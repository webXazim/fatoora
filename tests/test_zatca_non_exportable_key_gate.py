"""Cutover cannot accept a checkbox, stale key proof or exportable key."""
import hashlib
from types import SimpleNamespace
import pytest
from apps.zatca.services.phase2.cutover import _non_exportable_key_evidence


@pytest.mark.parametrize('mutation', ['missing', 'wrong_reference', 'extractable', 'sensitive', 'always_sensitive', 'never_extractable', 'generated_in_module', 'private_export_rejected', 'untyped_boolean', 'bad_module_hash', 'valid'])
def test_cutover_key_proof_is_bound_to_the_current_key(mutation):
    reference = 'local:synthetic/unit/opaque-token-reference.txt'
    proof = {'backend': 'pkcs11', 'module_sha256': 'a' * 64, 'extractable': False, 'sensitive': True, 'always_sensitive': True,
        'never_extractable': True, 'generated_in_module': True, 'private_export_rejected': True,
        'reference_sha256': hashlib.sha256(reference.encode()).hexdigest()}
    if mutation == 'missing': proof = {}
    elif mutation == 'wrong_reference': reference += '-rotated'
    elif mutation == 'extractable': proof['extractable'] = True
    elif mutation == 'untyped_boolean': proof['sensitive'] = 1
    elif mutation == 'bad_module_hash': proof['module_sha256'] = 'unapproved-module'
    elif mutation != 'valid': proof[mutation] = False
    profile = SimpleNamespace(metadata={'key_protection': proof}, private_key_reference=reference)
    assert bool(_non_exportable_key_evidence(profile)) is (mutation == 'valid')
