from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.utils import timezone

from apps.zatca.enums import ZatcaComplianceStatus, ZatcaInvoiceProfile, ZatcaSubmissionAction, ZatcaSubmissionStatus, ZatcaTransportMode
from apps.zatca.services.phase2.credential_lifecycle import evaluate_credential_lifecycle
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.rust_evidence import successful_rust_attempt_count


@dataclass(frozen=True, slots=True)
class ComplianceMatrixItem:
    key: str
    label: str
    status: str
    message: str
    blocking: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'label': self.label,
            'status': self.status,
            'message': self.message,
            'blocking': self.blocking,
        }


def _item(key: str, label: str, ok: bool, message: str, *, warning: bool = False) -> ComplianceMatrixItem:
    return ComplianceMatrixItem(
        key=key,
        label=label,
        status='warning' if warning and not ok else ('ready' if ok else 'blocked'),
        message=message,
        blocking=not ok and not warning,
    )


def build_phase2_compliance_matrix(*, business, profile=None, document=None) -> dict[str, Any]:
    readiness = evaluate_phase2_readiness(profile=profile, document=document)
    items: list[ComplianceMatrixItem] = []

    items.append(_item(
        'billing_gate',
        'Billing access gate',
        True,
        'ZATCA endpoints are guarded by the active ZATCA billing plan.',
    ))
    items.append(_item(
        'profile_readiness',
        'Business and EGS profile setup',
        readiness.profile_ready,
        'Business tax identity, active EGS profile, onboarding status, and Phase 2 enablement are checked by readiness preflight.',
    ))
    credential_lifecycle = evaluate_credential_lifecycle(profile) if profile else None
    items.append(_item(
        'credential_lifecycle',
        'CSID/certificate lifecycle',
        bool(credential_lifecycle) and not credential_lifecycle.renewal_required and not credential_lifecycle.revocation_required,
        credential_lifecycle.message if credential_lifecycle else 'No active profile is available for credential lifecycle checks.',
        warning=bool(credential_lifecycle) and credential_lifecycle.renewal_required,
    ))
    items.append(_item(
        'sdk_validation',
        'SDK validation gate',
        readiness.sdk_ready,
        'Unsigned and signed XML are validated through the configured SDK command when SDK validation is required.',
    ))
    items.append(_item(
        'signing_material',
        'XML signing material',
        readiness.signing_ready,
        'Certificate/private-key material is resolvable and checked for certificate/key match.',
    ))

    sequence = getattr(profile, 'egs_sequence', None) if profile is not None else None
    items.append(_item(
        'egs_sequence',
        'EGS ICV/hash chain',
        sequence is not None,
        'EGS sequence row exists and is used with database locking.' if sequence is not None else 'EGS sequence will be created on first Phase 2 submission.',
        warning=sequence is None,
    ))

    if document is not None:
        record = getattr(document, 'zatca_record', None)
    else:
        record = None
    items.append(_item(
        'immutable_archive',
        'Immutable XML archive',
        record is None or not getattr(record, 'compliance_status', '') in {ZatcaComplianceStatus.PHASE2_SUBMITTED, ZatcaComplianceStatus.PHASE2_ACCEPTED, ZatcaComplianceStatus.PHASE2_REJECTED} or bool(getattr(record, 'is_immutable', False) and getattr(record, 'submitted_xml_artifact_path', '')),
        'Submitted records are locked and store submitted XML artifacts.' if record is not None and getattr(record, 'is_immutable', False) else 'No submitted record is being checked yet.',
    ))

    if record is not None and getattr(record, 'invoice_profile', '') == ZatcaInvoiceProfile.STANDARD and getattr(record, 'compliance_status', '') == ZatcaComplianceStatus.PHASE2_ACCEPTED:
        clearance_ok = bool(getattr(record, 'cleared_xml_artifact_path', '')) or getattr(profile, 'transport_mode', '') != ZatcaTransportMode.LIVE
    else:
        clearance_ok = True
    items.append(_item(
        'clearance_archive',
        'B2B clearance archive',
        clearance_ok,
        'Accepted standard invoices archive cleared XML when it is returned by live clearance APIs.',
    ))

    pending_reporting = business.zatca_reporting_jobs.exclude(status__in=[ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED]).count() if business is not None else 0
    overdue_reporting = business.zatca_reporting_jobs.exclude(status__in=[ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED]).filter(first_due_at__isnull=False, first_due_at__lte=timezone.now()).count() if business is not None else 0
    reporting_message = 'No pending simplified-invoice reporting jobs.'
    if overdue_reporting:
        reporting_message = f'{overdue_reporting} simplified-invoice reporting job(s) are past the 24-hour SLA and need action.'
    elif pending_reporting:
        reporting_message = f'{pending_reporting} simplified-invoice reporting jobs require monitoring/retry.'
    items.append(_item(
        'reporting_outbox',
        'B2C reporting outbox/SLA',
        overdue_reporting == 0 and pending_reporting == 0,
        reporting_message,
        warning=pending_reporting > 0 and overdue_reporting == 0,
    ))

    successful_compliance_checks = successful_rust_attempt_count(business=business, profile=profile, action=ZatcaSubmissionAction.COMPLIANCE_CHECK) if business is not None and profile is not None else 0
    items.append(_item(
        'sandbox_compliance_checks',
        'Sandbox/simulation compliance checks',
        successful_compliance_checks > 0,
        f'{successful_compliance_checks} successful compliance check(s) recorded.' if successful_compliance_checks else 'Run SDK validation and sandbox/simulation compliance checks before production CSID.',
        warning=successful_compliance_checks == 0,
    ))

    blocking = [item for item in items if item.blocking]
    warnings = [item for item in items if item.status == 'warning']
    return {
        'status': 'blocked' if blocking else ('warning' if warnings else 'ready'),
        'ready': not blocking,
        'items': [item.as_dict() for item in items],
        'readiness': readiness.as_dict(),
    }
