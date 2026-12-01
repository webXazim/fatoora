from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.selectors import get_or_none_active_profile
from apps.zatca.services.phase2.transport_hardening import build_transport_health


class Command(BaseCommand):
    help = 'Check ZATCA Phase 2 clearance/reporting transport health and B2C reporting SLA queue.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', required=True)
        parser.add_argument('--profile-id')
        parser.add_argument('--window-days', type=int, default=7)
        parser.add_argument('--json', action='store_true')

    def handle(self, *args, **options):
        business = BusinessAccount.objects.filter(pk=options['business_id']).first()
        if business is None:
            raise CommandError(f"Business '{options['business_id']}' was not found.")
        profile = None
        if options.get('profile_id'):
            profile = ZatcaIntegrationProfile.objects.filter(pk=options['profile_id'], business=business).first()
            if profile is None:
                raise CommandError(f"Profile '{options['profile_id']}' was not found for this business.")
        else:
            profile = get_or_none_active_profile(business=business)

        result = build_transport_health(
            business=business,
            profile=profile,
            window_days=max(1, int(options.get('window_days') or 7)),
        )
        if options['json']:
            self.stdout.write(json.dumps(result, indent=2, sort_keys=True))
            return

        style = self.style.SUCCESS if result.get('ready') else self.style.ERROR
        self.stdout.write(style(f"Transport health: {result.get('status')}"))
        self.stdout.write(result.get('summary') or '')
        attempts = result.get('attempts') or {}
        jobs = result.get('reporting_jobs') or {}
        self.stdout.write(
            'Attempts: total={total} succeeded={succeeded} failed={failed} rejected={rejected} retryable={retryable}'.format(**{
                'total': attempts.get('total', 0),
                'succeeded': attempts.get('succeeded', 0),
                'failed': attempts.get('failed', 0),
                'rejected': attempts.get('rejected', 0),
                'retryable': attempts.get('retryable', 0),
            })
        )
        self.stdout.write(
            'Reporting jobs: unresolved={unresolved} due_now={due_now} overdue={overdue} at_risk_2h={at_risk_within_2h} blocked={blocked_without_retry}'.format(**{
                'unresolved': jobs.get('unresolved', 0),
                'due_now': jobs.get('due_now', 0),
                'overdue': jobs.get('overdue', 0),
                'at_risk_within_2h': jobs.get('at_risk_within_2h', 0),
                'blocked_without_retry': jobs.get('blocked_without_retry', 0),
            })
        )
        for blocker in result.get('blockers') or []:
            self.stdout.write(self.style.ERROR(f'- {blocker}'))
