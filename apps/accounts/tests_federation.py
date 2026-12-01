from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import FederatedIdentity, User
from apps.accounts.federation import federation_is_configured


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
@override_settings(CROSS_SERVICE_LOGIN_ENABLED=True)
class SessionPresenceTests(SimpleTestCase):
    def test_cancellation_returns_to_the_frontend_and_cannot_be_replayed(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlsplit
        from rest_framework.exceptions import ValidationError
        from apps.accounts.federation import callback_response, STATE_COOKIE
        cache.clear()
        state = "cancelled-destination-flow"
        cache.set(f"federation:state:{state}", {"next": "/settings/security", "verifier": "never-exchanged"}, 300)
        request = SimpleNamespace(query_params={"state": state, "error": "access_denied"}, COOKIES={STATE_COOKIE: state})
        with patch("apps.accounts.federation.peer_config", return_value={"frontend_callback": "https://docs.crescentsphere.com/auth/messenger/callback"}), patch("apps.accounts.federation.requests.post") as exchange:
            response = callback_response(request)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(parse_qs(urlsplit(response.url).query), {"error": ["access_denied"], "next": ["/settings/security"]})
            self.assertEqual(response.cookies[STATE_COOKIE]["max-age"], 0)
            self.assertIsNone(cache.get(f"federation:state:{state}"))
            with self.assertRaises(ValidationError):
                callback_response(request)
            exchange.assert_not_called()

    def test_boolean_discovery_does_not_require_an_upstream_account_provider(self):
        from unittest.mock import patch
        from rest_framework.test import APIRequestFactory
        from apps.api.v1.views.auth import federation_session_account
        with patch("apps.api.v1.views.auth.federation_peer_origin", side_effect=RuntimeError("upstream disabled")):
            response = federation_session_account(APIRequestFactory().get("/?presence=1", HTTP_ORIGIN="https://keylang.crescentsphere.com"))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, {"signed_in": False})

    def test_presence_does_not_disclose_identity_and_rejects_untrusted_origins(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from rest_framework.test import APIRequestFactory, force_authenticate
        from apps.api.v1.views.auth import federation_session_account
        factory = APIRequestFactory()
        with patch("apps.api.v1.views.auth.federation_peer_origin", return_value="https://connect.crescentsphere.com"), patch("apps.api.v1.views.auth._has_active_browser_session", return_value=True):
            for origin in ("https://connect.crescentsphere.com", "https://mail.crescentsphere.com", "https://mailer.crescentsphere.com", "https://notes.crescentsphere.com", "https://keylang.crescentsphere.com"):
                for verified in (True, False):
                    request = factory.get("/?presence=1", HTTP_ORIGIN=origin)
                    force_authenticate(request, user=SimpleNamespace(pk=1, is_authenticated=True, created_via_federation=False, is_active=True, is_email_verified=verified))
                    response = federation_session_account(request)
                    self.assertEqual(response.data, {"signed_in": verified})
                    self.assertEqual(response["Access-Control-Allow-Origin"], origin)
                    self.assertEqual(response["Cache-Control"], "no-store, private")
            response = federation_session_account(factory.get("/?presence=1", HTTP_ORIGIN="https://attacker.example"))
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("Access-Control-Allow-Origin", response)
            response = federation_session_account(factory.get("/?presence=1", HTTP_ORIGIN="https://mail.crescentsphere.com"))
            self.assertEqual(response.data, {"signed_in": False})


@override_settings(CROSS_SERVICE_LOGIN_ENABLED=True)
class FederationProductionOriginTests(SimpleTestCase):
    @override_settings(
        APP_DOMAIN="docs.crescentsphere.com",
        FEDERATION_ENABLED=True,
        FEDERATION_PEER_AUTHORIZE_URL="https://crescentsphere.com/o/authorize/",
        FEDERATION_PEER_TOKEN_URL="https://crescentsphere.com/o/token/",
        FEDERATION_PEER_USERINFO_URL="https://crescentsphere.com/api/v1/accounts/federation/userinfo/",
        FEDERATION_PEER_CLIENT_ID="test-client",
        FEDERATION_PEER_CLIENT_SECRET="test-secret",
        FEDERATION_CALLBACK_URL="https://docs.crescentsphere.com/api/v1/auth/federation/callback/",
        FEDERATION_FRONTEND_CALLBACK_URL="https://docs.crescentsphere.com/auth/messenger/callback",
    )
    def test_retired_root_hostname_cannot_be_advertised_as_connect(self):
        self.assertFalse(federation_is_configured())

    @override_settings(
        APP_DOMAIN="notes.crescentsphere.com",
        FEDERATION_ENABLED=True,
        FEDERATION_PEER_AUTHORIZE_URL="https://crescentsphere.com/o/authorize/",
        FEDERATION_PEER_TOKEN_URL="https://crescentsphere.com/o/token/",
        FEDERATION_PEER_USERINFO_URL="https://crescentsphere.com/api/v1/accounts/federation/userinfo/",
        FEDERATION_PEER_CLIENT_ID="test-client",
        FEDERATION_PEER_CLIENT_SECRET="test-secret",
        FEDERATION_CALLBACK_URL="https://docs.crescentsphere.com/api/v1/auth/federation/callback/",
        FEDERATION_FRONTEND_CALLBACK_URL="https://docs.crescentsphere.com/auth/messenger/callback",
    )
    def test_legacy_app_domain_cannot_bypass_production_origin_checks(self):
        self.assertFalse(federation_is_configured())


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    FEDERATION_ENABLED=True,
    FEDERATION_PEER_PROVIDER="messenger",
    FEDERATION_PEER_AUTHORIZE_URL="https://connect.crescentsphere.com/o/authorize/",
    FEDERATION_PEER_TOKEN_URL="https://connect.crescentsphere.com/o/token/",
    FEDERATION_PEER_USERINFO_URL="https://connect.crescentsphere.com/api/v1/accounts/federation/userinfo/",
    FEDERATION_PEER_CLIENT_ID="test-client",
    FEDERATION_PEER_CLIENT_SECRET="test-secret",
    FEDERATION_CALLBACK_URL="https://docs.crescentsphere.com/api/v1/auth/federation/callback/",
    FEDERATION_FRONTEND_CALLBACK_URL="https://docs.crescentsphere.com/auth/messenger/callback",
)
@override_settings(CROSS_SERVICE_LOGIN_ENABLED=True)
class FederationAccountSafetyTests(APITestCase):
    def setUp(self):
        cache.clear()

    def test_first_federated_sign_in_records_creation_provenance(self):
        ticket = "first-import-ticket"
        cache.set(f"federation:ticket:{ticket}", {
            "provider": "messenger",
            "profile": {"sub": "first-import-source", "email": "first-import@example.com",
                        "email_verified": True, "name": "Imported account"},
        }, 300)
        response = self.client.post("/api/v1/auth/federation/complete/", {"ticket": ticket}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        imported = User.objects.get(email="first-import@example.com")
        self.assertTrue(imported.created_via_federation)
        self.assertTrue(FederatedIdentity.objects.filter(user=imported, subject="first-import-source").exists())

    def test_same_email_is_never_linked_without_local_authentication(self):
        user = User.objects.create_user(
            username="existing-user",
            email="owner@example.com",
            password="local-password-only",
        )
        ticket = "test-ticket"
        cache.set(
            f"federation:ticket:{ticket}",
            {
                "provider": "messenger",
                "profile": {
                    "sub": "messenger-subject-123",
                    "email": user.email,
                    "email_verified": True,
                    "name": "Existing User",
                },
            },
            300,
        )

        response = self.client.post(
            "/api/v1/auth/federation/complete/",
            {"ticket": ticket},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["code"], "local_account_link_required")
        self.assertFalse(FederatedIdentity.objects.filter(user=user).exists())
        self.assertIsNotNone(cache.get(f"federation:ticket:{ticket}"))

    def test_session_account_is_only_readable_by_configured_messenger_origin(self):
        user = User.objects.create_user(
            username="current-notes-user",
            email="current@example.com",
            password="local-password",
            is_email_verified=True,
        )
        self.client.force_login(user)
        from apps.accounts.services import create_account_session
        session = create_account_session(user=user)
        cookie = self.client.session
        cookie["account_mfa_sid"] = str(session.session_id)
        cookie.save()

        denied = self.client.get(
            "/api/v1/auth/federation/session-account/",
            HTTP_ORIGIN="https://attacker.example",
        )
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.assertNotIn("Access-Control-Allow-Origin", denied)

        allowed = self.client.get(
            "/api/v1/auth/federation/session-account/",
            HTTP_ORIGIN="https://connect.crescentsphere.com",
        )
        self.assertEqual(allowed.status_code, status.HTTP_200_OK)
        self.assertTrue(allowed.data["signed_in"])
        self.assertEqual(allowed.data["account"]["email"], user.email)
        self.assertEqual(allowed["Access-Control-Allow-Origin"], "https://connect.crescentsphere.com")
        self.assertEqual(allowed["Cache-Control"], "no-store, private")
