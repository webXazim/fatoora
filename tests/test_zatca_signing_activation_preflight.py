"""Deployment rejects unusable activation files without exposing their contents."""
import os
from pathlib import Path
import runpy
import pytest

check = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/vps_preflight.py'))['signing_activation_failures']


@pytest.mark.parametrize('case', ['valid', 'missing', 'short', 'multiline', 'non_ascii', 'oversized', 'exportable_backend'])
def test_signing_activation_deployment_boundary(tmp_path, case):
    pin = tmp_path / 'activation'
    values = {'short': b'123', 'multiline': b'synthetic\nactivation', 'non_ascii': b'\xff'*16, 'oversized': b'A'*1025}
    secret = values.get(case, b'synthetic-test-activation')
    if case != 'missing':
        pin.write_bytes(secret); pin.chmod(0o400)
    env = {'ZATCA_PKCS11_PIN_HOST_PATH': str(pin)}
    if case == 'exportable_backend': env['RUST_ZATCA_SIGNER_BACKEND'] = 'local-pem'
    # Linux CI must use the same identity as the isolated signing service.
    if os.name != 'nt' and os.getuid() != 1000 and case == 'valid':
        pytest.skip('valid deployment fixture requires service UID 1000')
    findings = check(env, tmp_path)
    assert bool(findings) is (case != 'valid')
    assert secret.decode('ascii', errors='backslashreplace') not in '\n'.join(findings)


@pytest.mark.skipif(os.name == 'nt', reason='POSIX deployment ownership and permission boundary')
def test_signing_activation_cannot_be_public_or_redirected(tmp_path):
    pin = tmp_path / 'activation'; pin.write_bytes(b'synthetic-test-activation'); pin.chmod(0o644)
    assert check({'ZATCA_PKCS11_PIN_HOST_PATH': str(pin)}, tmp_path)
    redirect = tmp_path / 'redirect'; redirect.symlink_to(pin)
    assert check({'ZATCA_PKCS11_PIN_HOST_PATH': str(redirect)}, tmp_path)
