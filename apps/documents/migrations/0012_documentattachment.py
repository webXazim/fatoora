import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

import apps.documents.models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("documents", "0011_document_business_nullable"),
    ]

    operations = [
        migrations.CreateModel(
            name="DocumentAttachment",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("file", models.FileField(max_length=500, upload_to=apps.documents.models.document_attachment_upload_path)),
                ("original_filename", models.CharField(max_length=255)),
                ("label", models.CharField(blank=True, max_length=255)),
                ("mime_type", models.CharField(blank=True, max_length=100)),
                ("size_bytes", models.PositiveBigIntegerField(blank=True, null=True)),
                ("checksum", models.CharField(blank=True, max_length=128)),
                ("is_public_verification_visible", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="document_attachments",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "document",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="attachments",
                        to="documents.document",
                    ),
                ),
            ],
            options={
                "ordering": ["created_at", "original_filename"],
                "indexes": [
                    models.Index(fields=["document", "created_at"], name="documents_d_documen_d09c85_idx"),
                    models.Index(fields=["is_public_verification_visible"], name="documents_d_is_publ_657bf9_idx"),
                ],
            },
        ),
    ]
