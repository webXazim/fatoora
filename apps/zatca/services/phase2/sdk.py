from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from lxml import etree

from apps.zatca.services.phase2.config import (
    _find_sdk_jar,
    _get_sdk_global_version,
    get_sdk_java_bin,
    get_sdk_command,
    get_sdk_root,
    get_sdk_timeout_seconds,
    is_sdk_validation_required,
)
from apps.zatca.services.phase2.security import load_signing_material


@dataclass(frozen=True, slots=True)
class SdkValidationResult:
    ok: bool
    status: str
    message: str
    raw_output: str = ''
    stage: str = ''


@dataclass(frozen=True, slots=True)
class SdkSigningResult:
    ok: bool
    status: str
    message: str
    signed_xml: str = ''
    raw_output: str = ''


def _pem_body(value: str) -> str:
    return ''.join(
        line.strip()
        for line in str(value or '').splitlines()
        if line.strip() and 'BEGIN ' not in line and 'END ' not in line
    )


def _extract_pih_value(xml_content: str) -> str:
    try:
        root = etree.fromstring(xml_content.encode('utf-8'), parser=etree.XMLParser(remove_blank_text=True))
    except Exception:
        return ''
    values = root.xpath(
        "//*[local-name()='AdditionalDocumentReference'][*[local-name()='ID' and normalize-space(text())='PIH']]"
        "//*[local-name()='EmbeddedDocumentBinaryObject']/text()"
    )
    return str(values[0]).strip() if values else ''


def _write_profile_sdk_config(*, tmp: Path, sdk_root: Path, profile, xml_content: str) -> Path:
    material = load_signing_material(profile)
    if material.private_key is None or material.certificate is None:
        raise ValueError('SDK profile config requires certificate and private key material.')

    cert_path = tmp / 'cert.txt'
    key_path = tmp / 'private-key.txt'
    pih_path = tmp / 'pih.txt'
    config_path = tmp / 'config.json'

    cert_path.write_text(_pem_body(material.certificate_pem), encoding='utf-8')
    key_pem = material.private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode('utf-8')
    key_path.write_text(_pem_body(key_pem), encoding='utf-8')
    pih_path.write_text(_extract_pih_value(xml_content), encoding='utf-8')

    base_config_path = sdk_root / 'Configuration' / 'config.json'
    config = json.loads(base_config_path.read_text(encoding='utf-8')) if base_config_path.exists() else {}
    config.update({
        'xsdPath': str(sdk_root / 'Data' / 'Schemas' / 'xsds' / 'UBL2.1' / 'xsd' / 'maindoc' / 'UBL-Invoice-2.1.xsd'),
        'enSchematron': str(sdk_root / 'Data' / 'Rules' / 'Schematrons' / 'CEN-EN16931-UBL.xsl'),
        'zatcaSchematron': str(sdk_root / 'Data' / 'Rules' / 'Schematrons' / '20210819_ZATCA_E-invoice_Validation_Rules.xsl'),
        'certPath': str(cert_path),
        'privateKeyPath': str(key_path),
        'pihPath': str(pih_path),
        'inputPath': str(sdk_root / 'Data' / 'Input'),
        'usagePathFile': str(sdk_root / 'Configuration' / 'usage.txt'),
    })
    config_path.write_text(json.dumps(config), encoding='utf-8')
    return config_path


def _sdk_env(*, sdk_root: Path, config_path: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env['FATOORA_HOME'] = str(sdk_root / 'Apps')
    if config_path is not None:
        env['SDK_CONFIG'] = str(config_path)
    return env


def _classify_sdk_output(output: str, *, returncode: int, stage_label: str) -> SdkValidationResult:
    normalized = output.upper()
    has_global_failed = 'GLOBAL VALIDATION RESULT = FAILED' in normalized
    has_global_passed = 'GLOBAL VALIDATION RESULT = PASSED' in normalized
    has_not_pass = 'NOT PASS' in normalized or 'NOTPASS' in normalized
    has_failed_validation = ' VALIDATION RESULT : FAILED' in normalized
    has_error = '[ERROR]' in normalized or 'EXCEPTION' in normalized

    if has_global_failed or has_not_pass or has_failed_validation:
        return SdkValidationResult(
            ok=False,
            status='failed',
            message=f'SDK {stage_label} validation failed.',
            raw_output=output,
            stage=stage_label,
        )

    if returncode == 0 and (has_global_passed or 'VALIDATION RESULT : PASSED' in normalized):
        return SdkValidationResult(
            ok=True,
            status='passed',
            message=f'SDK {stage_label} validation passed.',
            raw_output=output,
            stage=stage_label,
        )

    if has_error:
        return SdkValidationResult(
            ok=False,
            status='failed',
            message=f'SDK {stage_label} validation failed.',
            raw_output=output,
            stage=stage_label,
        )

    if returncode == 0:
        return SdkValidationResult(
            ok=True,
            status='passed',
            message=f'SDK {stage_label} validation command completed.',
            raw_output=output,
            stage=stage_label,
        )

    return SdkValidationResult(
        ok=False,
        status='failed',
        message=f'SDK {stage_label} validation failed.',
        raw_output=output,
        stage=stage_label,
    )


def run_sdk_validation(xml_content: str, *, stage: str | None = None, profile=None) -> SdkValidationResult:
    stage_label = (stage or 'xml').strip() or 'xml'
    command = get_sdk_command()

    if not command:
        if is_sdk_validation_required():
            return SdkValidationResult(
                ok=False,
                status='missing_sdk',
                message=f'SDK validation is required but no SDK command could be resolved for {stage_label}.',
                stage=stage_label,
            )
        return SdkValidationResult(
            ok=True,
            status='skipped',
            message=f'SDK validation command is not configured. {stage_label} validation was skipped.',
            stage=stage_label,
        )

    try:
        with tempfile.TemporaryDirectory(prefix='zatca_sdk_') as tmpdir:
            tmp = Path(tmpdir)
            xml_path = Path(tmpdir) / f'{stage_label}.xml'
            xml_path.write_text(xml_content, encoding='utf-8')

            rendered = command.format(xml_path=str(xml_path), stage=stage_label)
            env = None
            sdk_root = get_sdk_root()
            if profile is not None and sdk_root is not None:
                sdk_jar = _find_sdk_jar(sdk_root)
                if sdk_jar is None:
                    return SdkValidationResult(
                        ok=False,
                        status='missing_sdk',
                        message=f'SDK validation is required but no SDK jar could be resolved for {stage_label}.',
                        stage=stage_label,
                    )
                args = [
                    get_sdk_java_bin(),
                    '-Djdk.module.illegalAccess=deny',
                    '-Djdk.sunec.disableNative=false',
                    '-jar',
                    str(sdk_jar),
                ]
                global_version = _get_sdk_global_version(sdk_root)
                if global_version:
                    args.extend(['--globalVersion', global_version])
                args.extend(['-invoice', str(xml_path), '-validate'])
                completed = subprocess.run(
                    args,
                    env=_sdk_env(
                        sdk_root=sdk_root,
                        config_path=_write_profile_sdk_config(tmp=tmp, sdk_root=sdk_root, profile=profile, xml_content=xml_content),
                    ),
                    capture_output=True,
                    text=True,
                    timeout=get_sdk_timeout_seconds(),
                )
            else:
                completed = subprocess.run(
                    rendered,
                    shell=True,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=get_sdk_timeout_seconds(),
                )

            output = '\n'.join(
                part for part in [completed.stdout, completed.stderr] if part
            ).strip()

            return _classify_sdk_output(
                output,
                returncode=completed.returncode,
                stage_label=stage_label,
            )
    except subprocess.TimeoutExpired:
        return SdkValidationResult(
            ok=False,
            status='timeout',
            message=f'SDK {stage_label} validation timed out.',
            stage=stage_label,
        )
    except Exception as exc:
        return SdkValidationResult(
            ok=False,
            status='error',
            message=f'SDK {stage_label} validation crashed: {exc}',
            stage=stage_label,
        )


def run_sdk_signing(xml_content: str, *, profile) -> SdkSigningResult:
    sdk_root = get_sdk_root()
    if sdk_root is None:
        return SdkSigningResult(False, 'missing_sdk', 'SDK signing is unavailable because no SDK root could be resolved.')
    sdk_jar = _find_sdk_jar(sdk_root)
    if sdk_jar is None:
        return SdkSigningResult(False, 'missing_sdk', 'SDK signing is unavailable because no SDK jar could be resolved.')

    try:
        material = load_signing_material(profile)
        if material.private_key is None or material.certificate is None:
            return SdkSigningResult(False, 'missing_credentials', 'SDK signing requires profile certificate and private key material.')
        with tempfile.TemporaryDirectory(prefix='zatca_sdk_sign_') as tmpdir:
            tmp = Path(tmpdir)
            unsigned_path = tmp / 'unsigned.xml'
            signed_path = tmp / 'signed.xml'
            unsigned_path.write_text(xml_content, encoding='utf-8')
            config_path = _write_profile_sdk_config(tmp=tmp, sdk_root=sdk_root, profile=profile, xml_content=xml_content)

            args = [
                get_sdk_java_bin(),
                '-Djdk.module.illegalAccess=deny',
                '-Djdk.sunec.disableNative=false',
                '-jar',
                str(sdk_jar),
            ]
            global_version = _get_sdk_global_version(sdk_root)
            if global_version:
                args.extend(['--globalVersion', global_version])
            args.extend(['-invoice', str(unsigned_path), '-signedInvoice', str(signed_path), '-sign'])

            completed = subprocess.run(
                args,
                env=_sdk_env(sdk_root=sdk_root, config_path=config_path),
                capture_output=True,
                text=True,
                timeout=get_sdk_timeout_seconds(),
            )
            output = '\n'.join(part for part in [completed.stdout, completed.stderr] if part).strip()
            if completed.returncode == 0 and signed_path.exists():
                return SdkSigningResult(True, 'passed', 'SDK signing completed.', signed_path.read_text(encoding='utf-8'), output)
            return SdkSigningResult(False, 'failed', 'SDK signing failed.', '', output)
    except subprocess.TimeoutExpired:
        return SdkSigningResult(False, 'timeout', 'SDK signing timed out.')
    except Exception as exc:
        return SdkSigningResult(False, 'error', f'SDK signing crashed: {exc}')
