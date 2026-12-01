from django.core.management.base import BaseCommand

from apps.documents.models import DocumentDefinition
from apps.documents.services import bootstrap_definition_sequences
from apps.generation.registry import registry


class Command(BaseCommand):
    help = "Sync registered document modules into DocumentDefinition table"

    def handle(self, *args, **options):
        registry.discover()
        manifests = registry.all()

        if not manifests:
            self.stdout.write(self.style.WARNING("No document modules discovered."))
            return

        count = 0
        sequence_created = 0

        for manifest in manifests:
            obj, created = DocumentDefinition.objects.update_or_create(
                code=manifest.code,
                defaults={
                    "name": manifest.name,
                    "description": manifest.description,
                    "module_path": manifest.module_path,
                    "schema_version": manifest.schema_version,
                    "is_enabled": manifest.enabled,
                    "category": manifest.category,
                    "capabilities": {
                        "formats": list(manifest.supported_formats),
                        "supports_preview": True,
                        "supports_versioning": True,
                    },
                },
            )

            summary = bootstrap_definition_sequences(definition=obj)
            sequence_created += int(summary.get("created", 0))

            status = "CREATED" if created else "UPDATED"
            self.stdout.write(f"{status}: {manifest.code}")
            count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Synced {count} document definitions and created {sequence_created} missing sequences."
            )
        )
