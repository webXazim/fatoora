from unittest.mock import Mock
from django.http import JsonResponse
from django.test import Client, RequestFactory, SimpleTestCase, override_settings
from apps.accounts.cross_service_login import CrossServiceLoginMiddleware


@override_settings(CROSS_SERVICE_LOGIN_ENABLED=False, FEDERATION_ENABLED=True)
class CrossServiceLoginDisabledTests(SimpleTestCase):
    def test_all_cross_login_entry_points_are_blocked_with_old_configuration_enabled(self):
        client = Client()
        for prefix in ("/api/v1/accounts/federation", "/api/v1/auth/federation", "/api/v1/federation"):
            for action in ("start", "callback", "complete", "userinfo", "disconnect"):
                for method in ("get", "post"):
                    with self.subTest(prefix=prefix, action=action, method=method):
                        response = getattr(client, method)(prefix + "/" + action + "/", {"code": "old-code", "ticket": "old-ticket"})
                        self.assertEqual(response.status_code, 503)
                        self.assertEqual(response.json()["code"], "cross_service_login_disabled")
                        self.assertEqual(response["Cache-Control"], "no-store, private")
            self.assertEqual(client.get(prefix + "/status/").json()["enabled"], False)
            self.assertEqual(client.get(prefix + "/session-account/?presence=1").json(), {"signed_in": False})
        for path in ("/o/authorize/", "/o/token/", "/o/revoke_token/", "/oauth/authorize/"):
            for method in ("get", "post"):
                self.assertEqual(getattr(client, method)(path).status_code, 503)

    def test_native_routes_continue_through_the_policy(self):
        handler = Mock(return_value=JsonResponse({"native": True}))
        gate = CrossServiceLoginMiddleware(handler)
        for path in ("/api/v1/auth/token/", "/api/v1/auth/passwordless/confirm/", "/api/v1/accounts/mfa/verify/", "/login", "/admin/"):
            response = gate(RequestFactory().post(path))
            self.assertEqual(response.content, b'{"native": true}')
        self.assertEqual(handler.call_count, 5)

    @override_settings(CROSS_SERVICE_LOGIN_ENABLED=True)
    def test_restoration_is_an_explicit_policy_change(self):
        handler = Mock(return_value=JsonResponse({"restored": True}))
        CrossServiceLoginMiddleware(handler)(RequestFactory().post("/o/token/"))
        handler.assert_called_once()
