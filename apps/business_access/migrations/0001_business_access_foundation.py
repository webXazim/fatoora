# Generated for Inventory Backend Upgrade 02.

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0020_authoritative_runtime_definitions"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="BusinessMembership",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("active", "Active"), ("invited", "Invited"), ("suspended", "Suspended"), ("archived", "Archived")], default="active", max_length=20)),
                ("invited_at", models.DateTimeField(blank=True, null=True)),
                ("activated_at", models.DateTimeField(blank=True, null=True)),
                ("suspended_at", models.DateTimeField(blank=True, null=True)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("notes", models.TextField(blank=True)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="business_memberships", to="documents.businessaccount")),
                ("invited_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="business_memberships_invited", to=settings.AUTH_USER_MODEL)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="business_memberships", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["business__name", "user__username"]},
        ),
        migrations.CreateModel(
            name="BusinessPermission",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("module", models.CharField(choices=[("documents", "ZATCA Phase 1"), ("zatca", "ZATCA Phase 2")], max_length=24)),
                ("code", models.CharField(max_length=120, unique=True)),
                ("label", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True)),
                ("sensitive", models.BooleanField(default=False)),
                ("is_system", models.BooleanField(default=True)),
                ("is_active", models.BooleanField(default=True)),
            ],
            options={"ordering": ["module", "code"]},
        ),
        migrations.CreateModel(
            name="BusinessModuleRole",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("module", models.CharField(choices=[("documents", "ZATCA Phase 1"), ("zatca", "ZATCA Phase 2")], max_length=24)),
                ("code", models.CharField(max_length=100)),
                ("label", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True)),
                ("is_system", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(default=True)),
                ("business", models.ForeignKey(blank=True, help_text="Null for immutable system role templates; set for business-owned custom roles.", null=True, on_delete=django.db.models.deletion.CASCADE, related_name="module_roles", to="documents.businessaccount")),
            ],
            options={"ordering": ["module", "label"]},
        ),
        migrations.CreateModel(
            name="BusinessRolePermission",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("permission", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="role_permissions", to="business_access.businesspermission")),
                ("role", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="role_permissions", to="business_access.businessmodulerole")),
            ],
        ),
        migrations.AddField(
            model_name="businessmodulerole",
            name="permissions",
            field=models.ManyToManyField(related_name="roles", through="business_access.BusinessRolePermission", to="business_access.businesspermission"),
        ),
        migrations.CreateModel(
            name="BusinessModuleAssignment",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("module", models.CharField(choices=[("documents", "ZATCA Phase 1"), ("zatca", "ZATCA Phase 2")], max_length=24)),
                ("permission_mode", models.CharField(choices=[("inherit", "Inherit role"), ("custom", "Exact custom permissions")], default="inherit", max_length=16)),
                ("membership", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="module_assignments", to="business_access.businessmembership")),
                ("role", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="assignments", to="business_access.businessmodulerole")),
            ],
            options={"ordering": ["membership__business__name", "membership__user__username", "module"]},
        ),
        migrations.CreateModel(
            name="BusinessAssignmentPermission",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("assignment", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="assignment_permissions", to="business_access.businessmoduleassignment")),
                ("permission", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="assignment_permissions", to="business_access.businesspermission")),
            ],
        ),
        migrations.AddField(
            model_name="businessmoduleassignment",
            name="custom_permissions",
            field=models.ManyToManyField(related_name="custom_assignments", through="business_access.BusinessAssignmentPermission", to="business_access.businesspermission"),
        ),
        migrations.CreateModel(
            name="BusinessScopeGrant",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("scope_kind", models.CharField(choices=[("company", "Company"), ("workspace", "Workspace"), ("branch", "Branch"), ("egs-unit", "EGS unit"), ("department", "Department"), ("project", "Project"), ("location", "Location"), ("cost-center", "Cost center"), ("custom", "Custom")], max_length=24)),
                ("scope_target_id", models.CharField(default="*", max_length=120)),
                ("scope_label", models.CharField(max_length=180)),
                ("assignment", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="scope_grants", to="business_access.businessmoduleassignment")),
            ],
            options={"ordering": ["assignment", "scope_kind", "scope_label"]},
        ),
        migrations.AddConstraint(model_name="businessmembership", constraint=models.UniqueConstraint(fields=("business", "user"), name="business_access_unique_membership")),
        migrations.AddIndex(model_name="businessmembership", index=models.Index(fields=["business", "status"], name="bizacc_member_biz_status_idx")),
        migrations.AddIndex(model_name="businessmembership", index=models.Index(fields=["user", "status"], name="bizacc_member_user_status_idx")),
        migrations.AddIndex(model_name="businesspermission", index=models.Index(fields=["module", "is_active"], name="bizacc_perm_module_active_idx")),
        migrations.AddConstraint(model_name="businessmodulerole", constraint=models.UniqueConstraint(condition=models.Q(business__isnull=True), fields=("module", "code"), name="business_access_unique_system_role")),
        migrations.AddConstraint(model_name="businessmodulerole", constraint=models.UniqueConstraint(condition=models.Q(business__isnull=False), fields=("business", "module", "code"), name="business_access_unique_custom_role")),
        migrations.AddConstraint(model_name="businessmodulerole", constraint=models.CheckConstraint(condition=(models.Q(is_system=True, business__isnull=True) | models.Q(is_system=False, business__isnull=False)), name="business_access_role_system_scope")),
        migrations.AddIndex(model_name="businessmodulerole", index=models.Index(fields=["module", "is_active"], name="bizacc_role_module_active_idx")),
        migrations.AddConstraint(model_name="businessrolepermission", constraint=models.UniqueConstraint(fields=("role", "permission"), name="business_access_unique_role_permission")),
        migrations.AddConstraint(model_name="businessmoduleassignment", constraint=models.UniqueConstraint(fields=("membership", "module"), name="business_access_unique_module_assignment")),
        migrations.AddIndex(model_name="businessmoduleassignment", index=models.Index(fields=["module", "role"], name="bizacc_assign_module_role_idx")),
        migrations.AddConstraint(model_name="businessassignmentpermission", constraint=models.UniqueConstraint(fields=("assignment", "permission"), name="business_access_unique_assignment_permission")),
        migrations.AddConstraint(model_name="businessscopegrant", constraint=models.UniqueConstraint(fields=("assignment", "scope_kind", "scope_target_id"), name="business_access_unique_scope_grant")),
        migrations.AddIndex(model_name="businessscopegrant", index=models.Index(fields=["scope_kind", "scope_target_id"], name="bizacc_scope_kind_target_idx")),
    ]
