from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import Document
from apps.zatca.services.phase2.orchestration import submit_phase2_document
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness
from apps.zatca.selectors import get_or_none_active_profile


class Command(BaseCommand):
    help = 'Run a controlled ZATCA Phase 2 test submission for a document and print a clear result summary.'

    def add_arguments(self, parser):
        parser.add_argument('--document-id', required=True, help='Document UUID to submit for Phase 2 testing.')
        parser.add_argument('--force-resubmit', action='store_true', help='Allow resubmission when the document is already accepted.')

    def handle(self, *args, **options):
        document_id = options['document_id']
        force_resubmit = bool(options['force_resubmit'])

        try:
            document = Document.objects.select_related('business', 'definition').get(pk=document_id)
        except Document.DoesNotExist as exc:
            raise CommandError(f'Document {document_id} was not found.') from exc

        profile = get_or_none_active_profile(business=document.business)
        readiness = evaluate_phase2_readiness(profile=profile, document=document)
        self.stdout.write(self.style.NOTICE('Phase 2 readiness:'))
        self.stdout.write(json.dumps(readiness.as_dict(), indent=2, ensure_ascii=False))
        if not readiness.ok:
            raise CommandError('Phase 2 readiness failed. Fix the issues above before running the test submission.')

        attempt = submit_phase2_document(document=document, actor=None, request=None, force_resubmit=force_resubmit)
        payload = {
            'attempt_id': str(attempt.id),
            'status': attempt.status,
            'action': attempt.action,
            'http_status_code': attempt.http_status_code,
            'external_reference': attempt.external_reference,
            'error_message': attempt.error_message,
            'response_payload': attempt.response_payload,
        }
        self.stdout.write(self.style.SUCCESS('Phase 2 test submission finished.'))
        self.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
