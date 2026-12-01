from __future__ import annotations

from typing import Any

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.business_access.services import has_platform_tenant_access
from apps.documents.enums import DocumentMode
from apps.zatca.enums import ZatcaEnvironment, ZatcaSubmissionQueue, ZatcaTransportMode
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.cutover import build_production_cutover_readiness, get_active_production_cutover_approval
from apps.zatca.services.phase2.final_readiness import build_final_compliance_readiness
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.transport_hardening import build_transport_health
from apps.zatca.services.shared.helpers import serialize_json_safe, sha256_hex

PRODUCTION_SUBMIT_CONFIRMATION_PHRASE = 'SUBMIT TO ZATCA PRODUCTION'


def per_invoice_production_confirmation_required() -> bool:
    return bool(getattr(settings, 'ZATCA_PHASE2_REQUIRE_PER_INVOICE_PRODUCTION_CONFIRMATION', False))


def queue_name_for_profile(profile: ZatcaIntegrationProfile | None) -> str:
    if profile is not None and profile.environment == ZatcaEnvironment.PRODUCTION:
        return ZatcaSubmissionQueue.PRODUCTION
    if profile is not None and profile.environment == ZatcaEnvironment.SIMULATION:
        return ZatcaSubmissionQueue.SIMULATION
    return ZatcaSubmissionQueue.SANDBOX


def user_can_submit_production(actor: Any) -> bool:
    if actor is None or not getattr(actor, 'is_authenticated', False):
        return False
    if has_platform_tenant_access(actor):
        return True
    has_perm = getattr(actor, 'has_perm', None)
    return bool(callable(has_perm) and has_perm('zatca.submit_zatca_production_document'))


def require_production_submit_permission(actor: Any) -> None:
    if not user_can_submit_production(actor):
        raise ValidationError({
            'permission': (
                'Production ZATCA submission requires the submit_zatca_production_document permission. '
                'Ask an admin to grant this role before using the production lane.'
            )
        })


def _check(key: str, label: str, condition: bool, ok_message: str, bad_message: str, *, blocking: bool = True, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        'key': key,
        'label': label,
        'status': 'ready' if condition else 'blocked',
        'blocking': blocking,
        'message': ok_message if condition else bad_message,
        'data': serialize_json_safe(data or {}),
    }


def _document_payload(document) -> dict[str, Any]:
    snapshot = getattr(document, 'zatca_snapshot', None)
    return {
        'id': str(getattr(document, 'id', '') or ''),
        'number': getattr(document, 'document_number', '') or getattr(document, 'number', '') or '',
        'title': getattr(document, 'title', '') or getattr(document, 'name', '') or '',
        'mode': getattr(document, 'document_mode', '') or '',
        'status': getattr(document, 'status', '') or '',
        'snapshot_id': str(getattr(snapshot, 'id', '') or '') if snapshot is not None else '',
        'snapshot_hash': getattr(snapshot, 'snapshot_hash', '') or '',
        'snapshot_frozen_at': snapshot.frozen_at.isoformat() if snapshot is not None and snapshot.frozen_at else None,
    }


def _profile_payload(profile: ZatcaIntegrationProfile) -> dict[str, Any]:
    return {
        'id': str(profile.id),
        'environment': profile.environment,
        'transport_mode': profile.transport_mode,
        'onboarding_status': profile.onboarding_status,
        'device_id': profile.device_id,
        'production_csid_reference_masked': _mask(profile.production_csid_reference),
        'production_certificate_reference_masked': _mask(profile.production_certificate_reference),
    }


def _mask(value: str) -> str:
    text = str(value or '').strip()
    if not text:
        return ''
    if len(text) <= 8:
        return '***'
    return f'{text[:4]}***{text[-4:]}'


def build_production_pre_submit_review(*, business, profile: ZatcaIntegrationProfile | None, document, actor=None) -> dict[str, Any]:
    """Build a human-readable final review before any production API transmission.

    This review is deliberately production-only. Sandbox/simulation submissions use the Rust compliance/transport lane; production live submission must pass this gate. Per-invoice
    exact phrase confirmation is optional and should normally be reserved for
    cutover/dangerous admin actions, not daily business invoicing.
    """
    checks: list[dict[str, Any]] = []
    if profile is None:
        checks.append(_check('profile_selected', 'Production profile selected', False, '', 'Select a production profile before submission.'))
        return {
            'ready': False,
            'status': 'blocked',
            'summary': 'Production submission is blocked because no profile is selected.',
            'required_confirmation': PRODUCTION_SUBMIT_CONFIRMATION_PHRASE if per_invoice_production_confirmation_required() else '',
            'confirmation_required': per_invoice_production_confirmation_required(),
            'checks': checks,
            'document': _document_payload(document),
            'profile': None,
            'can_submit': False,
        }

    document_mode = str(getattr(document, 'document_mode', '') or '').strip()
    record = ZatcaDocumentRecord.objects.filter(document=document, business=business).select_related('integration_profile').first()
    snapshot = getattr(document, 'zatca_snapshot', None)
    cutover = build_production_cutover_readiness(business=business, profile=profile)
    final_readiness = build_final_compliance_readiness(business=business, profile=profile)
    transport_health = build_transport_health(business=business, profile=profile)
    document_readiness = evaluate_phase2_readiness(profile=profile, document=document).as_dict()
    approval = get_active_production_cutover_approval(profile=profile)

    checks.extend([
        _check(
            'permission',
            'User production submit permission',
            user_can_submit_production(actor),
            'Current user can submit ZATCA production documents.',
            'Current user does not have permission to submit ZATCA production documents.',
            data={'permission': 'zatca.submit_zatca_production_document'},
        ),
        _check(
            'profile_business',
            'Profile belongs to workspace',
            getattr(profile, 'business_id', None) == getattr(business, 'id', None),
            'Selected production profile belongs to this workspace.',
            'Selected production profile does not belong to this workspace.',
        ),
        _check(
            'profile_environment',
            'Production profile',
            profile.environment == ZatcaEnvironment.PRODUCTION,
            'Selected profile is production.',
            'Selected profile is not production. Sandbox/simulation profiles cannot submit production documents.',
            data={'environment': profile.environment},
        ),
        _check(
            'profile_transport',
            'Live transport profile',
            profile.transport_mode == ZatcaTransportMode.LIVE,
            'Selected production profile uses live transport.',
            'Production submission requires live transport on the production profile.',
            data={'transport_mode': profile.transport_mode},
        ),
        _check(
            'document_mode',
            'Production document mode',
            document_mode == DocumentMode.ZATCA_PHASE2_PRODUCTION,
            'Selected document is a ZATCA Phase 2 Production copy.',
            'Selected document is not a ZATCA Phase 2 Production copy.',
            data={'document_mode': document_mode},
        ),
        _check(
            'snapshot_locked',
            'Frozen ZATCA snapshot',
            snapshot is not None and bool(getattr(snapshot, 'is_locked', False)) and bool(getattr(snapshot, 'snapshot_hash', '')),
            'Frozen immutable business snapshot is present.',
            'Frozen immutable snapshot is missing or incomplete.',
            data={'snapshot_hash': getattr(snapshot, 'snapshot_hash', '') if snapshot is not None else ''},
        ),
        _check(
            'record_profile_scope',
            'Record profile/environment scope',
            record is None or getattr(record, 'integration_profile_id', None) in {None, profile.id},
            'Existing ZATCA record is empty or scoped to the selected profile.',
            'Existing ZATCA record is linked to a different profile. Create a new production copy.',
            data={'record_id': str(getattr(record, 'id', '') or ''), 'record_profile_id': str(getattr(record, 'integration_profile_id', '') or '')},
        ),
        _check(
            'document_readiness',
            'Document readiness',
            bool(document_readiness.get('is_ready') or document_readiness.get('ok')),
            'Document readiness gates pass.',
            'Document readiness has blocking issues.',
            data=document_readiness,
        ),
        _check(
            'transport_health',
            'Production transport health',
            bool(transport_health.get('ready')),
            'Production transport health is ready.',
            transport_health.get('summary') or 'Production transport health is blocked.',
            data=transport_health,
        ),
        _check(
            'cutover_approval',
            'Production cutover approval',
            bool(cutover.get('production_submission_allowed')) and approval is not None,
            'Production cutover is approved and active.',
            'Production cutover is not approved or not active.',
            data={'cutover': cutover, 'approval_id': str(getattr(approval, 'id', '') or '')},
        ),
        _check(
            'final_readiness',
            'Final compliance readiness',
            bool(final_readiness.get('ready') or final_readiness.get('status') in {'ready', 'approved'}),
            'Final compliance readiness is ready.',
            final_readiness.get('summary') or 'Final compliance readiness is blocked.',
            data=final_readiness,
        ),
    ])

    blocking = [item for item in checks if item.get('blocking') and item.get('status') == 'blocked']
    ready = not blocking
    review = {
        'ready': ready,
        'can_submit': ready,
        'status': 'ready' if ready else 'blocked',
        'summary': (
            'Production pre-submit review passed.'
            if ready and not per_invoice_production_confirmation_required()
            else 'Production pre-submit review passed. Exact confirmation is required.'
            if ready
            else f'Production pre-submit review has {len(blocking)} blocker(s).'
        ),
        'required_confirmation': PRODUCTION_SUBMIT_CONFIRMATION_PHRASE if per_invoice_production_confirmation_required() else '',
        'confirmation_required': per_invoice_production_confirmation_required(),
        'queue_name': ZatcaSubmissionQueue.PRODUCTION,
        'checks': checks,
        'blocking_failures': len(blocking),
        'document': _document_payload(document),
        'profile': _profile_payload(profile),
        'reviewed_at': timezone.now().isoformat(),
    }
    review['review_hash'] = sha256_hex(serialize_json_safe(review))
    return serialize_json_safe(review)


def require_production_pre_submit_confirmation(*, business, profile: ZatcaIntegrationProfile | None, document, actor=None, confirmation: str = '') -> dict[str, Any]:
    review = build_production_pre_submit_review(business=business, profile=profile, document=document, actor=actor)
    if not review.get('ready'):
        raise ValidationError({'zatca': review})
    if per_invoice_production_confirmation_required() and str(confirmation or '').strip() != PRODUCTION_SUBMIT_CONFIRMATION_PHRASE:
        raise ValidationError({
            'confirmation': f'Type {PRODUCTION_SUBMIT_CONFIRMATION_PHRASE} to confirm production submission.',
            'review': review,
        })
    require_production_submit_permission(actor)
    return review
