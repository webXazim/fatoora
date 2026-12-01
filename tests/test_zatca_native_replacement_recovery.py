"""An accepted technical replacement closes only its own rejected reporting job."""
import json
import os
import subprocess
from urllib.parse import quote
from uuid import uuid4
import pytest
from django.apps import apps
from django.conf import settings
from django.utils import timezone
from apps.documents.models import DocumentRelation
from apps.engine.models import EngineJob
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaReportingJob, ZatcaSubmissionAttempt
from tests.test_zatca_clearance_disabled import transport_test_binary


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
@pytest.mark.parametrize('environment', ['sandbox', 'simulation', 'production'])
@pytest.mark.parametrize('case', ['accepted', 'unlinked', 'wrong_unit', 'unaccepted'])
def test_native_replacement_recovery(transport_test_binary, business, user, vat_document, document_factory, environment, case):
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment=environment)
    original = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile,
        invoice_profile='simplified', compliance_status='phase2_rejected', is_immutable=True)
    ZatcaReportingJob.objects.create(business=business, record=original, status='failed', first_due_at=timezone.now())
    document = document_factory(business=business, created_by=user, definition=vat_document.definition, document_number='REPLACEMENT-001')
    target_profile = ZatcaIntegrationProfile.objects.create(business=business, environment=environment) if case == 'wrong_unit' else profile
    record = ZatcaDocumentRecord.objects.create(business=business, document=document, integration_profile=target_profile,
        invoice_profile='simplified', compliance_status='phase2_submitted' if case == 'unaccepted' else 'phase2_accepted',
        canonical_payload={'technical_resubmission_source': {'record_id': str(original.id), 'document_id': str(vat_document.id)}})
    if case != 'unlinked': DocumentRelation.objects.create(from_document=document, to_document=vat_document, relation_type='replaces', created_by=user)
    job = EngineJob.objects.create(business=business, job_type='zatca.reporting.v1', subject='qualification.jobs', available_at=timezone.now(), idempotency_key=str(uuid4()))
    attempt = ZatcaSubmissionAttempt.objects.create(business=business, record=record, action='reporting', status='succeeded', queue_name=environment,
        request_hash='fixture', engine_job=job, transport_executor='rust', transport_contract_version=1)
    payload = {'contract_version': 1, 'submission_attempt_id': str(attempt.id), 'record_id': str(record.id), 'profile_id': str(target_profile.id),
        'action': 'reporting', 'request_hash': 'fixture', 'expected_environment': environment}
    db = settings.DATABASES['default']; assert str(db['NAME']).startswith('test_')
    url = f"postgresql://{quote(str(db['USER']), safe='')}:{quote(str(db['PASSWORD']), safe='')}@{db['HOST']}:{db['PORT']}/{quote(str(db['NAME']), safe='')}"
    fixture = {'job_id': str(job.id), 'job_payload': payload, 'original_record_id': str(original.id), 'allowed': case == 'accepted'}
    result = subprocess.run([transport_test_binary, '--ignored', '--exact', 'tests::postgres_accepted_replacement_reconciles_original_once', '--nocapture'],
        env={**os.environ, 'ZATCA_QUALIFICATION_DATABASE_URL': url, 'ZATCA_REPLACEMENT_FIXTURE': json.dumps(fixture)}, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout+result.stderr
