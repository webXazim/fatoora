from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.final_readiness import build_final_compliance_readiness
from apps.zatca.services.shared.helpers import serialize_json_safe


class Command(BaseCommand):
    help = 'Check final ZATCA Phase 2 code-side compliance readiness before official SDK/sandbox testing.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', required=True, help='BusinessAccount UUID.')
        parser.add_argument('--profile-id', required=False, help='ZATCA integration profile UUID. Defaults to latest active profile for business.')
        parser.add_argument('--json', action='store_true', help='Print full JSON readiness payload.')
        parser.add_argument('--fail-on-blocked', action='store_true', help='Exit with error when final readiness is blocked.')

    def handle(self, *args, **options):
        try:
            business = BusinessAccount.objects.get(pk=options['business_id'])
        except BusinessAccount.DoesNotExist as exc:
            raise CommandError('Business was not found.') from exc

        profile = None
        if options.get('profile_id'):
            try:
                profile = ZatcaIntegrationProfile.objects.get(pk=options['profile_id'], business=business)
            except ZatcaIntegrationProfile.DoesNotExist as exc:
                raise CommandError('ZATCA profile was not found for this business.') from exc
        else:
            profile = business.zatca_integration_profiles.filter(is_active=True).order_by('-updated_at', '-created_at').first()

        readiness = build_final_compliance_readiness(business=business, profile=profile)
        if options.get('json'):
            self.stdout.write(json.dumps(serialize_json_safe(readiness), indent=2, ensure_ascii=False))
        else:
            self.stdout.write(self.style.SUCCESS(f"Status: {readiness['status']}" if readiness['ready_for_official_testing'] else f"Status: {readiness['status']}"))
            self.stdout.write(readiness['summary'])
            for check in readiness.get('checks', []):
                style = self.style.SUCCESS if check.get('status') in {'ready', 'passed', 'covered', 'approved'} else self.style.WARNING
                if check.get('blocking') and check.get('status') == 'blocked':
                    style = self.style.ERROR
                self.stdout.write(style(f"- {check.get('label')}: {check.get('status')} — {check.get('message')}"))

        if options.get('fail_on_blocked') and not readiness.get('ready_for_official_testing'):
            raise CommandError('Final ZATCA readiness is blocked.')
