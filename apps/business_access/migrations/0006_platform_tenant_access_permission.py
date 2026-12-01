from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("business_access", "0005_business_assignment_authority")]

    operations = [
        migrations.AlterModelOptions(
            name="businessmembership",
            options={
                "ordering": ["business__name", "user__username"],
                "permissions": [
                    ("platform_tenant_access", "Can access customer tenants as an authorized platform operator"),
                ],
            },
        ),
    ]
