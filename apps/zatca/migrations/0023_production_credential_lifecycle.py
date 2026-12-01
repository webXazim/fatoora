from django.conf import settings
import uuid
from django.db import migrations, models
import django.db.models.deletion


IMMUTABLE_SQL = r"""
CREATE OR REPLACE FUNCTION zatca_protect_credential_lifecycle_event()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'zatca_credential_lifecycle_event is immutable';
END;
$$;
DROP TRIGGER IF EXISTS zatca_credential_lifecycle_event_no_update ON zatca_zatcacredentiallifecycleevent;
CREATE TRIGGER zatca_credential_lifecycle_event_no_update
BEFORE UPDATE OR DELETE ON zatca_zatcacredentiallifecycleevent
FOR EACH ROW EXECUTE FUNCTION zatca_protect_credential_lifecycle_event();

CREATE OR REPLACE FUNCTION zatca_guard_production_credential_lifecycle()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.credential_generation < OLD.credential_generation OR NEW.credential_generation > OLD.credential_generation + 1 THEN
        RAISE EXCEPTION 'invalid ZATCA production credential generation transition';
    END IF;
    IF (NEW.production_csid_reference IS DISTINCT FROM OLD.production_csid_reference
        OR NEW.production_secret_reference IS DISTINCT FROM OLD.production_secret_reference
        OR NEW.production_certificate_reference IS DISTINCT FROM OLD.production_certificate_reference)
       AND NEW.credential_generation <= OLD.credential_generation THEN
        RAISE EXCEPTION 'production credential rotation requires a new generation';
    END IF;
    IF OLD.production_credential_status = 'revoked' AND (
        NEW.production_credential_status <> 'revoked' OR NEW.phase2_enabled OR NEW.is_active OR NEW.transport_mode = 'live'
    ) THEN
        RAISE EXCEPTION 'revoked ZATCA production credentials are terminal; create a replacement EGS';
    END IF;
    IF NEW.production_credential_status = 'revoked' AND (NEW.phase2_enabled OR NEW.transport_mode = 'live') THEN
        RAISE EXCEPTION 'revoked ZATCA production credentials cannot remain enabled for live transport';
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS zatca_profile_credential_lifecycle_guard ON zatca_zatcaintegrationprofile;
CREATE CONSTRAINT TRIGGER zatca_profile_credential_lifecycle_guard
AFTER UPDATE ON zatca_zatcaintegrationprofile
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION zatca_guard_production_credential_lifecycle();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS zatca_profile_credential_lifecycle_guard ON zatca_zatcaintegrationprofile;
DROP FUNCTION IF EXISTS zatca_guard_production_credential_lifecycle();
DROP TRIGGER IF EXISTS zatca_credential_lifecycle_event_no_update ON zatca_zatcacredentiallifecycleevent;
DROP FUNCTION IF EXISTS zatca_protect_credential_lifecycle_event();
"""


def backfill_existing_credentials(apps, schema_editor):
    Profile = apps.get_model('zatca', 'ZatcaIntegrationProfile')
    Event = apps.get_model('zatca', 'ZatcaCredentialLifecycleEvent')
    for profile in Profile.objects.exclude(production_csid_reference='').iterator():
        generation = max(int(profile.credential_generation or 0), 1)
        Profile.objects.filter(pk=profile.pk).update(
            production_credential_status='active',
            credential_generation=generation,
        )
        Event.objects.get_or_create(
            profile_id=profile.pk,
            generation=generation,
            action='issue',
            defaults={
                'business_id': profile.business_id,
                'status': 'active',
                'device_id_snapshot': profile.device_id or '',
                'certificate_serial_number': profile.certificate_serial_number or '',
                'certificate_issued_at': profile.certificate_issued_at,
                'certificate_expires_at': profile.certificate_expires_at,
                'request_reference': 'upgrade93-backfill',
                'metadata': {'source': 'upgrade93-backfill', 'secret_material_retained_outside_event': True},
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ('zatca', '0022_remove_legacy_transport_modes'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name='zatcaintegrationprofile', name='production_credential_status', field=models.CharField(choices=[('not_issued','Not Issued'),('active','Active'),('renewal_due','Renewal Due'),('expired','Expired'),('revocation_pending','Revocation Pending'),('revoked','Revoked')], db_index=True, default='not_issued', max_length=24)),
        migrations.AddField(model_name='zatcaintegrationprofile', name='credential_generation', field=models.PositiveIntegerField(default=0)),
        migrations.AddField(model_name='zatcaintegrationprofile', name='credential_rotated_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='zatcaintegrationprofile', name='credential_revoked_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='zatcaintegrationprofile', name='replaces_profile', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='replacement_profiles', to='zatca.zatcaintegrationprofile')),
        migrations.CreateModel(
            name='ZatcaCredentialLifecycleEvent',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('action', models.CharField(choices=[('issue','Issue'),('renew','Renew'),('revoke','Revoke'),('replacement','Replacement')], max_length=24)),
                ('generation', models.PositiveIntegerField()),
                ('status', models.CharField(choices=[('not_issued','Not Issued'),('active','Active'),('renewal_due','Renewal Due'),('expired','Expired'),('revocation_pending','Revocation Pending'),('revoked','Revoked')], max_length=24)),
                ('device_id_snapshot', models.CharField(blank=True, max_length=255)),
                ('credential_fingerprint', models.CharField(blank=True, max_length=64)),
                ('previous_credential_fingerprint', models.CharField(blank=True, max_length=64)),
                ('certificate_serial_number', models.CharField(blank=True, max_length=255)),
                ('certificate_issued_at', models.DateTimeField(blank=True, null=True)),
                ('certificate_expires_at', models.DateTimeField(blank=True, null=True)),
                ('request_reference', models.CharField(blank=True, max_length=255)),
                ('reason', models.TextField(blank=True)),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('actor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='zatca_credential_lifecycle_events', to=settings.AUTH_USER_MODEL)),
                ('business', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='zatca_credential_events', to='documents.businessaccount')),
                ('profile', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='credential_events', to='zatca.zatcaintegrationprofile')),
            ],
            options={'ordering':['-created_at']},
        ),
        migrations.AddIndex(model_name='zatcacredentiallifecycleevent', index=models.Index(fields=['business','created_at'], name='zatca_cred_bus_created_idx')),
        migrations.AddIndex(model_name='zatcacredentiallifecycleevent', index=models.Index(fields=['profile','generation'], name='zatca_cred_prof_gen_idx')),
        migrations.AddIndex(model_name='zatcacredentiallifecycleevent', index=models.Index(fields=['profile','action'], name='zatca_cred_prof_action_idx')),
        migrations.AddIndex(model_name='zatcacredentiallifecycleevent', index=models.Index(fields=['status'], name='zatca_cred_status_idx')),
        migrations.AddConstraint(model_name='zatcacredentiallifecycleevent', constraint=models.UniqueConstraint(fields=('profile','generation','action'), name='unique_zatca_credential_generation_action')),
        migrations.RunPython(backfill_existing_credentials, migrations.RunPython.noop),
        migrations.RunSQL(IMMUTABLE_SQL, REVERSE_SQL),
    ]
