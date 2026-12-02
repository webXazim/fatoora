import type { Document } from "../types";

type Row = Record<string, unknown>;
const object = (value: unknown): Row => value && typeof value === "object" && !Array.isArray(value) ? value as Row : {};
const text = (value: unknown) => String(value ?? "").trim();
const number = (value: unknown) => value === undefined || value === null || value === "" ? NaN : Number(value);
const positive = (value: unknown) => Number.isFinite(number(value)) && number(value) > 0;
const nonnegative = (value: unknown) => Number.isFinite(number(value)) && number(value) >= 0;
const date = (value: unknown) => /^\d{4}-\d{2}-\d{2}$/.test(text(value)) && !Number.isNaN(Date.parse(text(value))) && new Date(text(value)).toISOString().slice(0, 10) === text(value);
const rows = (value: unknown) => Array.isArray(value) ? value.map(object) : [];
const families = new Set(["vat_invoice", "quotation", "proforma_invoice", "purchase_order", "delivery_note", "receipt_voucher", "payment_voucher", "credit_note", "debit_note", "service_agreement"]);

/** Incomplete drafts can autosave; customer-facing output needs usable content. */
export function generalDocumentOutputError(document: Document): string {
  const kind = document.definition_code;
  if (!families.has(kind)) return "";
  const payload = object(document.input_payload);
  if (!["vat_invoice", "credit_note", "debit_note"].includes(kind) && !text(document.document_number)) return "Save the document to assign its number before creating a PDF.";
  if (!date(document.issue_date)) return "Enter a valid document date before creating a PDF.";
  if (!/^[A-Z]{3}$/.test(text(document.currency))) return "Select a valid currency before creating a PDF.";
  const supplier = kind === "purchase_order" || kind === "payment_voucher";
  const walkIn = kind === "vat_invoice" && payload.invoice_profile === "simplified";
  if (!walkIn && !(supplier ? document.seller_party : document.buyer_party)) return supplier ? "Select a supplier / payee before creating a PDF." : "Select a customer / client before creating a PDF.";
  if (document.due_date && (!date(document.due_date) || document.due_date < (document.issue_date ?? ""))) return "The due date must be on or after the document date.";
  for (const [key, label] of [["valid_until", "Validity date"], ["requested_delivery", "Requested delivery date"]]) {
    if (payload[key] && (!date(payload[key]) || text(payload[key]) < text(document.issue_date))) return `${label} must be on or after the document date.`;
  }
  if (["quotation", "proforma_invoice"].includes(kind) && !date(payload.valid_until)) return "Enter a valid quotation / proforma validity date.";
  if (kind === "quotation" && !text(payload.subject)) return "Enter the quotation subject before creating a PDF.";
  if (kind === "purchase_order" && !date(payload.requested_delivery)) return "Enter the requested delivery date before creating a PDF.";
  if (["credit_note", "debit_note"].includes(kind) && (!text(payload.original_invoice) || !text(payload.reason_code))) return "Add the original invoice reference and adjustment reason before creating a PDF.";
  const items = rows(payload.items ?? payload.line_items);
  if (kind === "delivery_note") {
    if (!items.length || !items.some(row => positive(row.delivered))) return "Add at least one delivered item with a positive quantity.";
    for (const [index, row] of items.entries()) {
      const ordered = number(row.ordered || 0), previous = number(row.previous ?? 0), delivered = number(row.delivered);
      if (!text(row.description) || !Number.isFinite(ordered) || ordered < 0 || !nonnegative(previous) || !nonnegative(delivered) || (ordered > 0 ? previous + delivered > ordered : previous > 0)) return `Delivery line ${index + 1}: enter a description and valid quantities within the ordered amount, when provided.`;
      if (ordered > 0 && payload.partial_delivery === false && previous + delivered !== ordered) return "Enable partial delivery or complete all ordered quantities.";
    }
    const proof = object(payload.receiving_proof);
    if (proof.received_date && (!date(proof.received_date) || text(proof.received_date) < text(document.issue_date))) return "The receiving date must be on or after the delivery date.";
    return "";
  }
  if (["receipt_voucher", "payment_voucher"].includes(kind)) {
    if (!positive(payload.amount)) return "Enter a positive voucher amount.";
    if (Math.abs(number(payload.amount) * 100 - Math.round(number(payload.amount) * 100)) > 0.000001) return "Voucher amounts must use at most two decimal places.";
    const instrument = object(payload.payment_instrument);
    const required: Record<string, string[]> = { bank: ["bankAccount", "transactionReference", "valueDate"], cash: ["cashAccount", "cashDesk"], cheque: ["chequeNumber", "chequeDate", "issuingBank"], card: ["terminalReference", "authorizationCode", "settlementAccount"] };
    if (!required[text(instrument.method)] || required[text(instrument.method)].some(key => !text(instrument[key]) || (key.endsWith("Date") && !date(instrument[key])))) return "Complete the required details for the selected payment method.";
    if (kind === "receipt_voucher" && payload.allocation_mode === "on-account") return "";
    const allocations = rows(payload.allocations);
    if (!allocations.length) return "Add the document / account allocation for this voucher.";
    for (const [index, row] of allocations.entries()) {
      if (Math.abs(number(row.amount) * 100 - Math.round(number(row.amount) * 100)) > 0.000001) return "Allocation amounts must use at most two decimal places.";
      const bounded = kind === "receipt_voucher" || ["Supplier invoice", "Settlement"].includes(text(row.type) || "Supplier invoice") || positive(row.outstanding);
      if (!text(row.reference) || !positive(row.amount) || !nonnegative(row.outstanding ?? 0) || (bounded && (!positive(row.outstanding) || number(row.amount) > number(row.outstanding)))) return `Allocation ${index + 1}: enter a reference and positive amount within its outstanding / approved balance.`;
      if (kind === "payment_voucher" && !["Supplier invoice", "Expense", "Employee advance", "Advance to supplier", "Settlement", "Other"].includes(text(row.type) || "Supplier invoice")) return "Select a valid payment purpose type.";
      if (kind === "payment_voucher" && row.type === "Expense" && !text(row.account)) return `Allocation ${index + 1}: enter the expense account.`;
      if (row.documentDate && !date(row.documentDate)) return `Allocation ${index + 1}: enter a valid document date.`;
    }
    if (Math.abs(allocations.reduce((sum, row) => sum + number(row.amount), 0) - number(payload.amount)) > 0.005) return "The voucher allocations must equal the voucher amount.";
    return "";
  }
  if (kind === "service_agreement") {
    if (!text(payload.agreement_title)) return "Enter the agreement title.";
    if (!date(payload.commencement_date) || !date(payload.expiry_date) || text(payload.expiry_date) < text(payload.commencement_date)) return "Enter valid commencement and expiry dates in order.";
    const clauses = rows(payload.clauses).filter(row => row.included !== false);
    if (!clauses.length || clauses.some(row => !text(row.title) || !text(row.content).replace(/<[^>]*>/g, "").trim())) return "Include at least one complete agreement clause.";
    if (!rows(payload.deliverables).some(row => text(row.description))) return "Describe at least one service deliverable.";
    if (rows(payload.deliverables).some(row => !text(row.description) && [row.due, row.narration].some(text))) return "Complete each entered service deliverable.";
    const representatives = object(payload.representatives);
    if (["provider_name", "provider_title", "client_name", "client_title"].some(key => !text(representatives[key]))) return "Enter both authorized representative names and titles.";
    for (const key of ["advance_percent", "retention_percent"]) if (payload[key] !== undefined && (!nonnegative(payload[key]) || number(payload[key]) > 100)) return "Advance and retention percentages must be between 0 and 100.";
    for (const key of ["provider_signature_date", "client_signature_date"]) if (payload[key] && !date(payload[key])) return "Enter valid signature dates or leave them blank for signing.";
    if (payload.notice_period !== undefined && (!nonnegative(payload.notice_period) || !Number.isInteger(number(payload.notice_period)))) return "Enter a whole, nonnegative notice period in days.";
    if (payload.renewal_model === "Automatic renewal" && (!positive(payload.renewal_period) || !Number.isInteger(number(payload.renewal_period)))) return "Enter the automatic renewal period in whole months.";
    if (rows(payload.service_levels).some(row => [row.description, row.target, row.measurement, row.narration].some(text) && (!text(row.description) || !text(row.target) || !text(row.measurement)))) return "Complete each entered service level, target and measurement.";
    if (!nonnegative(payload.contract_value)) return "Enter a valid agreement value.";
    const fees = rows(payload.fee_schedule);
    if (fees.some(row => !text(row.milestone) || !positive(row.periods) || !nonnegative(row.unitFee ?? row.unit_fee))) return "Complete each fee schedule milestone, period and fee.";
    const feeTotal = fees.reduce((sum, row) => sum + number(row.periods) * number(row.unitFee ?? row.unit_fee), 0);
    if (payload.pricing_model !== "Time & materials" && Math.abs(feeTotal - number(payload.contract_value)) > 0.005) return "Reconcile the fee schedule with the agreement value.";
    return "";
  }
  if (!items.length) return "Add at least one priced item before creating a PDF.";
  for (const [index, row] of items.entries()) {
    const quantity = number(row.quantity), price = number(row.unit_price ?? row.unitPrice);
    const discount = number(row.discount_value ?? row.discount ?? row.discount_amount ?? 0);
    const percent = (row.discount_type ?? row.discountType) === "%";
    if (!text(row.description) || !positive(quantity) || !nonnegative(price) || !nonnegative(discount) || discount > (percent ? 100 : quantity * price) || !nonnegative(row.vat_rate ?? row.vatRate ?? 0) || number(row.vat_rate ?? row.vatRate ?? 0) > 100) return `Item ${index + 1}: enter a description, positive quantity, valid price, discount and tax rate.`;
  }
  if (!positive(document.total_amount)) return "The document must have a positive total before creating a PDF.";
  return "";
}

export function assertGeneralDocumentOutputReady(document: Document): void {
  const error = generalDocumentOutputError(document);
  if (error) throw new Error(error);
}
