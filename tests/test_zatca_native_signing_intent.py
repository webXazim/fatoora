"""Crash-window reservation recovery through the actual Rust SQL boundary."""
import json
import os
from pathlib import Path
import subprocess
from datetime import timedelta
from urllib.parse import quote

import pytest
from django.apps import apps
from django.conf import settings
from django.utils import timezone
from apps.documents.enums import DocumentMode
from apps.engine.models import EngineJob
from apps.zatca.models import ZatcaDocumentRecord, ZatcaDocumentSnapshot, ZatcaIntegrationProfile, ZatcaOrchestrationRun


@pytest.fixture(scope='session')
def orchestration_test_binary():
    result = subprocess.run(['cargo', 'test', '--offline', '--locked', '-p', 'docgen-zatca-orchestration', '--no-run', '--message-format=json'],
        cwd=Path(settings.BASE_DIR) / 'rust', capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stderr[-5000:]
    return next(item['executable'] for line in result.stdout.splitlines() if line.startswith('{')
                for item in [json.loads(line)] if item.get('reason') == 'compiler-artifact'
                and item.get('target', {}).get('name') == 'docgen_zatca_orchestration' and item.get('executable'))


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
@pytest.mark.parametrize('case', ['preflight_failure', 'post_intent_failure', 'same_record_restart', 'expired_other_record', 'lost_reservation', 'duplicate_guard'])
def test_native_signing_intent_survives_missing_artifact_checkpoint(orchestration_test_binary, business, vat_document, user, document_factory, case):
    now = timezone.now()
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment='simulation', transport_mode='live',
        is_active=True, phase2_enabled=True, production_credential_status='active', credential_generation=1,
        certificate_issued_at=now-timedelta(days=1), certificate_expires_at=now+timedelta(days=1),
        certificate_reference='local:synthetic-certificate.pem', private_key_reference='local:synthetic-key.pem')

    def prepare(document):
        document.document_mode = DocumentMode.ZATCA_PHASE2_SANDBOX
        document.save(update_fields=['document_mode'])
        snapshot = ZatcaDocumentSnapshot.objects.create(business=business, document=document, integration_profile=profile,
            environment='simulation', invoice_profile='simplified', snapshot_hash='synthetic-snapshot')
        record = ZatcaDocumentRecord.objects.create(business=business, document=document, integration_profile=profile,
            invoice_profile='simplified', compliance_status='phase1_ready')
        job = EngineJob.objects.create(job_type='zatca.orchestration.v1', business=business, state='pending', available_at=timezone.now(),
            subject='qualification.jobs', aggregate_type='zatca_document_record', aggregate_id=str(record.id), idempotency_key=str(record.id))
        run = ZatcaOrchestrationRun.objects.create(business=business, record=record, profile=profile, snapshot=snapshot,
            engine_job=job, expected_snapshot_hash=snapshot.snapshot_hash, expected_record_updated_at=record.updated_at)
        return record, run

    record, run = prepare(vat_document)
    fixture = {'case': case, 'business_id': str(business.id), 'profile_id': str(profile.id), 'record_id': str(record.id), 'run_id': str(run.id),
        'engine_job_id': str(run.engine_job_id), 'snapshot_id': str(run.snapshot_id), 'document_id': str(record.document_id),
        'expected_record_updated_at': record.updated_at.isoformat()}
    if case == 'expired_other_record':
        other = document_factory(business=business, created_by=user, definition=vat_document.definition, document_number='INTENT-002')
        other_record, other_run = prepare(other)
        fixture.update(other_record_id=str(other_record.id), other_run_id=str(other_run.id))
    db = settings.DATABASES['default']
    assert str(db['NAME']).startswith('test_')
    url = f"postgresql://{quote(str(db['USER']), safe='')}:{quote(str(db['PASSWORD']), safe='')}@{db['HOST']}:{db['PORT']}/{quote(str(db['NAME']), safe='')}"
    result = subprocess.run([orchestration_test_binary, '--ignored', '--exact', 'recovery_qualification::postgres_signing_intent_boundaries', '--nocapture'],
        env={**os.environ, 'ZATCA_QUALIFICATION_DATABASE_URL': url, 'ZATCA_SIGNING_INTENT_FIXTURE': json.dumps(fixture)}, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
@pytest.mark.parametrize('lane', ['standard', 'simplified'])
def test_native_sdk_signing_and_database_transport_handoff(orchestration_test_binary, business, vat_document, lane):
    """Real PKI + SDK + orchestration SQL; queues transport without sending it."""
    if os.getenv('ZATCA_TRUST_RUN_SDK') != '1':
        pytest.skip('requires the pinned SDK and Java 11 signing qualification environment')
    now = timezone.now()
    vat_document.document_mode = DocumentMode.ZATCA_PHASE2_SANDBOX
    vat_document.save(update_fields=['document_mode'])
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment='simulation', transport_mode='live',
        is_active=True, phase2_enabled=True, production_credential_status='active', credential_generation=1,
        certificate_issued_at=now-timedelta(days=1), certificate_expires_at=now+timedelta(days=1))
    seller = {'name': 'Synthetic seller', 'legal_name': 'Synthetic seller', 'vat_number': '300000000000003',
        'commercial_registration_number': '1010000000', 'address': 'King Road', 'building_number': '1234',
        'district': 'Olaya', 'city': 'Riyadh', 'country_code': 'SA', 'postal_code': '12345'}
    buyer = {**seller, 'name': 'Synthetic buyer', 'legal_name': 'Synthetic buyer', 'vat_number': '311111111111113'}
    canonical = {'document_id': str(vat_document.id), 'document_number': 'SIGN-001', 'document_code': 'vat_invoice',
        'document_type_code': '388', 'invoice_kind': 'invoice', 'invoice_profile': lane, 'issue_date': now.date().isoformat(),
        'issue_datetime': now.isoformat(), 'supply_date': now.date().isoformat(), 'currency_code': 'SAR', 'tax_currency_code': 'SAR', 'seller': seller,
        'buyer': buyer if lane == 'standard' else None,
        'lines': [{'index': 1, 'description': 'Service', 'quantity': '1.00', 'unit_price': '100.00', 'net_amount': '100.00',
            'tax_amount': '15.00', 'gross_amount': '115.00', 'vat_rate': '15.00', 'vat_category': 'standard'}],
        'subtotal_amount': '100.00', 'discount_amount': '0.00', 'adjustment_amount': '0.00', 'tax_amount': '15.00',
        'total_amount': '115.00', 'payable_amount': '115.00', 'references': [], 'previous_invoice_number': '', 'note_reason': ''}
    snapshot = ZatcaDocumentSnapshot.objects.create(business=business, document=vat_document, integration_profile=profile,
        environment='simulation', invoice_profile=lane, snapshot_hash='synthetic-handoff', frozen_canonical_payload=canonical)
    record = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile,
        invoice_profile=lane, compliance_status='phase1_ready')
    job = EngineJob.objects.create(job_type='zatca.orchestration.v1', business=business, state='pending', available_at=now,
        subject='qualification.jobs', aggregate_type='zatca_document_record', aggregate_id=str(record.id), idempotency_key=str(record.id))
    ZatcaOrchestrationRun.objects.create(business=business, record=record, profile=profile, snapshot=snapshot, engine_job=job,
        expected_snapshot_hash=snapshot.snapshot_hash, expected_record_updated_at=record.updated_at)
    db = settings.DATABASES['default']; assert str(db['NAME']).startswith('test_')
    url = f"postgresql://{quote(str(db['USER']), safe='')}:{quote(str(db['PASSWORD']), safe='')}@{db['HOST']}:{db['PORT']}/{quote(str(db['NAME']), safe='')}"
    fixture = {'business_id': str(business.id), 'engine_job_id': str(job.id),
        'payload': {'contract_version': 1, 'record_id': str(record.id), 'profile_id': str(profile.id), 'snapshot_id': str(snapshot.id),
            'document_id': str(vat_document.id), 'expected_snapshot_hash': snapshot.snapshot_hash,
            'expected_record_updated_at': record.updated_at.isoformat()}}
    result = subprocess.run([os.sys.executable, '-X', 'utf8', 'scripts/test_zatca_signing_trust.py', orchestration_test_binary,
        '--test-name', 'recovery_qualification::postgres_sdk_signed_handoff_is_atomic_and_replay_safe'], cwd=settings.BASE_DIR,
        env={**os.environ, 'ZATCA_QUALIFICATION_DATABASE_URL': url, 'ZATCA_HANDOFF_FIXTURE': json.dumps(fixture)},
        capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
