from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.zatca.enums import ZatcaEnvironment, ZatcaInvoiceProfile, ZatcaSubmissionStatus, ZatcaTransportMode
from apps.zatca.models import ZatcaPhase2TestRun
from apps.zatca.selectors import get_record_for_document
from apps.zatca.services.phase2.manual_validate import validate_document_with_sdk
from apps.zatca.services.phase2.orchestration import submit_phase2_document
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.final_readiness import build_final_compliance_readiness
from apps.zatca.services.phase2.production import submit_compliance_check
from apps.zatca.services.phase2.ubl_validation import validate_document_ubl_xml
from apps.zatca.services.phase2.signing_validation import validate_document_signing_guardrails
from apps.zatca.services.phase2.transport_hardening import build_transport_health
from apps.zatca.services.shared.helpers import serialize_json_safe
from apps.documents.enums import DocumentMode


TEST_SCOPE_UBL_XML = 'ubl_xml'
TEST_SCOPE_SIGNING = 'signing'
TEST_SCOPE_SDK = 'sdk'
TEST_SCOPE_SANDBOX = 'sandbox'
TEST_SCOPE_LIVE_SANDBOX = 'live_sandbox'
TEST_SCOPE_TRANSPORT = 'transport'
TEST_SCOPE_FINAL = 'final'
SUPPORTED_TEST_SCOPES = {TEST_SCOPE_UBL_XML, TEST_SCOPE_SIGNING, TEST_SCOPE_SDK, TEST_SCOPE_SANDBOX, TEST_SCOPE_LIVE_SANDBOX, TEST_SCOPE_TRANSPORT, TEST_SCOPE_FINAL}


@dataclass(slots=True)
class Phase2TestStep:
    key: str
    label: str
    status: str
    blocking: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in {'succeeded', 'skipped'} or (self.status == 'warning' and not self.blocking)

    def as_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'label': self.label,
            'status': self.status,
            'blocking': self.blocking,
            'message': self.message,
            'data': serialize_json_safe(self.data),
        }


def normalize_test_scope(scope: str | None) -> str:
    value = str(scope or TEST_SCOPE_SDK).strip().lower().replace('-', '_')
    if value in {'xml', 'ubl', 'ubl21', 'ubl_2_1', 'ubl_xml', 'local_xml'}:
        value = TEST_SCOPE_UBL_XML
    if value in {'signing', 'signing_guardrails', 'signature', 'qr', 'xades'}:
        value = TEST_SCOPE_SIGNING
    if value in {'sdk_only', 'sdk_validation'}:
        value = TEST_SCOPE_SDK
    if value in {'sandbox_compliance', 'compliance'}:
        value = TEST_SCOPE_SANDBOX
    if value in {'sandbox_live', 'live-sandbox', 'live sandbox'}:
        value = TEST_SCOPE_LIVE_SANDBOX
    if value in {'transport', 'transport_health', 'reporting_sla', 'clearance_reporting'}:
        value = TEST_SCOPE_TRANSPORT
    if value in {'final_readiness', 'final-readiness', 'final compliance'}:
        value = TEST_SCOPE_FINAL
    if value not in SUPPORTED_TEST_SCOPES:
        raise ValidationError({'scope': f"Unsupported Phase 2 test scope '{scope}'. Use ubl_xml, signing, sdk, sandbox, live_sandbox, transport, or final."})
    return value


def _exception_payload(exc: Exception) -> dict[str, Any]:
    detail = getattr(exc, 'detail', None)
    if detail is None:
        detail = str(exc)
    return serialize_json_safe(detail)


def _exception_message(exc: Exception) -> str:
    payload = _exception_payload(exc)
    if isinstance(payload, dict):
        for key in ('zatca', 'detail', 'message', 'error'):
            value = payload.get(key)
            if value:
                return str(value)
        return str(payload)
    if isinstance(payload, list):
        return ' | '.join(str(item) for item in payload)
    return str(payload)


def _sdk_ok(result: dict[str, Any]) -> bool:
    if result.get('ok') is False:
        return False
    nested = []
    if result.get('unsigned'):
        nested.append(result['unsigned'])
    if result.get('signed'):
        nested.append(result['signed'])
    if result.get('results'):
        nested.extend(item for item in result['results'] if isinstance(item, dict))
    if not nested:
        return bool(result.get('ok'))
    return all(item.get('ok') is not False and str(item.get('status') or '').lower() not in {'failed', 'error', 'missing_sdk', 'timeout'} for item in nested)


def _attempt_payload(attempt) -> dict[str, Any]:
    return {
        'attempt_id': str(attempt.id),
        'action': attempt.action,
        'status': attempt.status,
        'http_status_code': attempt.http_status_code,
        'external_reference': attempt.external_reference,
        'remote_status': getattr(attempt, 'remote_status', ''),
        'remote_error_code': getattr(attempt, 'remote_error_code', ''),
        'remote_message': getattr(attempt, 'remote_message', ''),
        'remote_severity': getattr(attempt, 'remote_severity', ''),
        'is_retryable': getattr(attempt, 'is_retryable', False),
        'next_retry_at': attempt.next_retry_at.isoformat() if getattr(attempt, 'next_retry_at', None) else None,
        'error_message': attempt.error_message,
        'completed_at': attempt.completed_at.isoformat() if attempt.completed_at else None,
    }


def _save_run_step(test_run: ZatcaPhase2TestRun, step: Phase2TestStep) -> None:
    results = list(test_run.results or [])
    results.append(step.as_dict())
    test_run.results = results
    test_run.current_step = step.key
    test_run.save(update_fields=['results', 'current_step', 'updated_at'])


def _finish_run(test_run: ZatcaPhase2TestRun) -> ZatcaPhase2TestRun:
    steps = list(test_run.results or [])
    blocking_failures = [
        item for item in steps
        if item.get('blocking') and item.get('status') not in {'succeeded', 'skipped'}
    ]
    warnings = [item for item in steps if item.get('status') == 'warning']
    test_run.status = 'failed' if blocking_failures else 'succeeded'
    test_run.completed_at = timezone.now()
    test_run.current_step = ''
    if blocking_failures:
        test_run.summary = blocking_failures[0].get('message') or 'Phase 2 test suite failed.'
    elif warnings:
        test_run.summary = 'Phase 2 test suite completed with warnings.'
    else:
        test_run.summary = 'Phase 2 test suite completed successfully.'
    test_run.save(update_fields=['status', 'completed_at', 'current_step', 'summary', 'updated_at'])
    return test_run


def _create_run(*, business, profile, document, scope: str, actor=None, metadata: dict[str, Any] | None = None) -> ZatcaPhase2TestRun:
    return ZatcaPhase2TestRun.objects.create(
        business=business,
        profile=profile,
        document=document,
        record=get_record_for_document(document) if document is not None else None,
        scope=scope,
        status='processing',
        started_at=timezone.now(),
        created_by=actor,
        metadata=serialize_json_safe(metadata or {}),
        results=[],
    )




def _run_ubl_xml_step(*, document, profile=None) -> Phase2TestStep:
    result = validate_document_ubl_xml(document=document, profile=profile, use_invoice_chain=False, include_xml=False)
    ok = bool(result.get('ok'))
    payload_error_count = sum(len(messages) for messages in (result.get('payload_errors') or {}).values())
    structure_error_count = len(result.get('structure_errors') or [])
    return Phase2TestStep(
        key='ubl_xml',
        label='UBL 2.1 XML local guardrails',
        status='succeeded' if ok else 'failed',
        blocking=True,
        message='UBL 2.1 XML generation and local structure checks passed.' if ok else f'UBL 2.1 XML guardrails failed: {payload_error_count} payload error(s), {structure_error_count} structure error(s).',
        data=result,
    )


def _run_signing_guardrails_step(*, document, profile) -> Phase2TestStep:
    result = validate_document_signing_guardrails(
        document=document,
        profile=profile,
        use_invoice_chain=False,
        include_xml=False,
    )
    ok = bool(result.get('ok'))
    signed_structure_count = len(result.get('signed_structure_errors') or [])
    security_count = len(result.get('security_errors') or [])
    qr_count = len(result.get('qr_errors') or [])
    return Phase2TestStep(
        key='signing_guardrails',
        label='Signing, XAdES, invoice hash, and QR guardrails',
        status='succeeded' if ok else 'failed',
        blocking=True,
        message='Signed XML security/QR guardrails passed.' if ok else f'Signing guardrails failed: {signed_structure_count} XML error(s), {security_count} security error(s), {qr_count} QR error(s).',
        data=result,
    )

def _run_readiness_step(*, test_run: ZatcaPhase2TestRun, profile, document, scope: str) -> Phase2TestStep:
    readiness = evaluate_phase2_readiness(profile=profile, document=document)
    readiness_payload = readiness.as_dict()
    if scope == TEST_SCOPE_SIGNING:
        ok = readiness.profile_ready and readiness.signing_ready
        message = 'Profile and signing material are ready for local security/QR guardrails.' if ok else 'Signing guardrail prerequisites are not ready.'
    elif scope == TEST_SCOPE_SDK:
        ok = readiness.profile_ready and readiness.signing_ready and readiness.sdk_ready
        message = 'Profile, signing material, and SDK command are ready for SDK validation.' if ok else 'SDK validation prerequisites are not ready.'
    else:
        ok = readiness.ok
        message = 'Profile and selected document are ready for sandbox/simulation testing.' if ok else 'Sandbox/simulation prerequisites are not ready.'
    return Phase2TestStep(
        key='readiness',
        label='Readiness preflight',
        status='succeeded' if ok else 'failed',
        blocking=True,
        message=message,
        data=readiness_payload,
    )


def _run_sdk_step(*, document, profile, stage: str) -> Phase2TestStep:
    result = validate_document_with_sdk(
        document=document,
        profile=profile,
        stage=stage,
        use_invoice_chain=False,
    )
    ok = _sdk_ok(result)
    label = 'Unsigned SDK validation' if stage == 'unsigned' else 'Signed SDK validation'
    return Phase2TestStep(
        key=f'sdk_{stage}',
        label=label,
        status='succeeded' if ok else 'failed',
        blocking=True,
        message=f'{label} passed.' if ok else f'{label} failed.',
        data=result,
    )


def _run_unsigned_sdk_step(*, document, profile, record=None) -> Phase2TestStep:
    record = record or get_record_for_document(document)
    if getattr(record, 'invoice_profile', '') == ZatcaInvoiceProfile.SIMPLIFIED:
        return Phase2TestStep(
            key='sdk_unsigned',
            label='Unsigned SDK validation',
            status='skipped',
            blocking=False,
            message='Unsigned SDK validation is skipped for simplified documents because ZATCA requires cryptographic stamp and QR validation on signed XML.',
            data={
                'stage': 'unsigned',
                'invoice_profile': ZatcaInvoiceProfile.SIMPLIFIED,
                'signed_sdk_required': True,
            },
        )
    return _run_sdk_step(document=document, profile=profile, stage='unsigned')


def _run_compliance_step(*, document, profile, actor=None) -> Phase2TestStep:
    attempt = submit_compliance_check(profile=profile, document=document, actor=actor)
    ok = attempt.status == ZatcaSubmissionStatus.SUCCEEDED
    return Phase2TestStep(
        key='compliance_check',
        label='Sandbox/simulation compliance API check',
        status='succeeded' if ok else 'failed',
        blocking=True,
        message='Compliance API check succeeded.' if ok else (attempt.error_message or 'Compliance API check failed.'),
        data=_attempt_payload(attempt),
    )


def _run_live_sandbox_submission_step(*, document, profile, actor=None, request=None, confirm_submission: bool = False, force_resubmit: bool = False) -> Phase2TestStep:
    if profile.environment not in {ZatcaEnvironment.SANDBOX, ZatcaEnvironment.SIMULATION}:
        return Phase2TestStep(
            key='live_sandbox_submission',
            label='Live sandbox clearance/reporting submission',
            status='failed',
            blocking=True,
            message='Live sandbox submission is only allowed for sandbox or simulation profiles, not production.',
            data={'environment': profile.environment},
        )
    if profile.transport_mode != ZatcaTransportMode.LIVE:
        return Phase2TestStep(
            key='live_sandbox_submission',
            label='Live sandbox clearance/reporting submission',
            status='failed',
            blocking=True,
            message='Live sandbox submission requires transport mode live.',
            data={'transport_mode': profile.transport_mode},
        )
    if not confirm_submission:
        return Phase2TestStep(
            key='live_sandbox_submission',
            label='Live sandbox clearance/reporting submission',
            status='failed',
            blocking=True,
            message='Live sandbox submission was not sent because confirm_submission was false. This step will make the selected document immutable.',
            data={'requires_confirmation': True},
        )

    attempt = submit_phase2_document(
        document=document,
        profile=profile,
        actor=actor,
        request=request,
        force_resubmit=force_resubmit,
    )
    ok = attempt.status == ZatcaSubmissionStatus.SUCCEEDED
    return Phase2TestStep(
        key='live_sandbox_submission',
        label='Live sandbox clearance/reporting submission',
        status='succeeded' if ok else 'failed',
        blocking=True,
        message='Live sandbox submission succeeded.' if ok else (attempt.error_message or 'Live sandbox submission failed.'),
        data=_attempt_payload(attempt),
    )



def _run_transport_health_step(*, business, profile) -> Phase2TestStep:
    health = build_transport_health(business=business, profile=profile)
    ok = bool(health.get('ready'))
    return Phase2TestStep(
        key='transport_health',
        label='Clearance/reporting transport health and SLA queue',
        status='succeeded' if ok else 'failed',
        blocking=True,
        message=health.get('summary') or ('Transport health passed.' if ok else 'Transport health is blocked.'),
        data=health,
    )


def _run_final_readiness_step(*, business, profile) -> Phase2TestStep:
    readiness = build_final_compliance_readiness(business=business, profile=profile)
    ok = bool(readiness.get('ready_for_official_testing'))
    return Phase2TestStep(
        key='final_readiness',
        label='Final compliance readiness',
        status='succeeded' if ok else 'failed',
        blocking=True,
        message=readiness.get('summary') or ('Final readiness passed.' if ok else 'Final readiness is blocked.'),
        data=readiness,
    )


def run_phase2_test_suite(*, business, profile, document, scope: str = TEST_SCOPE_SDK, actor=None, request=None, confirm_submission: bool = False, force_resubmit: bool = False, metadata: dict[str, Any] | None = None) -> ZatcaPhase2TestRun:
    scope = normalize_test_scope(scope)
    if profile.business_id != business.id:
        raise ValidationError({'profile': 'Selected ZATCA profile does not belong to the current business.'})
    if profile.environment not in {ZatcaEnvironment.SANDBOX, ZatcaEnvironment.SIMULATION}:
        raise ValidationError({
            'profile': (
                'Phase 2 test suites require a sandbox or simulation profile. '
                'Production profiles are restricted to the production onboarding and cutover workflow.'
            )
        })
    if document is not None and document.business_id != business.id:
        raise ValidationError({'document': 'Selected document does not belong to the current business.'})
    if document is not None and document.document_mode == DocumentMode.ZATCA_PHASE2_PRODUCTION:
        raise ValidationError({
            'document': 'Production documents cannot be used for sandbox or simulation test suites.'
        })

    test_run = _create_run(
        business=business,
        profile=profile,
        document=document,
        scope=scope,
        actor=actor,
        metadata={
            **(metadata or {}),
            'confirm_submission': bool(confirm_submission),
            'force_resubmit': bool(force_resubmit),
        },
    )

    planned_steps = ['ubl_xml', 'readiness', 'signing_guardrails', 'sdk_unsigned', 'sdk_signed']
    if scope == TEST_SCOPE_UBL_XML:
        planned_steps = ['ubl_xml']
    if scope == TEST_SCOPE_SIGNING:
        planned_steps = ['ubl_xml', 'readiness', 'signing_guardrails']
    if scope == TEST_SCOPE_TRANSPORT:
        planned_steps = ['transport_health']
    if scope == TEST_SCOPE_FINAL:
        planned_steps = ['final_readiness']
    if scope in {TEST_SCOPE_SANDBOX, TEST_SCOPE_LIVE_SANDBOX}:
        planned_steps.append('compliance_check')
    if scope == TEST_SCOPE_LIVE_SANDBOX:
        planned_steps.append('live_sandbox_submission')
    test_run.metadata = {**dict(test_run.metadata or {}), 'planned_steps': planned_steps}
    test_run.save(update_fields=['metadata', 'updated_at'])

    for step_key in planned_steps:
        try:
            with transaction.atomic():
                test_run = ZatcaPhase2TestRun.objects.select_for_update().get(pk=test_run.pk)
                test_run.current_step = step_key
                test_run.save(update_fields=['current_step', 'updated_at'])

            if step_key == 'ubl_xml':
                step = _run_ubl_xml_step(document=document, profile=profile)
            elif step_key == 'readiness':
                step = _run_readiness_step(test_run=test_run, profile=profile, document=document, scope=scope)
            elif step_key == 'signing_guardrails':
                step = _run_signing_guardrails_step(document=document, profile=profile)
            elif step_key == 'sdk_unsigned':
                step = _run_unsigned_sdk_step(document=document, profile=profile, record=test_run.record)
            elif step_key == 'sdk_signed':
                step = _run_sdk_step(document=document, profile=profile, stage='signed')
            elif step_key == 'compliance_check':
                step = _run_compliance_step(document=document, profile=profile, actor=actor)
            elif step_key == 'live_sandbox_submission':
                step = _run_live_sandbox_submission_step(
                    document=document,
                    profile=profile,
                    actor=actor,
                    request=request,
                    confirm_submission=confirm_submission,
                    force_resubmit=force_resubmit,
                )
            elif step_key == 'transport_health':
                step = _run_transport_health_step(business=business, profile=profile)
            elif step_key == 'final_readiness':
                step = _run_final_readiness_step(business=business, profile=profile)
            else:
                step = Phase2TestStep(step_key, step_key, 'skipped', False, 'Unknown step skipped.')
        except Exception as exc:
            step = Phase2TestStep(
                key=step_key,
                label=step_key.replace('_', ' ').title(),
                status='failed',
                blocking=True,
                message=_exception_message(exc),
                data={'exception': _exception_payload(exc)},
            )

        _save_run_step(test_run, step)
        if step.blocking and step.status != 'succeeded':
            break

    return _finish_run(test_run)
