from __future__ import annotations

import pytest

from apps.zatca.enums import ZatcaEnvironment, ZatcaTransportMode
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.production_onboarding import build_production_onboarding_readiness
from apps.zatca.services.phase2.production import build_compliance_check_coverage


@pytest.mark.django_db
def test_production_onboarding_readiness_guides_business_when_profile_missing(business):
    readiness = build_production_onboarding_readiness(business=business, profile=None)

    assert readiness["status"] == "not_started"
    assert readiness["next_action"]["key"] == "create_production_profile"
    assert readiness["customer_ui_policy"]["show_technical_terms"] is False
    assert "Submit for clearance" in readiness["customer_ui_policy"]["business_actions"]


@pytest.mark.django_db
def test_production_onboarding_readiness_uses_business_steps_not_technical_jargon(business):
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        solution_name="CS Fatoora EGS",
        device_id="MAIN-BRANCH-EGS",
    )

    readiness = build_production_onboarding_readiness(business=business, profile=profile)
    labels = {step["key"]: step["label"] for step in readiness["steps"]}

    assert labels["business_identity"] == "Business identity"
    assert labels["production_profile"] == "Production profile"
    assert labels["compliance_onboarding"] == "Compliance onboarding"
    assert labels["compliance_checks"] == "Invoice and note compliance checks"
    assert labels["credential_lifecycle"] == "Certificate lifecycle"
    assert labels["production_cutover"] == "Onboarding complete"
    assert readiness["customer_ui_policy"]["daily_invoice_confirmation_required"] is False


@pytest.mark.django_db
def test_production_onboarding_requires_all_scenarios_for_combined_invoice_type(business):
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        solution_name="CS Fatoora EGS",
        device_id="MAIN-BRANCH-EGS",
        metadata={"csr_invoice_type": "1100"},
    )

    coverage = build_compliance_check_coverage(profile=profile)

    assert coverage["required"] == 6
    assert coverage["completed"] == 0
    assert coverage["complete"] is False
