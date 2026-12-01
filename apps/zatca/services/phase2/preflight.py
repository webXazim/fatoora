from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

from apps.documents.enums import DocumentMode
from apps.zatca.enums import ZatcaEnvironment, ZatcaInvoiceProfile, ZatcaOnboardingStatus, ZatcaTransportMode
from apps.zatca.enums import ZatcaComplianceStatus
from apps.zatca.services.phase2.config import (
    get_environment_base_url,
    get_phase2_runtime_config,
    is_live_transport_allowed,
    is_phase2_enabled,
    is_sdk_validation_required,
)
from apps.zatca.services.phase2.credentials import build_profile_credential_isolation_issues
from apps.zatca.services.phase2.credential_lifecycle import evaluate_credential_lifecycle
from apps.zatca.services.phase2.rust_evidence import rust_compliance_sdk_evidence
from apps.zatca.services.shared.classifier import classify_document_for_zatca
from rest_framework.exceptions import ValidationError

from apps.zatca.selectors import get_record_for_document
from apps.zatca.services.phase2.document_boundary import document_mode_for_profile, document_mode_label
from apps.zatca.services.phase2.snapshot import get_zatca_snapshot


@dataclass(slots=True)
class PreflightIssue:
    code: str
    level: str
    message: str


@dataclass(slots=True)
class Phase2ReadinessReport:
    ok: bool
    sandbox_ready: bool
    profile_ready: bool
    signing_ready: bool
    transport_ready: bool
    sdk_ready: bool
    submission_mode: str | None = None
    checks: list[PreflightIssue] = field(default_factory=list)

    def as_dict(self) -> dict:
        checks = [
            {'code': item.code, 'level': item.level, 'message': item.message}
            for item in self.checks
        ]
        errors = [item['message'] for item in checks if item['level'] == 'error']
        warnings = [item['message'] for item in checks if item['level'] == 'warning']
        infos = [item['message'] for item in checks if item['level'] == 'info']
        status = 'ready' if self.ok else ('warning' if warnings and not errors else 'blocked')
        return {
            'ok': self.ok,
            'is_ready': self.ok,
            'status': status,
            'sandbox_ready': self.sandbox_ready,
            'profile_ready': self.profile_ready,
            'signing_ready': self.signing_ready,
            'transport_ready': self.transport_ready,
            'sdk_ready': self.sdk_ready,
            'checks': checks,
            'errors': errors,
            'warnings': warnings,
            'info': infos,
            'submission_mode': self.submission_mode,
        }


def _issue(items: list[PreflightIssue], code: str, level: str, message: str):
    items.append(PreflightIssue(code=code, level=level, message=message))


def evaluate_phase2_readiness(*, profile=None, document=None) -> Phase2ReadinessReport:
    checks: list[PreflightIssue] = []
    submission_mode = None
    runtime_config = get_phase2_runtime_config()

    if not is_phase2_enabled():
        _issue(checks, 'phase2_disabled', 'error', 'Phase 2 is disabled in the active Django admin runtime control.')
    else:
        _issue(checks, 'phase2_runtime', 'info', f"Phase 2 runtime is {runtime_config.runtime_mode} from {runtime_config.source}.")

    if profile is None:
        _issue(checks, 'missing_profile', 'error', 'No active ZATCA integration profile is configured for this business.')
        return Phase2ReadinessReport(
            ok=False,
            sandbox_ready=False,
            profile_ready=False,
            signing_ready=False,
            transport_ready=False,
            sdk_ready=not is_sdk_validation_required(),
            checks=checks,
        )

    if profile.onboarding_status != ZatcaOnboardingStatus.ENABLED:
        _issue(checks, 'onboarding_not_enabled', 'error', 'Integration profile onboarding status is not enabled.')

    if not profile.phase2_enabled:
        _issue(checks, 'profile_phase2_disabled', 'error', 'Integration profile has phase2_enabled set to false.')

    if profile.transport_mode == ZatcaTransportMode.DISABLED:
        _issue(checks, 'transport_disabled', 'error', 'Transport mode is disabled.')

    if profile.environment == ZatcaEnvironment.SANDBOX and profile.transport_mode != ZatcaTransportMode.LIVE:
        _issue(checks, 'sandbox_not_live', 'warning', 'Sandbox API testing requires LIVE transport mode for this profile.')

    base_url = get_environment_base_url(profile.environment)
    if not base_url:
        _issue(checks, 'missing_base_url', 'error', f'No base URL configured for environment {profile.environment}.')

    if (
        profile.environment == ZatcaEnvironment.PRODUCTION
        and profile.transport_mode == ZatcaTransportMode.LIVE
        and not runtime_config.is_production
    ):
        _issue(checks, 'production_runtime_blocked', 'error', 'Production live profile is blocked while the active Phase 2 runtime is not production.')

    if (
        profile.environment == ZatcaEnvironment.PRODUCTION
        and profile.transport_mode == ZatcaTransportMode.LIVE
        and not is_live_transport_allowed()
    ):
        _issue(checks, 'live_transport_blocked', 'error', 'Production live transport is disabled by the active Django admin runtime control.')

    metadata = dict(getattr(profile, 'metadata', None) or {})
    simulated_refs = any(
        'simulated' in str(getattr(profile, field_name, '') or '').lower()
        for field_name in ('csid_reference', 'secret_reference', 'certificate_reference', 'private_key_reference', 'csr_reference')
    )
    if (
        runtime_config.is_production
        and profile.environment == ZatcaEnvironment.PRODUCTION
        and profile.transport_mode == ZatcaTransportMode.LIVE
        and (metadata.get('simulated_only') is True or metadata.get('onboarding_mode') == 'simulated' or simulated_refs)
    ):
        _issue(checks, 'production_simulated_credentials', 'error', 'Production live profile cannot use simulated onboarding credentials.')

    for issue in build_profile_credential_isolation_issues(profile):
        _issue(checks, f"credential_isolation_{issue.get('kind')}", 'error', issue.get('message') or 'Credential lane isolation failed.')

    required_refs = (
        'csid_reference', 'secret_reference', 'certificate_reference', 'private_key_reference',
    )
    for field_name in required_refs:
        value = str(getattr(profile, field_name, '') or '').strip()
        if not value:
            _issue(checks, f'missing_{field_name}', 'error', f'Missing {field_name} on the integration profile.')
        elif not value.startswith('local:'):
            _issue(checks, f'non_local_{field_name}', 'error', f'{field_name} must be an encrypted Rust-owned local: reference.')
        else:
            _issue(checks, f'rust_owned_{field_name}', 'info', f'{field_name} is stored as an opaque Rust-owned local reference.')

    production_live = (
        runtime_config.is_production
        and profile.environment == ZatcaEnvironment.PRODUCTION
        and profile.transport_mode == ZatcaTransportMode.LIVE
    )
    if production_live:
        if rust_compliance_sdk_evidence(business=profile.business, profile=profile) is None:
            _issue(checks, 'missing_successful_compliance_check', 'error', 'Run successful Rust compliance checks before Production CSID/live submission.')
        for field_name in ('production_csid_reference', 'production_secret_reference'):
            value = str(getattr(profile, field_name, '') or '').strip()
            if not value:
                _issue(checks, f'missing_{field_name}', 'error', f'Missing {field_name}; request Production CSID after compliance checks.')
            elif not value.startswith('local:'):
                _issue(checks, f'non_local_{field_name}', 'error', f'{field_name} must be an encrypted Rust-owned local: reference.')
            else:
                _issue(checks, f'rust_owned_{field_name}', 'info', f'{field_name} is stored as an opaque Rust-owned local reference.')

    password_reference = str(getattr(profile, 'private_key_password_reference', '') or '').strip()
    if password_reference and not password_reference.startswith('local:'):
        _issue(checks, 'non_local_private_key_password_reference', 'error', 'private_key_password_reference must use a Rust-owned local: reference.')

    # Django intentionally never opens certificate/private-key bytes. The Rust
    # orchestrator/SDK verifies actual signing material. Control-plane readiness
    # uses durable references plus Rust-populated certificate lifecycle metadata.
    if not str(getattr(profile, 'certificate_reference', '') or '').strip():
        _issue(checks, 'missing_certificate', 'error', 'Certificate reference is missing.')
    if not str(getattr(profile, 'private_key_reference', '') or '').strip():
        _issue(checks, 'missing_private_key', 'error', 'Private-key reference is missing.')

    now = timezone.now()
    expires_at = getattr(profile, 'certificate_expires_at', None)
    if expires_at:
        if expires_at <= now:
            _issue(checks, 'certificate_expired', 'error', 'Stored certificate lifecycle metadata indicates the certificate is expired.')
        elif expires_at <= now + timedelta(days=30):
            _issue(checks, 'certificate_expiring_soon', 'warning', 'Stored certificate lifecycle metadata indicates expiry within 30 days.')
    else:
        _issue(checks, 'certificate_expiry_metadata_missing', 'warning', 'Certificate expiry metadata is not stored; rely on Rust SDK/readiness checks before production cutover.')

    credential_lifecycle = evaluate_credential_lifecycle(profile)
    if credential_lifecycle.revocation_required:
        _issue(checks, 'csid_revocation_required', 'error', credential_lifecycle.message)
    elif credential_lifecycle.renewal_required:
        level = 'error' if production_live else 'warning'
        _issue(checks, f'csid_{credential_lifecycle.status}', level, credential_lifecycle.message)
    else:
        _issue(checks, 'csid_lifecycle_valid', 'info', credential_lifecycle.message)

    if is_sdk_validation_required():
        _issue(checks, 'rust_sdk_validation', 'info', 'Official SDK validation is enforced by the isolated Rust ZATCA runtime.')

    if document is not None:
        definition_code = str(getattr(getattr(document, 'definition', None), 'code', '') or '').strip()
        supported_codes = ('vat_invoice', 'credit_note', 'debit_note')
        expected_document_mode = document_mode_for_profile(profile)
        current_document_mode = str(getattr(document, 'document_mode', DocumentMode.GENERAL) or DocumentMode.GENERAL).strip()
        if current_document_mode == DocumentMode.GENERAL:
            _issue(checks, 'document_mode_general', 'error', 'General documents cannot enter ZATCA Phase 2 submission directly. Create a controlled ZATCA Phase 2 copy first.')
        elif current_document_mode != expected_document_mode:
            _issue(checks, 'document_mode_environment_mismatch', 'error', f'Document mode is {document_mode_label(current_document_mode)} but selected profile requires {document_mode_label(expected_document_mode)}.')
        else:
            _issue(checks, 'document_mode_isolated', 'info', f'Document is isolated as {document_mode_label(current_document_mode)}.')
        classification = classify_document_for_zatca(document)
        if classification.invoice_profile == ZatcaInvoiceProfile.SIMPLIFIED:
            submission_mode = 'reporting'
        elif classification.invoice_profile == ZatcaInvoiceProfile.STANDARD:
            submission_mode = 'clearance'
        if definition_code not in supported_codes:
            _issue(checks, 'document_not_supported', 'error', f"Document code '{definition_code}' is not supported for ZATCA Phase 2 submission.")
        if not getattr(document, 'document_number', None):
            _issue(checks, 'missing_document_number', 'error', 'Document does not have a document_number yet.')
        if current_document_mode != DocumentMode.GENERAL:
            snapshot = get_zatca_snapshot(document)
            if snapshot is None:
                _issue(checks, 'missing_frozen_snapshot', 'error', 'ZATCA Phase 2 document is missing its frozen business-content snapshot. Create a new controlled ZATCA copy before validation/submission.')
            else:
                if snapshot.document_mode != current_document_mode:
                    _issue(checks, 'snapshot_document_mode_mismatch', 'error', 'Frozen snapshot document mode does not match the selected ZATCA document.')
                if snapshot.environment != getattr(profile, 'environment', None):
                    _issue(checks, 'snapshot_environment_mismatch', 'error', 'Frozen snapshot environment does not match the selected integration profile.')
                if not snapshot.frozen_canonical_payload:
                    _issue(checks, 'snapshot_payload_missing', 'error', 'Frozen snapshot is missing its canonical payload.')
                else:
                    _issue(checks, 'frozen_snapshot_ready', 'info', f'Frozen ZATCA snapshot is locked at {snapshot.frozen_document_number or document.document_number}.')
        record = get_record_for_document(document)
        if record is None:
            _issue(checks, 'missing_phase1_record', 'warning', 'No ZATCA record exists for this document yet. The first Phase 2 submission will prepare the required tax data first.')
        else:
            ready_statuses = {
                ZatcaComplianceStatus.PHASE1_READY,
                ZatcaComplianceStatus.PHASE2_PENDING,
                ZatcaComplianceStatus.PHASE2_SUBMITTED,
                ZatcaComplianceStatus.PHASE2_ACCEPTED,
            }
            if str(getattr(record, 'compliance_status', '') or '') not in ready_statuses:
                _issue(checks, 'phase_record_not_ready', 'error', f"Document ZATCA status is '{record.compliance_status}', not one of phase1_ready, phase2_pending, phase2_submitted, or phase2_accepted.")
            if not getattr(record, 'qr_code_base64', None):
                _issue(checks, 'missing_qr_code', 'warning', 'The existing ZATCA record does not contain a QR payload yet.')
            if getattr(record, 'compliance_status', '') in {ZatcaComplianceStatus.PHASE2_SUBMITTED, ZatcaComplianceStatus.PHASE2_ACCEPTED, ZatcaComplianceStatus.PHASE2_REJECTED}:
                if not getattr(record, 'is_immutable', False):
                    _issue(checks, 'record_not_immutable', 'error', 'Submitted ZATCA records must be immutable.')
                if not getattr(record, 'submitted_xml_artifact_path', ''):
                    _issue(checks, 'missing_submitted_xml_artifact', 'error', 'Submitted ZATCA record is missing immutable submitted XML artifact path.')
            if classification.invoice_profile == ZatcaInvoiceProfile.STANDARD and record.compliance_status == ZatcaComplianceStatus.PHASE2_ACCEPTED:
                if not getattr(record, 'cleared_xml_artifact_path', '') and profile.transport_mode == ZatcaTransportMode.LIVE:
                    _issue(checks, 'missing_cleared_xml_archive', 'error', 'Accepted standard tax invoice must archive the cleared XML returned by ZATCA.')
            if classification.invoice_profile == ZatcaInvoiceProfile.SIMPLIFIED:
                job = getattr(record, 'reporting_job', None)
                if job is None and record.compliance_status in {ZatcaComplianceStatus.PHASE2_SUBMITTED, ZatcaComplianceStatus.PHASE2_FAILED, ZatcaComplianceStatus.PHASE2_REJECTED}:
                    _issue(checks, 'missing_reporting_job', 'error', 'Simplified invoice reporting requires a durable reporting job/outbox record.')
                elif job is not None and getattr(job, 'is_overdue', False):
                    _issue(checks, 'reporting_sla_overdue', 'error', 'Simplified invoice reporting job is past the 24-hour reporting SLA.')

    try:
        sequence = getattr(profile, 'egs_sequence', None)
    except Exception:
        sequence = None
    if sequence is None:
        _issue(checks, 'missing_egs_sequence', 'info', 'No EGS sequence exists yet. It will be created on the first Phase 2 submission.')
    else:
        _issue(checks, 'egs_sequence_ready', 'info', f'EGS sequence is ready at ICV {sequence.latest_invoice_counter_value}.')

    has_errors = any(item.level == 'error' for item in checks)
    sandbox_ready = not has_errors and profile.environment == ZatcaEnvironment.SANDBOX and profile.transport_mode == ZatcaTransportMode.LIVE
    if sandbox_ready:
        _issue(checks, 'test_submission_ready', 'info', 'Profile and document appear ready for a real sandbox Phase 2 test submission.')

    return Phase2ReadinessReport(
        ok=not has_errors,
        sandbox_ready=sandbox_ready,
        profile_ready=all(item.code not in {'missing_profile', 'onboarding_not_enabled', 'profile_phase2_disabled'} for item in checks if item.level == 'error'),
        signing_ready=all(item.code not in {'missing_certificate', 'missing_private_key', 'certificate_expired', 'non_local_certificate_reference', 'non_local_private_key_reference'} for item in checks if item.level == 'error'),
        transport_ready=all(item.code not in {'transport_disabled', 'missing_base_url', 'live_transport_blocked'} for item in checks if item.level == 'error'),
        sdk_ready=all(item.code != 'missing_sdk_command' for item in checks if item.level == 'error'),
        submission_mode=submission_mode,
        checks=checks,
    )
