from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.cutover import build_production_cutover_readiness


class Command(BaseCommand):
    help = 'Evaluate ZATCA Phase 2 production cutover readiness for a business/profile.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', required=True, help='BusinessAccount UUID')
        parser.add_argument('--profile-id', default='', help='Optional ZATCA integration profile UUID')
        parser.add_argument('--show-checks', action='store_true', help='Print every cutover check')

    def handle(self, *args, **options):
        try:
            business = BusinessAccount.objects.get(pk=options['business_id'])
        except BusinessAccount.DoesNotExist as exc:
            raise CommandError(f"Business not found: {options['business_id']}") from exc

        profile_id = str(options.get('profile_id') or '').strip()
        if profile_id:
            try:
                profile = ZatcaIntegrationProfile.objects.get(pk=profile_id, business=business)
            except ZatcaIntegrationProfile.DoesNotExist as exc:
                raise CommandError(f'ZATCA profile not found for this business: {profile_id}') from exc
        else:
            profile = (
                ZatcaIntegrationProfile.objects
                .filter(business=business, is_active=True)
                .order_by('-updated_at', '-created_at')
                .first()
            )

        readiness = build_production_cutover_readiness(business=business, profile=profile)
        self.stdout.write(self.style.SUCCESS(f"Status: {readiness['status']}" if readiness.get('production_submission_allowed') else f"Status: {readiness['status']}"))
        self.stdout.write(readiness.get('summary') or '')
        self.stdout.write(f"Ready: {readiness.get('ready')} | Approved: {readiness.get('approved')} | Production submission allowed: {readiness.get('production_submission_allowed')}")

        if options.get('show_checks'):
            for item in readiness.get('checks', []):
                prefix = 'OK' if item.get('status') in {'ready', 'warning', 'info', 'approved'} else 'BLOCKED'
                self.stdout.write(f"[{prefix}] {item.get('label')}: {item.get('message')}")

        if not readiness.get('ready'):
            raise CommandError('Production cutover is not technically ready.')
