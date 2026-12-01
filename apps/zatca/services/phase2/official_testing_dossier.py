from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.documents.models import Document
from apps.zatca.models import (
    ZatcaDocumentRecord,
    ZatcaIntegrationProfile,
    ZatcaReportingJob,
    ZatcaSubmissionAttempt,
)
from apps.zatca.services.phase2.cutover import build_production_cutover_readiness
from apps.zatca.services.phase2.evidence import build_zatca_evidence_pack
from apps.zatca.services.phase2.final_readiness import build_final_compliance_readiness
from apps.zatca.services.phase2.official_testing_plan import build_official_testing_plan
from apps.zatca.services.phase2.transport_hardening import build_transport_health
from apps.zatca.services.shared.helpers import serialize_json_safe, sha256_hex


DOSSIER_README = """# ZATCA Phase 2 Rust runtime evidence dossier\n\nThis archive is an internal evidence pack for the authoritative Rust ZATCA runtime, official SDK validation, and sandbox/simulation readiness review.\n\nIt is not a ZATCA approval certificate and must not be used as a final compliance claim by itself. Final approval still depends on the official ZATCA tooling and ZATCA API results for the taxpayer profile and EGS unit.\n\nRecommended order:\n1. Review final-readiness.json and official-testing-plan.json.\n2. Resolve every blocking item.\n3. Run Rust compliance checks; Rust builds UBL and the isolated official SDK signs/validates it.\n4. Run controlled Rust clearance/reporting tests in sandbox/simulation.\n5. Review transport health and immutable evidence.\n6. Export a fresh dossier after meaningful runtime changes.\n7. Only then prepare Production CSID and production cutover approval.\n"""


@dataclass(slots=True)
class DossierFile:
    name: str
    content: bytes
    content_type: str = 'application/octet-stream'
    sha256: str = ''

    def as_dict(self) -> dict[str, Any]:
        checksum = self.sha256 or sha256_hex(self.content)
        return {
            'name': self.name,
            'content_type': self.content_type,
            'size_bytes': len(self.content),
            'sha256': checksum,
        }


@dataclass(slots=True)
class OfficialTestingDossier:
    business: Any
    profile: ZatcaIntegrationProfile
    document: Document | None = None
    files: list[DossierFile] = field(default_factory=list)
    manifest_payload: dict[str, Any] = field(default_factory=dict)

    def manifest(self) -> dict[str, Any]:
        return {
            **self.manifest_payload,
            'files': [item.as_dict() for item in self.files],
        }

    def zip_bytes(self) -> bytes:
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('README.md', DOSSIER_README)
            zf.writestr('manifest.json', json.dumps(serialize_json_safe(self.manifest()), indent=2, ensure_ascii=False))
            for file in self.files:
                zf.writestr(file.name, file.content)
        return buffer.getvalue()


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(serialize_json_safe(payload), indent=2, ensure_ascii=False).encode('utf-8')


def _safe_name(value: str | None, fallback: str = 'item') -> str:
    raw = ''.join(ch if ch.isalnum() or ch in {'-', '_', '.'} else '-' for ch in str(value or '').strip())
    return raw.strip('-')[:120] or fallback


def _add_json(files: list[DossierFile], name: str, payload: Any) -> None:
    content = _json_bytes(payload)
    files.append(DossierFile(name=name, content=content, content_type='application/json', sha256=sha256_hex(content)))


def _add_text(files: list[DossierFile], name: str, content: str, content_type: str = 'text/plain; charset=utf-8') -> None:
    if content in (None, ''):
        return
    raw = str(content).encode('utf-8')
    files.append(DossierFile(name=name, content=raw, content_type=content_type, sha256=sha256_hex(raw)))


def _document_payload(document: Document | None) -> dict[str, Any]:
    if document is None:
        return {}
    definition = getattr(document, 'definition', None)
    return {
        'id': str(document.id),
        'document_number': getattr(document, 'document_number', '') or '',
        'title': getattr(document, 'title', '') or '',
        'definition_code': getattr(definition, 'code', '') or '',
        'definition_name': getattr(definition, 'name', '') or '',
        'status': getattr(document, 'status', '') or '',
        'created_at': document.created_at.isoformat() if getattr(document, 'created_at', None) else None,
        'updated_at': document.updated_at.isoformat() if getattr(document, 'updated_at', None) else None,
    }


def _profile_payload(profile: ZatcaIntegrationProfile) -> dict[str, Any]:
    return {
        'id': str(profile.id),
        'environment': profile.environment,
        'transport_mode': profile.transport_mode,
        'onboarding_status': profile.onboarding_status,
        'phase2_enabled': profile.phase2_enabled,
        'is_active': profile.is_active,
        'solution_name': profile.solution_name,
        'device_id': profile.device_id,
        'certificate_serial_number': profile.certificate_serial_number,
        'certificate_issued_at': profile.certificate_issued_at.isoformat() if profile.certificate_issued_at else None,
        'certificate_expires_at': profile.certificate_expires_at.isoformat() if profile.certificate_expires_at else None,
        'has_csid_reference': bool(profile.csid_reference),
        'has_secret_reference': bool(profile.secret_reference),
        'has_certificate_reference': bool(profile.certificate_reference),
        'has_private_key_reference': bool(profile.private_key_reference),
        'has_production_csid_reference': bool(profile.production_csid_reference),
        'has_production_secret_reference': bool(profile.production_secret_reference),
        'has_production_certificate_reference': bool(profile.production_certificate_reference),
    }


def _latest_successful_records(*, business, limit: int = 50) -> list[ZatcaDocumentRecord]:
    records: list[ZatcaDocumentRecord] = list(
        ZatcaDocumentRecord.objects
        .select_related('document', 'integration_profile')
        .filter(business=business)
        .exclude(xml_hash='')
        .order_by('-is_immutable', '-phase2_synced_at', '-updated_at', '-created_at')[:limit]
    )
    return records


def _attempts_payload(*, business, profile: ZatcaIntegrationProfile | None = None, limit: int = 50) -> list[dict[str, Any]]:
    queryset = (
        ZatcaSubmissionAttempt.objects
        .select_related('record', 'record__document', 'record__integration_profile')
        .filter(business=business)
        .order_by('-completed_at', '-submitted_at', '-created_at')
    )
    if profile is not None:
        queryset = queryset.filter(record__integration_profile=profile)
    payload: list[dict[str, Any]] = []
    for attempt in queryset[:limit]:
        record = getattr(attempt, 'record', None)
        document = getattr(record, 'document', None) if record else None
        payload.append({
            'id': str(attempt.id),
            'record_id': str(attempt.record_id or ''),
            'document_id': str(getattr(document, 'id', '') or ''),
            'document_number': getattr(document, 'document_number', '') or '',
            'action': attempt.action,
            'transport_executor': attempt.transport_executor,
            'status': attempt.status,
            'http_status_code': attempt.http_status_code,
            'remote_status': attempt.remote_status,
            'remote_error_code': attempt.remote_error_code,
            'remote_severity': attempt.remote_severity,
            'remote_message': attempt.remote_message,
            'external_reference': attempt.external_reference,
            'is_retryable': attempt.is_retryable,
            'retry_count': attempt.retry_count,
            'next_retry_at': attempt.next_retry_at.isoformat() if attempt.next_retry_at else None,
            'request_hash': attempt.request_hash,
            'response_hash': attempt.response_hash,
            'submitted_at': attempt.submitted_at.isoformat() if attempt.submitted_at else None,
            'completed_at': attempt.completed_at.isoformat() if attempt.completed_at else None,
            'error_message': attempt.error_message,
        })
    return payload


def _reporting_jobs_payload(*, business, profile: ZatcaIntegrationProfile | None = None, limit: int = 50) -> list[dict[str, Any]]:
    queryset = (
        ZatcaReportingJob.objects
        .select_related('record', 'record__document', 'record__integration_profile', 'last_attempt')
        .filter(business=business)
        .order_by('first_due_at', '-created_at')
    )
    if profile is not None:
        queryset = queryset.filter(record__integration_profile=profile)
    payload: list[dict[str, Any]] = []
    for job in queryset[:limit]:
        record = getattr(job, 'record', None)
        document = getattr(record, 'document', None) if record else None
        payload.append({
            'id': str(job.id),
            'record_id': str(job.record_id or ''),
            'document_id': str(getattr(document, 'id', '') or ''),
            'document_number': getattr(document, 'document_number', '') or '',
            'status': job.status,
            'first_due_at': job.first_due_at.isoformat() if job.first_due_at else None,
            'next_attempt_at': job.next_attempt_at.isoformat() if job.next_attempt_at else None,
            'attempt_count': job.attempt_count,
            'last_attempt_id': str(job.last_attempt_id or ''),
            'last_error': job.last_error,
            'is_overdue': job.is_overdue,
            'metadata': job.metadata,
        })
    return payload


def _coverage_records_from_final_readiness(final_readiness: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for item in final_readiness.get('scenario_coverage') or []:
        record_id = str(item.get('record_id') or '').strip()
        if record_id and record_id not in ids:
            ids.append(record_id)
    return ids


def build_official_testing_dossier(*, business, profile: ZatcaIntegrationProfile | None = None, document: Document | None = None) -> OfficialTestingDossier:
    if business is None:
        raise ValidationError({'business': 'Business is required.'})
    if profile is None:
        profile = business.zatca_integration_profiles.filter(is_active=True).order_by('-updated_at', '-created_at').first()
    if profile is None:
        raise ValidationError({'profile': 'A ZATCA integration profile is required to build the official testing dossier.'})
    if profile.business_id != business.id:
        raise ValidationError({'profile': 'ZATCA profile does not belong to the selected business.'})
    if document is not None and getattr(document, 'business_id', None) != business.id:
        raise ValidationError({'document': 'Document does not belong to the selected business.'})

    generated_at = timezone.now()
    files: list[DossierFile] = []

    final_readiness = build_final_compliance_readiness(business=business, profile=profile)
    official_plan = build_official_testing_plan(business=business, profile=profile, document=document)
    transport_health = build_transport_health(business=business, profile=profile)
    production_cutover = build_production_cutover_readiness(business=business, profile=profile)
    attempts = _attempts_payload(business=business, profile=profile)
    reporting_jobs = _reporting_jobs_payload(business=business, profile=profile)

    _add_json(files, 'readiness/final-readiness.json', final_readiness)
    _add_json(files, 'readiness/official-testing-plan.json', official_plan)
    _add_json(files, 'readiness/transport-health.json', transport_health)
    _add_json(files, 'readiness/production-cutover.json', production_cutover)
    _add_json(files, 'transport/submission-attempts.json', attempts)
    _add_json(files, 'transport/reporting-jobs.json', reporting_jobs)
    _add_json(files, 'scenario-coverage/scenarios.json', final_readiness.get('scenario_coverage') or [])
    _add_text(files, 'testing/commands.txt', '\n'.join(official_plan.get('commands') or []))

    record_ids = _coverage_records_from_final_readiness(final_readiness)
    # Include recent immutable/XML records even if scenario coverage has no explicit ID yet.
    for record in _latest_successful_records(business=business, limit=20):
        record_id = str(record.id)
        if record_id not in record_ids:
            record_ids.append(record_id)

    included_records: list[dict[str, Any]] = []
    if record_ids:
        records = (
            ZatcaDocumentRecord.objects
            .select_related('document', 'integration_profile')
            .filter(business=business, id__in=record_ids)
        )
        record_map = {str(record.id): record for record in records}
        for record_id in record_ids:
            record = record_map.get(record_id)
            if record is None:
                continue
            document_number = _safe_name(getattr(getattr(record, 'document', None), 'document_number', ''), str(record.id))
            record_dir = f'evidence-records/{document_number}-{str(record.id)[:8]}'
            pack = build_zatca_evidence_pack(record)
            _add_json(files, f'{record_dir}/manifest.json', pack.manifest())
            for evidence_file in pack.files:
                # Flatten the single-record evidence pack into this business-level dossier.
                name = evidence_file.name.split('/', 1)[-1] if '/' in evidence_file.name else evidence_file.name
                files.append(DossierFile(
                    name=f'{record_dir}/{name}',
                    content=evidence_file.content,
                    content_type=evidence_file.content_type,
                    sha256=evidence_file.sha256 or sha256_hex(evidence_file.content),
                ))
            included_records.append({
                'record_id': str(record.id),
                'document_id': str(record.document_id),
                'document_number': getattr(getattr(record, 'document', None), 'document_number', '') or '',
                'invoice_kind': record.invoice_kind,
                'invoice_profile': record.invoice_profile,
                'compliance_status': record.compliance_status,
                'sdk_validation_status': record.sdk_validation_status,
                'is_immutable': record.is_immutable,
                'xml_hash': record.xml_hash,
                'official_xml_hash': record.official_xml_hash,
                'invoice_counter_value': record.invoice_counter_value,
                'previous_invoice_hash': record.previous_invoice_hash,
                'last_submission_reference': record.last_submission_reference,
            })

    _add_json(files, 'evidence-records/index.json', included_records)

    blocking_failures = int(final_readiness.get('blocking_failures') or 0)
    manifest_payload = {
        'generated_at': generated_at.isoformat(),
        'dossier_version': '2026-08-rust-authoritative-v1',
        'business': {
            'id': str(business.id),
            'name': getattr(business, 'name', '') or getattr(business, 'legal_name', '') or '',
            'vat_number': getattr(business, 'vat_number', '') or '',
            'commercial_registration_number': getattr(business, 'commercial_registration_number', '') or '',
        },
        'profile': _profile_payload(profile),
        'selected_document': _document_payload(document),
        'status': final_readiness.get('status') or 'unknown',
        'summary': final_readiness.get('summary') or '',
        'ready_for_official_testing': bool(final_readiness.get('ready_for_official_testing')),
        'production_submission_allowed': bool(final_readiness.get('production_submission_allowed')),
        'blocking_failures': blocking_failures,
        'official_testing_plan_status': official_plan.get('status'),
        'next_action': official_plan.get('next_action') or {},
        'evidence_record_count': len(included_records),
        'rust_attempt_count': sum(1 for item in attempts if item.get('transport_executor') == 'rust'),
        'submission_attempt_count': len(attempts),
        'reporting_job_count': len(reporting_jobs),
        'archive_rules': {
            'purpose': 'internal Rust ZATCA runtime readiness review and evidence archive',
            'not_a_compliance_certificate': True,
            'requires_official_sdk_and_zatca_sandbox_results': True,
            'production_cutover_is_separate': True,
        },
    }
    return OfficialTestingDossier(
        business=business,
        profile=profile,
        document=document,
        files=files,
        manifest_payload=manifest_payload,
    )


def build_official_testing_dossier_manifest(*, business, profile: ZatcaIntegrationProfile | None = None, document: Document | None = None) -> dict[str, Any]:
    return build_official_testing_dossier(business=business, profile=profile, document=document).manifest()


def official_testing_dossier_filename(*, business, profile: ZatcaIntegrationProfile) -> str:
    business_name = _safe_name(getattr(business, 'name', '') or getattr(business, 'legal_name', ''), str(business.id))
    env = _safe_name(getattr(profile, 'environment', ''), 'profile')
    device = _safe_name(getattr(profile, 'device_id', ''), str(profile.id)[:8])
    stamp = timezone.now().strftime('%Y%m%d%H%M%S')
    return f'zatca-phase2-official-testing-dossier-{business_name}-{env}-{device}-{stamp}.zip'
