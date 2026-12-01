from django.db import migrations, models


def backfill_imported_accounts(apps, schema_editor):
    # Legacy imports had no local password. Do not classify native accounts merely
    # because they later linked a sister service, or because their emails match.
    User = apps.get_model("accounts", "User")
    Identity = apps.get_model("accounts", "FederatedIdentity")
    db = schema_editor.connection.alias
    User.objects.using(db).filter(
        password__startswith="!",
        pk__in=Identity.objects.using(db).values("user_id"),
    ).update(created_via_federation=True)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0017_accountauthenticator_accountmfachallenge")]
    operations = [
        migrations.AddField(
            model_name="user",
            name="created_via_federation",
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.RunPython(backfill_imported_accounts, migrations.RunPython.noop),
    ]
