type InvoiceItem = { description: string; quantity: number; unitPrice: number; discount: number; discountType?: string; vatRate: number };
export type VatInvoiceValidationInput = {
  number: string; issueDate: string; dueDate: string; currency: string; customer: string;
  customerAvailable: boolean; sellerAvailable: boolean;
  items: readonly InvoiceItem[]; total: number; taxIssues?: readonly string[];
};
const validDate = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;

/** One quiet readiness check for autosave and explicit invoice actions. */
export function vatInvoiceValidationIssues(input: VatInvoiceValidationInput): string[] {
  const issues: string[] = [];
  if (!input.number.trim()) issues.push("Invoice number: enter an invoice number.");
  if (!validDate(input.issueDate)) issues.push("Issue date: enter a valid date.");
  if (input.dueDate && !validDate(input.dueDate)) issues.push("Due date: enter a valid date or leave it blank.");
  else if (input.dueDate && validDate(input.issueDate) && input.dueDate < input.issueDate) issues.push("Due date: must be on or after the issue date.");
  if (!/^[A-Z]{3}$/.test(input.currency)) issues.push("Currency: select a valid currency.");
  if (!input.sellerAvailable) issues.push("Seller: select an available seller or use the business profile.");
  if (!input.customer) issues.push("Customer: select a customer.");
  else if (!input.customerAvailable) issues.push("Customer: this party is unavailable. Select an active customer.");
  if (!input.items.length) issues.push("Items: add at least one item.");
  input.items.forEach((item, index) => {
    const label = `Item ${index + 1}`;
    if (!item.description.trim()) issues.push(`${label} description: describe the product or service.`);
    if (!Number.isFinite(item.quantity) || item.quantity <= 0) issues.push(`${label} quantity: enter a number greater than zero.`);
    if (!Number.isFinite(item.unitPrice) || item.unitPrice < 0) issues.push(`${label} rate: enter a nonnegative price.`);
    if (!Number.isFinite(item.discount) || item.discount < 0) issues.push(`${label} discount: enter a nonnegative value.`);
    else if (item.discountType === "%" && item.discount > 100) issues.push(`${label} discount: cannot exceed 100%.`);
    else if (item.discountType !== "%" && item.discount > item.quantity * item.unitPrice) issues.push(`${label} discount: cannot exceed the quantity × rate.`);
    if (!Number.isFinite(item.vatRate) || item.vatRate < 0 || item.vatRate > 100) issues.push(`${label} VAT: enter a rate between 0 and 100%.`);
  });
  issues.push(...(input.taxIssues ?? []));
  if (!Number.isFinite(input.total) || input.total <= 0) issues.push("Invoice total: enter item rates and discounts that give a total greater than zero.");
  return [...new Set(issues)];
}

/** Preserve server field details instead of replacing them with a generic toast. */
export function documentBuilderErrorMessage(error: { message: string; fieldErrors?: Record<string, string[]> }): string {
  const labels: Record<string, string> = {
    document_number: "Invoice number", issue_date: "Issue date", due_date: "Due date", currency: "Currency",
    seller_party: "Seller", seller_party_id: "Seller", buyer_party: "Customer", buyer_party_id: "Customer",
    description: "Description", quantity: "Quantity", unit_price: "Rate", discount_value: "Discount", vat_rate: "VAT",
    non_field_errors: "Invoice",
  };
  const details = Object.entries(error.fieldErrors ?? {}).flatMap(([path, messages]) => {
    const parts = path.replace(/\[(\d+)\]/g, ".$1").split(".");
    const item = path.match(/(?:items|line_items)(?:\.|\[)(\d+)/);
    const field = parts[parts.length - 1];
    const label = labels[field] ?? field.replace(/_/g, " ");
    return (Array.isArray(messages) ? messages : [messages]).filter(value => typeof value === "string" && value.trim()).map(message => `${item ? `Item ${Number(item[1]) + 1} · ` : ""}${label}: ${message}`);
  });
  return details.length ? [...new Set(details)].join("\n") : error.message;
}
