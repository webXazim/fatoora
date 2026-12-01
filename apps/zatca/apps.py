from django.apps import AppConfig


class ZatcaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.zatca"
    verbose_name = "ZATCA Compliance"

    def ready(self):
        from . import signals  # noqa: F401
