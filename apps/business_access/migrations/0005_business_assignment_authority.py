from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("business_access", "0004_business_role_authority"),
    ]

    operations = [
        migrations.AddField(
            model_name="businessmoduleassignment",
            name="revision",
            field=models.PositiveBigIntegerField(default=1),
        ),
        migrations.CreateModel(
            name="BusinessAssignmentMutationReceipt",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("request_id", models.CharField(max_length=160)),
                ("action", models.CharField(max_length=64)),
                ("request_hash", models.CharField(max_length=64)),
                ("target_assignment_id", models.UUIDField(blank=True, null=True)),
                ("target_membership_id", models.UUIDField(blank=True, null=True)),
                ("module", models.CharField(choices=[("documents", "ZATCA Phase 1"), ("zatca", "ZATCA Phase 2")], max_length=24)),
                ("result", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="business_assignment_mutation_receipts", to="documents.businessaccount")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="businessassignmentmutationreceipt",
            constraint=models.UniqueConstraint(fields=("business", "request_id"), name="business_access_unique_assignment_mutation_request"),
        ),
        migrations.AddIndex(
            model_name="businessassignmentmutationreceipt",
            index=models.Index(fields=["business", "module", "-created_at"], name="bizacc_asnmut_biz_mod_idx"),
        ),
    ]
