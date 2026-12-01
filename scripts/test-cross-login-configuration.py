#!/usr/bin/env python3
"""Regression checks for URL repair and four-service public readiness."""
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("readiness", ROOT / "check-cross-login-production.py")
readiness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(readiness)


class CrossLoginConfigurationTests(unittest.TestCase):
    def test_url_repair_updates_duplicates_and_preserves_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = Path(temporary) / ".env.production"
            env.write_text(
                "FEDERATION_ENABLED=False\n"
                "FEDERATION_PEER_CLIENT_ID=keep-client\n"
                "FEDERATION_PEER_CLIENT_SECRET=keep-secret\n"
                "OIDC_RSA_PRIVATE_KEY=keep-key\n"
                "FEDERATION_PEER_AUTHORIZE_URL=https://crescentsphere.com/o/authorize/\n"
                "FEDERATION_PEER_AUTHORIZE_URL=https://old.example/o/authorize/\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, str(ROOT / "configure-federation.py"), "--env-file", str(env), "--repair-urls"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            content = env.read_text(encoding="utf-8")
            self.assertEqual(content.count("FEDERATION_PEER_AUTHORIZE_URL=https://connect.crescentsphere.com/o/authorize/"), 2)
            for preserved in ("FEDERATION_ENABLED=False", "FEDERATION_PEER_CLIENT_ID=keep-client", "FEDERATION_PEER_CLIENT_SECRET=keep-secret", "OIDC_RSA_PRIVATE_KEY=keep-key"):
                self.assertIn(preserved, content)
            self.assertNotIn("keep-secret", result.stdout)
            self.assertNotIn("keep-key", result.stdout)
            self.assertIn("FEDERATION_CALLBACK_URL=https://docs.crescentsphere.com/api/v1/auth/federation/callback/", content)
            self.assertEqual(len(list(Path(temporary).glob("*.bak"))), 1)

    def responses(self):
        return {
            "https://docs.crescentsphere.com/api/v1/auth/federation/status/": {"enabled": True, "session_account_url": "https://connect.crescentsphere.com/api/v1/accounts/federation/session-account/"},
            "https://connect.crescentsphere.com/api/v1/accounts/federation/status/": {"enabled": True, "providers": {"notes": True, "mail": True, "mailer": True}, "session_account_url": "https://docs.crescentsphere.com/api/v1/auth/federation/session-account/"},
            "https://connect.crescentsphere.com/api/v1/accounts/federation/session-account/": {"signed_in": False},
            "https://docs.crescentsphere.com/api/v1/auth/federation/session-account/": {"signed_in": False},
            "https://mail.crescentsphere.com/api/auth/connect/config": {"enabled": True, "client_id": "mail-client", "authorize_url": "https://connect.crescentsphere.com/o/authorize/", "redirect_uri": "https://mail.crescentsphere.com/auth/connect/callback"},
            "https://mailer.crescentsphere.com/api/v1/auth/connect/config": {"data": {"enabled": True, "clientId": "mailer-client", "authorizeUrl": "https://connect.crescentsphere.com/o/authorize/", "redirectUri": "https://mailer.crescentsphere.com/auth/connect/callback"}},
        }

    def run_readiness(self, responses):
        with patch.object(readiness, "public_json", side_effect=lambda url, **kwargs: responses[url]), patch.object(sys, "argv", ["check"]), contextlib.redirect_stdout(io.StringIO()):
            return readiness.main()

    def test_all_four_services_are_required(self):
        responses = self.responses()
        self.assertEqual(self.run_readiness(responses), 0)
        responses["https://mailer.crescentsphere.com/api/v1/auth/connect/config"]["data"]["enabled"] = False
        self.assertEqual(self.run_readiness(responses), 1)

    def test_retired_peer_is_rejected(self):
        responses = self.responses()
        responses["https://docs.crescentsphere.com/api/v1/auth/federation/status/"]["session_account_url"] = "https://crescentsphere.com/api/v1/accounts/federation/session-account/"
        self.assertEqual(self.run_readiness(responses), 1)

    def test_missing_source_provider_is_rejected(self):
        responses = self.responses()
        responses["https://connect.crescentsphere.com/api/v1/accounts/federation/status/"]["providers"]["mail"] = False
        self.assertEqual(self.run_readiness(responses), 1)


if __name__ == "__main__":
    unittest.main()
