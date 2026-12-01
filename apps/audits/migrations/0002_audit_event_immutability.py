from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def install_postgres_audit_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        r"""
        CREATE OR REPLACE FUNCTION audits_protect_audit_event()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'Audit events are append-only and cannot be updated or deleted.' USING ERRCODE = '55000';
        END;
        $$ LANGUAGE plpgsql;
        DROP TRIGGER IF EXISTS audits_auditevent_immutable ON audits_auditevent;
        CREATE TRIGGER audits_auditevent_immutable
        BEFORE UPDATE OR DELETE ON audits_auditevent
        FOR EACH ROW EXECUTE FUNCTION audits_protect_audit_event();
        CREATE INDEX IF NOT EXISTS audit_business_created_idx
        ON audits_auditevent ((payload->>'business_id'), created_at DESC);
        """
    )


def remove_postgres_audit_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        r"""
        DROP INDEX IF EXISTS audit_business_created_idx;
        DROP TRIGGER IF EXISTS audits_auditevent_immutable ON audits_auditevent;
        DROP FUNCTION IF EXISTS audits_protect_audit_event();
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("audits", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="auditevent",
            name="actor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="audit_events",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddIndex(
            model_name="auditevent",
            index=models.Index(fields=["action", "-created_at"], name="audit_action_created_idx"),
        ),
        migrations.AddIndex(
            model_name="auditevent",
            index=models.Index(fields=["target_type", "target_id"], name="audit_target_idx"),
        ),
        migrations.AddIndex(
            model_name="auditevent",
            index=models.Index(fields=["actor", "-created_at"], name="audit_actor_created_idx"),
        ),
        migrations.RunPython(install_postgres_audit_guards, remove_postgres_audit_guards),
    ]
