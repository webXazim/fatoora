from __future__ import annotations

import pytest
from django.utils import timezone

from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.production import build_compliance_check_coverage
from apps.zatca.services.phase2.rust_evidence import rust_compliance_sdk_evidence, successful_rust_attempt_count


def test_ordinary_taxpayer_vat_is_accepted_without_group_indicator():
    from apps.zatca.api.serializers import SAUDI_VAT_RE as onboarding
    from apps.zatca.services.phase2.data_dictionary import SAUDI_VAT_RE as dictionary
    for validator in (onboarding, dictionary):
        assert validator.fullmatch('300526831400003')
        assert validator.fullmatch('310000000110003')
        for invalid in ('3005268314000A3', '30052683140003', '200526831400003', '300526831400004'):
            assert not validator.fullmatch(invalid)


@pytest.fixture
def proven_attempt(business, vat_document):
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment='simulation', transport_mode='live', phase2_enabled=True)
    record = ZatcaDocumentRecord.objects.create(business=business, document=vat_document, integration_profile=profile,
        invoice_kind='invoice', invoice_profile='standard', sdk_validation_status='passed', sdk_validated_at=timezone.now(), is_immutable=True)
    attempt = ZatcaSubmissionAttempt.objects.create(business=business, record=record, action='compliance_check', status='succeeded',
        queue_name='simulation', transport_executor='rust', http_status_code=200, request_payload={'sdk_validation_status':'passed'},
        response_payload={'validationResults':{'status':'PASS','errorMessages':[]}}, completed_at=timezone.now())
    return profile, attempt


@pytest.mark.django_db
def test_readiness_requires_gateway_and_sdk_evidence(proven_attempt):
    profile, attempt = proven_attempt
    assert rust_compliance_sdk_evidence(business=profile.business, profile=profile).id == attempt.id
    assert build_compliance_check_coverage(profile=profile)['completed'] == 1
    for response in ({}, {'validationResults':{'status':'PASS','errorMessages':{'bad':'shape'}}},
        {'validationResults':{'status':'PASS','errorMessages':[{'severity':'INFO'}]}}, {'validationResults':{'status':'ERROR'}}):
        attempt.response_payload = response
        attempt.save(update_fields=['response_payload'])
        assert rust_compliance_sdk_evidence(business=profile.business, profile=profile) is None
        assert build_compliance_check_coverage(profile=profile)['completed'] == 0
    attempt.response_payload = {'validationResults':{'status':'PASS'}}
    attempt.request_payload = {'sdk_validation_status':'failed'}
    attempt.save(update_fields=['response_payload','request_payload'])
    assert rust_compliance_sdk_evidence(business=profile.business, profile=profile) is None


@pytest.mark.django_db
def test_readiness_does_not_mix_test_lanes_or_units(proven_attempt):
    profile, attempt = proven_attempt
    attempt.queue_name = 'sandbox'
    attempt.save(update_fields=['queue_name'])
    assert successful_rust_attempt_count(business=profile.business, profile=profile) == 0
    other = ZatcaIntegrationProfile.objects.create(business=profile.business, environment='simulation')
    assert build_compliance_check_coverage(profile=other)['completed'] == 0


@pytest.mark.django_db
def test_clearance_readiness_requires_matching_disposition_and_official_archive(proven_attempt):
    profile, attempt = proven_attempt
    attempt.action = 'clearance'
    attempt.response_payload.update(clearanceStatus='CLEARED')
    attempt.save(update_fields=['action','response_payload'])
    assert successful_rust_attempt_count(business=profile.business, profile=profile) == 0

    record = attempt.record
    record.cleared_xml_content = '<Invoice />'
    record.cleared_xml_artifact_path = 'test/cleared.xml'
    record.save(update_fields=['cleared_xml_content','cleared_xml_artifact_path'])
    assert successful_rust_attempt_count(business=profile.business, profile=profile) == 1
    attempt.response_payload['clearanceStatus'] = 'REPORTED'
    attempt.save(update_fields=['response_payload'])
    assert successful_rust_attempt_count(business=profile.business, profile=profile) == 0


@pytest.mark.django_db
def test_connected_audit_queries_real_schema_without_claiming_missing_scenarios(proven_attempt, monkeypatch, tmp_path):
    import importlib.util
    import json
    import sys
    from pathlib import Path
    from django.db import connection
    spec=importlib.util.spec_from_file_location('connected_audit', Path(__file__).resolve().parents[1]/'scripts/zatca-regression-audit.py')
    audit=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    profile, attempt=proven_attempt
    output=tmp_path/'evidence.json'
    def query(sql, env):
        with connection.cursor() as cursor:
            cursor.execute(sql)
            result=cursor.fetchone()
            return json.dumps(result[0]) if result and isinstance(result[0], (dict,list)) else str(result[0]) if result else ''
    monkeypatch.setattr(audit,'psql',query)
    monkeypatch.setattr(audit,'env_values',lambda:{})
    monkeypatch.setattr(sys,'argv',['audit','--profile-id',str(profile.id),'--environment','simulation','--output',str(output)])
    assert audit.main()==1
    report=json.loads(output.read_text())
    assert report['passed'] is False
    assert report['production_acceptance_proven'] is False
    assert report['proven_attempt_ids']==[str(attempt.id)]
    assert len(report['failures'])==7  # Five compliance scenarios and both exchange lanes remain missing.


@pytest.mark.django_db
def test_simulation_uses_its_own_post_compliance_invoice_credential(business):
    from apps.zatca.services.phase2.credentials import build_profile_credential_isolation_issues
    profile = ZatcaIntegrationProfile.objects.create(business=business, environment='simulation', transport_mode='live',
        csid_reference='local:test-ccsid.txt', secret_reference='local:test-compliance-secret.txt',
        production_csid_reference='local:test-invoice-csid.txt', production_secret_reference='local:test-invoice-secret.txt')
    assert build_profile_credential_isolation_issues(profile) == []
    ZatcaIntegrationProfile.objects.create(business=business, environment='sandbox', production_csid_reference='local:test-invoice-csid.txt')
    assert any(issue['kind'] == 'cross_environment_credential_reference' for issue in build_profile_credential_isolation_issues(profile))
