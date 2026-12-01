from __future__ import annotations

import pytest
from django.utils import timezone

from apps.zatca.enums import ZatcaSubmissionAction, ZatcaSubmissionStatus
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.cutover import build_production_cutover_readiness


def _check(readiness, key):
    return next(item for item in readiness['checks'] if item['key'] == key)


@pytest.mark.django_db
def test_cutover_uses_only_selected_egs_compliance_evidence(business, vat_document):
    selected = ZatcaIntegrationProfile.objects.create(business=business, environment='production', device_id='EGS-SELECTED')
    other = ZatcaIntegrationProfile.objects.create(business=business, environment='production', device_id='EGS-OTHER')
    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=vat_document,
        integration_profile=other,
        invoice_kind='invoice',
        invoice_profile='standard',
    )
    ZatcaSubmissionAttempt.objects.create(
        business=business,
        record=record,
        action=ZatcaSubmissionAction.COMPLIANCE_CHECK,
        status=ZatcaSubmissionStatus.SUCCEEDED,
        request_payload={'sdk_validation_status': 'passed'},
        queue_name='production',
        http_status_code=200,
        response_payload={'validationResults': {'status': 'PASS', 'errorMessages': []}},
        completed_at=timezone.now(),
        transport_executor='rust',
    )

    selected_readiness = build_production_cutover_readiness(business=business, profile=selected)
    other_readiness = build_production_cutover_readiness(business=business, profile=other)

    assert _check(selected_readiness, 'recent_rust_sdk_evidence')['status'] == 'blocked'
    assert _check(selected_readiness, 'successful_compliance_attempt')['status'] == 'blocked'
    assert _check(other_readiness, 'recent_rust_sdk_evidence')['status'] == 'ready'
    assert _check(other_readiness, 'successful_compliance_attempt')['status'] == 'ready'


@pytest.mark.django_db
def test_cutover_blocks_expired_or_revoked_production_csid(business):
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment='production',
        device_id='EGS-EXPIRED',
        production_credential_status='active',
        certificate_expires_at=timezone.now() - timezone.timedelta(minutes=1),
    )
    expired = build_production_cutover_readiness(business=business, profile=profile)
    assert _check(expired, 'production_credential_validity')['status'] == 'blocked'

    profile.certificate_expires_at = timezone.now() + timezone.timedelta(days=90)
    profile.production_credential_status = 'revoked'
    revoked = build_production_cutover_readiness(business=business, profile=profile)
    assert _check(revoked, 'production_credential_validity')['status'] == 'blocked'
