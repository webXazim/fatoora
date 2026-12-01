from __future__ import annotations

import base64

from django.utils import timezone

from apps.documents.enums import DocumentStatus
from rest_framework.exceptions import ValidationError

from apps.zatca.enums import ZatcaComplianceStatus, ZatcaEnvironment, ZatcaInvoiceProfile, ZatcaPhaseLevel
from apps.zatca.services.phase1.orchestration import ensure_phase1_record
from apps.zatca.services.phase2.document_boundary import validate_document_profile_boundary
from apps.zatca.services.phase2.chain import (
    abort_invoice_chain_reservation,
    finalize_invoice_chain,
    reserve_invoice_chain,
)
from apps.zatca.services.phase2.clearance import submit_for_clearance
from apps.zatca.services.phase2.compliance import validate_phase2_payload
from apps.zatca.services.phase2.onboarding import ensure_active_phase2_profile, refresh_profile_certificate_metadata
from apps.zatca.services.phase2.reporting import submit_for_reporting
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.services.phase2.production_submit import (
    attach_pre_submit_review_to_attempt,
    require_production_pre_submit_confirmation,
)
from apps.zatca.services.phase2.qr import build_phase2_qr_base64, validate_phase2_qr_base64
from apps.zatca.services.phase2.sdk import run_sdk_validation
from apps.zatca.services.phase2.snapshot import ensure_zatca_document_snapshot
from apps.zatca.services.phase2.security import build_xml_security_metadata, validate_signed_xml_security_structure
from apps.zatca.services.phase2.storage import persist_xml_artifact
from apps.zatca.services.phase2.xml_builder import build_phase2_xml, replace_qr_document_reference
from apps.zatca.services.phase2.xml_standard import validate_zatca_xml_structure
from apps.zatca.services.shared.audit import log_zatca_event
from apps.zatca.services.shared.helpers import serialize_json_safe
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


def _set_phase2_failure(record, *, message: str, validation_errors=None, update_fields_extra=None) -> None:
    record.phase_level = ZatcaPhaseLevel.PHASE2
    record.compliance_status = ZatcaComplianceStatus.PHASE2_FAILED
    record.last_compliance_message = message
    record.phase2_synced_at = timezone.now()
    if validation_errors is not None:
        record.validation_errors = serialize_json_safe(validation_errors)
    update_fields = [
        'phase_level',
        'compliance_status',
        'last_compliance_message',
        'phase2_synced_at',
        'updated_at',
    ]
    if validation_errors is not None:
        update_fields.append('validation_errors')
    if update_fields_extra:
        update_fields.extend(update_fields_extra)
    record.save(update_fields=update_fields)


def submit_phase2_document(*, document, profile=None, actor=None, request=None, force_resubmit: bool = False, production_confirmation: str = ''):
    profile = profile or ensure_active_phase2_profile(business=document.business)
    if getattr(profile, 'business_id', None) != getattr(document, 'business_id', None):
        raise ValidationError({'zatca': 'Selected ZATCA profile does not belong to this business.'})
    if force_resubmit and getattr(profile, 'environment', None) == ZatcaEnvironment.PRODUCTION:
        raise ValidationError({'zatca': 'Production ZATCA documents cannot be force-resubmitted. Create a corrected invoice or note instead.'})
    validate_document_profile_boundary(document=document, profile=profile, action_label='Phase 2 submission')
    ensure_zatca_document_snapshot(document=document, profile=profile, actor=actor)

    record = ensure_phase1_record(document=document, actor=actor, request=request, raise_on_invalid=False)
    if getattr(record, 'is_immutable', False) and not force_resubmit:
        raise ValidationError({'zatca': 'This document already has an immutable ZATCA Phase 2 record. Create a credit/debit note or a new document instead of editing/resubmitting it.'})
    if record.compliance_status != ZatcaComplianceStatus.PHASE1_READY:
        raise ValidationError({'zatca': 'Document must be ZATCA ready before Phase 2 submission.'})

    existing_profile = getattr(record, 'integration_profile', None)
    if existing_profile is not None and existing_profile.environment != profile.environment:
        raise ValidationError({
            'zatca': (
                'This document already has ZATCA Phase 2 evidence tied to '
                f"'{existing_profile.environment}'. Create a separate document for "
                f"'{profile.environment}' so non-production and production evidence never mix."
            )
        })
    if profile.environment == ZatcaEnvironment.PRODUCTION and not document.business.zatca_integration_profiles.filter(
        id=profile.id,
        environment=ZatcaEnvironment.PRODUCTION,
        is_active=True,
    ).exists():
        raise ValidationError({'zatca': 'Production submission requires an active production ZATCA profile.'})
    if record.business_id != document.business_id:
        record.business = document.business
        record.save(update_fields=['business', 'updated_at'])
    refresh_profile_certificate_metadata(profile=profile)
    production_review = None
    if profile.environment == ZatcaEnvironment.PRODUCTION:
        production_review = require_production_pre_submit_confirmation(
            business=document.business,
            profile=profile,
            document=document,
            actor=actor,
            confirmation=production_confirmation,
        )
    readiness = evaluate_phase2_readiness(profile=profile, document=document)
    if not readiness.ok:
        raise ValidationError({'zatca': readiness.as_dict()})
    canonical_payload = CanonicalInvoicePayload(**record.canonical_payload)
    validation_errors = validate_phase2_payload(canonical_payload)
    if validation_errors:
        _set_phase2_failure(
            record,
            message='Phase 2 payload validation failed. Fix the listed fields before submission.',
            validation_errors=validation_errors,
        )
        raise ValidationError({'zatca': validation_errors})

    chain = reserve_invoice_chain(business=document.business, profile=profile, record=record)
    chain_finalized = False

    try:
        previous_hash = chain.previous_invoice_hash
        icv = chain.invoice_counter_value
        xml_content = build_phase2_xml(
            canonical_payload,
            previous_invoice_hash=previous_hash,
            invoice_counter_value=icv,
            qr_base64=record.qr_code_base64 or '',
        )

        structure_errors = validate_zatca_xml_structure(xml_content, invoice_profile=canonical_payload.invoice_profile)
        if structure_errors:
            _set_phase2_failure(
                record,
                message='Phase 2 XML structure validation failed before SDK validation.',
                validation_errors={'xml_structure': structure_errors},
            )
            raise ValidationError({'zatca': record.validation_errors})

        unsigned_sdk_result = run_sdk_validation(xml_content, stage='unsigned')
        record.sdk_validation_status = unsigned_sdk_result.status
        record.sdk_validation_message = (unsigned_sdk_result.message if not unsigned_sdk_result.raw_output else (unsigned_sdk_result.message + '\n' + unsigned_sdk_result.raw_output))[:5000]
        record.sdk_validated_at = timezone.now()
        if not unsigned_sdk_result.ok:
            record.phase_level = ZatcaPhaseLevel.PHASE2
            record.compliance_status = ZatcaComplianceStatus.PHASE2_FAILED
            record.last_compliance_message = 'Phase 2 unsigned XML SDK validation failed.'
            record.phase2_synced_at = timezone.now()
            record.save(update_fields=['phase_level', 'compliance_status', 'sdk_validation_status', 'sdk_validation_message', 'sdk_validated_at', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
            raise ValidationError({'zatca': record.sdk_validation_message})

        security_metadata = build_xml_security_metadata(
            xml_content,
            profile=profile,
            previous_invoice_hash=previous_hash,
            invoice_counter_value=icv,
        )
        final_xml_content = security_metadata.get('signed_xml_content') or xml_content
        if not security_metadata.get('is_signed'):
            _set_phase2_failure(
                record,
                message='Phase 2 signing failed. Check certificate and private key references.',
            )
            raise ValidationError({'zatca': record.last_compliance_message})

        security_metadata['phase2_qr_base64'] = build_phase2_qr_base64(
            canonical_payload,
            security_metadata=security_metadata,
            profile=profile,
        )
        final_xml_content = replace_qr_document_reference(final_xml_content, security_metadata['phase2_qr_base64'])
        security_metadata['signed_xml_content'] = final_xml_content
        security_metadata['signed_xml_base64'] = base64.b64encode(final_xml_content.encode('utf-8')).decode('ascii')
        signed_security_check = validate_signed_xml_security_structure(
            final_xml_content,
            expected_invoice_hash_base64=security_metadata.get('invoice_hash_sha256_base64') or '',
            require_qr=True,
        )
        qr_check = validate_phase2_qr_base64(security_metadata['phase2_qr_base64'], require_signed_tags=True)
        if not signed_security_check.get('ok') or not qr_check.get('ok'):
            _set_phase2_failure(
                record,
                message='Phase 2 signing/QR local guardrails failed before signed SDK validation.',
                validation_errors={
                    'signed_xml_security': signed_security_check.get('errors') or [],
                    'signed_xml_security_warnings': signed_security_check.get('warnings') or [],
                    'phase2_qr': qr_check.get('errors') or [],
                    'phase2_qr_warnings': qr_check.get('warnings') or [],
                },
            )
            raise ValidationError({'zatca': record.validation_errors})

        signed_sdk_result = run_sdk_validation(final_xml_content, stage='signed')
        record.sdk_validation_status = signed_sdk_result.status
        record.sdk_validation_message = (signed_sdk_result.message if not signed_sdk_result.raw_output else (signed_sdk_result.message + '\n' + signed_sdk_result.raw_output))[:5000]
        record.sdk_validated_at = timezone.now()
        if not signed_sdk_result.ok:
            record.phase_level = ZatcaPhaseLevel.PHASE2
            record.compliance_status = ZatcaComplianceStatus.PHASE2_FAILED
            record.last_compliance_message = 'Phase 2 signed XML SDK validation failed.'
            record.phase2_synced_at = timezone.now()
            record.save(update_fields=['phase_level', 'compliance_status', 'sdk_validation_status', 'sdk_validation_message', 'sdk_validated_at', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
            raise ValidationError({'zatca': record.sdk_validation_message})

        signed_artifact_path = persist_xml_artifact(
            business=document.business,
            record=record,
            xml_content=final_xml_content,
            kind='signed',
        )
        submitted_artifact_path = persist_xml_artifact(
            business=document.business,
            record=record,
            xml_content=final_xml_content,
            kind='submitted',
        )

        finalize_invoice_chain(
            business=document.business,
            profile=profile,
            record=record,
            invoice_hash=security_metadata['invoice_hash_sha256_hex'],
        )
        chain_finalized = True

        record.phase_level = ZatcaPhaseLevel.PHASE2
        record.integration_profile = profile
        record.qr_code_base64 = security_metadata['phase2_qr_base64']
        record.xml_content = final_xml_content
        record.xml_hash = security_metadata['invoice_hash_sha256_hex']
        record.official_xml_hash = security_metadata['invoice_hash_sha256_hex']
        record.previous_invoice_hash = previous_hash
        record.invoice_counter_value = icv
        record.signed_xml_artifact_path = signed_artifact_path
        record.submitted_xml_artifact_path = submitted_artifact_path
        record.xml_artifact_path = record.submitted_xml_artifact_path
        record.compliance_status = ZatcaComplianceStatus.PHASE2_SUBMITTED
        record.validation_errors = {}
        record.is_immutable = True
        record.locked_at = record.locked_at or timezone.now()
        record.last_compliance_message = 'Phase 2 submission prepared with XML structure checks, SDK validation, signing metadata, immutable artifact storage, and EGS chain fields.'
        record.phase2_synced_at = timezone.now()
        record.save(update_fields=['phase_level', 'integration_profile', 'qr_code_base64', 'xml_content', 'xml_hash', 'official_xml_hash', 'previous_invoice_hash', 'invoice_counter_value', 'xml_artifact_path', 'signed_xml_artifact_path', 'submitted_xml_artifact_path', 'compliance_status', 'validation_errors', 'is_immutable', 'locked_at', 'sdk_validation_status', 'sdk_validation_message', 'sdk_validated_at', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])

        document_update_fields = []
        if not getattr(document, 'is_locked', False):
            document.is_locked = True
            document_update_fields.append('is_locked')
        # B2C simplified invoices are issued first, then reported to ZATCA within
        # the 24-hour SLA. Do not block the customer copy while reporting is
        # pending/retrying. B2B remains locked until clearance acceptance.
        if canonical_payload.invoice_profile == ZatcaInvoiceProfile.SIMPLIFIED:
            if getattr(document, 'status', '') == DocumentStatus.DRAFT:
                document.status = DocumentStatus.ISSUED
                document_update_fields.append('status')
            if getattr(document, 'issued_at', None) is None:
                document.issued_at = timezone.now()
                document_update_fields.append('issued_at')
        if document_update_fields:
            document.save(update_fields=[*document_update_fields, 'updated_at'])
    except Exception:
        if not chain_finalized:
            abort_invoice_chain_reservation(business=document.business, profile=profile, record=record)
        raise

    if canonical_payload.invoice_profile == ZatcaInvoiceProfile.STANDARD:
        attempt = submit_for_clearance(
            profile=profile,
            record=record,
            xml_content=record.xml_content,
            security_metadata=security_metadata,
            actor=actor,
        )
    else:
        attempt = submit_for_reporting(
            profile=profile,
            record=record,
            xml_content=record.xml_content,
            security_metadata=security_metadata,
            actor=actor,
        )

    if production_review is not None:
        attach_pre_submit_review_to_attempt(
            attempt=attempt,
            profile=profile,
            review=production_review,
            actor=actor,
            confirmation=production_confirmation,
        )

    log_zatca_event(actor=actor, action='zatca.phase2.submitted', document=document, payload={
        'record_id': str(record.id), 'attempt_id': str(attempt.id), 'invoice_profile': record.invoice_profile,
        'status': record.compliance_status, 'transport_mode': profile.transport_mode, 'environment': profile.environment,
        'signed': bool(security_metadata.get('is_signed')), 'invoice_counter_value': record.invoice_counter_value,
        'previous_invoice_hash': record.previous_invoice_hash, 'xml_artifact_path': record.xml_artifact_path,
        'sdk_validation_status': record.sdk_validation_status,
    }, request=request)
    return attempt
