from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.zatca.models import ZatcaPhase2RuntimeControl


class Command(BaseCommand):
    help = "Prepare the active Phase 2 runtime for connected testing or production onboarding."

    @transaction.atomic
    def handle(self, *args, **options):
        mode = settings.ZATCA_PHASE2_RUNTIME_MODE
        if (
            mode not in {"development", "production"}
            or not settings.ZATCA_PHASE2_ENABLED
            or not settings.ZATCA_PHASE2_REQUIRE_SDK_VALIDATION
            or settings.ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT
        ):
            raise CommandError("Enable Phase 2 and SDK validation with production transport disabled.")

        control = ZatcaPhase2RuntimeControl.objects.select_for_update().filter(is_active=True).first()
        if control is None:
            control = ZatcaPhase2RuntimeControl()
        if control.allow_live_transport:
            raise CommandError("Disable live transport explicitly before changing the runtime mode.")
        if (control.runtime_mode, control.phase2_enabled, control.require_sdk_validation) != (mode, True, True):
            control.runtime_mode = mode
            control.phase2_enabled = True
            control.require_sdk_validation = True
            control.save()
        self.stdout.write(f"Phase 2 runtime prepared in {mode} mode with production transport disabled.")
