"""Seed only a disposable docs_delete_test database after current Django migrations.

Run through manage.py shell before the ignored Rust document_delete test.
File fields use names only: no files are uploaded or written.
"""
from django.contrib.auth import get_user_model
from django.db import connection
from apps.documents.models import (
    BusinessAccount, Document, DocumentArtifact, DocumentAttachment,
    DocumentDefinition, DocumentGenerationRun, DocumentMoneyEntry,
    DocumentOutputPreference, DocumentRelation, DocumentStatusHistory,
)
from apps.zatca.models import ZatcaDocumentRecord

assert connection.settings_dict["NAME"] == "docs_delete_test", "Use a disposable regression database."
assert not Document.objects.exists(), "Start with a fresh migrated regression database."
actor = get_user_model().objects.create_user(
    username="rust-delete-regression", email="delete-test@example.invalid", password=None,
)
business = BusinessAccount.objects.create(owner=actor, name="Delete regression", slug="delete-regression")
definition, _ = DocumentDefinition.objects.get_or_create(
    code="vat_invoice", defaults={"name": "VAT Invoice"},
)

def draft(number, **kwargs):
    document = Document.objects.create(
        business=business, created_by=actor, definition=definition,
        document_number=number, **kwargs,
    )
    DocumentOutputPreference.objects.create(document=document)
    return document

def owned_records(document):
    ZatcaDocumentRecord.objects.create(document=document, business=business, phase_level="phase1")
    artifact = DocumentArtifact.objects.create(
        document=document, kind="pdf", file="regression/fixture.pdf", created_by=actor,
    )
    document.current_artifact = artifact
    document.save(update_fields=["current_artifact", "updated_at"])
    DocumentGenerationRun.objects.create(document=document, status="succeeded", artifact=artifact)
    DocumentAttachment.objects.create(
        document=document, file="regression/attachment.pdf",
        original_filename="attachment.pdf", created_by=actor,
    )
    DocumentStatusHistory.objects.create(document=document, to_status="draft", changed_by=actor)

owned_records(draft("DELETE-OWNED"))
draft("DELETE-PREFERENCE-ONLY")
draft("DELETE-ISSUED", status="issued", is_locked=True)
draft("DELETE-LOCKED", is_locked=True)
draft("DELETE-PHASE2", document_mode="zatca_phase2_production")
evidence = draft("DELETE-EVIDENCE")
ZatcaDocumentRecord.objects.create(document=evidence, business=business, phase_level="phase2", is_immutable=True)
partial_evidence = draft("DELETE-PARTIAL-EVIDENCE")
ZatcaDocumentRecord.objects.create(document=partial_evidence, business=business, phase_level="phase1", xml_content="retained-xml-evidence")
linked = draft("DELETE-LINKED")
other = draft("DELETE-LINK-TARGET")
DocumentRelation.objects.create(from_document=linked, to_document=other, relation_type="related")
money = draft("DELETE-MONEY")
related_money = draft("DELETE-RELATED-MONEY")
DocumentMoneyEntry.objects.create(
    business=business, document=money, entry_type="payment_received",
    direction="in", amount=10, created_by=actor, related_document=related_money,
)
active = draft("DELETE-ACTIVE")
DocumentGenerationRun.objects.create(document=active, status="processing")
draft("DELETE-STALE")
rollback = draft("DELETE-ROLLBACK")
owned_records(rollback)
with connection.cursor() as cursor:
    cursor.execute("CREATE TABLE delete_test_retained_reference (document_id uuid REFERENCES documents_document(id))")
    cursor.execute("INSERT INTO delete_test_retained_reference VALUES (%s)", [rollback.id])
print("Prepared document deletion regression fixtures using the migrated PostgreSQL schema.")
