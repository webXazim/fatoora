from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.production_safety_qa import build_a2docs_production_safety_qa


class Command(BaseCommand):
    help = 'Run the final production-safety QA pack for side-by-side General Documents and ZATCA Phase 2.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', dest='business_id', default='', help='Optional business UUID.')
        parser.add_argument('--profile-id', dest='profile_id', default='', help='Optional ZATCA profile UUID.')
        parser.add_argument('--json', action='store_true', dest='as_json', help='Print full JSON report.')
        parser.add_argument('--fail-on-error', action='store_true', dest='fail_on_error', help='Exit non-zero if blocking safety checks fail.')

    def handle(self, *args, **options):
        business = None
        profile = None
        business_id = str(options.get('business_id') or '').strip()
        profile_id = str(options.get('profile_id') or '').strip()

        if business_id:
            business = BusinessAccount.objects.filter(id=business_id).first()
            if business is None:
                raise CommandError('Business not found.')
        if profile_id:
            profile = ZatcaIntegrationProfile.objects.select_related('business').filter(id=profile_id).first()
            if profile is None:
                raise CommandError('ZATCA integration profile not found.')
            if business is not None and profile.business_id != business.id:
                raise CommandError('Profile does not belong to the supplied business.')
            business = business or profile.business

        report = build_a2docs_production_safety_qa(business=business, profile=profile)
        if options.get('as_json'):
            self.stdout.write(json.dumps(report, indent=2, sort_keys=True, default=str))
        else:
            style = self.style.SUCCESS if report.get('ready') else self.style.ERROR
            self.stdout.write(style(report.get('summary') or 'Production-safety QA finished.'))
            self.stdout.write(f"Status: {report.get('status')}")
            self.stdout.write(f"Blocking failures: {report.get('blocking_failures')}")
            self.stdout.write(f"Warnings: {report.get('warning_count')}")
            self.stdout.write('')
            for check in report.get('checks') or []:
                marker = {'pass': 'OK', 'warn': 'WARN', 'fail': 'FAIL'}.get(check.get('status'), str(check.get('status')).upper())
                line = f"[{marker}] {check.get('label')}: {check.get('message')}"
                if check.get('status') == 'fail':
                    self.stdout.write(self.style.ERROR(line))
                    if check.get('remediation'):
                        self.stdout.write(f"      Fix: {check.get('remediation')}")
                elif check.get('status') == 'warn':
                    self.stdout.write(self.style.WARNING(line))
                else:
                    self.stdout.write(line)
            self.stdout.write('')
            self.stdout.write('Next command sequence:')
            for command in report.get('command_sequence') or []:
                self.stdout.write(f'  {command}')

        if options.get('fail_on_error') and not report.get('ready'):
            raise CommandError(report.get('summary') or 'Production-safety QA failed.')
