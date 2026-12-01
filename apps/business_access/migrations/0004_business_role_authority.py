from django.db import migrations, models
import django.db.models.deletion
import uuid


PLATFORM_PERMISSIONS = {
    "documents": [
        "documents.view", "documents.edit", "documents.export", "documents.manage",
    ],
    "zatca": [
        "zatca.view", "zatca.document.prepare", "zatca.standard.issue", "zatca.simplified.issue",
        "zatca.adjustment.create", "zatca.submission.retry", "zatca.queue.manage", "zatca.setup.manage",
        "zatca.units.manage", "zatca.policy.manage", "zatca.evidence.export", "zatca.evidence.manage",
        "zatca.delivery.manage", "zatca.alerts.acknowledge", "zatca.reports.export", "zatca.integrations.view",
        "zatca.integrations.manage", "zatca.access.manage",
    ],
}

SENSITIVE_PERMISSIONS = {
    "documents.manage",
    "zatca.standard.issue", "zatca.simplified.issue", "zatca.adjustment.create", "zatca.submission.retry",
    "zatca.queue.manage", "zatca.setup.manage", "zatca.units.manage", "zatca.policy.manage",
    "zatca.evidence.manage", "zatca.integrations.manage", "zatca.access.manage",
}

PLATFORM_ROLES = {
    "documents": {
        "documents-manager": ("Document Manager", "Create, edit, export and administer ZATCA Phase 1.", ["documents.view", "documents.edit", "documents.export", "documents.manage"]),
        "documents-editor": ("Document Editor", "Create and edit business documents without company administration.", ["documents.view", "documents.edit", "documents.export"]),
        "documents-viewer": ("Document Viewer", "Read and export permitted ZATCA Phase 1.", ["documents.view", "documents.export"]),
    },
    "zatca": {
        "zatca-owner": ("ZATCA Owner", "Final authority for Phase 2 access, issuing units, production policy and compliance evidence.", PLATFORM_PERMISSIONS["zatca"]),
        "zatca-manager": ("ZATCA Manager", "Issue compliant documents, manage submission operations and review compliance evidence within assigned scopes.", ["zatca.view", "zatca.document.prepare", "zatca.standard.issue", "zatca.simplified.issue", "zatca.adjustment.create", "zatca.submission.retry", "zatca.queue.manage", "zatca.evidence.export", "zatca.evidence.manage", "zatca.delivery.manage", "zatca.alerts.acknowledge", "zatca.reports.export", "zatca.integrations.view"]),
        "zatca-operator": ("ZATCA Operator", "Prepare documents and perform permitted operational submissions within assigned scopes.", ["zatca.view", "zatca.document.prepare", "zatca.standard.issue", "zatca.simplified.issue", "zatca.submission.retry", "zatca.delivery.manage"]),
        "zatca-viewer": ("ZATCA Viewer", "Read Phase 2 documents, status and retained evidence within assigned scopes.", ["zatca.view"]),
    },
}


def _label(code):
    leaf = code.split(".", 1)[1]
    return leaf.replace(".", " ").replace("-", " ").replace("vat", "VAT").replace("zatca", "ZATCA").title().replace("Vat", "VAT")


def seed_platform_access(apps, schema_editor):
    Permission = apps.get_model("business_access", "BusinessPermission")
    Role = apps.get_model("business_access", "BusinessModuleRole")
    RolePermission = apps.get_model("business_access", "BusinessRolePermission")
    for module, codes in PLATFORM_PERMISSIONS.items():
        unknown_permissions = list(Permission.objects.filter(module=module).exclude(code__in=codes).values_list("code", flat=True))
        if unknown_permissions:
            raise RuntimeError(f"Refusing to seed {module} access over unknown permissions: {', '.join(sorted(unknown_permissions))}")
        roles = PLATFORM_ROLES[module]
        unknown_roles = list(Role.objects.filter(business__isnull=True, module=module, is_system=True).exclude(code__in=roles).values_list("code", flat=True))
        if unknown_roles:
            raise RuntimeError(f"Refusing to seed {module} access over unknown system roles: {', '.join(sorted(unknown_roles))}")
        shadow_roles = list(Role.objects.filter(module=module, code__in=roles, business__isnull=False).values_list("code", flat=True).distinct())
        if shadow_roles:
            raise RuntimeError(f"Custom {module} roles shadow reserved system-role codes: {', '.join(sorted(shadow_roles))}")
        permission_map = {}
        for code in codes:
            existing = Permission.objects.filter(code=code).first()
            if existing is not None and (existing.module != module or not existing.is_system):
                raise RuntimeError(f"Permission code {code!r} already exists outside the {module} system catalog.")
            permission, _ = Permission.objects.update_or_create(
                code=code,
                defaults={"module": module, "label": _label(code), "description": f"Authoritative {module} permission: {code}.", "sensitive": code in SENSITIVE_PERMISSIONS, "is_system": True, "is_active": True},
            )
            permission_map[code] = permission
        for code, (label, description, permission_codes) in roles.items():
            role, _ = Role.objects.update_or_create(
                business=None, module=module, code=code,
                defaults={"label": label, "description": description, "is_system": True, "is_active": True, "revision": 1},
            )
            RolePermission.objects.filter(role=role).exclude(permission__code__in=permission_codes).delete()
            for permission_code in permission_codes:
                RolePermission.objects.get_or_create(role=role, permission=permission_map[permission_code])


class Migration(migrations.Migration):
    dependencies = [
        ("business_access", "0003_business_user_lifecycle"),
    ]

    operations = [
        migrations.AddField(
            model_name="businessmodulerole",
            name="revision",
            field=models.PositiveBigIntegerField(default=1),
        ),
        migrations.CreateModel(
            name="BusinessAccessPolicy",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("require_mfa_for_privileged_users", models.BooleanField(default=True)),
                ("business", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="business_access_policy", to="documents.businessaccount")),
            ],
            options={"ordering": ["business__name"]},
        ),
        migrations.CreateModel(
            name="BusinessRoleMutationReceipt",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("request_id", models.CharField(max_length=160)),
                ("action", models.CharField(max_length=48)),
                ("request_hash", models.CharField(max_length=64)),
                ("target_role_id", models.UUIDField(blank=True, null=True)),
                ("result", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="business_role_mutation_receipts", to="documents.businessaccount")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="businessrolemutationreceipt",
            constraint=models.UniqueConstraint(fields=("business", "request_id"), name="business_access_unique_role_mutation_request"),
        ),
        migrations.AddIndex(
            model_name="businessrolemutationreceipt",
            index=models.Index(fields=["business", "action", "-created_at"], name="bizacc_rolemut_biz_action_idx"),
        ),
        migrations.RunPython(seed_platform_access, migrations.RunPython.noop),
    ]
