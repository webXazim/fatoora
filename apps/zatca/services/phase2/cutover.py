from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import hashlib
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.zatca.enums import (
    ZatcaEnvironment,
    ZatcaOnboardingStatus,
    ZatcaSubmissionAction,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)
from apps.zatca.services.phase2.rust_evidence import rust_compliance_sdk_evidence
from apps.zatca.models import (
    ZatcaIntegrationProfile,
    ZatcaProductionCutoverApproval,
    ZatcaReportingJob,
    ZatcaSubmissionAttempt,
)
from apps.zatca.services.phase2.config import (
    get_environment_base_url,
    get_phase2_runtime_config,
    is_sdk_validation_required,
)
from apps.zatca.services.phase2.credentials import build_profile_credential_isolation_issues
from apps.zatca.services.phase2.credential_lifecycle import evaluate_credential_lifecycle
from apps.zatca.services.phase2.production import build_compliance_check_coverage
from apps.zatca.services.shared.helpers import serialize_json_safe


CUTOVER_CONFIRMATION_PHRASE = 'APPROVE PRODUCTION CUTOVER'
DEFAULT_TEST_MAX_AGE_DAYS = 30


@dataclass(frozen=True, slots=True)
class CutoverCheck:
    key: str
    label: str
    status: str
    blocking: bool
    message: str
    data: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.status in {'ready', 'warning', 'info'} or (self.status == 'approved')

    def as_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'label': self.label,
            'status': self.status,
            'blocking': self.blocking,
            'message': self.message,
            'data': serialize_json_safe(self.data or {}),
        }


def get_cutover_test_max_age_days() -> int:
    return max(1, int(getattr(settings, 'ZATCA_PHASE2_CUTOVER_TEST_MAX_AGE_DAYS', DEFAULT_TEST_MAX_AGE_DAYS)))


def get_active_production_cutover_approval(*, profile: ZatcaIntegrationProfile) -> ZatcaProductionCutoverApproval | None:
    return (
        ZatcaProductionCutoverApproval.objects
        .filter(profile=profile, business=profile.business, status=ZatcaProductionCutoverApproval.STATUS_APPROVED, revoked_at__isnull=True)
        .order_by('-approved_at', '-created_at')
        .first()
    )


def _status_for(condition: bool, *, ready: str = 'ready', blocked: str = 'blocked') -> str:
    return ready if condition else blocked


def _add(checks: list[CutoverCheck], key: str, label: str, condition: bool, message_ok: str, message_bad: str, *, blocking: bool = True, data: dict[str, Any] | None = None) -> None:
    checks.append(CutoverCheck(
        key=key,
        label=label,
        status=_status_for(condition),
        blocking=blocking,
        message=message_ok if condition else message_bad,
        data=data,
    ))


def _approval_payload(approval: ZatcaProductionCutoverApproval | None) -> dict[str, Any] | None:
    if approval is None:
        return None
    return {
        'id': str(approval.id),
        'status': approval.status,
        'approval_code': approval.approval_code,
        'approved_at': approval.approved_at.isoformat() if approval.approved_at else None,
        'approved_by': str(approval.approved_by_id or ''),
        'revoked_at': approval.revoked_at.isoformat() if approval.revoked_at else None,
        'is_active': approval.is_active,
        'notes': approval.notes,
    }


def _has_text(value: Any) -> bool:
    return bool(str(value or '').strip())


def _non_exportable_key_evidence(profile) -> dict[str, Any]:
    metadata = profile.metadata if isinstance(profile.metadata, dict) else {}
    evidence = metadata.get('key_protection')
    if not isinstance(evidence, dict):
        return {}
    reference = str(profile.private_key_reference or '')
    if not reference or evidence.get('reference_sha256') != hashlib.sha256(reference.encode()).hexdigest():
        return {}
    if evidence.get('backend') != 'pkcs11' or evidence.get('extractable') is not False:
        return {}
    module_hash = evidence.get('module_sha256')
    if not isinstance(module_hash, str) or len(module_hash) != 64 or any(c not in '0123456789abcdefABCDEF' for c in module_hash):
        return {}
    required = ('sensitive', 'always_sensitive', 'never_extractable', 'generated_in_module', 'private_export_rejected')
    if not all(evidence.get(key) is True for key in required):
        return {}
    return {key: evidence[key] for key in ('backend', 'module_sha256', 'extractable', *required, 'reference_sha256')}


def build_production_cutover_readiness(*, business, profile: ZatcaIntegrationProfile | None) -> dict[str, Any]:
    runtime = get_phase2_runtime_config()
    now = timezone.now()
    max_age_days = get_cutover_test_max_age_days()
    since = now - timedelta(days=max_age_days)
    checks: list[CutoverCheck] = []

    _add(
        checks,
        'phase2_runtime_enabled',
        'Phase 2 runtime enabled',
        runtime.phase2_enabled,
        'Phase 2 runtime is enabled.',
        'Phase 2 runtime is disabled in the active runtime control.',
        data={'runtime_mode': runtime.runtime_mode, 'source': runtime.source, 'control_id': runtime.control_id},
    )
    _add(
        checks,
        'runtime_production_mode',
        'Runtime production mode',
        runtime.is_production,
        'Runtime mode is production.',
        'Runtime mode is still development. Switch only after sandbox/simulation evidence is complete.',
        data={'runtime_mode': runtime.runtime_mode},
    )
    _add(
        checks,
        'runtime_live_transport',
        'Production live transport switch',
        runtime.allow_live_transport,
        'Production live transport is enabled by admin runtime control.',
        'Production live transport is still blocked by admin runtime control.',
        data={'allow_live_transport': runtime.allow_live_transport},
    )
    _add(
        checks,
        'sdk_enforced',
        'SDK validation enforced',
        is_sdk_validation_required(),
        'SDK validation is required by runtime control.',
        'SDK validation should remain required before production cutover.',
        data={'require_sdk_validation': runtime.require_sdk_validation},
    )
    # The official SDK is executed only by the isolated Rust ZATCA image. Django
    # intentionally no longer carries Java/SDK execution code; runtime evidence is
    # verified below from successful Rust compliance attempts instead.

    if profile is None:
        checks.append(CutoverCheck('production_profile', 'Production profile', 'blocked', True, 'No ZATCA integration profile was selected.'))
        blocking_failed = True
        active_approval = None
        status = 'blocked'
        return {
            'ready': False,
            'approved': False,
            'production_submission_allowed': False,
            'status': status,
            'summary': 'Select a production ZATCA profile before production cutover.',
            'required_confirmation': CUTOVER_CONFIRMATION_PHRASE,
            'test_max_age_days': max_age_days,
            'checks': [item.as_dict() for item in checks],
            'active_approval': active_approval,
            'blocking_failures': 1 if blocking_failed else 0,
        }

    same_business = profile.business_id == business.id
    _add(
        checks,
        'profile_business_scope',
        'Profile belongs to workspace',
        same_business,
        'Selected profile belongs to this workspace.',
        'Selected profile does not belong to the current workspace.',
        data={'profile_id': str(profile.id), 'business_id': str(profile.business_id)},
    )
    _add(
        checks,
        'profile_active',
        'Profile active',
        bool(profile.is_active),
        'Selected profile is active.',
        'Selected profile is not active.',
    )
    _add(
        checks,
        'profile_phase2_enabled',
        'Profile Phase 2 enabled',
        bool(profile.phase2_enabled),
        'Selected profile has Phase 2 enabled.',
        'Selected profile does not have Phase 2 enabled.',
    )
    _add(
        checks,
        'profile_production_environment',
        'Production environment',
        profile.environment == ZatcaEnvironment.PRODUCTION,
        'Selected profile targets production.',
        'Selected profile is not a production profile. Create/select a production profile for cutover.',
        data={'environment': profile.environment},
    )
    _add(
        checks,
        'profile_live_transport',
        'Live transport profile',
        profile.transport_mode == ZatcaTransportMode.LIVE,
        'Selected profile uses live transport.',
        'Selected profile must use live transport for production cutover.',
        data={'transport_mode': profile.transport_mode},
    )
    _add(
        checks,
        'production_base_url',
        'Production API base URL',
        _has_text(get_environment_base_url(ZatcaEnvironment.PRODUCTION)),
        'Production base URL is configured.',
        'Production base URL is not configured.',
    )
    _add(
        checks,
        'profile_onboarded',
        'Profile onboarded',
        profile.onboarding_status == ZatcaOnboardingStatus.ENABLED,
        'Profile onboarding status is enabled.',
        'Profile onboarding is not enabled.',
        data={'onboarding_status': profile.onboarding_status},
    )

    credential_fields = (
        ('csid_reference', 'Compliance CSID reference'),
        ('secret_reference', 'Compliance secret reference'),
        ('certificate_reference', 'Certificate reference'),
        ('private_key_reference', 'Private key reference'),
        ('production_csid_reference', 'Production CSID reference'),
        ('production_secret_reference', 'Production secret reference'),
        ('production_certificate_reference', 'Production certificate reference'),
    )
    for field_name, label in credential_fields:
        _add(
            checks,
            f'credential_{field_name}',
            label,
            _has_text(getattr(profile, field_name, '')),
            f'{label} is stored.',
            f'{label} is missing.',
        )

    protection = _non_exportable_key_evidence(profile)
    _add(checks, 'non_exportable_signing_key', 'Non-exportable signing key', bool(protection),
         'This unit has verified token-generated key protection and private-export rejection.',
         'This unit needs a verified non-exportable signing key before production cutover.', data=protection)

    lifecycle = evaluate_credential_lifecycle(profile)
    credential_state = str(profile.production_credential_status or '').strip().lower()
    _add(
        checks,
        'production_credential_validity',
        'Production CSID validity',
        credential_state in {'active', 'renewal_due'} and lifecycle.status in {'valid', 'renewal_due'},
        lifecycle.message,
        lifecycle.message,
        data={'credential_state': credential_state, **lifecycle.as_dict()},
    )

    credential_isolation_issues = build_profile_credential_isolation_issues(profile)
    _add(
        checks,
        'credential_lane_isolation',
        'Sandbox/production credential isolation',
        not credential_isolation_issues,
        'Production, compliance, sandbox, and simulation credential references are isolated.',
        'Production credential references are missing, reused, or look like sandbox/simulation/mock material.',
        data={'issues': credential_isolation_issues},
    )

    recent_rust_compliance = rust_compliance_sdk_evidence(business=business, profile=profile, since=since)
    recent_request = dict(recent_rust_compliance.request_payload or {}) if recent_rust_compliance else {}
    rust_sdk_passed = bool(
        recent_rust_compliance
        and str(recent_request.get('sdk_validation_status') or '').strip().lower() == 'passed'
    )
    _add(
        checks,
        'recent_rust_sdk_evidence',
        'Recent Rust + official SDK validation',
        rust_sdk_passed,
        f'Rust generated and official-SDK validated a compliance invoice within the last {max_age_days} days.',
        f'No recent successful Rust + official SDK compliance evidence was found within the last {max_age_days} days.',
        data={
            'attempt_id': str(recent_rust_compliance.id) if recent_rust_compliance else '',
            'completed_at': recent_rust_compliance.completed_at.isoformat() if recent_rust_compliance and recent_rust_compliance.completed_at else None,
            'engine': 'rust_authoritative_runtime',
            'sdk_validation_status': recent_request.get('sdk_validation_status') if recent_rust_compliance else '',
        },
    )


    successful_compliance = rust_compliance_sdk_evidence(business=business, profile=profile)
    _add(
        checks,
        'successful_compliance_attempt',
        'Successful compliance API attempt',
        successful_compliance is not None,
        'At least one Rust compliance API attempt has succeeded.',
        'No successful Rust compliance API attempt was found.',
        data={
            'attempt_id': str(successful_compliance.id) if successful_compliance else '',
            'completed_at': successful_compliance.completed_at.isoformat() if successful_compliance and successful_compliance.completed_at else None,
        },
    )

    compliance_coverage = build_compliance_check_coverage(profile=profile)
    _add(
        checks,
        'complete_compliance_coverage',
        'Required compliance scenario coverage',
        compliance_coverage['complete'],
        'All invoice and note scenarios required by the CSR invoice type passed.',
        (
            f"Compliance scenario coverage is incomplete for CSR invoice type {compliance_coverage['invoice_type']} "
            f"({compliance_coverage['completed']}/{compliance_coverage['required']} passed)."
        ),
        data=compliance_coverage,
    )

    overdue_jobs = ZatcaReportingJob.objects.filter(business=business, first_due_at__lte=now).exclude(status__in=[ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED]).count()
    _add(
        checks,
        'no_overdue_reporting_jobs',
        'No overdue B2C reporting jobs',
        overdue_jobs == 0,
        'There are no overdue simplified-invoice reporting jobs.',
        f'There are {overdue_jobs} overdue simplified-invoice reporting job(s).',
        data={'overdue_jobs': overdue_jobs},
    )

    active_approval = get_active_production_cutover_approval(profile=profile)
    checks.append(CutoverCheck(
        key='human_cutover_approval',
        label='Human production cutover approval',
        status='approved' if active_approval else 'blocked',
        blocking=False,
        message='Production cutover has an active approval.' if active_approval else 'Production cutover is not approved yet. Approval is separate from technical readiness.',
        data=_approval_payload(active_approval) or {},
    ))

    blocking_failures = [item for item in checks if item.blocking and item.status == 'blocked']
    ready = not blocking_failures
    approved = active_approval is not None
    if ready and approved:
        status = 'approved'
        summary = 'Production cutover is technically ready and approved.'
    elif ready:
        status = 'ready_for_approval'
        summary = f'Production cutover is technically ready. Type {CUTOVER_CONFIRMATION_PHRASE!r} to approve.'
    else:
        status = 'blocked'
        summary = blocking_failures[0].message if blocking_failures else 'Production cutover is blocked.'

    return {
        'ready': ready,
        'approved': approved,
        'production_submission_allowed': ready and approved,
        'status': status,
        'summary': summary,
        'required_confirmation': CUTOVER_CONFIRMATION_PHRASE,
        'test_max_age_days': max_age_days,
        'checked_at': now.isoformat(),
        'runtime': {
            'phase2_enabled': runtime.phase2_enabled,
            'runtime_mode': runtime.runtime_mode,
            'allow_live_transport': runtime.allow_live_transport,
            'require_sdk_validation': runtime.require_sdk_validation,
            'source': runtime.source,
            'control_id': runtime.control_id,
        },
        'profile': {
            'id': str(profile.id),
            'environment': profile.environment,
            'transport_mode': profile.transport_mode,
            'onboarding_status': profile.onboarding_status,
            'phase2_enabled': profile.phase2_enabled,
            'is_active': profile.is_active,
        },
        'checks': [item.as_dict() for item in checks],
        'active_approval': _approval_payload(active_approval),
        'blocking_failures': len(blocking_failures),
    }


def approve_production_cutover(*, business, profile: ZatcaIntegrationProfile, actor=None, confirmation: str = '', notes: str = '') -> tuple[ZatcaProductionCutoverApproval, dict[str, Any]]:
    if str(confirmation or '').strip() != CUTOVER_CONFIRMATION_PHRASE:
        raise ValidationError({'confirmation': f'Type {CUTOVER_CONFIRMATION_PHRASE!r} to approve production cutover.'})
    readiness = build_production_cutover_readiness(business=business, profile=profile)
    if not readiness.get('ready'):
        raise ValidationError({'zatca': readiness})

    with transaction.atomic():
        existing = (
            ZatcaProductionCutoverApproval.objects
            .select_for_update()
            .filter(profile=profile, business=business, status=ZatcaProductionCutoverApproval.STATUS_APPROVED, revoked_at__isnull=True)
            .order_by('-approved_at', '-created_at')
            .first()
        )
        if existing is not None:
            existing.readiness_snapshot = serialize_json_safe(readiness)
            existing.notes = str(notes or existing.notes or '').strip()
            existing.save(update_fields=['readiness_snapshot', 'notes', 'updated_at'])
            return existing, readiness

        approval = ZatcaProductionCutoverApproval.objects.create(
            business=business,
            profile=profile,
            status=ZatcaProductionCutoverApproval.STATUS_APPROVED,
            readiness_snapshot=serialize_json_safe(readiness),
            approval_code=f'ZATCA-PROD-{timezone.now():%Y%m%d%H%M%S}',
            approved_by=actor if getattr(actor, 'is_authenticated', False) else None,
            approved_at=timezone.now(),
            notes=str(notes or '').strip(),
        )
    return approval, readiness


def revoke_production_cutover(*, business, profile: ZatcaIntegrationProfile, actor=None, reason: str = '') -> ZatcaProductionCutoverApproval | None:
    approval = get_active_production_cutover_approval(profile=profile)
    if approval is None or approval.business_id != business.id:
        return None
    approval.status = ZatcaProductionCutoverApproval.STATUS_REVOKED
    approval.revoked_at = timezone.now()
    approval.revoked_by = actor if getattr(actor, 'is_authenticated', False) else None
    approval.revocation_reason = str(reason or '').strip()
    approval.save(update_fields=['status', 'revoked_at', 'revoked_by', 'revocation_reason', 'updated_at'])
    return approval


def assert_production_cutover_allowed(*, profile: ZatcaIntegrationProfile) -> None:
    if profile.environment != ZatcaEnvironment.PRODUCTION or profile.transport_mode != ZatcaTransportMode.LIVE:
        return
    readiness = build_production_cutover_readiness(business=profile.business, profile=profile)
    if not readiness.get('production_submission_allowed'):
        raise ValidationError({
            'zatca': 'Production live submission is blocked until production cutover is technically ready and explicitly approved.',
            'cutover': readiness,
        })
