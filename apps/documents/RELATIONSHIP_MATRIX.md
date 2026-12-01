# Document Relationship Matrix

This file is the human-readable companion to `apps.documents.services.relation_matrix`.

## Purpose

The relationship matrix is the formal source of truth for:
- which document types may relate to each other
- which relation types are allowed between those documents
- when a downstream document should be created
- why that downstream document exists in the workflow
- what business lifecycle stage the document belongs to

## Lifecycle Stages

- `pre_sales` — quotation and early offer stage
- `pre_billing` — proforma / advance approval stage
- `contracting` — agreement and commitment stage
- `ordering` — purchase authorization stage
- `fulfillment` — delivery / completion stage
- `billing` — invoice stage
- `settlement_inbound` — customer receipts and incoming settlement
- `settlement_outbound` — supplier/vendor payments and outgoing settlement
- `post_billing_adjustment` — credit/debit corrections after billing

## Canonical Creation Paths

### Quotation
Typical next documents:
- proforma invoice
- purchase order
- service agreement
- VAT invoice

### Proforma Invoice
Typical next documents:
- VAT invoice
- payment voucher (when used in payable/advance workflows)

### Service Agreement
Typical next documents:
- VAT invoice
- payment voucher

### Purchase Order
Typical next documents:
- delivery note
- VAT invoice
- payment voucher

### Delivery Note
Typical next documents:
- VAT invoice

### VAT Invoice
Typical next documents:
- receipt voucher
- credit note
- debit note

## Best-Practice Rules

1. Receipt vouchers should settle sales-side receivables, primarily VAT invoices.
2. Payment vouchers should settle outgoing obligations, not customer-facing sales invoices.
3. Credit notes and debit notes should always trace back to the VAT invoice they adjust.
4. Downstream documents should point to their upstream source using the formal matrix instead of ad-hoc references.
5. The relationship matrix should remain the single source of truth for validation, API guidance, and UI guidance.

## API Surfaces

- `GET /api/v1/document-definitions/relation-matrix/`
- `GET /api/v1/document-definitions/<code>/workflow/`
- `GET /api/v1/documents/<uuid>/relationship-guide/`

## Implementation Notes

- Validation uses the formal matrix from `apps.documents.services.relation_matrix`.
- Auto-created relations from payload reference fields are validated against the same matrix.
- Payload reference key detection remains intentionally conservative and business-safe.

## Related-document automation

The matrix now also drives relation-based document automation so the frontend can render consistent **Create related document** buttons without hard-coding pair rules.

### Document endpoints

- `GET /api/v1/documents/<uuid>/related-actions/`
  - returns all available relation-based actions for the source document
  - includes labels, target document code, lifecycle explanation, and availability state
- `POST /api/v1/documents/<uuid>/related-prefill/`
  - input: `{ "target_document_code": "..." }`
  - returns a prefilled draft payload for builders that should open an editable form
- `POST /api/v1/documents/<uuid>/create-related-draft/`
  - input: `{ "target_document_code": "...", ...optional overrides }`
  - creates a related draft document and creates the matrix-approved relation automatically

### Current supported related actions

- quotation → proforma invoice
- quotation → purchase order
- quotation → service agreement
- quotation → VAT invoice
- proforma invoice → VAT invoice
- proforma invoice → payment voucher
- purchase order → delivery note
- purchase order → VAT invoice
- purchase order → payment voucher
- delivery note → VAT invoice
- service agreement → VAT invoice
- service agreement → payment voucher
- VAT invoice → receipt voucher
- VAT invoice → credit note
- VAT invoice → debit note
