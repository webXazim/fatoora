from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount, Document
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.test_suite import run_phase2_test_suite


class Command(BaseCommand):
    help = 'Run the controlled ZATCA Phase 2 UBL XML/signing/SDK/sandbox/transport/final test suite for one document.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', required=True, help='BusinessAccount UUID.')
        parser.add_argument('--document-id', required=True, help='Document UUID to validate/submit.')
        parser.add_argument('--profile-id', default='', help='ZATCA integration profile UUID. Defaults to active profile for the business.')
        parser.add_argument('--scope', default='sdk', choices=['ubl_xml', 'signing', 'sdk', 'sandbox', 'live_sandbox', 'transport', 'final'])
        parser.add_argument('--confirm-submission', action='store_true', help='Required to run the live_sandbox submission step because it locks the ZATCA record.')
        parser.add_argument('--force-resubmit', action='store_true', help='Pass force_resubmit to the Phase 2 submission orchestration.')

    def handle(self, *args, **options):
        business = BusinessAccount.objects.filter(pk=options['business_id']).first()
        if business is None:
            raise CommandError('Business not found.')

        document = Document.objects.filter(pk=options['document_id'], business=business).first()
        if document is None:
            raise CommandError('Document not found for the selected business.')

        profile_id = str(options.get('profile_id') or '').strip()
        if profile_id:
            profile = ZatcaIntegrationProfile.objects.filter(pk=profile_id, business=business).first()
        else:
            profile = business.zatca_integration_profiles.filter(is_active=True).order_by('-updated_at', '-created_at').first()
        if profile is None:
            raise CommandError('ZATCA integration profile not found for the selected business.')

        test_run = run_phase2_test_suite(
            business=business,
            profile=profile,
            document=document,
            scope=options['scope'],
            confirm_submission=bool(options['confirm_submission']),
            force_resubmit=bool(options['force_resubmit']),
            metadata={'source': 'management_command'},
        )

        self.stdout.write(f'Run: {test_run.id}')
        self.stdout.write(f'Status: {test_run.status}')
        self.stdout.write(f'Summary: {test_run.summary}')
        for step in test_run.results:
            self.stdout.write(f"- {step.get('label')}: {step.get('status')} — {step.get('message')}")

        if test_run.status != 'succeeded':
            raise CommandError('Phase 2 test suite completed with blockers.')
