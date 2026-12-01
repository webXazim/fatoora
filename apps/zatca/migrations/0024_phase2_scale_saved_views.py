# Upgrade 104 — Phase 2 scale/query/saved-view/export authority.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("zatca", "0023_production_credential_lifecycle"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ZatcaSavedView",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("resource", models.CharField(choices=[
                    ("e-invoicing", "E-Invoicing"),
                    ("compliance-reports", "Compliance Reports"),
                    ("submission-queue", "Submission Queue"),
                    ("submission-incidents", "Submission Incidents"),
                    ("submission-alerts", "Submission Alerts"),
                    ("action-center", "Action Center"),
                    ("audit-trail", "Audit Trail"),
                ], max_length=40)),
                ("name", models.CharField(max_length=100)),
                ("normalized_name", models.CharField(max_length=100)),
                ("state", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="zatca_saved_views", to="documents.businessaccount")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="zatca_saved_views", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["resource", "name", "created_at"]},
        ),
        migrations.AddConstraint(
            model_name="zatcasavedview",
            constraint=models.UniqueConstraint(fields=("business", "user", "resource", "normalized_name"), name="zatca_saved_view_name_unique"),
        ),
        migrations.AddIndex(
            model_name="zatcasavedview",
            index=models.Index(fields=["business", "user", "resource"], name="zatca_saved_view_owner_idx"),
        ),
        migrations.AddIndex(
            model_name="zatcadocumentrecord",
            index=models.Index(fields=["business", "invoice_profile", "compliance_status", "updated_at"], name="zatca_scale_prof_status_idx"),
        ),
    ]
