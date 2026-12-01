export type PrototypeDocumentEnvironment = "general" | "zatca";

export type PrototypeDocumentStatus = "Editable" | "Draft" | "Issued" | "Needs review" | "ZATCA failed";

export type PrototypeDocument = {
  id: string;
  type: string;
  party: string;
  date: string;
  total: string;
  status: PrototypeDocumentStatus;
  environment: PrototypeDocumentEnvironment;
  zatca?: "Cleared" | "Reported" | "Failed";
};

export const prototypeDocuments: PrototypeDocument[] = [
  { id: "INV-B2B-2026-00184", type: "VAT Invoice", party: "Almarai Trading Co.", date: "13 Aug 2026", total: "SAR 18,250.00", status: "Issued", environment: "zatca", zatca: "Cleared" },
  { id: "QT-2026-00192", type: "Quotation", party: "Aramco Projects", date: "13 Aug 2026", total: "SAR 42,900.00", status: "Editable", environment: "general" },
  { id: "PO-2026-00081", type: "Purchase Order", party: "Gulf Materials Ltd.", date: "12 Aug 2026", total: "SAR 11,300.00", status: "Editable", environment: "general" },
  { id: "INV-B2C-2026-00391", type: "VAT Invoice", party: "Saudi Build Group", date: "12 Aug 2026", total: "SAR 27,440.00", status: "Issued", environment: "zatca", zatca: "Reported" },
  { id: "DN-2026-00037", type: "Delivery Note", party: "Riyadh Site Services", date: "11 Aug 2026", total: "—", status: "Needs review", environment: "general" },
  { id: "RV-2026-00054", type: "Receipt Voucher", party: "Northline Contracting", date: "11 Aug 2026", total: "SAR 9,750.00", status: "Editable", environment: "general" },
  { id: "INV-B2B-2026-00183", type: "VAT Invoice", party: "Eastern Industrial Co.", date: "10 Aug 2026", total: "SAR 6,325.00", status: "ZATCA failed", environment: "zatca", zatca: "Failed" },
  { id: "CN-P2-2026-00018", type: "Credit Note", party: "Almarai Trading Co.", date: "10 Aug 2026", total: "SAR 1,150.00", status: "Issued", environment: "zatca", zatca: "Cleared" },
  { id: "INV-2026-00282", type: "VAT Invoice", party: "Jubail Mechanical", date: "10 Aug 2026", total: "SAR 16,850.00", status: "Editable", environment: "general" },
  { id: "CN-2026-00017", type: "Credit Note", party: "Almarai Trading Co.", date: "10 Aug 2026", total: "SAR 1,150.00", status: "Editable", environment: "general" },
  { id: "PI-2026-00042", type: "Proforma Invoice", party: "Jubail Mechanical", date: "9 Aug 2026", total: "SAR 63,800.00", status: "Editable", environment: "general" },
  { id: "SA-2026-00009", type: "Service Agreement", party: "Horizon Facilities", date: "8 Aug 2026", total: "SAR 120,000.00", status: "Editable", environment: "general" },
];

export type PrototypeDocumentType = {
  id: string;
  label: string;
  description: string;
  category: "Sales" | "Purchasing & fulfilment" | "Payments" | "Adjustments" | "Agreements" | "Other";
  environments: PrototypeDocumentEnvironment[];
  badge?: string;
};

export const prototypeDocumentTypes: PrototypeDocumentType[] = [
  { id: "vat-invoice", label: "VAT Invoice", description: "Phase 1 VAT invoice for goods and services.", category: "Sales", environments: ["general"], badge: "Phase 1" },
  { id: "zatca-b2b", label: "Standard Tax Invoice", description: "Business invoice · clear with ZATCA before issue", category: "Sales", environments: ["zatca"], badge: "Clearance" },
  { id: "zatca-b2c", label: "Simplified Tax Invoice", description: "Retail invoice · issue now and report within 24 hours", category: "Sales", environments: ["zatca"], badge: "Reporting" },
  { id: "zatca-prepayment-b2b", label: "Prepayment Tax Invoice", description: "Advance-payment tax invoice · clear before issue", category: "Sales", environments: ["zatca"], badge: "Clearance · 386" },
  { id: "zatca-prepayment-b2c", label: "Simplified Prepayment Tax Invoice", description: "Retail advance-payment tax invoice · report within 24 hours", category: "Sales", environments: ["zatca"], badge: "Reporting · 386" },
  { id: "quotation", label: "Quotation", description: "Customer-facing commercial offer.", category: "Sales", environments: ["general"] },
  { id: "proforma", label: "Proforma Invoice", description: "Preliminary invoice before final billing.", category: "Sales", environments: ["general"] },
  { id: "purchase-order", label: "Purchase Order", description: "Formal order prepared for a supplier.", category: "Purchasing & fulfilment", environments: ["general"] },
  { id: "delivery-note", label: "Delivery Note", description: "Record goods delivered to a customer or site.", category: "Purchasing & fulfilment", environments: ["general"] },
  { id: "receipt-voucher", label: "Receipt Voucher", description: "Record money received and its allocation.", category: "Payments", environments: ["general"] },
  { id: "payment-voucher", label: "Payment Voucher", description: "Record money paid to a supplier or party.", category: "Payments", environments: ["general"] },
  { id: "credit-note", label: "Credit Note", description: "Reduce or reverse a previously invoiced amount.", category: "Adjustments", environments: ["general"] },
  { id: "debit-note", label: "Debit Note", description: "Increase or adjust an amount against a reference.", category: "Adjustments", environments: ["general"] },
  { id: "service-agreement", label: "Service Agreement", description: "Define commercial scope, fees and terms.", category: "Agreements", environments: ["general"] },
  { id: "universal", label: "Universal Document", description: "Word-style document editor with rich page authoring and PDF/DOCX output.", category: "Other", environments: ["general"] },
];
