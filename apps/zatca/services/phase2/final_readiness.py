from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.utils import timezone

from apps.zatca.enums import ZatcaSubmissionAction
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.compliance_matrix import build_phase2_compliance_matrix
from apps.zatca.services.phase2.cutover import build_production_cutover_readiness
from apps.zatca.services.phase2.data_dictionary import PHASE2_SCENARIOS
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.rust_evidence import (
    attempt_payload,
    latest_rust_attempt,
    rust_compliance_sdk_evidence,
    successful_rust_attempt_count,
)
from apps.zatca.services.phase2.transport_hardening import build_transport_health
from apps.zatca.services.shared.helpers import serialize_json_safe


@dataclass(slots=True)
class FinalReadinessCheck:
    key: str
    label: str
    status: str
    blocking: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in {'ready', 'passed', 'succeeded', 'covered'} or (self.status == 'warning' and not self.blocking)

    def as_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'label': self.label,
            'status': self.status,
            'blocking': self.blocking,
            'message': self.message,
            'data': serialize_json_safe(self.data),
        }


def _scenario_coverage(*, business) -> list[dict[str, Any]]:
    coverage: list[dict[str, Any]] = []
    for scenario in PHASE2_SCENARIOS:
        record = (
            ZatcaDocumentRecord.objects
            .filter(
                business=business,
                invoice_kind=scenario.invoice_kind,
                invoice_profile=scenario.invoice_profile,
            )
            .exclude(xml_hash='')
            .order_by('-phase2_synced_at', '-updated_at', '-created_at')
            .first()
        )
        coverage.append({
            **scenario.as_dict(),
            'covered': record is not None,
            'record_id': str(record.id) if record else '',
            'document_id': str(record.document_id) if record else '',
            'compliance_status': record.compliance_status if record else '',
            'sdk_validation_status': record.sdk_validation_status if record else '',
            'phase2_synced_at': record.phase2_synced_at.isoformat() if record and record.phase2_synced_at else None,
        })
    return coverage


def build_final_compliance_readiness(*, business, profile: ZatcaIntegrationProfile | None) -> dict[str, Any]:
    now = timezone.now()
    checks: list[FinalReadinessCheck] = []
    profile_readiness = evaluate_phase2_readiness(profile=profile)
    matrix = build_phase2_compliance_matrix(business=business, profile=profile)
    cutover = build_production_cutover_readiness(business=business, profile=profile)
    coverage = _scenario_coverage(business=business)

    checks.append(FinalReadinessCheck(
        key='profile_readiness',
        label='Profile/readiness preflight',
        status='ready' if profile_readiness.ok else 'blocked',
        blocking=True,
        message='Active profile, credentials, Rust SDK policy, and selected runtime gates are ready.' if profile_readiness.ok else (profile_readiness.as_dict().get('errors') or ['Profile readiness is blocked.'])[0],
        data=profile_readiness.as_dict(),
    ))
    matrix_ready = bool(matrix.get('ready') or matrix.get('status') == 'ready')
    checks.append(FinalReadinessCheck(
        key='compliance_matrix',
        label='Lifecycle compliance matrix',
        status='ready' if matrix_ready else 'blocked',
        blocking=True,
        message='Lifecycle matrix has no blocking items.' if matrix_ready else matrix.get('summary') or 'Lifecycle matrix still has blockers.',
        data=matrix,
    ))

    rust_compliance = rust_compliance_sdk_evidence(business=business, profile=profile)
    checks.append(FinalReadinessCheck(
        key='rust_compliance_engine',
        label='Rust compliance engine + official SDK',
        status='passed' if rust_compliance else 'blocked',
        blocking=True,
        message='A successful Rust compliance check with official SDK validation is recorded.' if rust_compliance else 'Run a successful Rust compliance check for this profile before final readiness.',
        data=attempt_payload(rust_compliance),
    ))

    covered_required = [item for item in coverage if item.get('required_for_testing')]
    missing_coverage = [item for item in covered_required if not item.get('covered')]
    checks.append(FinalReadinessCheck(
        key='scenario_coverage',
        label='Required invoice/note scenario coverage',
        status='covered' if not missing_coverage else 'blocked',
        blocking=True,
        message='All required invoice/note scenarios have Rust-generated Phase 2 evidence.' if not missing_coverage else f'{len(missing_coverage)} required scenario(s) are missing Rust-generated Phase 2 evidence.',
        data={'coverage': coverage, 'missing': missing_coverage},
    ))

    clearance_success = successful_rust_attempt_count(business=business, profile=profile, action=ZatcaSubmissionAction.CLEARANCE)
    reporting_success = successful_rust_attempt_count(business=business, profile=profile, action=ZatcaSubmissionAction.REPORTING)
    latest_clearance = latest_rust_attempt(business=business, profile=profile, action=ZatcaSubmissionAction.CLEARANCE, succeeded_only=True)
    latest_reporting = latest_rust_attempt(business=business, profile=profile, action=ZatcaSubmissionAction.REPORTING, succeeded_only=True)
    checks.append(FinalReadinessCheck(
        key='clearance_reporting_success',
        label='Rust clearance and reporting evidence',
        status='passed' if clearance_success > 0 and reporting_success > 0 else 'blocked',
        blocking=True,
        message='Both Rust clearance and Rust reporting have successful evidence.' if clearance_success > 0 and reporting_success > 0 else 'Need at least one successful Rust clearance and one successful Rust reporting attempt.',
        data={
            'clearance_success_count': clearance_success,
            'reporting_success_count': reporting_success,
            'latest_clearance': attempt_payload(latest_clearance),
            'latest_reporting': attempt_payload(latest_reporting),
        },
    ))

    transport_health = build_transport_health(business=business, profile=profile)
    overdue_reporting = int((transport_health.get('reporting_jobs') or {}).get('overdue', 0) or 0)
    blocked_retry = int((transport_health.get('reporting_jobs') or {}).get('blocked_without_retry', 0) or 0)
    checks.append(FinalReadinessCheck(
        key='transport_health',
        label='Rust clearance/reporting transport health',
        status='ready' if transport_health.get('ready') else 'blocked',
        blocking=True,
        message=transport_health.get('summary') or 'Transport health is unavailable.',
        data=transport_health,
    ))
    checks.append(FinalReadinessCheck(
        key='reporting_sla',
        label='Simplified invoice 24h reporting SLA',
        status='ready' if overdue_reporting == 0 and blocked_retry == 0 else 'blocked',
        blocking=True,
        message='No overdue or blocked simplified-invoice reporting jobs.' if overdue_reporting == 0 and blocked_retry == 0 else f'{overdue_reporting} overdue and {blocked_retry} blocked reporting job(s) must be resolved.',
        data={'overdue_reporting_jobs': overdue_reporting, 'blocked_without_retry': blocked_retry},
    ))

    immutable_records = ZatcaDocumentRecord.objects.filter(business=business, is_immutable=True).exclude(xml_hash='').count()
    archived_attempts = ZatcaSubmissionAttempt.objects.filter(business=business, transport_executor='rust').exclude(response_hash='').count()
    checks.append(FinalReadinessCheck(
        key='evidence_archive',
        label='Immutable Rust evidence archive',
        status='ready' if immutable_records > 0 and archived_attempts > 0 else 'blocked',
        blocking=True,
        message='Immutable records and archived Rust API responses exist.' if immutable_records > 0 and archived_attempts > 0 else 'Generate at least one immutable Rust record with archived API response before final testing.',
        data={'immutable_records': immutable_records, 'rust_attempts_with_response_hash': archived_attempts},
    ))

    production_allowed = bool(cutover.get('production_submission_allowed'))
    checks.append(FinalReadinessCheck(
        key='production_cutover_lock',
        label='Production cutover lock',
        status='approved' if production_allowed else ('ready' if cutover.get('ready') else 'blocked'),
        blocking=False,
        message=cutover.get('summary') or 'Production cutover status unavailable.',
        data=cutover,
    ))

    blocking_failures = [item for item in checks if item.blocking and not item.ok]
    ready_for_official_testing = not blocking_failures
    if ready_for_official_testing and production_allowed:
        status = 'production_cutover_approved'
        summary = 'Rust ZATCA runtime evidence is ready and production cutover is approved.'
    elif ready_for_official_testing:
        status = 'ready_for_official_testing'
        summary = 'Rust ZATCA runtime evidence is ready for official sandbox/simulation review; production cutover approval remains separate.'
    else:
        status = 'blocked'
        summary = blocking_failures[0].message if blocking_failures else 'Final readiness is blocked.'

    return {
        'ready_for_official_testing': ready_for_official_testing,
        'production_submission_allowed': production_allowed,
        'status': status,
        'summary': summary,
        'checked_at': now.isoformat(),
        'profile_id': str(profile.id) if profile else '',
        'checks': [item.as_dict() for item in checks],
        'scenario_coverage': coverage,
        'blocking_failures': len(blocking_failures),
    }
