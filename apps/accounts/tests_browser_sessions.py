"""Browser discovery must end with the application's tracked sign-in session."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts import models


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
@override_settings(CROSS_SERVICE_LOGIN_ENABLED=True)
class BrowserSessionTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        if not hasattr(models, "UserSession"):
            from django.apps import apps
            from importlib import import_module
            import_module("apps.billing.migrations.0005_generic_billing_domain_foundation").seed_generic_catalog(apps, None)

    def setUp(self):
        cache.clear()
        self.connect = hasattr(models, "UserSession")
        verified = "email_verified" if self.connect else "is_email_verified"
        self.user = get_user_model().objects.create_user(
            username="browser-owner", email="browser@example.com", password="Strong-password-8472!", **{verified: True},
        )
        self.presence_url = "/api/v1/accounts/federation/session-account/?presence=1" if self.connect else "/api/v1/auth/federation/session-account/?presence=1"
        self.logout_url = "/api/v1/accounts/browser-session/logout/" if self.connect else "/api/v1/auth/browser-session/logout/"
        payload = {"username" if self.connect else "email": self.user.username if self.connect else self.user.email, "password": "Strong-password-8472!"}
        response = self.client.post("/api/v1/auth/token/", payload, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.tokens = response.data
        self.sessions = models.UserSession.objects.filter(user=self.user) if self.connect else models.AccountSession.objects.filter(user=self.user)
        self.session = self.sessions.get()

    def presence(self):
        response = self.client.get(self.presence_url, HTTP_ORIGIN="https://mail.crescentsphere.com")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store, private")
        self.assertEqual(set(response.data), {"signed_in"})
        return response.data["signed_in"]

    def test_native_sign_in_is_detected_and_logout_clears_cookie_and_app_session(self):
        self.assertTrue(self.presence())
        self.client.credentials(HTTP_AUTHORIZATION="Bearer expired-or-invalid")
        self.assertEqual(self.client.post(self.logout_url).status_code, 200)
        self.client.credentials()
        self.assertFalse(self.presence())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.session.refresh_from_db()
        self.assertIsNotNone(self.session.revoked_at)
        self.assertEqual(self.client.post(self.logout_url).status_code, 200)

    def test_imported_account_is_not_a_second_sign_in_provider(self):
        self.user.created_via_federation = True
        self.user.save(update_fields=["created_via_federation"])
        # Even a local password login must not change where the account began.
        self.assertFalse(self.presence())
        identity = models.FederatedIdentity.objects.create(
            user=self.user, provider="connect" if not self.connect else "keylang",
            subject="original-account", email_at_link=self.user.email,
        )
        identity.delete()
        self.assertFalse(self.presence(), "unlinking must not turn an import into an original account")

    def test_legacy_backfill_preserves_native_accounts_with_optional_links(self):
        from django.apps import apps
        from django.db import connection
        from importlib import import_module
        from types import SimpleNamespace

        models.FederatedIdentity.objects.create(
            user=self.user, provider="connect" if not self.connect else "keylang",
            subject="legacy-native-link", email_at_link=self.user.email,
        )
        imported = get_user_model().objects.create_user(
            username="legacy-import", email="legacy-import@example.com", password=None,
        )
        models.FederatedIdentity.objects.create(
            user=imported, provider="connect" if not self.connect else "keylang",
            subject="legacy-import-source", email_at_link=imported.email,
        )
        import_module(f"apps.accounts.migrations.{'0014' if self.connect else '0018'}_user_creation_provenance").backfill_imported_accounts(
            apps, SimpleNamespace(connection=connection),
        )
        self.user.refresh_from_db()
        imported.refresh_from_db()
        self.assertFalse(self.user.created_via_federation)
        self.assertTrue(imported.created_via_federation)

    def test_linking_a_native_account_does_not_hide_its_original_service(self):
        models.FederatedIdentity.objects.create(
            user=self.user, provider="connect" if not self.connect else "keylang",
            subject="linked-native-account", email_at_link=self.user.email,
        )
        self.assertTrue(self.presence())

    def test_revoked_app_session_cannot_be_advertised_by_a_leftover_cookie(self):
        self.sessions.update(revoked_at=timezone.now())
        self.assertFalse(self.presence())

    def test_expired_app_session_cannot_be_advertised_by_a_leftover_cookie(self):
        if self.connect:
            self.sessions.update(expires_at=timezone.now() - timedelta(seconds=1))
        else:
            self.sessions.update(created_at=timezone.now() - timedelta(days=8))
        self.assertFalse(self.presence())

    def test_legacy_unbound_cookie_does_not_advertise_an_account(self):
        cookie = self.client.session
        cookie.pop("account_mfa_sid", None)
        cookie.save()
        self.assertFalse(self.presence())
        self.assertEqual(self.client.post(self.logout_url).status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_wrong_session_binding_cannot_advertise_or_revoke_another_account(self):
        verified = "email_verified" if self.connect else "is_email_verified"
        other = get_user_model().objects.create_user(username="other-owner", email="other@example.com", **{verified: True})
        if self.connect:
            foreign = models.UserSession.objects.create(user=other, refresh_jti="other-refresh", expires_at=timezone.now() + timedelta(days=1))
            sid = foreign.pk
        else:
            foreign = models.AccountSession.objects.create(user=other)
            sid = foreign.session_id
        cookie = self.client.session
        cookie["account_mfa_sid"] = str(sid)
        cookie.save()
        self.assertFalse(self.presence())
        self.assertEqual(self.client.post(self.logout_url).status_code, 200)
        foreign.refresh_from_db()
        self.assertIsNone(foreign.revoked_at)

    def test_factor_enabled_after_sign_in_requires_verified_session_proof(self):
        models.AccountAuthenticator.objects.create(user=self.user, enabled_at=timezone.now())
        self.assertFalse(self.presence())
        if self.connect:
            self.sessions.update(mfa_verified=True)
        else:
            self.sessions.update(metadata={"mfa_verified": True})
        self.assertTrue(self.presence())

    def test_browser_logout_revokes_only_its_bound_session(self):
        if self.connect:
            other = models.UserSession.objects.create(user=self.user, refresh_jti="other-device", expires_at=timezone.now() + timedelta(days=1))
        else:
            other = models.AccountSession.objects.create(user=self.user)
        self.assertEqual(self.client.post(self.logout_url).status_code, 200)
        other.refresh_from_db()
        self.assertIsNone(other.revoked_at)

    @property
    def sync_url(self):
        return self.logout_url.replace("logout/", "sync/")

    def sync_with_access(self):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}")
        response = self.client.post(self.sync_url)
        self.client.credentials()
        return response

    def test_active_app_with_missing_cookie_recovers_discovery_without_signing_in_again(self):
        self.client.cookies.clear()
        self.assertFalse(self.presence())
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}")
        self.assertEqual(self.client.get("/api/v1/users/me/").status_code, 200)
        self.client.credentials()
        self.assertFalse(self.presence(), "app auth alone does not supply the discovery cookie")
        self.assertEqual(self.sync_with_access().status_code, 200)
        self.assertTrue(self.presence())
        self.assertEqual(self.sessions.count(), 1, "sync binds the existing session, never creates a new one")
        self.assertEqual(self.client.session["account_mfa_sid"], str(self.session.pk if self.connect else self.session.session_id))
        self.assertEqual(self.client.post(self.logout_url).status_code, 200)
        self.assertEqual(self.sync_with_access().status_code, 401, "logout cannot be undone with an old token")
        self.assertFalse(self.presence())

    def test_refresh_restores_a_missing_discovery_cookie(self):
        self.client.cookies.clear()
        self.assertFalse(self.presence())
        response = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.tokens["refresh"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(self.presence())
        self.assertEqual(self.sessions.count(), 1)
        # Rotated tokens retain the original session's revocation boundary.
        self.client.post(self.logout_url)
        self.assertEqual(self.client.post("/api/v1/auth/token/refresh/", {"refresh": response.data["refresh"]}, format="json").status_code, 401)

    def test_legacy_cookie_recovers_only_with_valid_app_token(self):
        cookie = self.client.session
        cookie.pop("account_mfa_sid", None)
        cookie.save()
        self.assertFalse(self.presence())
        self.assertEqual(self.client.post(self.sync_url).status_code, 401)
        self.assertEqual(self.sync_with_access().status_code, 200)
        self.assertTrue(self.presence())

    def test_cookie_alone_cannot_synchronize_an_app_session(self):
        self.assertTrue(self.presence())
        self.assertEqual(self.client.post(self.sync_url).status_code, 401)

    def test_invalid_token_cannot_create_a_discovery_cookie(self):
        self.client.cookies.clear()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid-token")
        self.assertEqual(self.client.post(self.sync_url).status_code, 401)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_revoked_session_cannot_recover_a_discovery_cookie(self):
        self.client.cookies.clear()
        self.sessions.update(revoked_at=timezone.now())
        self.assertEqual(self.sync_with_access().status_code, 401)
        response = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.tokens["refresh"]}, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertFalse(self.presence())

    def test_expired_session_cannot_recover_a_discovery_cookie(self):
        self.client.cookies.clear()
        if self.connect:
            self.sessions.update(expires_at=timezone.now() - timedelta(seconds=1))
        else:
            self.sessions.update(created_at=timezone.now() - timedelta(days=8))
        self.assertEqual(self.sync_with_access().status_code, 401)
        self.assertFalse(self.presence())

    def test_sync_cannot_bypass_newly_enabled_mfa(self):
        self.client.cookies.clear()
        models.AccountAuthenticator.objects.create(user=self.user, enabled_at=timezone.now())
        self.assertEqual(self.sync_with_access().status_code, 401)
        self.assertFalse(self.presence())
        if self.connect:
            self.sessions.update(mfa_verified=True)
        else:
            self.sessions.update(metadata={"mfa_verified": True})
        self.assertEqual(self.sync_with_access().status_code, 200)
        self.assertTrue(self.presence())

    def test_sync_does_not_advertise_an_unverified_email(self):
        verified = "email_verified" if self.connect else "is_email_verified"
        get_user_model().objects.filter(pk=self.user.pk).update(**{verified: False})
        self.client.cookies.clear()
        self.assertEqual(self.sync_with_access().status_code, 200)
        self.assertFalse(self.presence())

    def test_sync_replaces_another_cookie_identity_with_the_validated_app_identity(self):
        verified = "email_verified" if self.connect else "is_email_verified"
        other = get_user_model().objects.create_user(username="other-cookie", email="other-cookie@example.com", **{verified: True})
        self.client.force_login(other)
        self.assertEqual(self.sync_with_access().status_code, 200)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertTrue(self.presence())

    def test_sync_does_not_rotate_an_already_matching_cookie(self):
        key = self.client.session.session_key
        self.assertEqual(self.sync_with_access().status_code, 200)
        self.assertEqual(self.client.session.session_key, key)
        self.assertEqual(self.sessions.count(), 1)

    def test_presence_is_available_to_each_of_the_five_sister_services(self):
        current = "connect" if self.connect else "docs"
        for service in ("connect", "docs", "mail", "mailer", "notes", "keylang"):
            if service == current:
                continue
            origin = f"https://{service}.crescentsphere.com"
            response = self.client.get(self.presence_url, HTTP_ORIGIN=origin)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.data["signed_in"], service)
            self.assertEqual(response["Access-Control-Allow-Origin"], origin)
            self.assertEqual(response["Access-Control-Allow-Credentials"], "true")

    def test_form_refresh_cannot_create_a_browser_login(self):
        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.tokens["refresh"]}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(self.presence())

    def test_cross_origin_refresh_cannot_create_a_browser_login(self):
        self.client.cookies.clear()
        response = self.client.post("/api/v1/auth/token/refresh/", {"refresh": self.tokens["refresh"]}, format="json", HTTP_ORIGIN="https://untrusted.example")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(self.presence())
