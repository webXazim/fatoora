from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apps.documents.models import Document
from apps.zatca.enums import ZatcaSubmissionAction
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile
from apps.zatca.services.phase2.data_dictionary import PHASE2_SCENARIOS
from apps.zatca.services.phase2.final_readiness import build_final_compliance_readiness
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.rust_evidence import (
    attempt_payload,
    latest_rust_attempt,
    rust_compliance_sdk_evidence,
)
from apps.zatca.services.shared.helpers import serialize_json_safe


PHASE2_DEFINITION_CODES = {'vat_invoice', 'credit_note', 'debit_note'}


@dataclass(slots=True)
class OfficialTestingPhase:
    key: str
    label: str
    status: str
    blocking: bool
    message: str
    command: str = ''
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in {'ready', 'passed', 'covered', 'optional', 'done'} or (self.status == 'warning' and not self.blocking)

    def as_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'label': self.label,
            'status': self.status,
            'blocking': self.blocking,
            'message': self.message,
            'command': self.command,
            'data': serialize_json_safe(self.data),
        }


def _profile_payload(profile: ZatcaIntegrationProfile | None) -> dict[str, Any]:
    if profile is None:
        return {}
    return {
        'id': str(profile.id),
        'environment': profile.environment,
        'transport_mode': profile.transport_mode,
        'onboarding_status': profile.onboarding_status,
        'phase2_enabled': profile.phase2_enabled,
        'is_active': profile.is_active,
        'device_id': profile.device_id,
        'solution_name': profile.solution_name,
    }


def _document_payload(document: Document | None) -> dict[str, Any]:
    if document is None:
        return {}
    definition = getattr(document, 'definition', None)
    return {
        'id': str(document.id),
        'document_number': document.document_number,
        'title': document.title,
        'definition_code': getattr(definition, 'code', ''),
        'status': document.status,
        'updated_at': document.updated_at.isoformat() if getattr(document, 'updated_at', None) else None,
    }


def _latest_phase2_document(*, business) -> Document | None:
    return (
        Document.objects.select_related('definition')
        .filter(business=business, definition__code__in=PHASE2_DEFINITION_CODES)
        .order_by('-updated_at', '-created_at')
        .first()
    )


def _pick_record_for_scenario(*, business, invoice_kind: str, invoice_profile: str) -> ZatcaDocumentRecord | None:
    return (
        ZatcaDocumentRecord.objects.select_related('document', 'document__definition')
        .filter(business=business, invoice_kind=invoice_kind, invoice_profile=invoice_profile)
        .exclude(xml_hash='')
        .order_by('-phase2_synced_at', '-updated_at', '-created_at')
        .first()
    )


def _scenario_coverage(*, business) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for scenario in PHASE2_SCENARIOS:
        record = _pick_record_for_scenario(
            business=business,
            invoice_kind=scenario.invoice_kind,
            invoice_profile=scenario.invoice_profile,
        )
        document = getattr(record, 'document', None) if record else None
        items.append({
            **scenario.as_dict(),
            'covered': record is not None,
            'record_id': str(record.id) if record else '',
            'document': _document_payload(document),
            'compliance_status': record.compliance_status if record else '',
            'sdk_validation_status': record.sdk_validation_status if record else '',
            'phase2_synced_at': record.phase2_synced_at.isoformat() if record and record.phase2_synced_at else None,
        })
    return items


def _first_covered_document_id(coverage: list[dict[str, Any]]) -> str:
    for item in coverage:
        document = item.get('document') or {}
        document_id = str(document.get('id') or '').strip()
        if item.get('covered') and document_id:
            return document_id
    return ''


def _dossier_command(*, business_id, profile_id: str, document_id: str = '') -> str:
    bits = ['python manage.py export_zatca_official_testing_dossier', f'--business-id {business_id}']
    if profile_id:
        bits.append(f'--profile-id {profile_id}')
    if document_id:
        bits.append(f'--document-id {document_id}')
    bits.append('--output-dir ./zatca_dossiers')
    return ' '.join(bits)


def build_official_testing_plan(*, business, profile: ZatcaIntegrationProfile | None = None, document: Document | None = None) -> dict[str, Any]:
    """Build the Rust-authoritative ZATCA readiness plan.

    Django only summarizes stored configuration and Rust-generated evidence here.
    It does not build XML, sign invoices, invoke the SDK, or submit anything.
    """
    if profile is None:
        profile = business.zatca_integration_profiles.filter(is_active=True).order_by('-updated_at', '-created_at').first()
    if document is None:
        document = _latest_phase2_document(business=business)

    profile_id = str(profile.id) if profile else ''
    coverage = _scenario_coverage(business=business)
    selected_document_id = str(document.id) if document else _first_covered_document_id(coverage)
    readiness = evaluate_phase2_readiness(profile=profile, document=document) if profile else None
    readiness_payload = readiness.as_dict() if readiness else {'is_ready': False, 'errors': ['No active ZATCA integration profile exists.'], 'warnings': []}
    final_readiness = build_final_compliance_readiness(business=business, profile=profile) if profile else {}

    rust_compliance = rust_compliance_sdk_evidence(business=business, profile=profile) if profile else None
    latest_clearance = latest_rust_attempt(business=business, profile=profile, action=ZatcaSubmissionAction.CLEARANCE, succeeded_only=True) if profile else None
    latest_reporting = latest_rust_attempt(business=business, profile=profile, action=ZatcaSubmissionAction.REPORTING, succeeded_only=True) if profile else None

    profile_ready = bool(profile and readiness and readiness.profile_ready)
    signing_ready = bool(profile and readiness and readiness.signing_ready)
    document_ready = bool(document or selected_document_id)
    setup_ok = profile_ready and signing_ready and document_ready

    phases: list[OfficialTestingPhase] = []
    missing: list[str] = []
    if not profile_ready:
        missing.append('active/onboarded integration profile')
    if not signing_ready:
        missing.append('CSID/certificate/private-key references')
    if not document_ready:
        missing.append('at least one Phase 2 VAT invoice, credit note, or debit note')
    phases.append(OfficialTestingPhase(
        key='setup_preflight',
        label='Rust runtime setup preflight',
        status='ready' if setup_ok else 'blocked',
        blocking=True,
        message='Profile, credentials, and a Phase 2 document are ready for the Rust ZATCA runtime.' if setup_ok else f"Missing: {', '.join(missing)}.",
        data={'readiness': readiness_payload, 'selected_document': _document_payload(document)},
    ))

    missing_required = [item for item in coverage if item.get('required_for_testing') and not item.get('covered')]
    phases.append(OfficialTestingPhase(
        key='scenario_coverage',
        label='Invoice/note scenario coverage',
        status='covered' if not missing_required else 'warning',
        blocking=False,
        message='All required scenarios have Rust-generated evidence.' if not missing_required else f'{len(missing_required)} required scenario(s) still need Rust-generated evidence.',
        data={'missing': missing_required, 'coverage': coverage},
    ))

    compliance_ok = rust_compliance is not None
    phases.append(OfficialTestingPhase(
        key='rust_compliance_check',
        label='Rust UBL + official SDK + compliance check',
        status='passed' if compliance_ok else ('ready' if setup_ok else 'blocked'),
        blocking=True,
        message='Rust compliance execution and official SDK validation have succeeded.' if compliance_ok else ('Run the compliance check from the ZATCA setup page.' if setup_ok else 'Compliance execution is blocked by setup preflight.'),
        data={'latest_attempt': attempt_payload(rust_compliance)},
    ))

    transport_ok = latest_clearance is not None and latest_reporting is not None
    phases.append(OfficialTestingPhase(
        key='rust_transport_evidence',
        label='Rust clearance/reporting evidence',
        status='passed' if transport_ok else ('ready' if compliance_ok else 'blocked'),
        blocking=True,
        message='Successful Rust clearance and reporting evidence exists.' if transport_ok else ('Run controlled standard clearance and simplified reporting tests.' if compliance_ok else 'Transport evidence is blocked until the Rust compliance check passes.'),
        data={'latest_clearance': attempt_payload(latest_clearance), 'latest_reporting': attempt_payload(latest_reporting)},
    ))

    final_ok = bool(final_readiness.get('ready_for_official_testing'))
    phases.append(OfficialTestingPhase(
        key='final_readiness',
        label='Final Rust runtime readiness',
        status='passed' if final_ok else ('ready' if transport_ok else 'blocked'),
        blocking=True,
        message='Final Rust runtime readiness is passing.' if final_ok else ('Refresh final readiness and resolve any remaining scenario/evidence blockers.' if transport_ok else 'Final readiness is blocked until Rust compliance and transport evidence pass.'),
        data={'final_readiness': final_readiness},
    ))

    phases.append(OfficialTestingPhase(
        key='official_testing_dossier',
        label='Export Rust evidence dossier',
        status='ready' if final_ok else 'blocked',
        blocking=False,
        message='Export a fresh internal evidence dossier after final readiness passes.' if final_ok else 'Evidence export remains available for diagnosis while readiness is incomplete.',
        command=_dossier_command(business_id=business.id, profile_id=profile_id, document_id=selected_document_id),
        data={'contains': ['final_readiness', 'rust_submission_attempts', 'transport_health', 'evidence_records']},
    ))

    blocking = [phase for phase in phases if phase.blocking and not phase.ok]
    next_phase = blocking[0] if blocking else None
    ready_for_official_testing = not blocking
    return {
        'status': 'ready_for_official_testing' if ready_for_official_testing else ('ready_to_start' if setup_ok else 'blocked'),
        'ready_for_official_testing': ready_for_official_testing,
        'summary': 'All Rust ZATCA runtime launch gates are complete.' if ready_for_official_testing else (next_phase.message if next_phase else 'Review warnings before continuing.'),
        'business_id': str(business.id),
        'profile': _profile_payload(profile),
        'selected_document': _document_payload(document),
        'recommended_document_id': selected_document_id,
        'phases': [phase.as_dict() for phase in phases],
        'scenario_coverage': coverage,
        'latest_rust_attempts': {
            'compliance_check': attempt_payload(rust_compliance),
            'clearance': attempt_payload(latest_clearance),
            'reporting': attempt_payload(latest_reporting),
        },
        'commands': [phase.command for phase in phases if phase.command],
        'next_action': next_phase.as_dict() if next_phase else {},
    }
