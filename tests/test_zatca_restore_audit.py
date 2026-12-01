"""Run the production restore auditor on isolated, synthetic encrypted evidence."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.apps import apps
from django.conf import settings
from django.utils import timezone
from apps.engine.models import EngineJob
from apps.zatca.models import ZatcaDocumentRecord, ZatcaDocumentSnapshot, ZatcaEGSSequence, ZatcaIntegrationProfile, ZatcaOrchestrationRun, ZatcaSubmissionAttempt, ZatcaTransportExchange


@pytest.fixture(scope='session')
def restore_auditor():
    result = subprocess.run(['cargo', 'build', '--offline', '--locked', '-p', 'docgen-zatca-evidence', '--bin', 'docgen-zatca-restore-audit'],
        cwd=Path(settings.BASE_DIR) / 'rust', capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stderr[-5000:]
    return Path(settings.BASE_DIR) / 'rust' / 'target' / 'debug' / ('docgen-zatca-restore-audit.exe' if os.name == 'nt' else 'docgen-zatca-restore-audit')


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
@pytest.mark.parametrize('case', ['intact', 'wrong_key', 'changed_xml', 'wrong_chain_head', 'ambiguous_exchange', 'explicit_ambiguity', 'missing_sequence', 'bad_checkpoint', 'signing_intent', 'missing_token'])
def test_offline_restore_auditor_never_replays_or_exports_secrets(restore_auditor, business, vat_document, tmp_path, case):
    now = timezone.now()
    media = tmp_path / 'restored-media'
    root = media / 'zatca' / 'xml'
    secret = root / '_secrets' / 'fixture-secret.txt'
    secret.parent.mkdir(parents=True)
    key = b'\x01' * 32
    nonce = b'\x02' * 12  # Synthetic fixture only; production uses random nonces.
    profile_id = uuid4()
    value = (f'pkcs11:v1:simulation:{business.id}:{profile_id}:{uuid4()}'.encode()
        if case == 'missing_token' else b'qualification-secret-never-print-this')
    encrypted = nonce + AESGCM(key).encrypt(nonce, value, b'zatca.phase2.local-secret:v1')
    secret.write_text('enc:v1:' + base64.urlsafe_b64encode(encrypted).decode().rstrip('='))
    profile = ZatcaIntegrationProfile.objects.create(id=profile_id, business=business, environment='simulation', csid_reference='local:fixture-secret.txt',
        private_key_reference='local:fixture-secret.txt' if case == 'missing_token' else '')
    xml = b'<Invoice>Synthetic retained invoice</Invoice>'
    (root / 'signed.xml').write_bytes(xml)
    digest = hashlib.sha256(xml).hexdigest()
    record = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile,
        phase_level='phase2',
        xml_content=xml.decode(), xml_hash=digest, previous_invoice_hash=hashlib.sha256(b'0').hexdigest(), invoice_counter_value=1,
        signed_xml_artifact_path='signed.xml', submitted_xml_artifact_path='signed.xml')
    if case != 'missing_sequence':
        ZatcaEGSSequence.objects.create(business=business, profile=profile, latest_invoice_counter_value=2 if case == 'wrong_chain_head' else 1,
            latest_invoice_hash=digest, latest_record=record)
    job = EngineJob.objects.create(job_type='zatca.reporting.v1', business=business, state='pending', available_at=now,
        subject='qualification.jobs', aggregate_type='zatca_submission_attempt', aggregate_id=str(record.id), idempotency_key=str(record.id),
        result={'sealed_checkpoint': 'checkpoint:v1:corrupted'} if case == 'bad_checkpoint' else {})
    attempt = ZatcaSubmissionAttempt.objects.create(business=business, record=record, engine_job=job, action='reporting',
        queue_name='simulation', transport_executor='rust', request_hash=digest)
    if case in ['ambiguous_exchange', 'explicit_ambiguity']:
        ZatcaTransportExchange.objects.create(submission_attempt=attempt, engine_job=job, engine_attempt_number=1,
            action='reporting', environment='simulation', state='ambiguous' if case == 'explicit_ambiguity' else 'sending', request_hash=digest)
    if case == 'changed_xml': (root / 'signed.xml').write_bytes(b'tampered')
    if case == 'signing_intent':
        vat_document.document_mode = 'zatca_phase2_sandbox'
        vat_document.save(update_fields=['document_mode'])
        snapshot = ZatcaDocumentSnapshot.objects.create(business=business, document=vat_document, integration_profile=profile, environment='simulation')
        ZatcaOrchestrationRun.objects.create(business=business, record=record, profile=profile, snapshot=snapshot, engine_job=job,
            state='processing', expected_snapshot_hash='synthetic', expected_record_updated_at=record.updated_at,
            metadata={'signing_intent': {'invoice_counter_value': 1}})
    db = settings.DATABASES['default']
    assert str(db['NAME']).startswith('test_')
    chosen_key = b'\x03' * 32 if case == 'wrong_key' else key
    env = {**os.environ, 'DB_HOST': str(db['HOST']), 'DB_PORT': str(db['PORT']), 'DB_USER': str(db['USER']), 'DB_PASSWORD': str(db['PASSWORD']),
        'RUNTIME_MEDIA_ROOT': str(media), 'ZATCA_PHASE2_ARTIFACT_ROOT': str(root),
        'ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY': base64.urlsafe_b64encode(chosen_key).decode().rstrip('='),
        'RUST_ZATCA_CHECKPOINT_SECRET_KEY': base64.urlsafe_b64encode(key).decode().rstrip('=')}
    if case == 'missing_token':
        env.update(RUST_ZATCA_PKCS11_BRIDGE_ROOT=str(tmp_path / 'missing-adapter'), RUST_ZATCA_PRIVATE_WORK_ROOT=str(tmp_path / 'private-work'))
    result = subprocess.run([str(restore_auditor), '--database', str(db['NAME'])], env=env, capture_output=True, text=True, timeout=30)
    report = json.loads(result.stdout)
    assert report['passed'] == (case == 'intact'), report
    assert (result.returncode == 0) == report['passed']
    assert report['replay_authorized'] is False
    assert report['pending_jobs'] == 1
    if case == 'signing_intent':
        assert report['unresolved_signing_intents'] == 1
        assert any(item['kind'] == 'signing_outcome_requires_reconciliation' for item in report['findings'])
    if case == 'missing_token':
        assert report['token_keys_checked'] == 0
        assert any(item['kind'] == 'restored_token_key_unavailable' for item in report['findings'])
    assert value.decode() not in result.stdout + result.stderr
    job.refresh_from_db()
    assert job.state == 'pending'
    rejected = subprocess.run([str(restore_auditor), '--database', 'production'], env=env, capture_output=True, text=True, timeout=10)
    assert rejected.returncode != 0
    assert rejected.stdout == ''
