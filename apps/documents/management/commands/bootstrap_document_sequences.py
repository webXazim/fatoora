from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount, DocumentDefinition
from apps.documents.services import (
    bootstrap_business_document_sequences,
    bootstrap_definition_sequences,
)


class Command(BaseCommand):
    help = "Create missing document sequences for businesses and document definitions."

    def add_arguments(self, parser):
        parser.add_argument("--business-id", dest="business_id")
        parser.add_argument("--definition-code", dest="definition_code")
        parser.add_argument(
            "--include-inactive-businesses",
            action="store_true",
            dest="include_inactive_businesses",
        )

    def handle(self, *args, **options):
        business_id = options.get("business_id")
        definition_code = options.get("definition_code")
        include_inactive_businesses = bool(options.get("include_inactive_businesses"))

        if business_id:
            try:
                business = BusinessAccount.objects.get(pk=business_id)
            except BusinessAccount.DoesNotExist as exc:
                raise CommandError("BusinessAccount not found.") from exc

            definitions = DocumentDefinition.objects.filter(is_enabled=True)
            if definition_code:
                definitions = definitions.filter(code=definition_code)
                if not definitions.exists():
                    raise CommandError("DocumentDefinition not found for the supplied code.")

            summary = bootstrap_business_document_sequences(
                business=business,
                definitions=definitions,
                only_enabled=False,
            )
            self.stdout.write(self.style.SUCCESS(str(summary)))
            return

        definitions = DocumentDefinition.objects.filter(is_enabled=True)
        if definition_code:
            definitions = definitions.filter(code=definition_code)
            if not definitions.exists():
                raise CommandError("DocumentDefinition not found for the supplied code.")

        for definition in definitions.order_by("code"):
            summary = bootstrap_definition_sequences(
                definition=definition,
                only_active_businesses=not include_inactive_businesses,
            )
            self.stdout.write(self.style.SUCCESS(str(summary)))
