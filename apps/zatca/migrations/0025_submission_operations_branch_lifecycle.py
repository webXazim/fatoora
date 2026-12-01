# Upgrade 106 — ZATCA Submission Operations + issuing branch lifecycle authority.
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [("zatca", "0024_phase2_scale_saved_views")]

    operations = [
        migrations.CreateModel(
            name="ZatcaIssuingBranch",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("code", models.CharField(max_length=64)),
                ("normalized_code", models.CharField(max_length=64)),
                ("name", models.CharField(max_length=255)),
                ("address_line1", models.CharField(blank=True, max_length=255)),
                ("address_line2", models.CharField(blank=True, max_length=255)),
                ("building_number", models.CharField(blank=True, max_length=64)),
                ("district", models.CharField(blank=True, max_length=128)),
                ("city", models.CharField(blank=True, max_length=128)),
                ("postal_code", models.CharField(blank=True, max_length=32)),
                ("country_code", models.CharField(default="SA", max_length=2)),
                ("seller_id_type", models.CharField(blank=True, max_length=32)),
                ("seller_id", models.CharField(blank=True, max_length=128)),
                ("status", models.CharField(choices=[("active", "Active"), ("inactive", "Inactive"), ("retired", "Retired")], db_index=True, default="active", max_length=16)),
                ("is_default", models.BooleanField(default=False)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("retired_at", models.DateTimeField(blank=True, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="zatca_issuing_branches", to="documents.businessaccount")),
            ],
            options={"ordering": ["-is_default", "name", "code"]},
        ),
        migrations.AddConstraint(
            model_name="zatcaissuingbranch",
            constraint=models.UniqueConstraint(fields=("business", "normalized_code"), name="zatca_branch_code_business_uq"),
        ),
        migrations.AddConstraint(
            model_name="zatcaissuingbranch",
            constraint=models.UniqueConstraint(condition=models.Q(("is_default", True), ("status", "active")), fields=("business",), name="zatca_branch_one_active_default_uq"),
        ),
        migrations.AddIndex(
            model_name="zatcaissuingbranch",
            index=models.Index(fields=["business", "status"], name="zatca_branch_business_status_idx"),
        ),
        migrations.AddIndex(
            model_name="zatcaissuingbranch",
            index=models.Index(fields=["business", "is_default"], name="zatca_branch_business_default_idx"),
        ),
        migrations.AddField(
            model_name="zatcaintegrationprofile",
            name="issuing_branch",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="integration_profiles", to="zatca.zatcaissuingbranch"),
        ),
        migrations.RemoveConstraint(
            model_name="zatcaintegrationprofile",
            name="unique_active_zatca_profile_per_business_environment",
        ),
    ]
