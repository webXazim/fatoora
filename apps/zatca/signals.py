from __future__ import annotations

from django.db.models.deletion import ProtectedError
from django.db.models.signals import pre_delete
from django.dispatch import receiver

from apps.zatca.models import ZatcaDocumentRecord, ZatcaSubmissionAttempt


@receiver(pre_delete, sender=ZatcaDocumentRecord)
def protect_immutable_zatca_record(sender, instance: ZatcaDocumentRecord, **kwargs):
    if getattr(instance, 'is_immutable', False):
        raise ProtectedError(
            'Immutable ZATCA Phase 2 records cannot be deleted. Issue a reversal/credit/debit note instead.',
            [instance],
        )


@receiver(pre_delete, sender=ZatcaSubmissionAttempt)
def protect_final_zatca_attempt(sender, instance: ZatcaSubmissionAttempt, **kwargs):
    record = getattr(instance, 'record', None)
    if record is not None and getattr(record, 'is_immutable', False):
        raise ProtectedError(
            'Submission attempts linked to immutable ZATCA records cannot be deleted.',
            [instance],
        )
