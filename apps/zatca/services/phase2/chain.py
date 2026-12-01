from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.zatca.enums import ZatcaComplianceStatus
from apps.zatca.models import ZatcaDocumentRecord, ZatcaEGSSequence


@dataclass(frozen=True, slots=True)
class ReservedInvoiceChain:
    previous_invoice_hash: str
    invoice_counter_value: int
    sequence_id: str


_CHAINED_STATUSES = {
    ZatcaComplianceStatus.PHASE2_SUBMITTED,
    ZatcaComplianceStatus.PHASE2_ACCEPTED,
    ZatcaComplianceStatus.PHASE2_REJECTED,
    ZatcaComplianceStatus.PHASE2_FAILED,
}

_PENDING_KEYS = {
    'pending_record_id',
    'pending_invoice_counter_value',
    'pending_previous_hash',
    'pending_previous_counter_value',
    'pending_previous_record_id',
    'pending_started_at',
}


def _clear_pending(metadata: dict | None) -> dict:
    normalized = dict(metadata or {})
    for key in _PENDING_KEYS:
        normalized.pop(key, None)
    return normalized


def get_previous_invoice_chain(*, business, exclude_record_id=None, profile=None) -> tuple[str, int]:
    """
    Backwards-compatible helper for management commands/tests.

    Production submissions should use reserve_invoice_chain(...), because this helper
    does not lock the EGS sequence row and is not safe for concurrent invoice issuing.
    """
    qs = ZatcaDocumentRecord.objects.filter(
        business=business,
        compliance_status__in=_CHAINED_STATUSES,
    ).exclude(xml_hash='').order_by('-invoice_counter_value', '-phase2_synced_at', '-updated_at', '-created_at')
    if profile is not None:
        qs = qs.filter(integration_profile=profile)
    if exclude_record_id:
        qs = qs.exclude(id=exclude_record_id)
    previous = qs.first()
    if previous is None:
        return '', 1
    return previous.xml_hash or previous.official_xml_hash or '', int(previous.invoice_counter_value or 0) + 1


def reserve_invoice_chain(*, business, profile, record) -> ReservedInvoiceChain:
    """
    Reserve the next ICV for a single EGS/profile under a DB row lock.

    The reservation is recorded on the sequence row immediately, so concurrent
    submissions cannot receive the same ICV. A second request will fail fast while
    another record is pending final hash finalization; the caller should retry after
    the first request succeeds/fails.
    """
    if profile is None or getattr(profile, 'pk', None) is None:
        raise ValidationError({'zatca': 'Cannot reserve invoice chain without a persisted ZATCA integration profile.'})

    with transaction.atomic():
        sequence, _created = ZatcaEGSSequence.objects.select_for_update().get_or_create(
            business=business,
            profile=profile,
            defaults={
                'latest_invoice_counter_value': 0,
                'latest_invoice_hash': '',
                'is_active': True,
                'metadata': {},
            },
        )
        metadata = dict(sequence.metadata or {})
        pending_record_id = str(metadata.get('pending_record_id') or '').strip()
        if pending_record_id and pending_record_id != str(record.id):
            raise ValidationError({
                'zatca': 'Another invoice is currently reserving the ZATCA EGS chain for this profile. Retry after that submission finishes.'
            })

        previous_hash = str(sequence.latest_invoice_hash or '').strip()
        previous_counter = int(sequence.latest_invoice_counter_value or 0)
        previous_record_id = str(sequence.latest_record_id or '')
        next_icv = previous_counter + 1

        record.business = business
        record.integration_profile = profile
        record.previous_invoice_hash = previous_hash
        record.invoice_counter_value = next_icv
        record.save(update_fields=['business', 'integration_profile', 'previous_invoice_hash', 'invoice_counter_value', 'updated_at'])

        metadata.update({
            'pending_record_id': str(record.id),
            'pending_invoice_counter_value': next_icv,
            'pending_previous_hash': previous_hash,
            'pending_previous_counter_value': previous_counter,
            'pending_previous_record_id': previous_record_id,
            'pending_started_at': timezone.now().isoformat(),
        })
        sequence.latest_invoice_counter_value = next_icv
        sequence.latest_record = record
        sequence.latest_generated_at = timezone.now()
        sequence.metadata = metadata
        sequence.save(update_fields=['latest_invoice_counter_value', 'latest_record', 'latest_generated_at', 'metadata', 'updated_at'])

        return ReservedInvoiceChain(
            previous_invoice_hash=previous_hash,
            invoice_counter_value=next_icv,
            sequence_id=str(sequence.id),
        )


def abort_invoice_chain_reservation(*, business, profile, record) -> None:
    """Clear a pending reservation if local XML/signing/SDK preparation fails before finalization."""
    if profile is None or getattr(profile, 'pk', None) is None:
        return

    with transaction.atomic():
        try:
            sequence = ZatcaEGSSequence.objects.select_for_update().get(business=business, profile=profile)
        except ZatcaEGSSequence.DoesNotExist:
            return

        metadata = dict(sequence.metadata or {})
        if str(metadata.get('pending_record_id') or '') != str(record.id):
            return

        previous_counter = int(metadata.get('pending_previous_counter_value') or 0)
        previous_hash = str(metadata.get('pending_previous_hash') or '')
        previous_record_id = str(metadata.get('pending_previous_record_id') or '') or None

        sequence.latest_invoice_counter_value = previous_counter
        sequence.latest_invoice_hash = previous_hash
        sequence.latest_record_id = previous_record_id
        sequence.latest_generated_at = None if previous_counter == 0 else sequence.latest_generated_at
        sequence.metadata = _clear_pending(metadata)
        sequence.save(update_fields=['latest_invoice_counter_value', 'latest_invoice_hash', 'latest_record', 'latest_generated_at', 'metadata', 'updated_at'])


def finalize_invoice_chain(*, business, profile, record, invoice_hash: str) -> None:
    """Persist the latest chain hash after the XML hash/signature was produced."""
    normalized_hash = str(invoice_hash or '').strip()
    if not normalized_hash:
        raise ValidationError({'zatca': 'Cannot finalize invoice chain without the generated invoice hash.'})

    with transaction.atomic():
        sequence = ZatcaEGSSequence.objects.select_for_update().get(business=business, profile=profile)
        metadata = dict(sequence.metadata or {})
        pending_record_id = str(metadata.get('pending_record_id') or '').strip()
        if pending_record_id and pending_record_id != str(record.id):
            raise ValidationError({'zatca': 'The ZATCA EGS chain reservation belongs to another document.'})
        if int(record.invoice_counter_value or 0) != int(sequence.latest_invoice_counter_value or 0):
            raise ValidationError({'zatca': 'The ZATCA EGS invoice counter changed before finalization. Retry this submission.'})
        sequence.latest_invoice_hash = normalized_hash
        sequence.latest_record = record
        sequence.latest_generated_at = timezone.now()
        sequence.metadata = _clear_pending(metadata)
        sequence.save(update_fields=['latest_invoice_hash', 'latest_record', 'latest_generated_at', 'metadata', 'updated_at'])
