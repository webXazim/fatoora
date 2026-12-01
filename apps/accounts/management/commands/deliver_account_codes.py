import time
from datetime import timedelta
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from apps.accounts.email_delivery import deliver_due
from apps.accounts.models import AccountEmailWorkerHeartbeat
from apps.accounts.worker_health import MAX_HEARTBEAT_AGE_SECONDS, MAX_HEARTBEAT_FUTURE_SECONDS


class Command(BaseCommand):
    help = "Deliver the durable account-code outbox with bounded retries."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--check", action="store_true")

    def handle(self, *args, **options):
        if options["check"]:
            now = timezone.now()
            if not AccountEmailWorkerHeartbeat.objects.filter(name="account-code-delivery", last_seen_at__range=(now-timedelta(seconds=MAX_HEARTBEAT_AGE_SECONDS), now+timedelta(seconds=MAX_HEARTBEAT_FUTURE_SECONDS))).exists():
                raise CommandError("Account email worker heartbeat is stale.")
            return
        while True:
            deliver_due()
            if not options["loop"]:
                return
            time.sleep(2)
