from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.document_boundary import audit_zatca_document_boundaries


class Command(BaseCommand):
    help = 'Checks that General, ZATCA sandbox, and ZATCA production documents are isolated safely.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', default='', help='Optional business UUID.')
        parser.add_argument('--profile-id', default='', help='Optional ZATCA integration profile UUID.')
        parser.add_argument('--json', action='store_true', help='Print JSON output.')
        parser.add_argument('--fail-on-violation', action='store_true', help='Exit non-zero when violations are found.')

    def handle(self, *args, **options):
        business = None
        profile = None
        if options.get('business_id'):
            business = BusinessAccount.objects.filter(id=options['business_id']).first()
            if business is None:
                raise CommandError('Business not found.')
        if options.get('profile_id'):
            profile = ZatcaIntegrationProfile.objects.filter(id=options['profile_id']).first()
            if profile is None:
                raise CommandError('ZATCA profile not found.')
            if business is not None and profile.business_id != business.id:
                raise CommandError('Profile does not belong to the supplied business.')

        result = audit_zatca_document_boundaries(business=business, profile=profile)
        if options.get('json'):
            self.stdout.write(json.dumps(result, indent=2, default=str))
        else:
            status = 'OK' if result['ok'] else 'BLOCKED'
            self.stdout.write(self.style.SUCCESS(f'Document boundary check: {status}') if result['ok'] else self.style.ERROR(f'Document boundary check: {status}'))
            self.stdout.write(f"General: {result['counts']['general']}")
            self.stdout.write(f"ZATCA sandbox/simulation: {result['counts']['zatca_phase2_sandbox']}")
            self.stdout.write(f"ZATCA production: {result['counts']['zatca_phase2_production']}")
            self.stdout.write(f"Violations: {result['counts']['violations']}")
            for item in result['violations'][:50]:
                self.stdout.write(f"- {item['document_id']} {item['document_number']}: {', '.join(item['issues'])}")

        if options.get('fail_on_violation') and not result['ok']:
            raise CommandError('ZATCA document boundary violations found.')
