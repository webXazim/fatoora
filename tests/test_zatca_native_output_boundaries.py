"""Synthetic retained gateway evidence exercised through actual Rust output consumers."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import quote
from uuid import uuid4

import pytest
from django.apps import apps
from django.conf import settings
from django.utils import timezone

from apps.documents.enums import DocumentMode
from apps.documents.models import DocumentArtifact
from apps.engine.models import EngineJob
from apps.zatca.models import ZatcaDocumentRecord, ZatcaDocumentSnapshot, ZatcaIntegrationProfile, ZatcaSubmissionAttempt, ZatcaTransportExchange


@pytest.fixture(scope='session')
def output_test_binary():
    result = subprocess.run(['cargo', 'test', '--offline', '--locked', '-p', 'docgen-documents', '--no-run', '--message-format=json'],
                            cwd=Path(settings.BASE_DIR) / 'rust', capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stderr[-5000:]
    return next(item['executable'] for line in result.stdout.splitlines() if line.startswith('{')
                for item in [json.loads(line)] if item.get('reason') == 'compiler-artifact'
                and item.get('target', {}).get('name') == 'docgen_documents' and item.get('executable'))


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def jhash(value):
    return sha(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')))


@pytest.mark.django_db(transaction=True, available_apps=[config.name for config in apps.get_app_configs()])
@pytest.mark.parametrize('environment', ['sandbox', 'simulation', 'production'])
@pytest.mark.parametrize('case', ['cleared', 'reported_303', 'simplified_pending', 'missing_exchange', 'wrong_environment',
                                'wrong_hash', 'missing_cleared_xml', 'reporting_without_303', 'unbound_pdf', 'gateway_errors', 'mismatched_cleared_response'])
def test_rust_output_consumers_require_matching_evidence(output_test_binary, business, vat_document, user, environment, case):
    now = timezone.now()
    standard = case != 'simplified_pending'
    lane = 'standard' if standard else 'simplified'
    mode = DocumentMode.ZATCA_PHASE2_PRODUCTION if environment == 'production' else DocumentMode.ZATCA_PHASE2_SANDBOX
    vat_document.document_mode = mode
    vat_document.status = 'issued'
    vat_document.save(update_fields=['document_mode', 'status'])
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment=environment)
    qr = base64.b64encode(b'\x01\x06Seller\x02\x0f300000000000003\x03\x142026-11-02T10:00:00Z\x04\x06115.00\x05\x0515.00').decode()
    cleared_qr = base64.b64encode(base64.b64decode(qr) + b'\x06\x04hash').decode()
    digest = base64.b64encode(b'a' * 32).decode()

    def xml(code):
        return (f'<Invoice><UUID>{vat_document.id}</UUID><Reference Id="invoiceSignedData"><DigestValue>{digest}</DigestValue></Reference>'
                f'<AdditionalDocumentReference><ID>QR</ID><Attachment><EmbeddedDocumentBinaryObject>{code}</EmbeddedDocumentBinaryObject></Attachment></AdditionalDocumentReference></Invoice>')

    signed = xml(qr)
    cleared = xml(cleared_qr) if case not in ('missing_cleared_xml', 'reported_303', 'reporting_without_303', 'simplified_pending') else ''
    canonical = {'document_id': str(vat_document.id), 'document_number': 'INV/001', 'issue_date': '2026-11-02',
                 'issue_datetime': '2026-11-02T13:00:00+03:00', 'invoice_profile': lane,
                 'seller': {'vat_number': '300000000000003'}}
    canonical_hash = jhash(canonical)
    record = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile,
        invoice_profile=lane, phase_level='phase2', compliance_status='phase2_accepted' if standard else 'phase2_submitted',
        canonical_payload=canonical, xml_content=signed, xml_hash=(b'a' * 32).hex(), qr_code_base64=qr,
        cleared_xml_content=cleared, cleared_xml_artifact_path='cleared.xml' if cleared else '',
        is_immutable=True, sdk_validation_status='passed', sdk_validated_at=now)
    ZatcaDocumentSnapshot.objects.create(business=business, document=vat_document, integration_profile=profile,
        environment=environment, document_mode=mode, invoice_profile=lane, invoice_kind='invoice',
        frozen_canonical_payload=canonical, canonical_payload_hash=canonical_hash, snapshot_hash='fixture-snapshot',
        frozen_normalized_payload={}, frozen_at=now, is_locked=True)
    job = EngineJob.objects.create(job_type='zatca.reporting.v1', business=business, state='pending', available_at=now,
        subject='qualification.jobs', aggregate_type='zatca_submission_attempt', aggregate_id=str(uuid4()), idempotency_key=str(uuid4()))
    action = 'reporting' if case in ('reported_303', 'reporting_without_303', 'simplified_pending') else 'clearance'
    response = {'validationResults': {'status': 'PASS', 'errorMessages': []}, 'clearanceStatus': 'CLEARED'} if action == 'clearance' else {'validationResults': {'status': 'PASS', 'errorMessages': []}, 'reportingStatus': 'REPORTED'}
    if action == 'clearance': response['clearedInvoice'] = base64.b64encode((signed if case == 'mismatched_cleared_response' else cleared).encode()).decode()
    if case == 'gateway_errors': response['validationResults']['errorMessages'] = [{'code': 'REJECTED'}]
    request = {'security_metadata': {'document_uuid': str(vat_document.id), 'invoice_hash_sha256_base64': digest}}
    request_hash = sha(signed) if case != 'wrong_hash' else 'incorrect'
    attempt = ZatcaSubmissionAttempt.objects.create(business=business, record=record, engine_job=job, transport_executor='rust',
        action=action, status='pending' if not standard else 'succeeded', queue_name=environment,
        request_payload=request, request_hash=request_hash, response_payload=response, response_hash=jhash(response),
        http_status_code=200, completed_at=now)
    if case == 'reported_303':
        source_job = EngineJob.objects.create(job_type='zatca.clearance.v1', business=business, state='succeeded', available_at=now,
            subject='qualification.jobs', aggregate_type='zatca_submission_attempt', aggregate_id=str(uuid4()), idempotency_key=str(uuid4()))
        source = ZatcaSubmissionAttempt.objects.create(business=business, record=record, engine_job=source_job, transport_executor='rust',
            action='clearance', status='failed', queue_name=environment, request_hash=sha(signed), http_status_code=303,
            metadata={'clearance_disabled_reporting_attempt_id': str(attempt.id)}, completed_at=now)
        exchange = ZatcaTransportExchange.objects.create(submission_attempt=source, engine_job=source_job, engine_attempt_number=1,
            action='clearance', environment=environment, request_hash=sha(signed), state='failed', http_status_code=303, completed_at=now)
        request['clearance_disabled_source'] = {'attempt_id': str(source.id), 'exchange_id': str(exchange.id)}
        attempt.request_payload = request
        attempt.save(update_fields=['request_payload'])
    if case != 'missing_exchange':
        ZatcaTransportExchange.objects.create(submission_attempt=attempt, engine_job=job, engine_attempt_number=1,
            action=action, environment=('sandbox' if environment != 'sandbox' else 'simulation') if case == 'wrong_environment' else environment,
            request_hash=request_hash, state='succeeded', response_payload=response, response_hash=jhash(response), http_status_code=200, completed_at=now)
    allowed = case in ('cleared', 'reported_303', 'simplified_pending', 'unbound_pdf')
    source_label = 'cleared_xml' if cleared else 'reported_signed_xml' if standard else 'signed_xml'
    proof = {'snapshot_hash': 'fixture-snapshot', 'canonical_payload_hash': canonical_hash, 'signed_xml_sha256': sha(signed),
             'official_xml_sha256': sha(cleared or signed), 'source': source_label, 'environment': environment, 'attempt_id': str(attempt.id)}
    artifact = DocumentArtifact.objects.create(document=vat_document, kind='pdf', file='documents/artifacts/fixture.pdf',
        checksum='fixture-pdf-checksum', mime_type='application/pdf', size_bytes=123, created_by=user,
        metadata={} if case == 'unbound_pdf' else {'phase2_evidence': proof})
    database = settings.DATABASES['default']
    assert str(database['NAME']).startswith('test_')
    url = f"postgresql://{quote(str(database['USER']), safe='')}:{quote(str(database['PASSWORD']), safe='')}@{database['HOST']}:{database['PORT']}/{quote(str(database['NAME']), safe='')}"
    fixture = {'business_id': str(business.id), 'document_id': str(vat_document.id), 'artifact_id': str(artifact.id), 'actor_id': user.id,
               'allowed': allowed, 'pdf_bound': case != 'unbound_pdf', 'filename': '300000000000003_20261102T130000_INV-001.xml',
               'source': source_label, 'qr': cleared_qr if cleared else qr}
    result = subprocess.run([output_test_binary, '--ignored', '--exact', 'phase2_qualification::postgres_customer_output_boundaries', '--nocapture'],
        env={**os.environ, 'ZATCA_QUALIFICATION_DATABASE_URL': url, 'ZATCA_OUTPUT_FIXTURE': json.dumps(fixture),
             'DOCGEN_PUBLIC_BASE_URL': 'https://docs.example.invalid', 'RUST_DELIVERY_LINK_MAX_AGE_SECONDS': '300',
             'CS_MAILER_API_URL': '', 'EMAIL_HOST': 'smtp.example.invalid', 'EMAIL_PORT': '587',
             'EMAIL_HOST_USER': 'qualification@example.invalid', 'EMAIL_HOST_PASSWORD': 'synthetic-test-only',
             'DEFAULT_FROM_EMAIL': 'qualification@example.invalid', 'EMAIL_USE_TLS': 'true', 'EMAIL_USE_SSL': 'false',
             'RUST_DELIVERY_SIGNING_KEY': base64.urlsafe_b64encode(b'\x11' * 32).decode().rstrip('=')}, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
