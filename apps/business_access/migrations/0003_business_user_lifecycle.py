import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("business_access", "0001_business_access_foundation"),
        ("documents", "0021_businessaccount_profile_revision"),
    ]

    operations = [
        migrations.AddField(
            model_name="businessmembership",
            name="revision",
            field=models.PositiveBigIntegerField(default=1),
        ),
        migrations.CreateModel(
            name="BusinessUserMutationReceipt",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("request_id", models.CharField(max_length=160)),
                ("action", models.CharField(max_length=48)),
                ("request_hash", models.CharField(max_length=64)),
                ("target_user_id", models.PositiveBigIntegerField(blank=True, null=True)),
                ("result", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="business_user_mutation_receipts", to="documents.businessaccount")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="businessusermutationreceipt",
            constraint=models.UniqueConstraint(fields=("business", "request_id"), name="business_access_unique_user_mutation_request"),
        ),
        migrations.AddIndex(
            model_name="businessusermutationreceipt",
            index=models.Index(fields=["business", "action", "-created_at"], name="bizacc_usrmut_biz_action_idx"),
        ),
    ]
