from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount, Document
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.official_testing_plan import build_official_testing_plan
from apps.zatca.services.shared.helpers import serialize_json_safe


class Command(BaseCommand):
    help = 'Build a safe dry-run plan for official ZATCA Phase 2 SDK/sandbox/simulation testing.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', required=True, help='BusinessAccount UUID.')
        parser.add_argument('--profile-id', default='', help='ZATCA integration profile UUID. Defaults to active profile for the business.')
        parser.add_argument('--document-id', default='', help='Optional preferred Phase 2 document UUID for test commands.')
        parser.add_argument('--json', action='store_true', help='Print full JSON plan.')
        parser.add_argument('--commands-only', action='store_true', help='Print only the recommended command sequence.')
        parser.add_argument('--fail-on-blocked', action='store_true', help='Exit non-zero when SDK testing is not ready to start.')

    def handle(self, *args, **options):
        try:
            business = BusinessAccount.objects.get(pk=options['business_id'])
        except BusinessAccount.DoesNotExist as exc:
            raise CommandError('Business was not found.') from exc

        profile = None
        profile_id = str(options.get('profile_id') or '').strip()
        if profile_id:
            try:
                profile = ZatcaIntegrationProfile.objects.get(pk=profile_id, business=business)
            except ZatcaIntegrationProfile.DoesNotExist as exc:
                raise CommandError('ZATCA profile was not found for this business.') from exc

        document = None
        document_id = str(options.get('document_id') or '').strip()
        if document_id:
            try:
                document = Document.objects.get(pk=document_id, business=business)
            except Document.DoesNotExist as exc:
                raise CommandError('Document was not found for this business.') from exc

        plan = build_official_testing_plan(business=business, profile=profile, document=document)

        if options.get('json'):
            self.stdout.write(json.dumps(serialize_json_safe(plan), indent=2, ensure_ascii=False))
        elif options.get('commands_only'):
            for command in plan.get('commands', []):
                self.stdout.write(command)
        else:
            style = self.style.SUCCESS if plan.get('ready_to_start_sdk') else self.style.ERROR
            self.stdout.write(style(f"Status: {plan.get('status')}"))
            self.stdout.write(plan.get('summary') or '')
            self.stdout.write('')
            self.stdout.write('Phases:')
            for phase in plan.get('phases', []):
                phase_style = self.style.SUCCESS if phase.get('status') in {'ready', 'passed', 'covered'} else self.style.WARNING
                if phase.get('blocking') and phase.get('status') == 'blocked':
                    phase_style = self.style.ERROR
                self.stdout.write(phase_style(f"- {phase.get('label')}: {phase.get('status')} — {phase.get('message')}"))
            self.stdout.write('')
            self.stdout.write('Recommended commands:')
            for command in plan.get('commands', []):
                self.stdout.write(command)

        if options.get('fail_on_blocked') and not plan.get('ready_to_start_sdk'):
            raise CommandError('Official ZATCA testing plan is blocked before SDK testing can start.')
