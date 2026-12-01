import json
import os
import socket
import ssl
import unittest
from io import BytesIO, StringIO
from urllib.error import HTTPError, URLError
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.management.base import CommandError
from django.test import override_settings

from config.mailer_email_backend import MailerAPIError, MailerEmailBackend


if not settings.configured:
    settings.configure(DEFAULT_CHARSET="utf-8")


@patch.dict(os.environ, {
    "CS_MAILER_API_URL": "https://mailer.crescentsphere.com/api/v1/emails",
    "CS_MAILER_API_KEY": "cs_live_test_only",
})
class MailerEmailBackendTests(unittest.TestCase):
    @patch("config.mailer_email_backend.urlopen")
    def test_sends_html_reply_to_and_attachment(self, open_url):
        response = MagicMock()
        response.status = 202
        response.read.return_value = b'{"data":{"id":"accepted-id","status":"queued"}}'
        open_url.return_value.__enter__.return_value = response
        message = EmailMultiAlternatives(
            "Receipt", "Plain body", "notes@crescentsphere.com",
            ["reader@example.org"], reply_to=["support@crescentsphere.com"],
            headers={"Message-ID": "<receipt-1@crescentsphere.com>"},
        )
        message.attach_alternative("<p>HTML body</p>", "text/html")
        message.attach("receipt.pdf", b"PDF", "application/pdf")

        self.assertEqual(MailerEmailBackend().send_messages([message]), 1)
        request = open_url.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload["environment"], "production")
        self.assertEqual(payload["from"], "CS Fatoora <notes@crescentsphere.com>")
        self.assertEqual(payload["html"], "<p>HTML body</p>")
        self.assertEqual(payload["reply_to"], "support@crescentsphere.com")
        self.assertEqual(payload["attachments"][0]["content"], "UERG")
        self.assertTrue(request.get_header("Idempotency-key"))


    @patch("config.mailer_email_backend.urlopen")
    def test_surfaces_structured_mailer_rejection(self, open_url):
        open_url.side_effect = HTTPError(
            "https://mailer.crescentsphere.com/api/v1/emails",
            400,
            "Bad Request",
            hdrs=None,
            fp=BytesIO(b'{"code":"sender_domain_unverified","message":"The sender domain is not verified for this workspace"}'),
        )
        message = EmailMultiAlternatives(
            "Verify", "Body", "notes@crescentsphere.com", ["reader@example.org"]
        )

        with self.assertRaises(MailerAPIError) as raised:
            MailerEmailBackend().send_messages([message])

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.code, "sender_domain_unverified")
        self.assertIn("sender domain is not verified", str(raised.exception))

    def test_rejects_custom_headers_before_sending(self):
        message = EmailMultiAlternatives(
            "Subject", "Body", "notes@crescentsphere.com",
            ["reader@example.org"], headers={"X-Custom": "value"},
        )
        with self.assertRaisesRegex(ValueError, "custom email headers"):
            MailerEmailBackend().send_messages([message])

    @patch("config.mailer_email_backend.urlopen")
    def test_classifies_network_failures_without_exposing_exception_text(self, open_url):
        message = EmailMultiAlternatives("Verify", "Private code", "notes@crescentsphere.com", ["reader@example.org"])
        for reason, expected in [
            (ssl.SSLCertVerificationError("private TLS detail"), "mailer_tls_error"),
            (socket.gaierror("private DNS detail"), "mailer_dns_error"),
            (TimeoutError("private timeout detail"), "mailer_timeout"),
        ]:
            with self.subTest(code=expected):
                open_url.side_effect = URLError(reason)
                with self.assertRaises(MailerAPIError) as raised:
                    MailerEmailBackend().send_messages([message])
                self.assertEqual(raised.exception.code, expected)
                self.assertNotIn("private", str(raised.exception))

    @patch("config.mailer_email_backend.urlopen", side_effect=TimeoutError("private timeout detail"))
    def test_classifies_a_direct_socket_timeout(self, _open_url):
        message = EmailMultiAlternatives("Verify", "Private code", "notes@crescentsphere.com", ["reader@example.org"])
        with self.assertRaises(MailerAPIError) as raised:
            MailerEmailBackend().send_messages([message])
        self.assertEqual(raised.exception.code, "mailer_timeout")
        self.assertNotIn("private", str(raised.exception))

    @override_settings(EMAIL_BACKEND="config.mailer_email_backend.MailerEmailBackend", DEFAULT_FROM_EMAIL="CS Fatoora <notes@crescentsphere.com>")
    @patch("apps.accounts.management.commands.check_account_email.urlopen")
    def test_connection_probe_never_supplies_a_recipient_or_exposes_the_key(self, open_url):
        from apps.accounts.management.commands.check_account_email import Command
        open_url.side_effect = HTTPError("https://mailer.crescentsphere.com/api/v1/emails", 400, "Bad Request", None,
            BytesIO(b'{"code":"invalid_recipients","message":"Provide between 1 and 50 recipients"}'))
        output = StringIO()
        Command(stdout=output).handle()
        payload = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(payload["to"], [])
        self.assertNotIn("cc", payload)
        self.assertNotIn("bcc", payload)
        self.assertIn("PASS", output.getvalue())
        self.assertNotIn("cs_live_test_only", output.getvalue())

    @override_settings(EMAIL_BACKEND="config.mailer_email_backend.MailerEmailBackend", DEFAULT_FROM_EMAIL="CS Fatoora <notes@crescentsphere.com>")
    @patch("apps.accounts.management.commands.check_account_email.urlopen")
    def test_connection_probe_reports_invalid_sending_credentials(self, open_url):
        from apps.accounts.management.commands.check_account_email import Command
        open_url.side_effect = HTTPError("https://mailer.crescentsphere.com/api/v1/emails", 401, "Unauthorized", None,
            BytesIO(b'{"code":"invalid_api_key","message":"Valid sending key required"}'))
        with self.assertRaisesRegex(CommandError, "HTTP 401, code=invalid_api_key"):
            Command(stdout=StringIO()).handle()


if __name__ == "__main__":
    unittest.main()
