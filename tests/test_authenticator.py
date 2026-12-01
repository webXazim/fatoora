"""Shared authenticator regressions, exercised through real JWT/API views."""
from unittest.mock import patch
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, RequestFactory, override_settings
from rest_framework.test import APIClient

from apps.accounts import authenticator as mfa, models


class AuthenticatorTests(TestCase):
    def setUp(self):
        cache.clear()
        self.connect = hasattr(models, "UserSession")
        self.prefix = "/api/v1/accounts/mfa/" if self.connect else "/api/v1/auth/mfa/"
        self.login_url = "/api/v1/auth/token/"
        field = "email_verified" if self.connect else "is_email_verified"
        self.user = get_user_model().objects.create_user(username="mfa-owner", email="mfa@example.com", password="Strong-password-8472!", **{field: True})
        self.client = APIClient()
        if self.connect:
            response = self.client.post(self.login_url, {"username": self.user.username, "password": "Strong-password-8472!"}, format="json")
            self.tokens = response.data
        else:
            from apps.accounts.services import create_account_session
            from apps.api.v1.views.auth import _token_payload
            self.tokens = _token_payload(self.user, account_session=create_account_session(user=self.user))
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}")

    def enroll(self):
        setup = self.client.post(self.prefix + "setup/", {"current_password": "Strong-password-8472!"}, format="json")
        self.assertEqual(setup.status_code, 200)
        secret = setup.data["secret"]
        factor = models.AccountAuthenticator.objects.get(user=self.user)
        self.assertNotIn(secret, factor.pending_secret_encrypted)
        code = mfa.code_at(secret, int(mfa.timezone.now().timestamp()) // 30)
        self.setup_code = code
        enabled = self.client.post(self.prefix + "enable/", {"current_password": "Strong-password-8472!", "code": code}, format="json")
        self.assertEqual(enabled.status_code, 200)
        self.assertEqual(len(enabled.data["recovery_codes"]), 10)
        return secret, enabled.data["recovery_codes"]

    def begin(self):
        data = {"password": "Strong-password-8472!", "username" if self.connect else "email": self.user.username if self.connect else self.user.email}
        result = APIClient().post(self.login_url, data, format="json")
        self.assertIn(result.status_code, [200, 202])
        self.assertTrue(result.data["requires_mfa"])
        self.assertNotIn("access", result.data)
        return result.data["challenge_token"]

    def test_rfc6238_code_vector(self):
        self.assertEqual(mfa.code_at("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 1), "287082")

    def test_mutation_cannot_restore_a_session_revoked_after_authentication(self):
        # Force authentication represents an actor accepted just before the
        # device was revoked; the view must recheck authority under its lock.
        sid = self.tokens["session_id"]
        sessions = models.UserSession.objects.filter(pk=sid) if self.connect else models.AccountSession.objects.filter(session_id=sid)
        sessions.update(revoked_at=mfa.timezone.now())
        client = APIClient()
        client.force_authenticate(user=self.user, token={"session_id" if self.connect else "sid": sid})
        self.assertEqual(client.post(self.prefix + "setup/", {"current_password": "Strong-password-8472!"}, format="json").status_code, 401)
        password_url = "/api/v1/accounts/password/change/" if self.connect else "/api/v1/auth/change-password/"
        self.assertEqual(client.post(password_url, {"current_password": "Strong-password-8472!", "new_password": "New-password-8472!"}, format="json").status_code, 401)
        self.assertIsNotNone(sessions.first().revoked_at)
        self.assertFalse(models.AccountAuthenticator.objects.filter(user=self.user).exists())

    def test_federation_ticket_consumption_rejects_concurrent_or_late_replay(self):
        from apps.accounts.federation import get_ticket, consume_ticket
        from rest_framework.exceptions import NotFound
        cache.set("federation:ticket:qa-one-use", {"provider": "messenger", "profile": {"sub": "qa"}}, 300)
        self.assertEqual(get_ticket("qa-one-use")["profile"]["sub"], "qa")
        consume_ticket("qa-one-use")
        with self.assertRaises(NotFound):
            consume_ticket("qa-one-use")
        with self.assertRaises(NotFound):
            get_ticket("qa-one-use")

    @override_settings(CROSS_SERVICE_LOGIN_ENABLED=True)
    def test_existing_email_link_requires_registered_current_factor_proof(self):
        self.enroll()
        url = "/api/v1/accounts/federation/complete/" if self.connect else "/api/v1/auth/federation/complete/"
        payload = {"provider": "notes" if self.connect else "messenger", "profile": {"sub": "qa-link-owner", "email": self.user.email, "email_verified": True}}
        cache.set("federation:ticket:qa-link", payload, 300)
        self.assertEqual(APIClient().post(url, {"ticket": "qa-link"}, format="json").status_code, 409)
        unproved = APIClient()
        unproved.force_authenticate(user=self.user)
        self.assertEqual(unproved.post(url, {"ticket": "qa-link"}, format="json").status_code, 409)
        self.assertFalse(models.FederatedIdentity.objects.filter(user=self.user).exists())
        result = self.client.post(url, {"ticket": "qa-link"}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertTrue(models.FederatedIdentity.objects.filter(user=self.user).exists())
        self.assertEqual(self.client.post(url, {"ticket": "qa-link"}, format="json").status_code, 404)

    def test_factor_key_is_independent_of_session_signing_secret(self):
        with override_settings(AUTH_MFA_ENCRYPTION_KEY="dedicated-test-factor-key-8472-000000", SECRET_KEY="old-session-key"):
            encrypted = mfa.cipher().encrypt(b"private-factor")
        with override_settings(AUTH_MFA_ENCRYPTION_KEY="dedicated-test-factor-key-8472-000000", SECRET_KEY="new-session-key"):
            self.assertEqual(mfa.cipher().decrypt(encrypted), b"private-factor")

    def test_regeneration_retires_old_codes_and_disable_requires_both_credentials(self):
        _, codes = self.enroll()
        response = self.client.post(self.prefix + "recovery/", {"current_password": "wrong", "code": codes[0]}, format="json")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(self.prefix + "recovery/", {"current_password": "Strong-password-8472!", "code": codes[0]}, format="json")
        self.assertEqual(response.status_code, 200)
        new_codes = response.data["recovery_codes"]
        self.assertEqual(len(new_codes), 10)
        response = self.client.post(self.prefix + "disable/", {"current_password": "Strong-password-8472!", "code": codes[1]}, format="json")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(self.prefix + "disable/", {"current_password": "Strong-password-8472!", "code": new_codes[0]}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.client.get(self.prefix + "status/").data["enabled"])
        self.assertFalse(models.AccountAuthenticator.objects.filter(user=self.user).exists())

    def test_cookie_consent_requires_registered_factor_proof(self):
        if not self.connect:
            return  # Docs' production cookie-consent regression covers this path.
        self.enroll()
        from config.middleware import AccountFactorMiddleware
        request = RequestFactory().get("/o/authorize/")
        request.user = self.user
        request.resolver_match = SimpleNamespace(namespace="oauth2_provider")
        request.session = {}
        guard = AccountFactorMiddleware(lambda _: None)
        self.assertEqual(guard.process_view(request, None, [], {}).status_code, 302)

        session = models.UserSession.objects.get(pk=self.tokens["session_id"])
        request.session["account_mfa_sid"] = str(session.pk)
        self.assertIsNone(guard.process_view(request, None, [], {}))
        session.revoked_at = mfa.timezone.now()
        session.save(update_fields=["revoked_at"])
        self.assertEqual(guard.process_view(request, None, [], {}).status_code, 302)

    def test_oauth_code_is_consumed_atomically_and_recovery_retires_grants(self):
        from datetime import timedelta
        from oauthlib.oauth2 import InvalidGrantError
        from oauth2_provider.models import get_application_model, get_grant_model, get_access_token_model
        from apps.accounts.oauth_validator import AccountOAuthValidator
        Application = get_application_model()
        app = Application.objects.create(name="QA peer", client_id="qa-client", client_secret="qa-secret", client_type=Application.CLIENT_CONFIDENTIAL, authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE, redirect_uris="https://peer.example.test/callback")
        grant = get_grant_model().objects.create(user=self.user, application=app, code="qa-code", expires=mfa.timezone.now()+timedelta(minutes=1), redirect_uri="https://peer.example.test/callback", scope="email profile", code_challenge="x"*43, code_challenge_method="S256")
        from oauthlib.common import Request
        request = Request("https://provider.example.test/o/token/", http_method="POST", body="grant_type=authorization_code&code=qa-code")
        request.user = self.user
        request.client = app
        request.scopes = ["email", "profile"]
        validator = AccountOAuthValidator()
        validator.save_bearer_token({"access_token":"qa-access-1","scope":"email profile","expires_in":300},request)
        validator.invalidate_authorization_code(app.client_id, "qa-code", request)
        with self.assertRaises(InvalidGrantError):
            validator.invalidate_authorization_code(app.client_id, "qa-code", request)
        self.assertFalse(get_grant_model().objects.filter(pk=grant.pk).exists())
        with self.assertRaises(InvalidGrantError):
            validator.save_bearer_token({"access_token":"qa-access-2","scope":"email profile","expires_in":300},request)
        self.assertEqual(get_access_token_model().objects.filter(user=self.user).count(),1)
        get_grant_model().objects.create(user=self.user, application=app, code="qa-code-2", expires=mfa.timezone.now()+timedelta(minutes=1), redirect_uri="https://peer.example.test/callback", scope="email profile")
        self.enroll()
        self.assertFalse(get_grant_model().objects.filter(user=self.user).exists())
        self.assertFalse(get_access_token_model().objects.filter(user=self.user).exists())

    def test_real_oauth_token_view_completes_pkce_and_rejects_replay(self):
        import base64, hashlib, json
        from datetime import timedelta
        from oauth2_provider.models import get_application_model, get_grant_model
        from oauth2_provider.views import TokenView
        Application = get_application_model()
        app = Application.objects.create(name="QA actual token view", client_id="qa-view-client", client_secret="qa-view-secret", client_type=Application.CLIENT_CONFIDENTIAL, authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE, redirect_uris="https://peer.example.test/callback")
        verifier = "v" * 43
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        get_grant_model().objects.create(user=self.user, application=app, code="qa-view-code", expires=mfa.timezone.now()+timedelta(minutes=1), redirect_uri="https://peer.example.test/callback", scope="email profile", code_challenge=challenge, code_challenge_method="S256")
        data = {"grant_type": "authorization_code", "code": "qa-view-code", "redirect_uri": "https://peer.example.test/callback", "client_id": app.client_id, "client_secret": "qa-view-secret", "code_verifier": verifier}
        from urllib.parse import urlencode
        view = TokenView.as_view()
        response = view(RequestFactory().post("/o/token/", urlencode(data), content_type="application/x-www-form-urlencoded"))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("access_token", json.loads(response.content))
        replay = view(RequestFactory().post("/o/token/", urlencode(data), content_type="application/x-www-form-urlencoded"))
        self.assertEqual(replay.status_code, 400, replay.content)

    def test_setup_requires_primary_password_and_encryption(self):
        self.assertEqual(self.client.post(self.prefix + "setup/", {}, format="json").status_code, 400)
        secret, codes = self.enroll()
        factor = models.AccountAuthenticator.objects.get(user=self.user)
        self.assertNotIn(secret, factor.secret_encrypted)
        self.assertNotIn(codes[0].replace("-", ""), str(factor.recovery_hashes))
        self.assertTrue(self.client.get(self.prefix + "status/").data["enabled"])

    def test_recovery_login_creates_session_once_and_code_cannot_replay(self):
        _, codes = self.enroll()
        challenge = self.begin()
        body = {"challenge_token": challenge, "code": codes[0]}
        result = APIClient().post(self.prefix + "login/", body, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertIn("access", result.data)
        self.assertEqual(APIClient().post(self.prefix + "login/", body, format="json").status_code, 400)
        second = self.begin()
        self.assertEqual(APIClient().post(self.prefix + "login/", {**body, "challenge_token": second}, format="json").status_code, 400)
        self.assertEqual(len(models.AccountAuthenticator.objects.get(user=self.user).recovery_hashes), 9)

    def test_totp_replay_and_five_wrong_attempts_are_rejected(self):
        secret, codes = self.enroll()
        challenge = self.begin()
        code = self.setup_code
        client = APIClient()
        self.assertEqual(client.post(self.prefix + "login/", {"challenge_token": challenge, "code": code}, format="json").status_code, 400)
        for _ in range(4):
            self.assertEqual(client.post(self.prefix + "login/", {"challenge_token": challenge, "code": "invalid"}, format="json").status_code, 400)
        stored = models.AccountMfaChallenge.objects.get(token_hash=mfa.digest(challenge))
        self.assertEqual(stored.attempts, 5)
        self.assertIsNotNone(stored.used_at)
        self.assertEqual(client.post(self.prefix + "login/", {"challenge_token": challenge, "code": codes[0]}, format="json").status_code, 400)

    def test_ticket_is_invalid_after_password_change_and_different_browser(self):
        _, codes = self.enroll()
        challenge = self.begin()
        result = APIClient(HTTP_USER_AGENT="different-browser").post(self.prefix + "login/", {"challenge_token": challenge, "code": codes[0]}, format="json")
        self.assertEqual(result.status_code, 400)
        self.user.set_password("Changed-password-8472!")
        self.user.save(update_fields=["password"])
        result = APIClient().post(self.prefix + "login/", {"challenge_token": challenge, "code": codes[0]}, format="json")
        self.assertEqual(result.status_code, 400)
        self.assertEqual(len(models.AccountAuthenticator.objects.get(user=self.user).recovery_hashes), 10)
