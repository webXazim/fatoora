from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.accounts.oauth_views import RememberedConsentAuthorizationView
from config.control_views import control_health
from config.auth_assets import auth_brand_asset

urlpatterns = [
    path("auth-assets/<str:service>.svg", auth_brand_asset, name="auth-brand-asset"),
    path("_control/healthz/", control_health, name="control-health"),
    path("accounts/", include("allauth.urls")),
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.api.v1.urls")),
]

if getattr(settings, "CROSS_SERVICE_LOGIN_ENABLED", False) and getattr(settings, "FEDERATION_ENABLED", False):
    urlpatterns.insert(2, path("o/", include("oauth2_provider.urls", namespace="oauth2_provider")))
    urlpatterns.insert(2, path("o/authorize/", RememberedConsentAuthorizationView.as_view(), name="federation-authorize"))

if getattr(settings, "ENABLE_API_DOCS", False):
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    ]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
