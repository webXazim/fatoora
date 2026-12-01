from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import Document
from apps.zatca.selectors import get_or_none_active_profile
from apps.zatca.services.phase2.manual_validate import validate_document_with_sdk


class Command(BaseCommand):
    help = 'Run manual ZATCA SDK validation for a document without submitting it to ZATCA.'

    def add_arguments(self, parser):
        parser.add_argument('--document-id', required=True, help='Document UUID to validate.')
        parser.add_argument('--stage', default='both', choices=['unsigned', 'signed', 'both'])
        parser.add_argument(
            '--ignore-chain',
            action='store_true',
            help='Validate as a first invoice with the default PIH. Useful for local SDK smoke tests with simulated/stale records.',
        )
        parser.add_argument(
            '--use-chain',
            action='store_true',
            help='Force previous-invoice-hash chain validation. Use this only when testing real production/live chain state.',
        )

    def handle(self, *args, **options):
        document_id = options['document_id']
        stage = options['stage']
        try:
            document = Document.objects.select_related('business', 'definition').get(pk=document_id)
        except Document.DoesNotExist as exc:
            raise CommandError(f'Document {document_id} was not found.') from exc

        profile = get_or_none_active_profile(business=document.business)
        use_invoice_chain = None
        if options['ignore_chain']:
            use_invoice_chain = False
        if options['use_chain']:
            use_invoice_chain = True
        result = validate_document_with_sdk(
            document=document,
            profile=profile,
            stage=stage,
            use_invoice_chain=use_invoice_chain,
        )
        if result['ok']:
            self.stdout.write(self.style.SUCCESS('SDK validation passed.'))
        else:
            self.stdout.write(self.style.ERROR('SDK validation failed.'))
        self.stdout.write(json.dumps(result, indent=2, ensure_ascii=False))
        if not result['ok']:
            raise CommandError('SDK validation failed.')
