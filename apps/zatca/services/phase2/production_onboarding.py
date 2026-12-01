from __future__ import annotations
from apps.zatca.services.phase2.rust_evidence import successful_rust_attempts

from dataclasses import dataclass, field
from typing import Any

from django.utils import timezone

from apps.zatca.enums import (
    ZatcaEnvironment,
    ZatcaInvoiceProfile,
    ZatcaOnboardingStatus,
    ZatcaSubmissionAction,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)
from apps.zatca.models import ZatcaEGSSequence, ZatcaIntegrationProfile, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.config import get_phase2_runtime_config
from apps.zatca.services.phase2.cutover import build_production_cutover_readiness
from apps.zatca.services.phase2.final_readiness import build_final_compliance_readiness
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.production import build_compliance_check_coverage
from apps.zatca.services.phase2.credential_lifecycle import evaluate_credential_lifecycle
from apps.zatca.services.phase2.transport_hardening import build_transport_health
from apps.zatca.services.shared.helpers import serialize_json_safe


@dataclass(slots=True)
class ProductionOnboardingStep:
    key: str
    label: str
    status: str
    message: str
    blocking: bool = True
    action_label: str = ""
    action_key: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in {"complete", "ready", "approved", "healthy"} or (
            self.status == "attention" and not self.blocking
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "status": self.status,
            "message": self.message,
            "blocking": self.blocking,
            "action_label": self.action_label,
            "action_key": self.action_key,
            "data": serialize_json_safe(self.data),
        }


def _has_text(value: Any) -> bool:
    return bool(str(value or "").strip())


def _profile_payload(profile: ZatcaIntegrationProfile | None) -> dict[str, Any] | None:
    if profile is None:
        return None
    return {
        "id": str(profile.id),
        "name": getattr(profile, "name", "") or getattr(profile, "display_name", "") or "Production profile",
        "environment": profile.environment,
        "transport_mode": profile.transport_mode,
        "onboarding_status": profile.onboarding_status,
        "phase2_enabled": profile.phase2_enabled,
        "is_active": profile.is_active,
        "device_id": profile.device_id,
        "solution_name": profile.solution_name,
    }


def _step(
    steps: list[ProductionOnboardingStep],
    key: str,
    label: str,
    condition: bool,
    message_ok: str,
    message_bad: str,
    *,
    status_ok: str = "complete",
    status_bad: str = "blocked",
    blocking: bool = True,
    action_label: str = "",
    action_key: str = "",
    data: dict[str, Any] | None = None,
) -> None:
    steps.append(
        ProductionOnboardingStep(
            key=key,
            label=label,
            status=status_ok if condition else status_bad,
            message=message_ok if condition else message_bad,
            blocking=blocking,
            action_label=action_label if not condition else "",
            action_key=action_key if not condition else "",
            data=data or {},
        )
    )


def _business_identity_complete(business) -> tuple[bool, dict[str, bool]]:
    checks = {
        "legal_name": _has_text(getattr(business, "legal_name", "")) or _has_text(getattr(business, "name", "")),
        "vat_number": _has_text(getattr(business, "vat_number", "")),
        "commercial_registration_number": _has_text(getattr(business, "commercial_registration_number", "")),
    }
    return all(checks.values()), checks


def _sequence_data(profile: ZatcaIntegrationProfile | None) -> dict[str, Any]:
    if profile is None:
        return {"exists": False, "latest_invoice_counter_value": 0, "latest_invoice_hash": ""}
    sequence = ZatcaEGSSequence.objects.filter(profile=profile, business=profile.business, is_active=True).first()
    if sequence is None:
        return {"exists": False, "latest_invoice_counter_value": 0, "latest_invoice_hash": ""}
    return {
        "exists": True,
        "latest_invoice_counter_value": sequence.latest_invoice_counter_value,
        "latest_invoice_hash_present": _has_text(sequence.latest_invoice_hash),
        "latest_generated_at": sequence.latest_generated_at.isoformat() if sequence.latest_generated_at else None,
    }


def _successful_attempt_count(*, business, profile: ZatcaIntegrationProfile | None, action: str, invoice_profile: str | None = None) -> int:
    queryset = successful_rust_attempts(business=business, profile=profile, action=action)
    if invoice_profile:
        queryset = queryset.filter(record__invoice_profile=invoice_profile)
    return queryset.count()


def build_production_onboarding_readiness(*, business, profile: ZatcaIntegrationProfile | None) -> dict[str, Any]:
    """Return a business-facing production onboarding board.

    This intentionally hides raw CSR/PIH/ICV/hash/API details from normal UI. The
    page can still expose diagnostics inside advanced/admin areas, but the main
    readiness path should answer one business question: can this business safely
    issue real Phase 2 documents now?
    """
    now = timezone.now()
    runtime = get_phase2_runtime_config()
    steps: list[ProductionOnboardingStep] = []

    identity_ok, identity_checks = _business_identity_complete(business)
    _step(
        steps,
        "business_identity",
        "Business identity",
        identity_ok,
        "Legal name, VAT number, and commercial registration are present.",
        "Complete the business legal name, VAT number, and commercial registration before onboarding.",
        action_label="Complete business details",
        action_key="open_business_settings",
        data=identity_checks,
    )

    profile_exists = profile is not None
    _step(
        steps,
        "production_profile",
        "Production profile",
        profile_exists
        and profile.environment == ZatcaEnvironment.PRODUCTION
        and profile.phase2_enabled
        and profile.is_active,
        "An active Phase 2 production profile is selected.",
        "Create or select an active Phase 2 production profile for this business.",
        action_label="Create production profile",
        action_key="create_production_profile",
        data={"profile": _profile_payload(profile)},
    )

    device_ok = bool(profile and _has_text(profile.solution_name) and _has_text(profile.device_id))
    _step(
        steps,
        "egs_device",
        "EGS/device readiness",
        device_ok,
        "Solution name and EGS/device identifier are set.",
        "Add the solution name and EGS/device identifier used for this business or branch.",
        action_label="Update EGS details",
        action_key="edit_profile_device",
        data={"solution_name": getattr(profile, "solution_name", "") if profile else "", "device_id": getattr(profile, "device_id", "") if profile else ""},
    )

    compliance_credentials_ok = bool(
        profile
        and _has_text(profile.csid_reference)
        and _has_text(profile.secret_reference)
        and _has_text(profile.certificate_reference)
        and _has_text(profile.private_key_reference)
    )
    compliance_onboarding_ok = bool(
        profile
        and profile.onboarding_status in {ZatcaOnboardingStatus.IN_PROGRESS, ZatcaOnboardingStatus.ENABLED}
        and compliance_credentials_ok
    )
    _step(
        steps,
        "compliance_onboarding",
        "Compliance onboarding",
        compliance_onboarding_ok,
        "Compliance onboarding is enabled and credential references are stored.",
        "Finish compliance onboarding with the FATOORA OTP and store the credential references.",
        action_label="Begin onboarding",
        action_key="begin_onboarding",
        data={
            "onboarding_status": getattr(profile, "onboarding_status", "") if profile else "",
            "compliance_credentials_present": compliance_credentials_ok,
        },
    )

    compliance_coverage = (
        build_compliance_check_coverage(profile=profile)
        if profile else {"invoice_type": "1100", "required": 6, "completed": 0, "complete": False, "scenarios": []}
    )
    _step(
        steps,
        "compliance_checks",
        "Invoice and note compliance checks",
        bool(compliance_coverage.get("complete")),
        "All compliance scenarios required by the CSR invoice type passed.",
        (
            f"Pass all ZATCA compliance scenarios before requesting Production CSID "
            f"({compliance_coverage.get('completed', 0)}/{compliance_coverage.get('required', 0)} passed)."
        ),
        action_label="Run compliance checks",
        action_key="run_compliance_checks",
        data=compliance_coverage,
    )

    production_credentials_ok = bool(
        profile
        and _has_text(profile.production_csid_reference)
        and _has_text(profile.production_secret_reference)
        and _has_text(profile.production_certificate_reference)
    )
    _step(
        steps,
        "production_csid",
        "Production certificate",
        production_credentials_ok,
        "Production CSID/certificate references are stored.",
        "Request or save the Production CSID/certificate after compliance onboarding is complete.",
        action_label="Request Production CSID",
        action_key="request_production_csid",
        data={"production_credentials_present": production_credentials_ok},
    )

    credential_lifecycle = evaluate_credential_lifecycle(profile) if profile else None
    credential_lifecycle_ok = bool(
        credential_lifecycle
        and not credential_lifecycle.renewal_required
        and not credential_lifecycle.revocation_required
    )
    _step(
        steps,
        "credential_lifecycle",
        "Certificate lifecycle",
        credential_lifecycle_ok,
        credential_lifecycle.message if credential_lifecycle else "Certificate lifecycle is healthy.",
        credential_lifecycle.message if credential_lifecycle else "Certificate lifecycle cannot be checked until a profile exists.",
        status_ok="healthy",
        status_bad="blocked" if credential_lifecycle and credential_lifecycle.revocation_required else "attention",
        blocking=bool(credential_lifecycle and credential_lifecycle.revocation_required),
        action_label="Renew or review CSID",
        action_key="review_credential_lifecycle",
        data=credential_lifecycle.as_dict() if credential_lifecycle else {},
    )

    sequence = _sequence_data(profile)
    _step(
        steps,
        "invoice_numbering",
        "Invoice numbering chain",
        bool(sequence.get("exists")) or compliance_onboarding_ok,
        "Invoice counter/hash chain can be initialized for this EGS when the first invoice is issued.",
        "Finish onboarding before issuing the first production invoice so numbering and hash chaining start in the correct EGS lane.",
        status_ok="ready",
        status_bad="blocked",
        action_label="Finish onboarding",
        action_key="begin_onboarding",
        data=sequence,
    )

    profile_readiness = evaluate_phase2_readiness(profile=profile).as_dict() if profile else {"is_ready": False}
    _step(
        steps,
        "profile_readiness",
        "Profile readiness checks",
        bool(profile_readiness.get("is_ready") or profile_readiness.get("ok")),
        "Profile readiness checks pass.",
        "Resolve profile readiness blockers before production cutover.",
        action_label="Review readiness blockers",
        action_key="review_profile_readiness",
        data=profile_readiness,
    )

    b2b_success_count = _successful_attempt_count(
        business=business,
        profile=profile,
        action=ZatcaSubmissionAction.CLEARANCE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
    )
    _step(
        steps,
        "b2b_clearance_path",
        "B2B clearance path",
        b2b_success_count > 0 or not runtime.is_production,
        "B2B clearance path has evidence or is ready for controlled production testing.",
        "Validate at least one B2B clearance path before relying on live production clearance.",
        status_ok="ready",
        status_bad="attention",
        blocking=False,
        action_label="Run B2B clearance test",
        action_key="run_b2b_clearance_test",
        data={"successful_clearance_attempts": b2b_success_count},
    )

    b2c_success_count = _successful_attempt_count(
        business=business,
        profile=profile,
        action=ZatcaSubmissionAction.REPORTING,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
    )
    transport_health = build_transport_health(business=business, profile=profile) if profile else {"ready": False}
    reporting_jobs = transport_health.get("reporting_jobs") or {}
    b2c_queue_ok = int(reporting_jobs.get("overdue", 0) or 0) == 0 and int(reporting_jobs.get("blocked_without_retry", 0) or 0) == 0
    _step(
        steps,
        "b2c_reporting_path",
        "B2C reporting path",
        b2c_queue_ok,
        "B2C reporting queue has no overdue or blocked jobs.",
        "Resolve overdue or blocked B2C reporting jobs before production cutover.",
        status_ok="healthy",
        status_bad="blocked",
        action_label="Review reporting queue",
        action_key="review_reporting_queue",
        data={"successful_reporting_attempts": b2c_success_count, "reporting_jobs": reporting_jobs},
    )

    cutover = build_production_cutover_readiness(business=business, profile=profile)
    _step(
        steps,
        "production_cutover",
        "Onboarding complete",
        bool(cutover.get("production_submission_allowed")),
        "Onboarding is complete. Users can issue through business actions.",
        cutover.get("summary") or "Onboarding is not completed yet.",
        status_ok="approved",
        status_bad="blocked" if not cutover.get("ready") else "ready",
        blocking=True,
        action_label="Complete onboarding" if cutover.get("ready") else "Review onboarding blockers",
        action_key="approve_cutover" if cutover.get("ready") else "review_cutover_blockers",
        data=cutover,
    )

    final_readiness = build_final_compliance_readiness(business=business, profile=profile)
    blocking_steps = [step for step in steps if step.blocking and not step.ok]
    attention_steps = [step for step in steps if step.status == "attention"]
    completed_steps = [step for step in steps if step.ok]

    if not profile_exists:
        status = "not_started"
        summary = "Create a production profile to start ZATCA Phase 2 onboarding."
        next_action = {"label": "Create production profile", "key": "create_production_profile"}
    elif blocking_steps:
        status = "blocked"
        summary = blocking_steps[0].message
        next_action = {"label": blocking_steps[0].action_label or "Review blocker", "key": blocking_steps[0].action_key or blocking_steps[0].key}
    elif attention_steps:
        status = "attention_needed"
        summary = attention_steps[0].message
        next_action = {"label": attention_steps[0].action_label or "Review warning", "key": attention_steps[0].action_key or attention_steps[0].key}
    elif cutover.get("production_submission_allowed"):
        status = "ready_for_business_use"
        summary = "Onboarding is complete. Users can issue through business actions."
        next_action = {"label": "Open invoice builder", "key": "open_invoice_builder"}
    else:
        status = "ready_to_complete_onboarding"
        summary = "Onboarding is ready to complete after final review."
        next_action = {"label": "Complete onboarding", "key": "approve_cutover"}

    return serialize_json_safe(
        {
            "status": status,
            "summary": summary,
            "checked_at": now.isoformat(),
            "profile": _profile_payload(profile),
            "business": {
                "id": str(getattr(business, "id", "") or ""),
                "name": getattr(business, "name", "") or "",
                "legal_name": getattr(business, "legal_name", "") or "",
                "vat_number_present": _has_text(getattr(business, "vat_number", "")),
                "commercial_registration_number_present": _has_text(getattr(business, "commercial_registration_number", "")),
            },
            "progress": {
                "completed": len(completed_steps),
                "total": len(steps),
                "blocking": len(blocking_steps),
                "attention": len(attention_steps),
            },
            "next_action": next_action,
            "steps": [step.as_dict() for step in steps],
            "cutover": cutover,
            "final_readiness": final_readiness,
            "transport_health": transport_health,
            "runtime": {
                "phase2_enabled": runtime.phase2_enabled,
                "runtime_mode": runtime.runtime_mode,
                "allow_live_transport": runtime.allow_live_transport,
                "require_sdk_validation": runtime.require_sdk_validation,
                "source": runtime.source,
                "control_id": runtime.control_id,
            },
            "customer_ui_policy": {
                "show_technical_terms": False,
                "daily_invoice_confirmation_required": False,
                "business_actions": [
                    "Submit for clearance",
                    "Issue invoice",
                    "Submit note to ZATCA",
                    "Download PDF",
                    "Download XML",
                    "Send to customer",
                ],
            },
        }
    )
