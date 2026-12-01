#!/usr/bin/env python3
"""Offline Linux qualification using a new disposable software token, never a live token."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from test_zatca_native_sdk import ROOT, SDK_NAME, verify_sdk


def qualify_csr_shape(java, classpath, sdk, private, env):
    """Compare token CSRs with SDK-generated synthetic references, all in RAM.

    Reference keys are unrelated disposable SDK test keys. Taxpayer/token keys
    are never exported. Compare DER fields, OIDs and ASN.1 types, not text labels.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import ec
    def shape(csr):
        extensions = []
        for extension in csr.extensions:
            if isinstance(extension.value, x509.SubjectAlternativeName):
                value = [(type(name).__name__, name.value.public_bytes().hex()) for name in extension.value]
            elif isinstance(extension.value, x509.UnrecognizedExtension):
                value = extension.value.value.hex()
            else:
                raise AssertionError('unexpected CSR extension')
            extensions.append((extension.oid.dotted_string, extension.critical, value))
        assert isinstance(csr.public_key().curve, ec.SECP256K1)
        assert csr.is_signature_valid
        return csr.subject.public_bytes().hex(), extensions, csr.signature_algorithm_oid.dotted_string
    for environment in ['sandbox', 'simulation', 'production']:
        fields = dict(common_name='CS-CSR-Qualification', serial_number='1-CS|2-Docs|3-CSR-parity',
            organization_identifier='300000000000003', organization_unit_name='Riyadh', organization_name='Synthetic Seller',
            country_name='SA', invoice_type='1100', location_address='Riyadh', industry_business_category='Testing')
        request = private / f'{environment}-csr-request.json'
        output = private / f'{environment}-csr-result.json'
        request.write_text(json.dumps({**fields, 'environment': environment, 'business_id': str(uuid4()), 'profile_id': str(uuid4())}))
        subprocess.run([str(java), '--add-modules', 'jdk.crypto.cryptoki', '--add-exports',
            'jdk.crypto.cryptoki/sun.security.pkcs11.wrapper=ALL-UNNAMED', '-cp', classpath, 'CsZatcaPkcs11', 'generate', str(request), str(output)], env=env, check=True)
        reference = private / f'{environment}-reference.csr'
        properties = private / f'{environment}-reference.properties'
        properties.write_text(''.join('csr.'+key.replace('_', '.')+'='+value+'\n' for key, value in fields.items()))
        command = [str(java), '-jar', str(sdk / 'Apps/zatca-einvoicing-sdk-238-R3.4.8.jar'), '-csr', '-csrConfig',
            str(properties), '-privateKey', str(private / f'{environment}-reference-key.pem'), '-generatedCsr', str(reference), '-pem']
        if environment != 'production': command.append('-nonprod' if environment == 'sandbox' else '-sim')
        result = subprocess.run(command, env={**env, 'FATOORA_HOME': str(sdk / 'Apps'), 'SDK_CONFIG': str(sdk / 'Configuration/config.json')}, capture_output=True, text=True)
        assert result.returncode == 0 and reference.is_file(), 'official SDK CSR reference generation failed'
        actual = x509.load_pem_x509_csr(json.loads(output.read_text())['csr_pem'].encode())
        expected = x509.load_pem_x509_csr(reference.read_bytes())
        assert shape(actual) == shape(expected), f'CSR subject/extensions/type mismatch: {environment}'
        print(f'Official SDK CSR DER structure matched: {environment}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', default=os.getenv('ZATCA_PHASE2_SDK_JAVA_BIN', '/opt/java/openjdk/bin/java'))
    parser.add_argument('--javac')
    parser.add_argument('--module', default='/usr/lib/softhsm/libsofthsm2.so')
    parser.add_argument('--softhsm-util', default='softhsm2-util')
    parser.add_argument('--bridge-root', type=Path, help='Use the adapter compiled into a candidate image')
    parser.add_argument('--prebuilt-test-binary', type=Path)
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('run the protected-key qualification on Linux with a disposable SoftHSM module')
    library = Path(args.module).resolve(strict=True)
    if library.name != 'libsofthsm2.so':
        parser.error('this test creates a disposable software token; hardware module initialization is forbidden')
    sdk = ROOT / 'vendor/zatca_sdk' / SDK_NAME
    verify_sdk(sdk)
    java = Path(shutil.which(args.java) or args.java).resolve(strict=True)
    version = subprocess.run([str(java), '-version'], capture_output=True, text=True, check=True)
    if '"11.' not in version.stderr + version.stdout:
        parser.error('qualification requires Java 11')
    binary = args.prebuilt_test_binary
    if binary is None:
        build = subprocess.run(['cargo', 'test', '--offline', '--locked', '-p', 'docgen-zatca-engine', '--no-run', '--message-format=json'],
            cwd=ROOT / 'rust', capture_output=True, text=True, check=True)
        binary = next(Path(obj['executable']) for line in build.stdout.splitlines() if line.startswith('{')
            for obj in [json.loads(line)] if obj.get('executable') and obj.get('target', {}).get('name') == 'docgen_zatca_engine')
    binary = binary.resolve(strict=True)
    sources = [ROOT / 'rust/Cargo.lock', *ROOT.glob('rust/crates/zatca-engine/**/*.rs'), *ROOT.glob('rust/crates/zatca-secrets/**/*.rs')]
    if binary.stat().st_mtime < max(path.stat().st_mtime for path in sources):
        parser.error('test binary predates the signing source; compile it again')
    with tempfile.TemporaryDirectory(prefix='docs-zatca-token-qa-') as directory, tempfile.TemporaryDirectory(dir='/dev/shm', prefix='docs-zatca-pin-qa-') as ram:
        root, private = Path(directory), Path(ram)
        root.chmod(0o700); private.chmod(0o700)
        tokens = root / 'tokens'; tokens.mkdir(mode=0o700)
        config = root / 'softhsm2.conf'
        config.write_text(f'directories.tokendir = {tokens}\nobjectstore.backend = file\nobjectstore.umask = 0077\nlog.level = ERROR\n')
        config.chmod(0o600)
        pin = private / 'pin'; pin.write_text('12345678'); pin.chmod(0o400)
        label = 'CS-ZATCA-QA-' + uuid4().hex[:12]
        bridge = args.bridge_root
        if bridge is None:
            bridge = root / 'classes'; bridge.mkdir()
            javac = Path(args.javac).resolve(strict=True) if args.javac else java.with_name('javac')
            if not javac.is_file(): parser.error('provide Java 11 javac or --bridge-root from the candidate image')
            subprocess.run([str(javac), '--add-modules', 'jdk.crypto.cryptoki', '--add-exports',
                'jdk.crypto.cryptoki/sun.security.pkcs11.wrapper=ALL-UNNAMED', '-cp', str(sdk / 'Apps/zatca-einvoicing-sdk-238-R3.4.8.jar'),
                '-d', str(bridge), str(ROOT / 'rust/zatca-pkcs11/CsZatcaPkcs11.java')], check=True)
            (bridge / 'module.sha256').write_text(hashlib.sha256(library.read_bytes()).hexdigest())
        bridge = bridge.resolve(strict=True)
        if not (bridge / 'CsZatcaPkcs11.class').is_file(): parser.error('compiled adapter is missing')
        env = {**os.environ, 'SOFTHSM2_CONF': str(config), 'RUST_ZATCA_PKCS11_LIBRARY': str(library),
            'RUST_ZATCA_PKCS11_TOKEN_LABEL': label, 'RUST_ZATCA_PKCS11_PIN_FILE': str(pin),
            'RUST_ZATCA_PKCS11_BRIDGE_ROOT': str(bridge), 'ZATCA_PHASE2_SDK_JAVA_BIN': str(java), 'ZATCA_PHASE2_SDK_ROOT': str(sdk)}
        # Ignore deployment fingerprint configuration for this disposable module.
        env['RUST_ZATCA_PKCS11_MODULE_SHA256_FILE'] = str(bridge / 'module.sha256')
        binding = root / 'public-binding.json'
        env['ZATCA_TOKEN_QA_PUBLIC_BINDING'] = str(binding)
        # These published fixture PINs protect only this new throwaway token.
        # No deployment activation value or token configuration is inherited.
        initialized = subprocess.run([args.softhsm_util, '--module', str(library), '--init-token', '--free', '--label', label,
            '--so-pin', '87654321', '--pin', '12345678'], env=env, capture_output=True, text=True)
        if initialized.returncode: raise SystemExit('Disposable token initialization failed')
        subprocess.run([sys.executable, str(ROOT / 'scripts/test_zatca_signing_trust.py'), str(binary), '--pkcs11',
            '--test-name', 'pkcs11_tests::non_exportable_sdk_pipeline'], env=env, cwd=ROOT, check=True)
        request = private / 'health.json'; request.write_text('{}')
        classpath = os.pathsep.join([str(bridge), str(sdk / 'Apps/zatca-einvoicing-sdk-238-R3.4.8.jar')])
        qualify_csr_shape(java, classpath, sdk, private, env)
        command = [str(java), '--add-modules', 'jdk.crypto.cryptoki', '--add-exports',
            'jdk.crypto.cryptoki/sun.security.pkcs11.wrapper=ALL-UNNAMED', '-cp', classpath, 'CsZatcaPkcs11', 'health', str(request), str(private / 'health-result.json')]
        restored = root / 'restored-tokens'; shutil.copytree(tokens, restored)
        restored_config = root / 'restored.conf'
        restored_config.write_text(config.read_text().replace(str(tokens), str(restored)))
        public_binding = json.loads(binding.read_text())
        request.write_text(json.dumps({'key_reference': public_binding['key_reference']}))
        public_command = [*command]; public_command[-3] = 'public'
        subprocess.run(public_command, env={**env, 'SOFTHSM2_CONF': str(restored_config)}, check=True)
        restored_public = json.loads((private / 'health-result.json').read_text())
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        import base64
        expected_public = x509.load_pem_x509_certificate(public_binding['certificate_pem'].encode()).public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        assert base64.b64decode(restored_public['public_key_der']) == expected_public
        assert restored_public['key_protection']['extractable'] is False
        print('Copied token store restore passed: non-exportable key and certificate match')
        request.write_text('{}')
        wrong_pin = private / 'wrong-pin'; wrong_pin.write_text('00000000'); wrong_pin.chmod(0o400)
        exposed = private / 'exposed-pin'; exposed.write_text('12345678'); exposed.chmod(0o644)
        wrong_module = private / 'wrong-module.sha256'; wrong_module.write_text('0' * 64)
        for case, overrides in [('wrong activation', {'RUST_ZATCA_PKCS11_PIN_FILE': str(wrong_pin)}),
                                ('public activation file', {'RUST_ZATCA_PKCS11_PIN_FILE': str(exposed)}),
                                ('unapproved module', {'RUST_ZATCA_PKCS11_MODULE_SHA256_FILE': str(wrong_module)}),
                                ('missing token', {'RUST_ZATCA_PKCS11_TOKEN_LABEL': 'missing-qualification-token'})]:
            rejected = subprocess.run(command, env={**env, **overrides}, capture_output=True, text=True)
            assert rejected.returncode != 0, f'{case} must fail closed'
            print(f'Token boundary passed: {case}')
    print('Protected-key qualification passed. No ZATCA request, production token or customer delivery was used.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
