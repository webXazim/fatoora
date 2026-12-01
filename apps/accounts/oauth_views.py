import re
from urllib.parse import urlsplit

from oauth2_provider.exceptions import OAuthToolkitError
from oauth2_provider.models import get_application_model
from oauth2_provider.views import AuthorizationView

from apps.accounts.models import FederationConsent


class RememberedConsentAuthorizationView(AuthorizationView):
    """Reuse a user's prior approval only for the same client and scopes."""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        application = context.get("application")
        name = str(getattr(application, "name", ""))
        # Provisioning suffixes are internal identifiers, never product branding.
        context["application_display_name"] = re.sub(
            r"^(CS (?:Docs|Connect|Mail|Mailer|Notes|KeyLang)) \d{8}T\d{6}Z$", r"\1", name
        )
        # Brand only a validated client callback; application names are arbitrary.
        services = {key: f"CS {label}" for key, label in (
            ("connect", "Connect"), ("docs", "Docs"), ("mail", "Mail"),
            ("mailer", "Mailer"), ("notes", "Notes"), ("keylang", "KeyLang"),
        )}
        callback = urlsplit(str(self.request.GET.get("redirect_uri", "")))
        service = callback.hostname.split(".")[0] if callback.hostname else ""
        if (application and callback.scheme == "https" and callback.netloc == f"{service}.crescentsphere.com"
                and service in services and callback.geturl() in application.redirect_uris.split()):
            context["application_display_name"] = services[service]
            context["application_logo"] = f"/auth-assets/{service}.svg"
        return context

    def get(self, request, *args, **kwargs):
        force_consent = request.GET.get("prompt") == "consent" or request.GET.get("approval_prompt") == "force"
        if request.user.is_authenticated and not force_consent:
            try:
                scopes, credentials = self.validate_authorization_request(request)
                application = get_application_model().objects.get(client_id=credentials["client_id"])
                consent = FederationConsent.objects.filter(user=request.user, client_id=application.client_id).first()
                granted_scopes = set((consent.scopes if consent else "").split())
                if consent is not None and set(scopes).issubset(granted_scopes):
                    uri, _headers, _body, _status = self.create_authorization_response(
                        request=request,
                        scopes=" ".join(scopes),
                        credentials=credentials,
                        allow=True,
                    )
                    return self.redirect(uri, application)
            except OAuthToolkitError as error:
                return self.error_response(error, application=None)
        return super().get(request, *args, **kwargs)
