"""Check the production Mailer connection without sending an email."""
import json
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from config.mailer_email_backend import MailerEmailBackend, _mailer_http_error


class Command(BaseCommand):
    help = "Check Mailer endpoint, sending key and workspace access without sending mail."
    requires_system_checks = []

    def handle(self, *args, **options):
        if settings.EMAIL_BACKEND != "config.mailer_email_backend.MailerEmailBackend":
            raise CommandError("EMAIL_BACKEND must select config.mailer_email_backend.MailerEmailBackend.")
        try:
            backend = MailerEmailBackend()
        except Exception as exc:
            raise CommandError("Mailer configuration is incomplete; check CS_MAILER_API_URL and CS_MAILER_API_KEY.") from exc
        self.stdout.write(f"Endpoint: {backend.endpoint}")
        self.stdout.write(f"Sender: {settings.DEFAULT_FROM_EMAIL}")
        # Mailer rejects an empty recipient list before admission, quota
        # reservation, storage or outbox insertion. No email can be queued.
        request = Request(backend.endpoint, method="POST", data=json.dumps({
            "from": settings.DEFAULT_FROM_EMAIL, "to": [],
            "subject": "Account email connection check", "text": "Connection check.",
            "environment": "production",
        }).encode(), headers={
            "Authorization": f"Bearer {backend.api_key}",
            "Content-Type": "application/json",
            "Idempotency-Key": f"docs-connection-check-{uuid.uuid4()}",
        })
        try:
            with urlopen(request, timeout=15):
                raise CommandError("Unexpected Mailer response: an empty recipient list must be rejected.")
        except HTTPError as exc:
            failure = _mailer_http_error(exc)
            if failure.status_code == 400 and failure.code == "invalid_recipients":
                self.stdout.write(self.style.SUCCESS("PASS: Mailer accepted the sending key and workspace; no email was sent."))
                self.stdout.write("Sender-domain verification, sending limits and inbox delivery still require a real send.")
                return
            advice = {
                "invalid_api_key": "Check that Docs uses an active production key with emails:send scope.",
                "production_access_required": "Verify the sender domain in the workspace that owns the Docs key.",
                "workspace_sending_paused": "Inspect the workspace sending controls before resuming it.",
                "invalid_sender": "Check DEFAULT_FROM_EMAIL contains a valid mailbox address.",
            }.get(failure.code, "Inspect Mailer admission logs and the Docs production environment.")
            code = "".join(character for character in failure.code if character.isalnum() or character == "_")[:80]
            raise CommandError(f"Mailer rejected the probe: HTTP {failure.status_code}, code={code}. {advice}") from None
        except TimeoutError:
            raise CommandError("Mailer connection timed out; inspect container connectivity to the HTTPS endpoint.") from None
        except URLError as exc:
            raise CommandError(f"Mailer network/TLS connection failed ({type(exc.reason).__name__}); inspect container DNS and CA certificates.") from None
