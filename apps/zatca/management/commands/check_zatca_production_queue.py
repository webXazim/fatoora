from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Q

from apps.documents.models import BusinessAccount
from apps.zatca.enums import ZatcaEnvironment, ZatcaSubmissionQueue, ZatcaSubmissionStatus
from apps.zatca.models import ZatcaReportingJob, ZatcaSubmissionAttempt
from apps.zatca.services.shared.helpers import serialize_json_safe


class Command(BaseCommand):
    help = 'Check sandbox/production ZATCA submission queue isolation and production pre-submit evidence.'

    def add_arguments(self, parser):
        parser.add_argument('--business-id', dest='business_id', default='', help='Business UUID to inspect.')
        parser.add_argument('--json', action='store_true', dest='as_json', help='Output JSON.')
        parser.add_argument('--fail-on-violation', action='store_true', dest='fail_on_violation')

    def handle(self, *args, **options):
        business_id = str(options.get('business_id') or '').strip()
        queryset = BusinessAccount.objects.all()
        if business_id:
            queryset = queryset.filter(id=business_id)
        business = queryset.first()
        if business is None:
            raise CommandError('No business found for the supplied --business-id.' if business_id else 'No business accounts found.')

        attempts = ZatcaSubmissionAttempt.objects.filter(business=business).select_related('record', 'record__integration_profile')
        counts = list(
            attempts.values('queue_name', 'status')
            .annotate(count=Count('id'))
            .order_by('queue_name', 'status')
        )
        violations = []
        production_attempts = attempts.filter(record__integration_profile__environment=ZatcaEnvironment.PRODUCTION)
        missing_queue = production_attempts.exclude(queue_name=ZatcaSubmissionQueue.PRODUCTION)
        missing_review = production_attempts.filter(status__in=[ZatcaSubmissionStatus.PROCESSING, ZatcaSubmissionStatus.SUCCEEDED]).filter(
            Q(pre_submit_review_hash='') | Q(pre_submit_confirmed_at__isnull=True)
        )
        sandbox_on_production_queue = attempts.filter(queue_name=ZatcaSubmissionQueue.PRODUCTION).exclude(record__integration_profile__environment=ZatcaEnvironment.PRODUCTION)
        for attempt in missing_queue[:20]:
            violations.append({'kind': 'production_attempt_wrong_queue', 'attempt_id': str(attempt.id), 'queue_name': attempt.queue_name})
        for attempt in missing_review[:20]:
            violations.append({'kind': 'production_attempt_missing_pre_submit_review', 'attempt_id': str(attempt.id), 'queue_name': attempt.queue_name})
        for attempt in sandbox_on_production_queue[:20]:
            violations.append({'kind': 'non_production_attempt_on_production_queue', 'attempt_id': str(attempt.id), 'queue_name': attempt.queue_name})

        production_jobs = ZatcaReportingJob.objects.filter(record__business=business, record__integration_profile__environment=ZatcaEnvironment.PRODUCTION)
        payload = {
            'business_id': str(business.id),
            'ready': not violations,
            'summary': 'ZATCA production queue isolation passed.' if not violations else f'{len(violations)} production queue isolation violation(s) found.',
            'attempt_counts': serialize_json_safe(counts),
            'violations': violations,
            'production_reporting_jobs': {
                'total': production_jobs.count(),
                'pending': production_jobs.filter(status=ZatcaSubmissionStatus.PENDING).count(),
                'processing': production_jobs.filter(status=ZatcaSubmissionStatus.PROCESSING).count(),
                'failed': production_jobs.filter(status=ZatcaSubmissionStatus.FAILED).count(),
                'succeeded': production_jobs.filter(status=ZatcaSubmissionStatus.SUCCEEDED).count(),
            },
        }
        if options.get('as_json'):
            self.stdout.write(json.dumps(payload, indent=2, sort_keys=True))
        else:
            self.stdout.write(payload['summary'])
            for item in counts:
                self.stdout.write(f"- {item.get('queue_name') or 'unknown'} / {item.get('status') or 'unknown'}: {item.get('count')}")
            for item in violations:
                self.stdout.write(self.style.ERROR(f"Violation: {item['kind']} attempt={item['attempt_id']}"))
        if violations and options.get('fail_on_violation'):
            raise CommandError(payload['summary'])
