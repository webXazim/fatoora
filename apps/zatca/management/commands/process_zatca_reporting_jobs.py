from __future__ import annotations

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.zatca.enums import ZatcaSubmissionStatus
from apps.zatca.models import ZatcaReportingJob
from apps.zatca.selectors import get_or_none_active_profile
from apps.zatca.services.phase2.reporting import submit_for_reporting
from apps.zatca.services.phase2.reporting_queue import build_reporting_queue_state, reporting_job_can_auto_retry, update_reporting_job_metadata
from apps.zatca.services.phase2.transport_hardening import build_transport_health
from apps.zatca.services.shared.helpers import sha256_base64


class Command(BaseCommand):
    help = 'Retry due ZATCA simplified-invoice reporting jobs and surface 24-hour SLA risk.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=50)
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--business-id')
        parser.add_argument('--show-health', action='store_true')
        parser.add_argument('--include-attention', action='store_true', help='Also list jobs that need manual attention; they are not automatically retried.')

    def handle(self, *args, **options):
        limit = max(1, int(options['limit']))
        dry_run = bool(options['dry_run'])
        now = timezone.now()
        jobs = (
            ZatcaReportingJob.objects
            .select_related('business', 'record', 'record__integration_profile', 'last_attempt')
            .exclude(status__in=[ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED, ZatcaSubmissionStatus.REJECTED])
            .filter(next_attempt_at__isnull=False, next_attempt_at__lte=now)
        )
        business_id = str(options.get('business_id') or '').strip()
        if business_id:
            jobs = jobs.filter(business_id=business_id)
        jobs = jobs.order_by('first_due_at', 'next_attempt_at')[:limit]
        processed = 0
        skipped = 0
        attention_only = []
        for job in jobs:
            queue_state = build_reporting_queue_state(job)
            update_reporting_job_metadata(job)
            if not reporting_job_can_auto_retry(job):
                skipped += 1
                if options.get('include_attention') or queue_state.needs_attention:
                    attention_only.append((job, queue_state))
                continue
            record = job.record
            profile = record.integration_profile or get_or_none_active_profile(business=job.business)
            if profile is None:
                skipped += 1
                metadata = dict(job.metadata or {})
                metadata['queue_blocker'] = 'missing_active_profile'
                job.metadata = metadata
                job.next_attempt_at = None
                job.last_error = 'Missing active ZATCA profile for reporting retry.'
                job.save(update_fields=['metadata', 'next_attempt_at', 'last_error', 'updated_at'])
                self.stderr.write(f'{job.id}: missing active profile')
                continue
            if not record.xml_content:
                skipped += 1
                metadata = dict(job.metadata or {})
                metadata['queue_blocker'] = 'missing_signed_xml_content'
                job.metadata = metadata
                job.next_attempt_at = None
                job.last_error = 'Missing signed XML content for reporting retry.'
                job.save(update_fields=['metadata', 'next_attempt_at', 'last_error', 'updated_at'])
                self.stderr.write(f'{job.id}: missing signed XML content')
                continue
            if dry_run:
                self.stdout.write(f'{job.id}: would submit {record.document_id} due {job.first_due_at} next {job.next_attempt_at} state={queue_state.key}')
                continue
            submit_for_reporting(
                profile=profile,
                record=record,
                xml_content=record.xml_content,
                security_metadata={
                    'invoice_counter_value': record.invoice_counter_value,
                    'previous_invoice_hash_sha256_hex': record.previous_invoice_hash,
                    'invoice_hash_sha256_base64': sha256_base64(record.xml_content),
                    'xml_hash_sha256_base64': sha256_base64(record.xml_content),
                    'signed_xml_base64': '',
                },
                actor=None,
            )
            processed += 1
        self.stdout.write(self.style.SUCCESS(f'Processed {processed} ZATCA reporting job(s); skipped {skipped}.'))
        for job, queue_state in attention_only[:25]:
            self.stderr.write(f'{job.id}: attention needed state={queue_state.key} action={queue_state.next_action_label}')
        if options['show_health']:
            health_businesses = {job.business for job in jobs if getattr(job, 'business_id', None)}
            for business in health_businesses:
                result = build_transport_health(business=business)
                self.stdout.write(f"{business.id}: {result.get('status')} — {result.get('summary')}")
