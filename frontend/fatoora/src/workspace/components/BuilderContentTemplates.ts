export type BuilderRichTextTemplate = {
  key: string;
  label: string;
  description?: string;
  content: string;
};

export const quotationTermsTemplates: BuilderRichTextTemplate[] = [
  {
    key: "standard",
    label: "Standard quotation terms",
    description: "General commercial terms for most service or supply quotations.",
    content: "Payment is due according to the agreed commercial schedule. Delivery follows the confirmed scope and availability. This quotation remains valid until the date shown above.",
  },
  {
    key: "advance",
    label: "Advance payment",
    description: "Use where an advance is required before mobilization or supply.",
    content: "Work or supply commences after receipt of the agreed advance payment. The remaining balance is payable according to the confirmed delivery or completion schedule. This quotation remains valid until the date shown above.",
  },
  {
    key: "project",
    label: "Project supply",
    description: "Useful for project/site quotations with coordinated delivery.",
    content: "Prices are based on the stated scope and quantities. Delivery dates are coordinated with the approved project schedule and site readiness. Variations or additional quantities require written confirmation before execution.",
  },
];

export const quotationNotesTemplates: BuilderRichTextTemplate[] = [
  {
    key: "scope",
    label: "Scope variation note",
    content: "Prices are based on the stated quantities and scope. Any approved variation will be quoted separately.",
  },
  {
    key: "availability",
    label: "Availability note",
    content: "Delivery and mobilization dates remain subject to final confirmation of availability at the time of order.",
  },
];

export const proformaTermsTemplates: BuilderRichTextTemplate[] = [
  {
    key: "standard",
    label: "Standard proforma terms",
    content: "This proforma invoice is issued for commercial and payment purposes only and is not a tax invoice. Supply or service commencement remains subject to the agreed payment and fulfilment conditions.",
  },
  {
    key: "deposit",
    label: "Deposit required",
    content: "The stated deposit is required before order confirmation or mobilization. The remaining balance is payable in accordance with the agreed delivery or completion schedule. This document is not a tax invoice.",
  },
  {
    key: "prepayment",
    label: "Full prepayment",
    content: "Full payment is required before dispatch or service commencement. Final fulfilment remains subject to availability and the confirmed delivery schedule. This document is not a tax invoice.",
  },
];

export const proformaNotesTemplates: BuilderRichTextTemplate[] = [
  {
    key: "bank-reference",
    label: "Payment reference reminder",
    content: "Please include the proforma number as the payment reference to support prompt allocation and order confirmation.",
  },
  {
    key: "delivery",
    label: "Delivery confirmation",
    content: "The final delivery date will be confirmed after payment and order acceptance.",
  },
];

export const purchaseOrderTermsTemplates: BuilderRichTextTemplate[] = [
  {
    key: "standard",
    label: "Standard purchase terms",
    content: "Supply must match the approved description, quantity and specification. Delivery is subject to receiving inspection and the agreed payment terms. Any variation requires written purchase authorization.",
  },
  {
    key: "project-site",
    label: "Project-site delivery",
    content: "Delivery must be coordinated with the nominated project/site contact. Materials remain subject to quantity and condition inspection at receipt. Unapproved substitutions or additional charges will not be accepted.",
  },
  {
    key: "service-order",
    label: "Service purchase order",
    content: "Services must be performed against the approved scope and schedule. Timesheets, completion evidence or other agreed supporting records are required before payment processing.",
  },
];

export const purchaseOrderNotesTemplates: BuilderRichTextTemplate[] = [
  {
    key: "receiving",
    label: "Receiving instruction",
    content: "Supplier should coordinate delivery with the receiving contact before dispatch and provide the PO number on all delivery documents.",
  },
  {
    key: "documents",
    label: "Supporting documents",
    content: "Include the supplier invoice, delivery note and applicable certificates or test reports with the delivery.",
  },
];

export const deliveryDispatchTemplates: BuilderRichTextTemplate[] = [
  {
    key: "site-contact",
    label: "Site contact",
    content: "Driver should contact the receiving representative before arrival and present the delivery reference at the site gate or receiving point.",
  },
  {
    key: "handling",
    label: "Handling instruction",
    content: "Handle, unload and store the delivered items in accordance with the applicable safety and material-handling requirements.",
  },
];

export const deliveryReceivingTemplates: BuilderRichTextTemplate[] = [
  {
    key: "accepted",
    label: "Accepted in good condition",
    content: "Items received in the quantities shown and in apparent good condition, subject to any remarks recorded on this delivery note.",
  },
  {
    key: "discrepancy",
    label: "Discrepancy recorded",
    content: "Receipt is acknowledged subject to the discrepancies or damage remarks recorded above. Final acceptance remains subject to verification.",
  },
];

export const receiptNarrationTemplates: BuilderRichTextTemplate[] = [
  {
    key: "invoice-settlement",
    label: "Invoice settlement",
    content: "Receipt against the referenced customer invoice(s) and allocated according to the settlement lines shown above.",
  },
  {
    key: "advance",
    label: "Customer advance",
    content: "Advance received from the customer and retained on account for allocation against future approved documents.",
  },
  {
    key: "deposit",
    label: "Project / order deposit",
    content: "Deposit received against the referenced project, quotation or order and recorded for subsequent allocation.",
  },
];

export const paymentNarrationTemplates: BuilderRichTextTemplate[] = [
  {
    key: "supplier-invoice",
    label: "Supplier invoice payment",
    content: "Payment against the approved supplier invoice(s) and accounting allocations shown above.",
  },
  {
    key: "employee-advance",
    label: "Employee advance",
    content: "Approved employee advance issued for the stated business purpose and subject to the applicable settlement process.",
  },
  {
    key: "project-expense",
    label: "Project expense",
    content: "Payment for the approved project expense and allocated to the project/accounting dimensions shown above.",
  },
];
