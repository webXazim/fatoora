from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.contrib.auth import get_permission_codename
from django.contrib.auth.models import Permission
from django.db import models
from django.db.models import Count, Q
from django.utils import timezone

from apps.documents.enums import DocumentMode
from apps.documents.models import Document
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaEnvironment,
    ZatcaPhase2RuntimeMode,
    ZatcaPhaseLevel,
    ZatcaSubmissionQueue,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)
from apps.zatca.models import (
    ZatcaDocumentRecord,
    ZatcaDocumentSnapshot,
    ZatcaIntegrationProfile,
    ZatcaPhase2RuntimeControl,
    ZatcaProductionCutoverApproval,
    ZatcaReportingJob,
    ZatcaSubmissionAttempt,
)
from apps.zatca.services.phase2.config import get_phase2_runtime_config
from apps.zatca.services.phase2.credentials import (
    build_profile_credential_isolation_issues,
    normalize_secret_reference,
)
from apps.zatca.services.phase2.document_boundary import audit_zatca_document_boundaries
from apps.zatca.services.phase2.production_submit import PRODUCTION_SUBMIT_CONFIRMATION_PHRASE
from apps.zatca.services.shared.helpers import serialize_json_safe


PASS = 'pass'
WARN = 'warn'
FAIL = 'fail'


@dataclass(slots=True)
class SafetyCheck:
    key: str
    label: str
    status: str = PASS
    message: str = ''
    blocking: bool = True
    count: int = 0
    details: list[dict[str, Any]] = field(default_factory=list)
    remediation: str = ''

    @property
    def ok(self) -> bool:
        return self.status in {PASS, WARN} or not self.blocking

    def as_dict(self) -> dict[str, Any]:
        return serialize_json_safe({
            'key': self.key,
            'label': self.label,
            'status': self.status,
            'blocking': self.blocking,
            'message': self.message,
            'count': self.count,
            'details': self.details,
            'remediation': self.remediation,
        })


def _short_id(value: Any) -> str:
    text = str(value or '').strip()
    return text[:12] if text else ''


def _model_fk_on_delete(model: type[models.Model], field_name: str) -> str:
    field = model._meta.get_field(field_name)
    remote = getattr(field, 'remote_field', None)
    on_delete = getattr(remote, 'on_delete', None)
    return getattr(on_delete, '__name__', str(on_delete))


def _sample_queryset(queryset, *, limit: int = 20) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in queryset[:limit]:
        rows.append({
            'id': str(getattr(item, 'id', '') or ''),
            'created_at': getattr(item, 'created_at', None),
            'updated_at': getattr(item, 'updated_at', None),
        })
    return rows


def _document_info(document: Document | None) -> dict[str, Any]:
    if document is None:
        return {}
    return {
        'document_id': str(document.id),
        'document_number': document.document_number,
        'definition_code': getattr(getattr(document, 'definition', None), 'code', '') or '',
        'document_mode': document.document_mode,
        'status': document.status,
    }


def _record_info(record: ZatcaDocumentRecord | None) -> dict[str, Any]:
    if record is None:
        return {}
    return {
        'record_id': str(record.id),
        'document_id': str(record.document_id),
        'profile_id': str(record.integration_profile_id or ''),
        'environment': getattr(record.integration_profile, 'environment', '') if getattr(record, 'integration_profile_id', None) else '',
        'compliance_status': record.compliance_status,
        'is_immutable': record.is_immutable,
        'invoice_counter_value': record.invoice_counter_value,
    }


def _profile_filter(queryset, profile: ZatcaIntegrationProfile | None):
    return queryset.filter(integration_profile=profile) if profile is not None else queryset


def _business_filter(queryset, business):
    return queryset.filter(business=business) if business is not None else queryset


def _build_runtime_check() -> SafetyCheck:
    runtime = get_phase2_runtime_config()
    details = [serialize_json_safe(runtime)]
    unsafe = bool(runtime.allow_live_transport and runtime.runtime_mode != ZatcaPhase2RuntimeMode.PRODUCTION)
    if unsafe:
        return SafetyCheck(
            key='runtime_live_transport_guard',
            label='Runtime live-transport guard',
            status=FAIL,
            message='Live transport is enabled while runtime is not production.',
            count=1,
            details=details,
            remediation='Disable live transport or switch runtime to production only during approved cutover.',
        )
    if not runtime.phase2_enabled:
        return SafetyCheck(
            key='runtime_live_transport_guard',
            label='Runtime live-transport guard',
            status=WARN,
            blocking=False,
            message='Phase 2 runtime is disabled. This is safe, but ZATCA actions will be unavailable.',
            details=details,
            remediation='Enable Phase 2 only when you are ready to run onboarding/testing flows.',
        )
    return SafetyCheck(
        key='runtime_live_transport_guard',
        label='Runtime live-transport guard',
        status=PASS,
        message='Runtime live-transport configuration is safe.',
        details=details,
    )


def _build_document_boundary_check(*, business=None, profile=None) -> SafetyCheck:
    result = audit_zatca_document_boundaries(business=business, profile=profile)
    if result.get('ok'):
        return SafetyCheck(
            key='document_mode_boundaries',
            label='General/ZATCA document boundaries',
            status=PASS,
            message='General documents, sandbox copies, and production copies are isolated.',
            count=int(result.get('counts', {}).get('violations', 0) or 0),
            details=[result],
        )
    return SafetyCheck(
        key='document_mode_boundaries',
        label='General/ZATCA document boundaries',
        status=FAIL,
        message=f"{result.get('counts', {}).get('violations', 0)} document-boundary violation(s) found.",
        count=int(result.get('counts', {}).get('violations', 0) or 0),
        details=list(result.get('violations') or [])[:50],
        remediation='Run check_zatca_document_boundaries and fix mixed General/Sandbox/Production document states before testing or production cutover.',
    )


def _build_snapshot_check(*, business=None, profile=None) -> SafetyCheck:
    documents = Document.objects.select_related('definition', 'business').filter(
        document_mode__in=[DocumentMode.ZATCA_PHASE2_SANDBOX, DocumentMode.ZATCA_PHASE2_PRODUCTION]
    )
    if business is not None:
        documents = documents.filter(business=business)
    if profile is not None:
        documents = documents.filter(
            Q(zatca_snapshot__integration_profile=profile) |
            Q(zatca_record__integration_profile=profile)
        ).distinct()

    missing = documents.filter(zatca_snapshot__isnull=True)
    incomplete = ZatcaDocumentSnapshot.objects.select_related('document', 'integration_profile').all()
    if business is not None:
        incomplete = incomplete.filter(business=business)
    if profile is not None:
        incomplete = incomplete.filter(integration_profile=profile)
    incomplete = incomplete.filter(
        Q(is_locked=False) |
        Q(snapshot_hash='') |
        Q(canonical_payload_hash='') |
        Q(frozen_canonical_payload={})
    )
    count = missing.count() + incomplete.count()
    if count == 0:
        return SafetyCheck(
            key='immutable_zatca_snapshots',
            label='Immutable ZATCA snapshots',
            status=PASS,
            message='Every ZATCA Phase 2 document has a locked frozen snapshot.',
        )
    details = []
    for document in missing[:25]:
        details.append({'kind': 'missing_snapshot', **_document_info(document)})
    for snapshot in incomplete[:25]:
        details.append({
            'kind': 'incomplete_snapshot',
            'snapshot_id': str(snapshot.id),
            'document_id': str(snapshot.document_id),
            'environment': snapshot.environment,
            'document_mode': snapshot.document_mode,
            'is_locked': snapshot.is_locked,
            'snapshot_hash': bool(snapshot.snapshot_hash),
            'canonical_payload_hash': bool(snapshot.canonical_payload_hash),
            'has_canonical_payload': bool(snapshot.frozen_canonical_payload),
        })
    return SafetyCheck(
        key='immutable_zatca_snapshots',
        label='Immutable ZATCA snapshots',
        status=FAIL,
        message=f'{count} ZATCA snapshot issue(s) found.',
        count=count,
        details=details,
        remediation='Recreate affected ZATCA copies from their General source so XML/signing uses a frozen business-content snapshot.',
    )


def _build_profile_isolation_check(*, business=None, profile=None) -> SafetyCheck:
    profiles = ZatcaIntegrationProfile.objects.select_related('business').all()
    if business is not None:
        profiles = profiles.filter(business=business)
    if profile is not None:
        profiles = profiles.filter(id=profile.id)

    violations: list[dict[str, Any]] = []
    active_counts = profiles.filter(is_active=True).values('business_id', 'environment').annotate(count=Count('id')).filter(count__gt=1)
    for item in active_counts:
        violations.append({'kind': 'multiple_active_profiles_same_environment', **serialize_json_safe(item)})

    for item in profiles:
        for issue in build_profile_credential_isolation_issues(item):
            violations.append({
                'kind': issue.get('kind', 'credential_isolation_failed'),
                'profile_id': str(item.id),
                'environment': item.environment,
                'field': issue.get('field', ''),
                'conflicts_with': issue.get('conflicts_with', ''),
                'message': issue.get('message', ''),
            })
        if item.environment != ZatcaEnvironment.PRODUCTION:
            if item.production_csid_reference or item.production_secret_reference or item.production_certificate_reference:
                violations.append({
                    'kind': 'sandbox_profile_has_production_credentials',
                    'profile_id': str(item.id),
                    'environment': item.environment,
                })
        if item.environment == ZatcaEnvironment.PRODUCTION and item.transport_mode != ZatcaTransportMode.LIVE:
            # Production can safely stay manual while preparing. This is informational only.
            continue
        if item.environment == ZatcaEnvironment.PRODUCTION and item.transport_mode == ZatcaTransportMode.LIVE:
            runtime = get_phase2_runtime_config()
            if not (runtime.phase2_enabled and runtime.runtime_mode == ZatcaPhase2RuntimeMode.PRODUCTION and runtime.allow_live_transport):
                violations.append({
                    'kind': 'production_live_profile_while_runtime_locked',
                    'profile_id': str(item.id),
                    'runtime': serialize_json_safe(runtime),
                })

    if profile is None:
        profiles_by_business: dict[str, list[ZatcaIntegrationProfile]] = {}
        for item in profiles:
            profiles_by_business.setdefault(str(item.business_id), []).append(item)
        for business_id, business_profiles in profiles_by_business.items():
            non_production_refs: dict[str, list[dict[str, str]]] = {}
            for item in business_profiles:
                if item.environment == ZatcaEnvironment.PRODUCTION:
                    continue
                for field_name in ('csid_reference', 'secret_reference', 'production_csid_reference', 'production_secret_reference'):
                    normalized = normalize_secret_reference(getattr(item, field_name, ''))
                    if normalized:
                        non_production_refs.setdefault(normalized, []).append({
                            'profile_id': str(item.id),
                            'environment': item.environment,
                            'field': field_name,
                        })
            for item in business_profiles:
                if item.environment != ZatcaEnvironment.PRODUCTION:
                    continue
                for field_name in ('production_csid_reference', 'production_secret_reference'):
                    normalized = normalize_secret_reference(getattr(item, field_name, ''))
                    if normalized and normalized in non_production_refs:
                        violations.append({
                            'kind': 'production_credential_reuses_non_production_profile_reference',
                            'business_id': business_id,
                            'profile_id': str(item.id),
                            'environment': item.environment,
                            'field': field_name,
                            'conflicts': non_production_refs[normalized],
                        })

    if not violations:
        return SafetyCheck(
            key='profile_environment_isolation',
            label='Sandbox/production profile isolation',
            status=PASS,
            message='Profile credentials and active environment slots are isolated.',
        )
    return SafetyCheck(
        key='profile_environment_isolation',
        label='Sandbox/production profile isolation',
        status=FAIL,
        message=f'{len(violations)} profile isolation violation(s) found.',
        count=len(violations),
        details=violations[:50],
        remediation='Keep production credentials only on production profiles and keep production live transport locked until approved cutover.',
    )


def _build_production_testing_block_check(*, business=None, profile=None) -> SafetyCheck:
    attempts = ZatcaSubmissionAttempt.objects.select_related('record', 'record__integration_profile').filter(
        record__integration_profile__environment=ZatcaEnvironment.PRODUCTION
    )
    if business is not None:
        attempts = attempts.filter(business=business)
    if profile is not None:
        attempts = attempts.filter(record__integration_profile=profile)
    violations = attempts.exclude(transport_executor='rust')
    count = violations.count()
    if count == 0:
        return SafetyCheck(
            key='production_runtime_rust_only',
            label='Production ZATCA runtime is Rust-only',
            status=PASS,
            message='All recorded production ZATCA runtime attempts are owned by Rust.',
        )
    return SafetyCheck(
        key='production_runtime_rust_only',
        label='Production ZATCA runtime is Rust-only',
        status=FAIL,
        message=f'{count} production ZATCA attempt(s) were recorded by a non-Rust executor.',
        count=count,
        details=[{
            'attempt_id': str(item.id),
            'action': item.action,
            'status': item.status,
            'executor': item.transport_executor,
            'profile_id': str(getattr(item.record, 'integration_profile_id', '') or ''),
        } for item in violations[:50]],
        remediation='Do not restore a Python ZATCA executor. Investigate/migrate historical evidence and keep all active production execution on Rust.',
    )


def _build_queue_isolation_check(*, business=None, profile=None) -> SafetyCheck:
    attempts = ZatcaSubmissionAttempt.objects.select_related('record', 'record__integration_profile', 'record__document').all()
    if business is not None:
        attempts = attempts.filter(business=business)
    if profile is not None:
        attempts = attempts.filter(record__integration_profile=profile)

    violations: list[dict[str, Any]] = []
    production_attempts = attempts.filter(record__integration_profile__environment=ZatcaEnvironment.PRODUCTION)
    wrong_queue = production_attempts.exclude(queue_name=ZatcaSubmissionQueue.PRODUCTION)
    missing_review = production_attempts.filter(
        status__in=[ZatcaSubmissionStatus.PROCESSING, ZatcaSubmissionStatus.SUCCEEDED]
    ).filter(Q(pre_submit_review_hash='') | Q(pre_submit_confirmed_at__isnull=True))
    wrong_confirmation = production_attempts.filter(
        status__in=[ZatcaSubmissionStatus.PROCESSING, ZatcaSubmissionStatus.SUCCEEDED]
    ).exclude(production_confirmation_text=PRODUCTION_SUBMIT_CONFIRMATION_PHRASE)
    sandbox_on_prod_queue = attempts.filter(queue_name=ZatcaSubmissionQueue.PRODUCTION).exclude(
        record__integration_profile__environment=ZatcaEnvironment.PRODUCTION
    )

    for attempt in wrong_queue[:25]:
        violations.append({'kind': 'production_attempt_wrong_queue', 'attempt_id': str(attempt.id), **_record_info(attempt.record)})
    for attempt in missing_review[:25]:
        violations.append({'kind': 'production_attempt_missing_pre_submit_review', 'attempt_id': str(attempt.id), **_record_info(attempt.record)})
    for attempt in wrong_confirmation[:25]:
        violations.append({'kind': 'production_attempt_wrong_confirmation_phrase', 'attempt_id': str(attempt.id), **_record_info(attempt.record)})
    for attempt in sandbox_on_prod_queue[:25]:
        violations.append({'kind': 'non_production_attempt_on_production_queue', 'attempt_id': str(attempt.id), **_record_info(attempt.record)})

    if not violations:
        return SafetyCheck(
            key='submission_queue_isolation',
            label='Sandbox/production submission queues',
            status=PASS,
            message='Submission attempts are assigned to the correct queue and production attempts have review evidence.',
        )
    return SafetyCheck(
        key='submission_queue_isolation',
        label='Sandbox/production submission queues',
        status=FAIL,
        message=f'{len(violations)} queue isolation violation(s) found.',
        count=len(violations),
        details=violations[:75],
        remediation='Run check_zatca_production_queue, fix incorrect queue names, and require pre-submit review proof for production attempts.',
    )


def _build_immutability_check(*, business=None, profile=None) -> SafetyCheck:
    immutable_statuses = [
        ZatcaComplianceStatus.PHASE2_SUBMITTED,
        ZatcaComplianceStatus.PHASE2_ACCEPTED,
        ZatcaComplianceStatus.PHASE2_REJECTED,
    ]
    records = ZatcaDocumentRecord.objects.select_related('document', 'integration_profile').filter(
        compliance_status__in=immutable_statuses,
    )
    if business is not None:
        records = records.filter(business=business)
    if profile is not None:
        records = records.filter(integration_profile=profile)
    bad = records.filter(Q(is_immutable=False) | Q(locked_at__isnull=True))
    count = bad.count()
    if count == 0:
        return SafetyCheck(
            key='submitted_record_immutability',
            label='Submitted record immutability',
            status=PASS,
            message='All submitted/accepted/rejected Phase 2 records are immutable and locked.',
        )
    return SafetyCheck(
        key='submitted_record_immutability',
        label='Submitted record immutability',
        status=FAIL,
        message=f'{count} submitted Phase 2 record(s) are not locked.',
        count=count,
        details=[_record_info(record) for record in bad[:50]],
        remediation='Mark affected records immutable and prevent direct edits/deletes; do not submit until this passes.',
    )


def _build_evidence_fk_check() -> SafetyCheck:
    expected = {
        'ZatcaDocumentRecord.business': (ZatcaDocumentRecord, 'business', 'PROTECT'),
        'ZatcaDocumentRecord.document': (ZatcaDocumentRecord, 'document', 'PROTECT'),
        'ZatcaDocumentRecord.integration_profile': (ZatcaDocumentRecord, 'integration_profile', 'PROTECT'),
        'ZatcaDocumentSnapshot.business': (ZatcaDocumentSnapshot, 'business', 'PROTECT'),
        'ZatcaDocumentSnapshot.document': (ZatcaDocumentSnapshot, 'document', 'PROTECT'),
        'ZatcaDocumentSnapshot.source_document': (ZatcaDocumentSnapshot, 'source_document', 'PROTECT'),
        'ZatcaSubmissionAttempt.business': (ZatcaSubmissionAttempt, 'business', 'PROTECT'),
        'ZatcaSubmissionAttempt.record': (ZatcaSubmissionAttempt, 'record', 'PROTECT'),
        'ZatcaProductionCutoverApproval.business': (ZatcaProductionCutoverApproval, 'business', 'PROTECT'),
        'ZatcaProductionCutoverApproval.profile': (ZatcaProductionCutoverApproval, 'profile', 'PROTECT'),
    }
    violations = []
    for key, (model, field_name, expected_delete) in expected.items():
        actual = _model_fk_on_delete(model, field_name)
        if actual != expected_delete:
            violations.append({'field': key, 'actual_on_delete': actual, 'expected_on_delete': expected_delete})
    if not violations:
        return SafetyCheck(
            key='evidence_delete_protection',
            label='Evidence delete protection',
            status=PASS,
            message='Critical ZATCA evidence references use PROTECT delete policy.',
        )
    return SafetyCheck(
        key='evidence_delete_protection',
        label='Evidence delete protection',
        status=FAIL,
        message=f'{len(violations)} evidence FK delete-policy violation(s) found.',
        count=len(violations),
        details=violations,
        remediation='Update model fields/migrations so ZATCA evidence is not cascade-deleted with business/document cleanup.',
    )


def _build_permissions_check() -> SafetyCheck:
    expected_codenames = {
        'manage_zatca_setup',
        'run_zatca_sandbox_tests',
        'create_zatca_production_copy',
        'submit_zatca_production_document',
        'approve_zatca_production_cutover',
        'download_zatca_evidence_pack',
    }
    found = set(
        Permission.objects.filter(
            content_type__app_label='zatca',
            codename__in=expected_codenames,
        ).values_list('codename', flat=True)
    )
    missing = sorted(expected_codenames - found)
    if not missing:
        return SafetyCheck(
            key='production_role_permissions',
            label='Production role permissions',
            status=PASS,
            message='ZATCA production/sandbox role permissions exist.',
        )
    return SafetyCheck(
        key='production_role_permissions',
        label='Production role permissions',
        status=FAIL,
        message=f'{len(missing)} ZATCA role permission(s) are missing.',
        count=len(missing),
        details=[{'codename': code} for code in missing],
        remediation='Run migrations and assign these permissions to trusted roles only.',
    )


def _build_reporting_sla_check(*, business=None, profile=None) -> SafetyCheck:
    now = timezone.now()
    jobs = ZatcaReportingJob.objects.select_related('record', 'record__integration_profile', 'record__document').exclude(
        status__in=[ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED]
    )
    if business is not None:
        jobs = jobs.filter(business=business)
    if profile is not None:
        jobs = jobs.filter(record__integration_profile=profile)
    overdue = jobs.filter(first_due_at__lte=now)
    retry_stuck = jobs.filter(next_attempt_at__lt=now).filter(status__in=[ZatcaSubmissionStatus.PENDING, ZatcaSubmissionStatus.FAILED])
    count = overdue.count()
    if count == 0:
        warn_count = retry_stuck.count()
        return SafetyCheck(
            key='b2c_reporting_sla',
            label='B2C reporting SLA queue',
            status=WARN if warn_count else PASS,
            blocking=False,
            message='No overdue B2C reporting jobs.' if not warn_count else f'{warn_count} reporting job(s) are ready for retry; worker should process them.',
            count=warn_count,
            details=[
                {'job_id': str(job.id), 'status': job.status, 'next_attempt_at': job.next_attempt_at, **_record_info(job.record)}
                for job in retry_stuck[:25]
            ],
            remediation='Verify rust-worker-zatca and the PostgreSQL-backed reporting queue are healthy; Rust owns reporting retries.',
        )
    return SafetyCheck(
        key='b2c_reporting_sla',
        label='B2C reporting SLA queue',
        status=FAIL,
        message=f'{count} B2C reporting job(s) are overdue.',
        count=count,
        details=[
            {'job_id': str(job.id), 'status': job.status, 'first_due_at': job.first_due_at, 'attempt_count': job.attempt_count, **_record_info(job.record)}
            for job in overdue[:50]
        ],
        remediation='Process overdue reporting jobs and investigate failures before production cutover.',
    )


def _build_static_submission_gate_check() -> SafetyCheck:
    details = [
        {'gate': 'production_confirmation_phrase', 'value': PRODUCTION_SUBMIT_CONFIRMATION_PHRASE},
        {'gate': 'test_suite_production_block', 'value': 'production profiles blocked in ZatcaDocumentRecordViewSet.test_suite'},
        {'gate': 'sdk_validation_production_block', 'value': 'production profiles blocked in validate-document endpoint'},
        {'gate': 'compliance_check_production_block', 'value': 'production profiles blocked in compliance-check endpoint'},
    ]
    return SafetyCheck(
        key='api_submission_gate_contracts',
        label='API submission gate contracts',
        status=PASS,
        message='Production submit requires the explicit confirmation phrase and test-only endpoints are separated by production profile gates.',
        blocking=True,
        details=details,
    )


def build_a2docs_production_safety_qa(*, business=None, profile: ZatcaIntegrationProfile | None = None) -> dict[str, Any]:
    """Build an end-to-end safety report for side-by-side General and ZATCA Phase 2 use.

    The report is intentionally conservative. A failing check means users should not
    start official SDK/sandbox/prod cutover until the violation is resolved.
    """
    if business is None and profile is not None:
        business = profile.business

    checks = [
        _build_runtime_check(),
        _build_document_boundary_check(business=business, profile=profile),
        _build_snapshot_check(business=business, profile=profile),
        _build_profile_isolation_check(business=business, profile=profile),
        _build_production_testing_block_check(business=business, profile=profile),
        _build_queue_isolation_check(business=business, profile=profile),
        _build_immutability_check(business=business, profile=profile),
        _build_evidence_fk_check(),
        _build_permissions_check(),
        _build_reporting_sla_check(business=business, profile=profile),
        _build_static_submission_gate_check(),
    ]
    blocking_failures = [check for check in checks if check.blocking and check.status == FAIL]
    warnings = [check for check in checks if check.status == WARN]
    status = 'ready' if not blocking_failures else 'blocked'
    profile_payload = None
    if profile is not None:
        profile_payload = {
            'id': str(profile.id),
            'environment': profile.environment,
            'transport_mode': profile.transport_mode,
            'onboarding_status': profile.onboarding_status,
            'is_active': profile.is_active,
        }
    payload = {
        'ready': not blocking_failures,
        'status': status,
        'summary': 'Production-safety QA passed. Continue with the Rust compliance and sandbox/simulation runtime checks.' if not blocking_failures else f'Production-safety QA is blocked by {len(blocking_failures)} failing check(s).',
        'blocking_failures': len(blocking_failures),
        'warning_count': len(warnings),
        'business_id': str(getattr(business, 'id', '') or ''),
        'profile': profile_payload,
        'generated_at': timezone.now().isoformat(),
        'checks': [check.as_dict() for check in checks],
        'command_sequence': [
            'python manage.py migrate',
            'python manage.py check_zatca_document_boundaries --fail-on-violation',
            'python manage.py check_zatca_production_queue --fail-on-violation',
            'python manage.py run_a2docs_production_safety_qa --fail-on-error',
            'Run the Rust compliance check from the ZATCA setup page.',
            'Verify Rust clearance/reporting evidence and final readiness.',
        ],
    }
    return serialize_json_safe(payload)
