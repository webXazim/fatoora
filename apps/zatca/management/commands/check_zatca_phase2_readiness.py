from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount, Document
from apps.zatca.selectors import get_or_none_active_profile
from apps.zatca.services.phase2.preflight import evaluate_phase2_readiness


class Command(BaseCommand):
    help = 'Evaluate ZATCA Phase 2 readiness for a business and optionally a specific document.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', required=True, help='BusinessAccount UUID')
        parser.add_argument('--document-id', required=False, help='Document UUID')

    def handle(self, *args, **options):
        business_id = options['business_id']
        document_id = options.get('document_id')

        business = BusinessAccount.objects.filter(pk=business_id).first()
        if business is None:
            raise CommandError(f'BusinessAccount {business_id} not found.')

        document = None
        if document_id:
            document = Document.objects.filter(pk=document_id, business=business).first()
            if document is None:
                raise CommandError(f'Document {document_id} not found for business {business_id}.')

        profile = get_or_none_active_profile(business=business)
        report = evaluate_phase2_readiness(profile=profile, document=document)

        summary = 'READY' if report.ok else 'NOT_READY'
        sandbox = 'YES' if report.sandbox_ready else 'NO'
        self.stdout.write(self.style.SUCCESS(f'Phase 2 readiness: {summary}'))
        self.stdout.write(f'Sandbox API test ready: {sandbox}')
        for item in report.checks:
            line = f'[{item.level.upper()}] {item.code}: {item.message}'
            if item.level == 'error':
                self.stdout.write(self.style.ERROR(line))
            elif item.level == 'warning':
                self.stdout.write(self.style.WARNING(line))
            else:
                self.stdout.write(line)

        if not report.ok:
            raise CommandError('Phase 2 readiness check failed.')
