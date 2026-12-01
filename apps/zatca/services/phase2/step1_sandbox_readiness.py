from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db.models import Q

from apps.documents.enums import DocumentMode
from apps.documents.models import Document
from apps.zatca.enums import ZatcaEnvironment, ZatcaSubmissionAction, ZatcaTransportMode
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.document_boundary import audit_zatca_document_boundaries
from apps.zatca.services.phase2.official_testing_plan import build_official_testing_plan
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.rust_evidence import attempt_payload, latest_rust_attempt, rust_compliance_sdk_evidence
from apps.zatca.services.shared.helpers import serialize_json_safe

SANDBOX_ENVIRONMENTS = {ZatcaEnvironment.SANDBOX, ZatcaEnvironment.SIMULATION}


@dataclass(slots=True)
class Step1SandboxCheck:
    key: str
    label: str
    status: str
    blocking: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in {'ready', 'passed', 'covered'} or (self.status == 'warning' and not self.blocking)

    def as_dict(self) -> dict[str, Any]:
        return {'key': self.key, 'label': self.label, 'status': self.status, 'blocking': self.blocking, 'message': self.message, 'data': serialize_json_safe(self.data)}


def _document_payload(document: Document | None) -> dict[str, Any]:
    if document is None:
        return {}
    return {
        'id': str(document.id),
        'document_number': document.document_number,
        'title': document.title,
        'document_mode': document.document_mode,
        'definition_code': getattr(getattr(document, 'definition', None), 'code', '') or '',
    }


def _latest_phase2_document(*, business, invoice_profile: str | None = None) -> Document | None:
    queryset = Document.objects.select_related('definition').filter(
        business=business,
        document_mode=DocumentMode.ZATCA_PHASE2_SANDBOX,
        definition__code__in={'vat_invoice', 'credit_note', 'debit_note'},
    )
    if invoice_profile:
        queryset = queryset.filter(
            Q(zatca_record__invoice_profile=invoice_profile)
            | Q(metadata__invoice_profile=invoice_profile)
            | Q(metadata__phase2_lane='b2b' if invoice_profile == 'standard' else 'b2c')
        )
    return queryset.order_by('-updated_at', '-created_at').first()


def build_step1_sandbox_readiness(*, business, profile: ZatcaIntegrationProfile | None = None, document: Document | None = None) -> dict[str, Any]:
    """Read-only control-plane summary for the Rust sandbox/simulation runtime."""
    if profile is None:
        profile = business.zatca_integration_profiles.filter(is_active=True, environment__in=SANDBOX_ENVIRONMENTS).order_by('-updated_at', '-created_at').first()
    if document is None:
        document = _latest_phase2_document(business=business)

    checks: list[Step1SandboxCheck] = []
    if profile is None:
        check = Step1SandboxCheck('sandbox_profile', 'Sandbox/simulation profile', 'blocked', True, 'Create an active sandbox or simulation ZATCA integration profile first.')
        return {'status': 'blocked', 'ready': False, 'summary': check.message, 'checks': [check.as_dict()], 'business_id': str(business.id), 'profile': {}, 'selected_document': _document_payload(document), 'commands': []}

    readiness = evaluate_phase2_readiness(profile=profile, document=document)
    profile_ok = profile.environment in SANDBOX_ENVIRONMENTS and profile.transport_mode == ZatcaTransportMode.LIVE and profile.phase2_enabled and profile.is_active
    checks.append(Step1SandboxCheck(
        'sandbox_profile', 'Sandbox/simulation profile', 'ready' if profile_ok else 'blocked', True,
        'Sandbox/simulation profile is active for the Rust runtime.' if profile_ok else 'Use an active sandbox/simulation profile with Phase 2 enabled.',
        {'profile_id': str(profile.id), 'environment': profile.environment, 'transport_mode': profile.transport_mode},
    ))
    checks.append(Step1SandboxCheck(
        'profile_preflight', 'Profile preflight', 'ready' if readiness.ok else 'blocked', True,
        'Profile preflight is ready.' if readiness.ok else (readiness.as_dict().get('errors') or ['Profile preflight is blocked.'])[0], readiness.as_dict(),
    ))

    compliance = rust_compliance_sdk_evidence(business=business, profile=profile)
    checks.append(Step1SandboxCheck(
        'rust_compliance_check', 'Rust compliance + official SDK', 'passed' if compliance else 'blocked', True,
        'A successful Rust compliance check with SDK validation exists.' if compliance else 'Run a Rust compliance check for the selected sandbox/simulation profile.',
        {'latest_attempt': attempt_payload(compliance)},
    ))
    clearance = latest_rust_attempt(business=business, profile=profile, action=ZatcaSubmissionAction.CLEARANCE, succeeded_only=True)
    reporting = latest_rust_attempt(business=business, profile=profile, action=ZatcaSubmissionAction.REPORTING, succeeded_only=True)
    checks.append(Step1SandboxCheck(
        'rust_transport', 'Rust clearance/reporting transport', 'passed' if clearance and reporting else 'blocked', True,
        'Successful Rust clearance and reporting evidence exists.' if clearance and reporting else 'Complete one controlled Rust standard clearance and one simplified reporting flow.',
        {'clearance': attempt_payload(clearance), 'reporting': attempt_payload(reporting)},
    ))

    boundary_report = audit_zatca_document_boundaries(business=business)
    boundary_ok = not bool(boundary_report.get('blocking_violations') or boundary_report.get('violations'))
    checks.append(Step1SandboxCheck(
        'document_boundaries', 'Phase 2 document isolation', 'ready' if boundary_ok else 'blocked', True,
        'Phase 2 document boundaries are clean.' if boundary_ok else 'Resolve Phase 2 document-boundary violations before submission.', boundary_report,
    ))

    testing_plan = build_official_testing_plan(business=business, profile=profile, document=document)
    blocking = [check for check in checks if check.blocking and not check.ok]
    return {
        'status': 'ready' if not blocking else 'blocked',
        'ready': not blocking,
        'summary': 'Rust sandbox/simulation readiness is complete.' if not blocking else blocking[0].message,
        'checks': [check.as_dict() for check in checks],
        'business_id': str(business.id),
        'profile': {'id': str(profile.id), 'environment': profile.environment, 'transport_mode': profile.transport_mode},
        'selected_document': _document_payload(document),
        'testing_plan': testing_plan,
        'commands': testing_plan.get('commands') or [],
    }
