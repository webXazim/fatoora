"""Exercise the real Rust transition against Django's disposable PostgreSQL schema."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import quote
from uuid import uuid4

import pytest
from django.conf import settings
from django.apps import apps
from django.utils import timezone
from apps.documents.enums import DocumentMode

from apps.engine.models import EngineJob
from apps.zatca.models import ZatcaDocumentRecord, ZatcaEGSSequence, ZatcaIntegrationProfile, ZatcaSubmissionAttempt, ZatcaTransportExchange
from apps.zatca.services.phase2.clearance_disabled import accepted_clearance_disabled_reporting
from apps.zatca.services.phase2.production_submit import queue_name_for_profile
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle
from apps.zatca.services.phase2.evidence_policy import select_official_xml_for_download


@pytest.fixture(scope='session')
def transport_test_binary():
    result = subprocess.run(
        ['cargo', 'test', '--offline', '--locked', '-p', 'docgen-zatca-transport', '--no-run', '--message-format=json'],
        cwd=Path(settings.BASE_DIR) / 'rust', capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, result.stderr[-4000:]
    binaries = [item['executable'] for line in result.stdout.splitlines() if line.startswith('{')
                for item in [json.loads(line)] if item.get('reason') == 'compiler-artifact'
                and item.get('target', {}).get('name') == 'docgen_zatca_transport'
                and item.get('profile', {}).get('test') and item.get('executable')]
    assert len(binaries) == 1
    return binaries[0]


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
@pytest.mark.parametrize('environment', ['sandbox', 'simulation', 'production'])
def test_retained_303_creates_one_reporting_attempt_without_changing_xml(business, vat_document, transport_test_binary, environment):
    assert settings.DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql', 'This qualification requires disposable PostgreSQL.'
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment=environment, transport_mode='live', phase2_enabled=True)
    assert queue_name_for_profile(profile) == environment
    xml = '<Invoice>Immutable signed fixture bytes</Invoice>'
    digest = hashlib.sha256(xml.encode()).hexdigest()
    record = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile,
        invoice_profile='standard', invoice_kind='invoice', xml_content=xml, is_immutable=True,
        sdk_validation_status='passed', sdk_validated_at=timezone.now(), compliance_status='phase2_submitted')
    sequence = ZatcaEGSSequence.objects.create(business=business, profile=profile, latest_invoice_counter_value=12,
        latest_invoice_hash=digest, latest_record=record)
    job = EngineJob.objects.create(business=business, job_type='zatca.transport.clearance.v1', subject='fixture.clearance',
        idempotency_key=f'fixture:{uuid4()}', aggregate_type='zatca_submission_attempt', aggregate_id=str(record.id), payload={}, available_at=timezone.now())
    attempt = ZatcaSubmissionAttempt.objects.create(business=business, record=record, action='clearance', status='processing',
        queue_name=environment, request_hash=digest, engine_job=job, transport_executor='rust', transport_contract_version=1,
        request_payload={'security_metadata': {'document_uuid': str(uuid4()), 'invoice_hash_sha256_base64': 'fixture'}})
    exchange = ZatcaTransportExchange.objects.create(submission_attempt=attempt, engine_job=job, engine_attempt_number=1,
        state='failed', action='clearance', environment=environment, request_hash=digest, http_status_code=303,
        response_payload={'message': 'Clearance is disabled'}, completed_at=timezone.now())
    payload = {'contract_version': 1, 'submission_attempt_id': str(attempt.id), 'record_id': str(record.id),
        'profile_id': str(profile.id), 'action': 'clearance', 'request_hash': digest, 'expected_environment': environment}
    database = settings.DATABASES['default']
    assert str(database['NAME']).startswith('test_'), 'Use the disposable Django test database.'
    url = f"postgresql://{quote(str(database['USER']), safe='')}:{quote(str(database['PASSWORD']), safe='')}@{database['HOST']}:{database['PORT']}/{quote(str(database['NAME']), safe='')}"
    env = {**os.environ, 'ZATCA_QUALIFICATION_DATABASE_URL': url,
        'ZATCA_QUALIFICATION_JOB_ID': str(job.id), 'ZATCA_QUALIFICATION_JOB_PAYLOAD': json.dumps(payload)}
    result = subprocess.run([transport_test_binary, '--ignored', '--exact',
        'clearance_disabled::tests::postgres_reporting_transition_is_idempotent', '--nocapture'],
        env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    report = record.submission_attempts.get(action='reporting')
    assert report.queue_name == environment
    assert report.request_payload['clearance_disabled_source'] == {'attempt_id': str(attempt.id), 'exchange_id': str(exchange.id)}
    assert accepted_clearance_disabled_reporting(record) is None  # Queued is not accepted.
    report.status = 'succeeded'
    report.http_status_code = 200
    report.completed_at = timezone.now()
    report.response_payload = {'validationResults': {'status': 'PASS', 'errorMessages': []}, 'reportingStatus': 'REPORTED'}
    report.save()
    assert accepted_clearance_disabled_reporting(record) == report
    vat_document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION if environment == 'production' else DocumentMode.ZATCA_PHASE2_SANDBOX
    vat_document.save(update_fields=['document_mode'])
    record.refresh_from_db()
    record.compliance_status = 'phase2_accepted'
    record.save(update_fields=['compliance_status'])
    lifecycle = build_phase2_business_lifecycle(vat_document, record)
    assert lifecycle.business_status == 'Reported'
    assert lifecycle.customer_copy_allowed is True
    assert select_official_xml_for_download(record) == (xml, 'reported_signed_xml', digest)
    # A copied or corrupt instruction cannot authorize customer output.
    exchange.environment = 'sandbox' if environment != 'sandbox' else 'simulation'
    exchange.save(update_fields=['environment'])
    assert accepted_clearance_disabled_reporting(record) is None
    assert build_phase2_business_lifecycle(vat_document, record).customer_copy_allowed is False
    record.refresh_from_db()
    assert record.xml_content == xml
    sequence.refresh_from_db()
    assert sequence.latest_invoice_counter_value == 12
    assert sequence.latest_invoice_hash == digest


@pytest.mark.django_db
def test_standard_reporting_success_without_a_retained_instruction_is_not_customer_evidence(business, vat_document):
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment='simulation')
    record = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile,
        invoice_profile='standard', xml_content='<Invoice/>', is_immutable=True, sdk_validation_status='passed', sdk_validated_at=timezone.now())
    ZatcaSubmissionAttempt.objects.create(business=business, record=record, action='reporting', status='succeeded', queue_name='simulation',
        transport_executor='rust', http_status_code=200, request_hash=hashlib.sha256(b'<Invoice/>').hexdigest(),
        response_payload={'validationResults': {'status': 'PASS'}, 'reportingStatus': 'REPORTED'}, completed_at=timezone.now())
    assert accepted_clearance_disabled_reporting(record) is None
