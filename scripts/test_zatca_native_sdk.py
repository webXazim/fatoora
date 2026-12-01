#!/usr/bin/env python3
"""Run native Rust invoice/CSR regression against the pinned real SDK, offline.

Sample keys are extracted from the checksum-verified official archive into a
disposable directory. No taxpayer credentials, database, or gateway are used.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from rust_test_gate import run_required_rust_test

ROOT = Path(__file__).resolve().parents[1]
SDK_NAME = 'zatca-einvoicing-sdk-Java-238-R3.4.8'
ARCHIVE_SHA = '91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6'
JAVA_IMAGE = 'eclipse-temurin:11-jre@sha256:ad419849e59e2c7a325078dff5eb64db6f61c8872e316dfd501031ed72efc2dd'


def verify_sdk(root):
    manifest = json.loads((root / 'source-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('sdk') != SDK_NAME or manifest.get('archive_sha256') != ARCHIVE_SHA:
        raise SystemExit('SDK manifest does not match the pinned official archive')
    digests = manifest.get('runtime_sha256', {})
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    if len(digests) != manifest.get('runtime_file_count') or actual != set(digests) | {'source-manifest.json'}:
        raise SystemExit('SDK file inventory is incomplete or modified')
    for relative, expected in digests.items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise SystemExit(f'SDK file checksum mismatch: {relative}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--java', default=os.getenv('ZATCA_PHASE2_SDK_JAVA_BIN', '/opt/java/openjdk/bin/java'))
    parser.add_argument('--docker', action='store_true', help='Use a pinned Java 11 container with networking disabled')
    parser.add_argument('--prebuilt-test-binary', type=Path, help='Use a freshly compiled Linux test binary, e.g. from WSL')
    args = parser.parse_args()
    if hashlib.sha256(args.archive.read_bytes()).hexdigest() != ARCHIVE_SHA:
        parser.error('official SDK archive SHA-256 differs from the pinned runtime')
    sdk = ROOT / 'vendor' / 'zatca_sdk' / SDK_NAME
    verify_sdk(sdk)
    binary = args.prebuilt_test_binary
    if binary is None:
        if os.name == 'nt' and args.docker:
            parser.error('Docker requires a prebuilt Linux test binary; omit --docker for native Windows testing')
        result = subprocess.run(['cargo','test','-p','docgen-zatca-engine','--locked','--no-run','--message-format=json'],
            cwd=ROOT / 'rust', check=True, text=True, stdout=subprocess.PIPE)
        for line in result.stdout.splitlines():
            item = json.loads(line)
            if item.get('reason') == 'compiler-artifact' and item.get('target', {}).get('name') == 'docgen_zatca_engine' and item.get('profile', {}).get('test') and item.get('executable'):
                binary = Path(item['executable'])
    if binary is None or not binary.is_file():
        parser.error('Rust SDK test executable was not produced')
    sources = [ROOT / 'rust/Cargo.lock', *ROOT.glob('rust/crates/zatca-engine/**/*.rs'), *ROOT.glob('rust/crates/zatca-secrets/**/*.rs')]
    if binary.stat().st_mtime < max(path.stat().st_mtime for path in sources):
        parser.error('test executable predates the runtime source; compile it again')
    if args.docker and not binary.resolve().is_relative_to(ROOT):
        parser.error('container test binary must be inside the repository')
    with tempfile.TemporaryDirectory(prefix='zatca-public-sdk-samples-') as folder:
        samples = Path(folder)
        with zipfile.ZipFile(args.archive) as bundle:
            for name in ('cert.pem','ec-secp256k1-priv-key.pem'):
                path = samples / name
                path.write_bytes(bundle.read(f'{SDK_NAME}/Data/Certificates/{name}'))
                path.chmod(0o600)
        common = {'RUST_ZATCA_SIGNER_BACKEND':'local-pem', 'ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY':'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'}
        if args.docker:
            env = {**common, 'ZATCA_PHASE2_ARTIFACT_ROOT':'/tmp/docs-zatca-sdk-test/runtime',
                'ZATCA_PHASE2_SDK_ROOT':f'/app/vendor/zatca_sdk/{SDK_NAME}', 'ZATCA_PHASE2_SDK_JAVA_BIN':'/opt/java/openjdk/bin/java',
                'ZATCA_SDK_TEST_SAMPLE_DIR':'/sdk-test-samples'}
            command = ['docker','run','--rm','--network','none','--hostname','docs-zatca-sdk-test',
                '--add-host','docs-zatca-sdk-test:127.0.0.1','-v',f'{ROOT.resolve()}:/app:ro','-v',f'{samples.resolve()}:/sdk-test-samples:ro']
            for key, value in env.items():
                command.extend(['-e',f'{key}={value}'])
            command += [JAVA_IMAGE, '/app/' + binary.resolve().relative_to(ROOT).as_posix()]
            run_required_rust_test(command, 'sdk_tests::official_sdk_native_invoice_matrix')
        else:
            java = Path(shutil.which(args.java) or args.java).resolve()
            test_root = Path(tempfile.gettempdir()) / 'docs-zatca-sdk-test'
            test_root.mkdir(mode=0o700, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=test_root, prefix='native-') as runtime, tempfile.TemporaryDirectory(dir='/dev/shm' if sys.platform.startswith('linux') else test_root, prefix='zatca-private-') as private_work:
                env = {**os.environ, **common, 'ZATCA_PHASE2_ARTIFACT_ROOT':runtime, 'RUST_ZATCA_PRIVATE_WORK_ROOT':private_work,
                    'ZATCA_PHASE2_SDK_ROOT':str(sdk), 'ZATCA_PHASE2_SDK_JAVA_BIN':str(java), 'ZATCA_SDK_TEST_SAMPLE_DIR':str(samples)}
                run_required_rust_test([str(binary.resolve())], 'sdk_tests::official_sdk_native_invoice_matrix', env=env)
                subprocess.run([sys.executable, str(ROOT / 'scripts/test_zatca_signing_trust.py'), str(binary.resolve())],
                    env={**env, 'ZATCA_TRUST_RUN_SDK': '1'}, check=True)
    print('Native SDK regression passed. Live sandbox/simulation and production acceptance remain separate checks.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
