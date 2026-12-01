import type {
  Phase2AccountingControls,
  Phase2AccountingSchedule,
  Phase2AccountingSchedulePosting,
  Phase2AccountingPrototypeData,
  Phase2CustomerPayment,
  Phase2EInvoice,
  Phase2FinancialActivity,
  Phase2FixedAssetClass,
  Phase2FixedAsset,
  Phase2DepreciationRun,
  Phase2FixedAssetDisposal,
  Phase2FixedAssetTransfer,
  Phase2Expense,
  Phase2ExpenseReimbursement,
  Phase2ExpenseCategoryPolicy,
  Phase2RecurringExpenseTemplate,
  Phase2MoneyAccount,
  Phase2BankReconciliationSession,
  Phase2BankStatementLine,
  Phase2BankStatementMatch,
  Phase2BankOutstandingBookItem,
  Phase2MoneyAllocation,
  Phase2MoneyTransaction,
  Phase2Party,
  Phase2SubmissionEvent,
  Phase2SupplierBill,
  Phase2SupplierPayment,
  Phase2VatAdjustment,
  Phase2VatAccountingSettings,
  Phase2VatReturn,
} from "./types";

export const phase2Parties: Phase2Party[] = [
  { id: "party-cus-001", legalName: "Almarai Trading Co.", displayName: "Almarai Trading Co.", roles: ["Customer"], vatNumber: "310112233400003", registrationNumber: "1010482210", buyerIdType: "CRN", buyerId: "1010482210", identityStatus: "Verified", email: "accounts@almarai-trading.example", phone: "+966 11 245 8100", address: "King Fahd Road", city: "Riyadh", district: "Al Olaya", buildingNumber: "2841", postalCode: "12214", additionalNumber: "7312", country: "Saudi Arabia", countryCode: "SA", paymentTermsDays: 30, active: true, notes: "Primary B2B customer account." },
  { id: "party-cus-002", legalName: "Saudi Build Group", displayName: "Saudi Build Group", roles: ["Customer"], vatNumber: "310223344500003", registrationNumber: "1010573344", buyerIdType: "CRN", buyerId: "1010573344", identityStatus: "Verified", email: "finance@saudibuild.example", phone: "+966 11 440 2190", address: "Olaya Street", city: "Riyadh", district: "Al Olaya", buildingNumber: "3180", postalCode: "12211", additionalNumber: "6594", country: "Saudi Arabia", countryCode: "SA", paymentTermsDays: 0, active: true, notes: "Phase 2 customer with same-day settlement terms." },
  { id: "party-cus-003", legalName: "Eastern Industrial Co.", displayName: "Eastern Industrial Co.", roles: ["Customer"], vatNumber: "310334455600003", registrationNumber: "2050094412", buyerIdType: "CRN", buyerId: "2050094412", identityStatus: "Needs review", email: "ap@easternindustrial.example", phone: "+966 13 812 6110", address: "Industrial Area 2", city: "Dammam", district: "Second Industrial City", buildingNumber: "4421", postalCode: "34332", additionalNumber: "8014", country: "Saudi Arabia", countryCode: "SA", paymentTermsDays: 30, active: true, notes: "Customer identity currently requires ZATCA review on one invoice." },
  { id: "party-cus-004", legalName: "Northline Contracting", displayName: "Northline Contracting", roles: ["Customer"], vatNumber: "310445566700003", registrationNumber: "1010667284", buyerIdType: "CRN", buyerId: "1010667284", identityStatus: "Verified", email: "accounts@northline.example", phone: "+966 11 478 3004", address: "Northern Ring Road", city: "Riyadh", district: "An Nakheel", buildingNumber: "1562", postalCode: "12382", additionalNumber: "4408", country: "Saudi Arabia", countryCode: "SA", paymentTermsDays: 30, active: true, notes: "Contracting customer with an overdue receivable." },
  { id: "party-cus-005", legalName: "Riyadh Technical Works", displayName: "Riyadh Technical Works", roles: ["Customer"], vatNumber: "310556677800003", registrationNumber: "1010742029", buyerIdType: "CRN", buyerId: "1010742029", identityStatus: "Verified", email: "finance@rtw.example", phone: "+966 11 265 5510", address: "Salah Ad Din Al Ayyubi Road", city: "Riyadh", district: "Al Malaz", buildingNumber: "2238", postalCode: "12836", additionalNumber: "5176", country: "Saudi Arabia", countryCode: "SA", paymentTermsDays: 30, active: true, notes: "Standard B2B customer." },
  { id: "party-cus-006", legalName: "Horizon Facilities", displayName: "Horizon Facilities", roles: ["Customer"], vatNumber: "310667788900003", registrationNumber: "1010829184", buyerIdType: "CRN", buyerId: "1010829184", identityStatus: "Verified", email: "billing@horizonfacilities.example", phone: "+966 11 490 8802", address: "King Abdullah Road", city: "Riyadh", district: "Al Wurud", buildingNumber: "3860", postalCode: "12253", additionalNumber: "6021", country: "Saudi Arabia", countryCode: "SA", paymentTermsDays: 30, active: true, notes: "Draft Phase 2 customer activity only." },
  { id: "party-cus-007", legalName: "Riyadh Public Services Authority", displayName: "Riyadh Public Services Authority", roles: ["Customer"], vatNumber: "", registrationNumber: "7001845291", buyerIdType: "TIN", buyerId: "7001845291", identityStatus: "Verified", email: "finance@rpsa.example", phone: "+966 11 401 7000", address: "King Abdulaziz Road", city: "Riyadh", district: "Al Murabba", buildingNumber: "1402", postalCode: "12613", additionalNumber: "7785", country: "Saudi Arabia", countryCode: "SA", paymentTermsDays: 30, active: true, notes: "Non-VAT-registered institutional buyer using an alternate buyer identifier." },
  { id: "party-cus-008", legalName: "Gulf Projects International LLC", displayName: "Gulf Projects International LLC", roles: ["Customer"], vatNumber: "", identityStatus: "Verified", email: "accounts@gulfprojects.example", phone: "+971 4 555 0184", address: "Sheikh Zayed Road", city: "Dubai", country: "United Arab Emirates", countryCode: "AE", paymentTermsDays: 30, active: true, notes: "Foreign customer fixture for export-invoice readiness scenarios; Saudi buyer tax identifiers are not populated." },
  { id: "party-sup-001", legalName: "Al Falah Trading", displayName: "Al Falah Trading", roles: ["Supplier"], vatNumber: "310722334400003", registrationNumber: "1010911001", identityStatus: "Verified", email: "receivables@alfalah.example", phone: "+966 11 301 2255", address: "Exit 18 Industrial Area", city: "Riyadh", country: "Saudi Arabia", paymentTermsDays: 30, active: true, notes: "Inventory supplier; latest invoice is awaiting review." },
  { id: "party-sup-002", legalName: "Gulf Materials Ltd.", displayName: "Gulf Materials Ltd.", commercialName: "Gulf Materials", roles: ["Supplier"], vatNumber: "310987654300003", registrationNumber: "2050112402", identityStatus: "Verified", email: "accounts@gulfmaterials.example", phone: "+966 13 820 4990", address: "Second Industrial City", city: "Dammam", country: "Saudi Arabia", paymentTermsDays: 30, active: true, notes: "Inventory supplier with a partially paid bill." },
  { id: "party-sup-003", legalName: "Saudi Cement Co.", displayName: "Saudi Cement Co.", roles: ["Supplier"], vatNumber: "310823344500003", registrationNumber: "2050318810", identityStatus: "Verified", email: "billing@saudicement.example", phone: "+966 13 835 8000", address: "Eastern Region", city: "Dammam", country: "Saudi Arabia", paymentTermsDays: 30, active: true, notes: "Inventory supplier with linked stock receipt." },
  { id: "party-sup-004", legalName: "Riyadh Site Services", displayName: "Riyadh Site Services", roles: ["Supplier"], vatNumber: "310934455600003", registrationNumber: "1011004921", identityStatus: "Verified", email: "finance@riyadhsiteservices.example", phone: "+966 11 477 9080", address: "Al Sulay", city: "Riyadh", country: "Saudi Arabia", paymentTermsDays: 30, active: true, notes: "Site-services supplier with an overdue payable." },
  { id: "party-sup-005", legalName: "Eastern Equipment", displayName: "Eastern Equipment", roles: ["Supplier"], vatNumber: "310945566700003", registrationNumber: "2050881734", identityStatus: "Verified", email: "accounts@easternequipment.example", phone: "+966 13 814 2370", address: "Industrial Port Road", city: "Dammam", country: "Saudi Arabia", paymentTermsDays: 30, active: true, notes: "Equipment supplier; current posted bill is settled." },
  { id: "party-sup-006", legalName: "Cloud Business Systems", displayName: "Cloud Business Systems", roles: ["Supplier"], vatNumber: "310778899000003", registrationNumber: "1011220348", identityStatus: "Verified", email: "billing@cloudbusiness.example", phone: "+966 11 455 7020", address: "King Abdullah Financial District", city: "Riyadh", country: "Saudi Arabia", paymentTermsDays: 30, active: true, notes: "Annual business-systems support supplier used by the prepayment schedule." },
];

const phase2FixtureSubmissionContext = { environment: "Production" as const, deviceId: "EGS-RUH-01", deviceName: "Main ERP", credentialSuffix: "8C31", credentialStatus: "Active", taxpayerLegalName: "A2T Development Company", taxpayerVatNumber: "310122393500003", branchId: "branch-a2-ruh", branchName: "Riyadh Head Office", branchSellerId: "CRN 1010928104" };

export const phase2EInvoices: Phase2EInvoice[] = [
  {
    id: "INV-B2B-2026-00187", type: "VAT Invoice", party: "Riyadh Technical Works", issueDate: "22 Aug 2026", dueDate: "21 Sep 2026",
    taxable: 4200, vat: 630, total: 4830, paid: 0, balance: 4830, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Pending", paymentStatus: "Unpaid", accountingStatus: "Pending", documentStatus: "Finalized", finalizedAt: "2026-08-22T11:12:00+03:00", finalizationContext: phase2FixtureSubmissionContext, accountingSign: 1,
  },
  {
    id: "INV-B2B-2026-00184", type: "VAT Invoice", party: "Almarai Trading Co.", issueDate: "13 Aug 2026", dueDate: "12 Sep 2026",
    taxable: 15869.57, vat: 2380.43, total: 18250, paid: 10000, balance: 7100, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Cleared", paymentStatus: "Partial", accountingStatus: "Posted", documentStatus: "Issued", accountingSign: 1,
    customerDelivery: { status: "Shared", channel: "Email", occurredAt: "2026-08-13T10:02:00+03:00" },
    customerDeliveryHistory: [
      { id: "delivery-00184-email", channel: "Email", artifact: "PDF + XML", status: "Delivered", recipient: "accounts@almarai-trading.example", recipientName: "Almarai Trading Co.", occurredAt: "2026-08-13T10:02:00+03:00", actor: "Aisha Khan", includeXml: true, detail: "Cleared invoice PDF and official XML were delivered to the saved customer email." },
      { id: "delivery-00184-download", channel: "Download", artifact: "PDF", status: "Downloaded", occurredAt: "2026-08-13T09:49:00+03:00", actor: "Aisha Khan", includeXml: false, detail: "Customer-facing PDF was downloaded from the immutable cleared record." },
    ],
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-eastern" },
  },
  {
    id: "INV-B2C-2026-00391", type: "VAT Invoice", party: "Saudi Build Group", issueDate: "12 Aug 2026", dueDate: "12 Aug 2026",
    taxable: 23860.87, vat: 3579.13, total: 27440, paid: 27440, balance: 0, profile: "Simplified", submissionAction: "Reporting",
    complianceStatus: "Reported", paymentStatus: "Paid", accountingStatus: "Posted", documentStatus: "Issued", finalizationContext: phase2FixtureSubmissionContext, issuedAt: "2026-08-12T09:20:00+03:00", reportingDueAt: "2026-08-13T09:20:00+03:00", reportedAt: "2026-08-12T09:31:00+03:00", accountingSign: 1,
    customerDelivery: { status: "Shared", channel: "Portal", occurredAt: "2026-08-12T09:22:00+03:00" },
    customerDeliveryHistory: [
      { id: "delivery-00391-link", channel: "Secure link", artifact: "Secure customer page", status: "Opened", recipient: "finance@saudibuild.example", recipientName: "Saudi Build Group", occurredAt: "2026-08-12T09:22:00+03:00", actor: "Aisha Khan", includeXml: false, secureLinkSuffix: "7D2A91C4", detail: "Protected customer page was created and later opened by the recipient." },
    ],
    dimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-projects", branchId: "branch-riyadh" },
  },
  {
    id: "INV-B2C-2026-00394", type: "VAT Invoice", party: "Walk-in customer", issueDate: "22 Aug 2026", dueDate: "22 Aug 2026",
    taxable: 1565.22, vat: 234.78, total: 1800, paid: 1800, balance: 0, profile: "Simplified", submissionAction: "Reporting",
    complianceStatus: "Pending", paymentStatus: "Paid", accountingStatus: "Posted", documentStatus: "Issued", finalizationContext: phase2FixtureSubmissionContext, issuedAt: "2026-08-22T09:00:00+03:00", reportingDueAt: "2026-08-23T09:00:00+03:00", accountingSign: 1,
  },
  {
    id: "INV-B2C-2026-00393", type: "VAT Invoice", party: "Retail customer", issueDate: "22 Aug 2026", dueDate: "22 Aug 2026",
    taxable: 782.61, vat: 117.39, total: 900, paid: 900, balance: 0, profile: "Simplified", submissionAction: "Reporting",
    complianceStatus: "Pending", paymentStatus: "Paid", accountingStatus: "Posted", documentStatus: "Issued", finalizationContext: phase2FixtureSubmissionContext, issuedAt: "2026-08-22T10:45:00+03:00", reportingDueAt: "2026-08-23T10:45:00+03:00", accountingSign: 1,
  },
  {
    id: "INV-B2C-2026-00392", type: "VAT Invoice", party: "Counter sale", issueDate: "20 Aug 2026", dueDate: "20 Aug 2026",
    taxable: 2608.7, vat: 391.3, total: 3000, paid: 3000, balance: 0, profile: "Simplified", submissionAction: "Reporting",
    complianceStatus: "Pending", paymentStatus: "Paid", accountingStatus: "Posted", documentStatus: "Issued", finalizationContext: phase2FixtureSubmissionContext, issuedAt: "2026-08-20T14:00:00+03:00", reportingDueAt: "2026-08-21T14:00:00+03:00", accountingSign: 1,
  },
  {
    id: "INV-B2B-2026-00183", type: "VAT Invoice", party: "Eastern Industrial Co.", issueDate: "10 Aug 2026", dueDate: "9 Sep 2026",
    taxable: 5500, vat: 825, total: 6325, paid: 0, balance: 6325, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Needs review", paymentStatus: "Unpaid", accountingStatus: "Pending", documentStatus: "Needs attention", accountingSign: 1,
  },
  {
    id: "CN-P2-2026-00018", type: "Credit Note", party: "Almarai Trading Co.", issueDate: "14 Aug 2026", dueDate: "14 Aug 2026",
    taxable: 1000, vat: 150, total: 1150, paid: 0, balance: 0, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Cleared", paymentStatus: "Paid", accountingStatus: "Posted", documentStatus: "Issued", accountingSign: -1,
    relatedInvoiceId: "INV-B2B-2026-00184", adjustmentReasonCode: "price-reduction", adjustmentReasonReference: "Approved commercial adjustment",
    adjustmentEvidencePolicy: "Recommended",
    adjustmentEvidence: [{
      id: "EVD-CN18-001", category: "Price-change approval", title: "Approved commercial price adjustment", referenceNumber: "APR-2026-144", evidenceDate: "2026-08-14",
      description: "Customer-approved price reduction supporting the credit note.", filename: "customer-price-adjustment-approval.pdf", sizeBytes: 428032, mimeType: "application/pdf",
      uploadedAt: "2026-08-14T13:35:00+03:00", uploadedBy: "Abdul Azeem", state: "Retained", retentionScope: "Issuance snapshot", retainedAt: "2026-08-14T13:40:00+03:00", reasonCodeSnapshot: "price-reduction", sourceInvoiceIds: ["INV-B2B-2026-00184"],
    }],
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-eastern" },
  },
  {
    id: "INV-B2B-2026-00182", type: "VAT Invoice", party: "Northline Contracting", issueDate: "1 Jul 2026", dueDate: "31 Jul 2026",
    taxable: 10000, vat: 1500, total: 11500, paid: 3000, balance: 8500, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Cleared", paymentStatus: "Overdue", accountingStatus: "Posted", documentStatus: "Issued", accountingSign: 1,
    dimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-projects", branchId: "branch-riyadh" },
  },
  {
    id: "INV-B2B-2026-00181", type: "VAT Invoice", party: "Riyadh Technical Works", issueDate: "5 Aug 2026", dueDate: "4 Sep 2026",
    taxable: 8000, vat: 1200, total: 9200, paid: 0, balance: 9200, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Cleared", paymentStatus: "Unpaid", accountingStatus: "Pending", documentStatus: "Issued", accountingSign: 1,
  },
  {
    id: "INV-B2B-2026-00185", type: "VAT Invoice", party: "Horizon Facilities", issueDate: "16 Aug 2026", dueDate: "15 Sep 2026",
    taxable: 32000, vat: 4800, total: 36800, paid: 0, balance: 36800, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Pending", paymentStatus: "Unpaid", accountingStatus: "Pending", documentStatus: "Draft", accountingSign: 1,
  },
  {
    id: "INV-B2B-2026-00186", type: "VAT Invoice", party: "Najd Engineering Services", issueDate: "18 Aug 2026", dueDate: "17 Sep 2026",
    taxable: 12400, vat: 1860, total: 14260, paid: 0, balance: 14260, profile: "Standard", submissionAction: "Clearance",
    complianceStatus: "Pending", paymentStatus: "Unpaid", accountingStatus: "Pending", documentStatus: "Needs attention", accountingSign: 1,
  },
];

export const phase2SubmissionEvents: Phase2SubmissionEvent[] = [
  { id: "evt-187-validation", invoiceId: "INV-B2B-2026-00187", action: "Validation", status: "Passed", tone: "success", occurredAt: "Today · 11:11", detail: "Local Standard-invoice validation passed and the clearance snapshot was finalized." },
  { id: "evt-394-validation", invoiceId: "INV-B2C-2026-00394", action: "Validation", status: "Passed", tone: "success", occurredAt: "Today · 09:00", detail: "Local simplified-invoice validation passed before issuance." },
  { id: "evt-394-accounting", invoiceId: "INV-B2C-2026-00394", action: "Accounting", status: "Posted", tone: "success", occurredAt: "Today · 09:00", detail: "Accounting posted when the simplified invoice was issued." },
  { id: "evt-393-report", invoiceId: "INV-B2C-2026-00393", action: "Reporting", submissionContext: phase2FixtureSubmissionContext, status: "Transport failed", tone: "warning", occurredAt: "Today · 11:02", detail: "ZATCA reporting could not be reached. The issued simplified invoice remains unchanged and can be reported again.", attempt: 1, issueKind: "Technical retry", retryable: true, responseOutcome: "Transport failure", code: "REPORTING_TIMEOUT", retainedPayload: true, nextRetryAt: "Today · 11:07", deliveryIdentitySuffix: "92A7D134", payloadFingerprintSuffix: "6F31C8B2" },
  { id: "evt-393-validation", invoiceId: "INV-B2C-2026-00393", action: "Validation", status: "Passed", tone: "success", occurredAt: "Today · 10:45", detail: "Local simplified-invoice validation passed before issuance." },
  { id: "evt-393-accounting", invoiceId: "INV-B2C-2026-00393", action: "Accounting", status: "Posted", tone: "success", occurredAt: "Today · 10:45", detail: "Accounting posted when the simplified invoice was issued." },
  { id: "evt-392-validation", invoiceId: "INV-B2C-2026-00392", action: "Validation", status: "Passed", tone: "success", occurredAt: "20 Aug 2026 · 14:00", detail: "Local simplified-invoice validation passed before issuance." },
  { id: "evt-392-accounting", invoiceId: "INV-B2C-2026-00392", action: "Accounting", status: "Posted", tone: "success", occurredAt: "20 Aug 2026 · 14:00", detail: "Accounting posted when the simplified invoice was issued." },
  { id: "evt-186-clearance", invoiceId: "INV-B2B-2026-00186", action: "Clearance", submissionContext: phase2FixtureSubmissionContext, status: "Transport failed", tone: "warning", occurredAt: "Today · 11:05", detail: "ZATCA could not be reached after the finalized document was prepared. The same snapshot can be retried safely.", attempt: 1, issueKind: "Technical retry", retryable: true, responseOutcome: "Transport failure", code: "TRANSPORT_TIMEOUT", retainedPayload: true, nextRetryAt: "Today · 11:10", deliveryIdentitySuffix: "18D22FE4", payloadFingerprintSuffix: "AC91D011" },
  { id: "evt-186-validation", invoiceId: "INV-B2B-2026-00186", action: "Validation", status: "Passed", tone: "success", occurredAt: "Today · 11:04", detail: "Local Phase 2 validation passed before finalization." },
  { id: "evt-281-clear", invoiceId: "INV-B2B-2026-00184", action: "Clearance", submissionContext: phase2FixtureSubmissionContext, status: "Cleared", tone: "success", occurredAt: "Today · 09:38", detail: "Standard invoice accepted and cleared by ZATCA.", attempt: 1, responseOutcome: "Accepted", httpStatus: 200, zatcaRequestId: "REQ-CLR-00184", deliveryIdentitySuffix: "7310FA2C", payloadFingerprintSuffix: "D40B8A31" },
  { id: "evt-281-post", invoiceId: "INV-B2B-2026-00184", action: "Accounting", status: "Posted", tone: "success", occurredAt: "Today · 09:38", detail: "Receivable, revenue and output VAT posting created after issuance." },
  { id: "evt-281-delivery", invoiceId: "INV-B2B-2026-00184", action: "Delivery", status: "Delivered", tone: "success", occurredAt: "13 Aug 2026 · 10:02", detail: "Cleared invoice PDF and official XML delivered to the customer by email." },
  { id: "evt-391-report", invoiceId: "INV-B2C-2026-00391", action: "Reporting", submissionContext: phase2FixtureSubmissionContext, status: "Reported", tone: "success", occurredAt: "Today · 09:31", detail: "Simplified invoice reported successfully.", attempt: 1, responseOutcome: "Accepted", httpStatus: 200, zatcaRequestId: "REQ-RPT-00391", deliveryIdentitySuffix: "0F83C2A1", payloadFingerprintSuffix: "C03AB7E2" },
  { id: "evt-391-delivery", invoiceId: "INV-B2C-2026-00391", action: "Delivery", status: "Opened", tone: "success", occurredAt: "12 Aug 2026 · 09:22", detail: "Secure customer page created for the issued simplified invoice and opened by the recipient." },
  { id: "evt-183-clearance", invoiceId: "INV-B2B-2026-00183", action: "Clearance", submissionContext: phase2FixtureSubmissionContext, status: "Rejected", tone: "danger", occurredAt: "Yesterday · 16:12", detail: "Buyer VAT registration data was rejected during clearance.", attempt: 1, issueKind: "Business correction", retryable: false, responseOutcome: "Rejected", httpStatus: 400, zatcaRequestId: "REQ-CLR-00183", code: "BR-KSA-46", retainedPayload: true, deliveryIdentitySuffix: "F091D8B4", payloadFingerprintSuffix: "7A1D35E9" },
  { id: "evt-183-validation", invoiceId: "INV-B2B-2026-00183", action: "Validation", status: "Passed", tone: "success", occurredAt: "Yesterday · 16:10", detail: "Local Phase 2 validation passed before finalization." },
  { id: "evt-cn18", invoiceId: "CN-P2-2026-00018", action: "Clearance", submissionContext: phase2FixtureSubmissionContext, status: "Cleared", tone: "success", occurredAt: "Yesterday · 13:44", detail: "Credit note cleared and applied to INV-B2B-2026-00184.", attempt: 1, responseOutcome: "Accepted", httpStatus: 200, zatcaRequestId: "REQ-CLR-CN00018", deliveryIdentitySuffix: "B8710ED1", payloadFingerprintSuffix: "1E4A0CB9" },
  { id: "evt-182-clear", invoiceId: "INV-B2B-2026-00182", action: "Clearance", submissionContext: phase2FixtureSubmissionContext, status: "Cleared with warning", tone: "warning", occurredAt: "1 Jul 2026 · 10:18", detail: "The Standard invoice was accepted and cleared, with a seller-address warning returned for review.", attempt: 1, responseOutcome: "Accepted with warnings", httpStatus: 200, zatcaRequestId: "REQ-CLR-00182", warningCodes: ["SELLER_ADDRESS_WARNING"], warningDetails: ["Review the issuing branch National Address before future submissions."], retainedPayload: true, deliveryIdentitySuffix: "2C188A70", payloadFingerprintSuffix: "8FE041B2" },
  { id: "evt-181-accounting-ready", invoiceId: "INV-B2B-2026-00181", action: "Accounting", status: "Pending", tone: "neutral", occurredAt: "5 Aug 2026 · 10:22", detail: "ZATCA clearance is complete; the immutable invoice is waiting for accounting handoff." },
  { id: "evt-181-clear", invoiceId: "INV-B2B-2026-00181", action: "Clearance", submissionContext: phase2FixtureSubmissionContext, status: "Cleared", tone: "success", occurredAt: "5 Aug 2026 · 10:22", detail: "Standard invoice cleared by ZATCA. Accounting posting remains an independent state.", attempt: 1, responseOutcome: "Accepted", httpStatus: 200, zatcaRequestId: "REQ-CLR-00181", deliveryIdentitySuffix: "80A3164F", payloadFingerprintSuffix: "E13359C0" },
];

export const phase2SupplierBills: Phase2SupplierBill[] = [
  {
    id: "BILL-2026-00092", supplierInvoiceNumber: "AF-77820", supplier: "Al Falah Trading", supplierVatNumber: "310722334400003",
    issueDate: "15 Aug 2026", receivedDate: "16 Aug 2026", dueDate: "14 Sep 2026", taxable: 5000, vat: 750, total: 5750, paid: 0,
    balance: 5750, status: "Unpaid", accountingStatus: "Pending", documentStatus: "Inbox", source: "Upload", category: "Inventory purchases",
    project: "ARAMCO-01", attachmentName: "AF-77820.pdf", inventoryRelated: true, inventoryLinkStatus: "Needs receipt link", inventoryReceiptRefs: [], purchasePostingMode: null,
    notes: "Received from supplier and awaiting review before posting.",
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-eastern" },
  },
  {
    id: "BILL-2026-00091", supplierInvoiceNumber: "GM-44918", supplier: "Gulf Materials Ltd.", supplierVatNumber: "310987654300003",
    issueDate: "12 Aug 2026", receivedDate: "12 Aug 2026", dueDate: "11 Sep 2026", taxable: 20000, vat: 3000, total: 23000, paid: 8000,
    balance: 15000, status: "Partial", accountingStatus: "Posted", documentStatus: "Posted", source: "Electronic import", category: "Inventory purchases",
    project: "ARAMCO-01", attachmentName: "GM-44918.xml", inventoryRelated: true, inventoryLinkStatus: "Needs receipt link", inventoryReceiptRefs: [], purchasePostingMode: "Inventory clearing",
    notes: "Inventory invoice posted to receipt clearing until stock receipt is linked.",
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-eastern" },
  },
  {
    id: "BILL-2026-00090", supplierInvoiceNumber: "SC-89413", supplier: "Saudi Cement Co.", supplierVatNumber: "310823344500003",
    issueDate: "7 Aug 2026", receivedDate: "8 Aug 2026", dueDate: "6 Sep 2026", taxable: 12000, vat: 1800, total: 13800, paid: 0,
    balance: 13800, status: "Unpaid", accountingStatus: "Posted", documentStatus: "Posted", source: "Upload", category: "Inventory purchases",
    project: "ARAMCO-01", attachmentName: "SC-89413.pdf", inventoryRelated: true, inventoryLinkStatus: "Linked", inventoryReceiptRefs: ["move-007"], purchasePostingMode: "Inventory clearing",
    notes: "Linked to an immutable inventory receipt so the purchase and stock receipt remain one economic transaction.",
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-eastern" },
  },
  {
    id: "BILL-2026-00084", supplierInvoiceNumber: "RSS-23071", supplier: "Riyadh Site Services", supplierVatNumber: "310934455600003",
    issueDate: "15 Jul 2026", receivedDate: "16 Jul 2026", dueDate: "14 Aug 2026", taxable: 7608.7, vat: 1141.3, total: 8750, paid: 0,
    balance: 8750, status: "Overdue", accountingStatus: "Posted", documentStatus: "Posted", source: "Manual", category: "Site services",
    project: "RYD-12", attachmentName: "RSS-23071.pdf", inventoryRelated: false, inventoryLinkStatus: "Not inventory", inventoryReceiptRefs: [], purchasePostingMode: "Direct",
    notes: "Site services bill with no inventory effect.",
    dimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-projects", branchId: "branch-riyadh" },
  },
  {
    id: "BILL-2026-00083", supplierInvoiceNumber: "EE-2026-1088", supplier: "Eastern Equipment", supplierVatNumber: "310945566700003",
    issueDate: "4 Jul 2026", receivedDate: "4 Jul 2026", dueDate: "3 Aug 2026", taxable: 15652.17, vat: 2347.83, total: 18000, paid: 18000,
    balance: 0, status: "Paid", accountingStatus: "Posted", documentStatus: "Posted", source: "Electronic import", category: "Equipment",
    project: "RYD-12", attachmentName: "EE-2026-1088.xml", inventoryRelated: false, inventoryLinkStatus: "Not inventory", inventoryReceiptRefs: [], purchasePostingMode: "Direct",
    notes: "Equipment bill settled in full.",
    dimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-riyadh" },
  },
  {
    id: "BILL-2026-00082", supplierInvoiceNumber: "CBS-SUPPORT-2607", supplier: "Cloud Business Systems", supplierVatNumber: "310778899000003",
    issueDate: "1 Jul 2026", receivedDate: "1 Jul 2026", dueDate: "31 Jul 2026", taxable: 12000, vat: 1800, total: 13800, paid: 0,
    balance: 13800, status: "Overdue", accountingStatus: "Posted", documentStatus: "Posted", source: "Electronic import", category: "Prepaid expenses",
    project: "", attachmentName: "CBS-SUPPORT-2607.xml", inventoryRelated: false, inventoryLinkStatus: "Not inventory", inventoryReceiptRefs: [], purchasePostingMode: "Direct",
    notes: "Annual support contract capitalized to Prepaid expenses and recognized monthly through Accounting Schedules.",
    dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" },
  },
];

export const phase2Expenses: Phase2Expense[] = [
  {
    id: "EXP-2026-0014", date: "16 Aug 2026", merchant: "Riyadh Office Supply", merchantVatNumber: "310556677800003", supplierInvoiceNumber: "ROS-1608-44",
    category: "Office expense", description: "Printer consumables and site-office stationery", taxable: 650, vat: 97.5, total: 747.5, vatTreatment: "Recoverable input VAT",
    paymentMode: "Company paid", accountId: "bank-main", method: "Card", project: "ARAMCO-01", costCenter: "Site administration", receiptName: "ROS-1608-44.pdf", receiptNumber: "POS-8844",
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-eastern" },
    notes: "Corporate card purchase with tax receipt attached.", source: "Receipt upload", status: "Posted", submittedAt: "16 Aug 2026 · 10:15", postedAt: "16 Aug 2026 · 10:18", postedBy: "Administrator", idempotencyKey: "fixture-expense-0014",
  },
  {
    id: "EXP-2026-0013", date: "15 Aug 2026", merchant: "Aramco Fuel Station", merchantVatNumber: "310667788900003", supplierInvoiceNumber: "FUEL-88219",
    category: "Fuel & travel", description: "Project vehicle fuel", taxable: 400, vat: 60, total: 460, vatTreatment: "Recoverable input VAT", paymentMode: "Company paid", accountId: "petty-cash", method: "Cash",
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-transport", departmentId: "dept-projects", branchId: "branch-eastern" },
    project: "ARAMCO-01", costCenter: "Site transport", receiptName: "fuel-88219.jpg", receiptNumber: "88219", notes: "Site vehicle fuel receipt.", source: "Receipt upload", status: "Posted", submittedAt: "15 Aug 2026 · 18:40", postedAt: "15 Aug 2026 · 18:43", postedBy: "Administrator", idempotencyKey: "fixture-expense-0013",
  },
  {
    id: "EXP-2026-0012", date: "14 Aug 2026", merchant: "Riyadh Metro & Taxi", merchantVatNumber: "", supplierInvoiceNumber: "", category: "Fuel & travel", description: "Employee site travel reimbursement",
    taxable: 230, vat: 0, total: 230, vatTreatment: "No VAT", paymentMode: "Employee paid", method: "Other", employeeName: "Abdul Azeem", project: "RYD-12", costCenter: "Engineering",
    dimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-riyadh" },
    receiptName: "site-travel-14aug.pdf", receiptNumber: "TRAVEL-14AUG", notes: "Employee paid personally; reimbursement partially settled.", source: "Receipt upload", status: "Posted", submittedAt: "14 Aug 2026 · 17:10", postedAt: "14 Aug 2026 · 17:18", postedBy: "Administrator", idempotencyKey: "fixture-expense-0012",
  },
  {
    id: "EXP-2026-0011", date: "16 Aug 2026", merchant: "Site Refreshments", merchantVatNumber: "", supplierInvoiceNumber: "", category: "Office expense", description: "Site meeting refreshments",
    taxable: 345, vat: 0, total: 345, vatTreatment: "No VAT", paymentMode: "Employee paid", method: "Other", employeeName: "Storekeeper", project: "ARAMCO-01", costCenter: "Site administration",
    dimensions: { projectId: "project-aramco", costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-eastern" },
    receiptName: "", receiptNumber: "", notes: "Receipt still required before posting.", source: "Manual", status: "Submitted", submittedAt: "16 Aug 2026 · 11:05", idempotencyKey: "fixture-expense-0011",
  },
  {
    id: "EXP-2026-0010", date: "16 Aug 2026", merchant: "Cloud Services", merchantVatNumber: "", supplierInvoiceNumber: "", category: "Office expense", description: "Draft software subscription expense",
    taxable: 220, vat: 0, total: 220, vatTreatment: "No VAT", paymentMode: "Company paid", accountId: "bank-main", method: "Card", project: "", costCenter: "Administration", receiptName: "", receiptNumber: "",
    dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" },
    notes: "Draft only; no accounting or cash effect yet.", source: "Manual", status: "Draft", idempotencyKey: "fixture-expense-0010",
  },
  {
    id: "EXP-2026-0009", date: "10 Aug 2026", merchant: "Parking", merchantVatNumber: "", supplierInvoiceNumber: "", category: "Fuel & travel", description: "Duplicate parking receipt corrected by reversal",
    taxable: 50, vat: 0, total: 50, vatTreatment: "No VAT", paymentMode: "Company paid", accountId: "petty-cash", method: "Cash", project: "RYD-12", costCenter: "Engineering", receiptName: "parking-duplicate.jpg", receiptNumber: "PK-991",
    dimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-riyadh" },
    notes: "Duplicate receipt reversed; historical entry retained.", source: "Receipt upload", status: "Reversed", reversalDate: "10 Aug 2026", submittedAt: "10 Aug 2026 · 12:05", postedAt: "10 Aug 2026 · 12:08", postedBy: "Administrator", reversedAt: "10 Aug 2026 · 12:20", reversedBy: "Administrator", reversalReason: "Duplicate receipt", idempotencyKey: "fixture-expense-0009",
  },
];

export const phase2ExpenseReimbursements: Phase2ExpenseReimbursement[] = [
  { id: "REIMB-2026-0001", expenseId: "EXP-2026-0012", employeeName: "Abdul Azeem", date: "16 Aug 2026", amount: 100, accountId: "cash-office", method: "Cash", reference: "CASH-REIMB-0816", notes: "Partial reimbursement; SAR 130 remains outstanding.", status: "Posted", idempotencyKey: "fixture-reimb-0001" },
];

export const phase2ExpenseCategoryPolicies: Phase2ExpenseCategoryPolicy[] = [
  { id: "exp-policy-office", accountName: "Office expense", receiptRequired: true, defaultVatTreatment: "Recoverable input VAT", approvalThreshold: 1000, active: true, notes: "Standard office operating spend. Tax receipt required before recoverable VAT can be posted." },
  { id: "exp-policy-travel", accountName: "Fuel & travel", receiptRequired: true, defaultVatTreatment: "Recoverable input VAT", approvalThreshold: 1500, active: true, notes: "Fuel, local transport and business travel. Employee-paid items become reimbursement claims." },
  { id: "exp-policy-petty", accountName: "Petty cash expense", receiptRequired: true, defaultVatTreatment: "No VAT", approvalThreshold: 500, active: true, notes: "Small cash expenses with controlled evidence." },
  { id: "exp-policy-professional", accountName: "Professional services", receiptRequired: true, defaultVatTreatment: "Recoverable input VAT", approvalThreshold: 5000, active: true, notes: "Use Purchases instead when the supplier invoice should remain payable rather than being paid immediately." },
  { id: "exp-policy-other", accountName: "Other expense", receiptRequired: true, defaultVatTreatment: "No VAT", approvalThreshold: 1000, active: true, notes: "Fallback operating expense category; finance review expected." },
];

export const phase2RecurringExpenseTemplates: Phase2RecurringExpenseTemplate[] = [
  { id: "RECUR-EXP-0001", name: "Cloud productivity subscription", merchant: "Cloud Services", category: "Office expense", description: "Monthly cloud productivity subscription", taxable: 220, vat: 0, vatTreatment: "No VAT", accountId: "bank-main", method: "Card", frequency: "Monthly", nextExpenseDate: "16 Sep 2026", project: "", costCenter: "Administration", notes: "Generate a draft for finance review; never auto-post.", active: true, lastGeneratedAt: "16 Aug 2026", dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
  { id: "RECUR-EXP-0002", name: "Office internet service", merchant: "Business Telecom", category: "Utilities expense", description: "Monthly office connectivity charge", taxable: 650, vat: 97.5, vatTreatment: "Recoverable input VAT", accountId: "bank-main", method: "Bank transfer", frequency: "Monthly", nextExpenseDate: "1 Sep 2026", project: "", costCenter: "Administration", notes: "Receipt/tax invoice must be attached before posting Input VAT.", active: true, dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
  { id: "RECUR-EXP-0003", name: "Annual domain renewals", merchant: "Domain Registrar", category: "Office expense", description: "Annual company domain renewals", taxable: 780, vat: 0, vatTreatment: "No VAT", accountId: "bank-main", method: "Card", frequency: "Annual", nextExpenseDate: "20 Jan 2027", project: "", costCenter: "Administration", notes: "Annual reminder template.", active: false, dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
];

export const phase2MoneyAccounts: Phase2MoneyAccount[] = [
  { id: "bank-main", name: "Main bank · 1842", type: "Bank", balance: 175502.5, currency: "SAR", ledgerAccountId: "coa-1000", bankName: "Riyadh Bank", accountNumber: "0000608010161842", iban: "SA0380000000608010161842", branchId: "branch-riyadh", reconciliationRequired: true, active: true, notes: "Primary operating account for customer receipts, supplier payments and company transfers." },
  { id: "cash-office", name: "Office cash", type: "Cash", balance: 5700, currency: "SAR", ledgerAccountId: "coa-1010", branchId: "branch-riyadh", reconciliationRequired: false, active: true, notes: "Controlled office cash float." },
  { id: "petty-cash", name: "Petty cash", type: "Cash", balance: 1740, currency: "SAR", ledgerAccountId: "coa-1020", branchId: "branch-riyadh", reconciliationRequired: false, active: true, notes: "Small operating cash purchases and reimbursements." },
];


export const phase2MoneyTransactions: Phase2MoneyTransaction[] = [
  {
    id: "MNY-2026-0012", type: "Money in", date: "16 Aug 2026", amount: 12500, accountId: "bank-main",
    counterparty: "Unidentified bank credit", description: "Incoming bank transaction awaiting customer match", category: "Uncategorized",
    reference: "BANK-CR-88192", method: "Bank transfer", source: "Imported", reconciliationStatus: "Unmatched", notes: "Imported statement line. Match to a posted sales invoice before treating it as settled.", idempotencyKey: "fixture-money-0012",
  },
  {
    id: "MNY-2026-0011", type: "Money out", date: "15 Aug 2026", amount: 650, accountId: "bank-main",
    counterparty: "Bank charges", description: "Monthly account and transfer charges", category: "Bank fees",
    dimensions: { costCenterId: "cc-administration", departmentId: "dept-finance", branchId: "branch-riyadh" },
    reference: "BANK-FEE-AUG", method: "Bank transfer", source: "Imported", reconciliationStatus: "Not required", notes: "Categorized direct bank expense; no supplier bill is required for reconciliation.", idempotencyKey: "fixture-money-0011",
  },
  {
    id: "TRF-2026-0003", type: "Transfer", date: "12 Aug 2026", amount: 2000, accountId: "bank-main", counterAccountId: "petty-cash",
    counterparty: "Internal transfer", description: "Petty cash funding", category: "Transfer", reference: "PC-AUG-01", method: "Bank transfer",
    source: "Manual", reconciliationStatus: "Not required", notes: "Internal movement only; total company cash is unchanged.", idempotencyKey: "fixture-transfer-0003",
  },
];

export const phase2MoneyAllocations: Phase2MoneyAllocation[] = [];

export const phase2BankReconciliationSessions: Phase2BankReconciliationSession[] = [
  {
    id: "BANK-REC-2026-0001", accountId: "bank-main", statementName: "MainBank-Aug-2026.csv", periodFrom: "1 Aug 2026", periodTo: "16 Aug 2026",
    openingStatementBalance: 151960, closingStatementBalance: 175227.5, status: "In progress", importedAt: "16 Aug 2026 · 09:58", importedBy: "Administrator", idempotencyKey: "fixture-bank-rec-0001",
  },
];

export const phase2BankStatementLines: Phase2BankStatementLine[] = [
  { id: "BSL-0001", sessionId: "BANK-REC-2026-0001", date: "3 Aug 2026", description: "EASTERN EQUIPMENT EE-1088", reference: "EE-1088-SETTLED", amount: -18000, statementBalance: 133960, status: "Open", sourceRow: 2 },
  { id: "BSL-0002", sessionId: "BANK-REC-2026-0001", date: "12 Aug 2026", description: "SAUDI BUILD GROUP RECEIPT", reference: "SBG-391", amount: 27440, statementBalance: 161400, status: "Open", sourceRow: 3 },
  { id: "BSL-0003", sessionId: "BANK-REC-2026-0001", date: "12 Aug 2026", description: "PETTY CASH FUNDING", reference: "PC-AUG-01", amount: -2000, statementBalance: 159400, status: "Open", sourceRow: 4 },
  { id: "BSL-0004", sessionId: "BANK-REC-2026-0001", date: "14 Aug 2026", description: "GULF MATERIALS LTD", reference: "GM-44918-P1", amount: -8000, statementBalance: 151400, status: "Open", sourceRow: 5 },
  { id: "BSL-0005", sessionId: "BANK-REC-2026-0001", date: "15 Aug 2026", description: "MONTHLY ACCOUNT CHARGES", reference: "BANK-FEE-AUG", amount: -650, statementBalance: 150750, status: "Open", sourceRow: 6 },
  { id: "BSL-0006", sessionId: "BANK-REC-2026-0001", date: "15 Aug 2026", description: "ALMARAI TRADING ALM-TRX-8841", reference: "ALM-TRX-8841", amount: 10000, statementBalance: 160750, status: "Open", sourceRow: 7 },
  { id: "BSL-0007", sessionId: "BANK-REC-2026-0001", date: "15 Aug 2026", description: "NORTHLINE CONTRACTING", reference: "NLC-778", amount: 3000, statementBalance: 163750, status: "Open", sourceRow: 8 },
  { id: "BSL-0008", sessionId: "BANK-REC-2026-0001", date: "16 Aug 2026", description: "UNIDENTIFIED BANK CREDIT", reference: "BANK-CR-88192", amount: 12500, statementBalance: 176250, status: "Open", sourceRow: 9 },
  { id: "BSL-0009", sessionId: "BANK-REC-2026-0001", date: "16 Aug 2026", description: "POS SETTLEMENT SERVICE FEE", reference: "POS-FEE-1608", amount: -275, statementBalance: 175975, status: "Open", sourceRow: 10 },
  { id: "BSL-0010", sessionId: "BANK-REC-2026-0001", date: "16 Aug 2026", description: "RIYADH OFFICE SUPPLY POS-8844", reference: "POS-8844", amount: -747.5, statementBalance: 175227.5, status: "Open", sourceRow: 11 },
];

export const phase2BankOutstandingBookItems: Phase2BankOutstandingBookItem[] = [];

export const phase2BankStatementMatches: Phase2BankStatementMatch[] = [
  { id: "BM-2026-0001", sessionId: "BANK-REC-2026-0001", statementLineId: "BSL-0001", bookEntryId: "PAY-OUT-0027", amount: 18000, method: "Manual", matchedAt: "16 Aug 2026 · 10:01", matchedBy: "Administrator", idempotencyKey: "fixture-bank-match-0001" },
  { id: "BM-2026-0002", sessionId: "BANK-REC-2026-0001", statementLineId: "BSL-0002", bookEntryId: "PAY-IN-0045", amount: 27440, method: "Suggested", matchedAt: "16 Aug 2026 · 10:02", matchedBy: "Administrator", idempotencyKey: "fixture-bank-match-0002" },
  { id: "BM-2026-0003", sessionId: "BANK-REC-2026-0001", statementLineId: "BSL-0003", bookEntryId: "TRF-2026-0003:out", amount: 2000, method: "Suggested", matchedAt: "16 Aug 2026 · 10:02", matchedBy: "Administrator", idempotencyKey: "fixture-bank-match-0003" },
  { id: "BM-2026-0004", sessionId: "BANK-REC-2026-0001", statementLineId: "BSL-0004", bookEntryId: "PAY-OUT-0028", amount: 8000, method: "Suggested", matchedAt: "16 Aug 2026 · 10:03", matchedBy: "Administrator", idempotencyKey: "fixture-bank-match-0004" },
  { id: "BM-2026-0005", sessionId: "BANK-REC-2026-0001", statementLineId: "BSL-0006", bookEntryId: "PAY-IN-0046", amount: 10000, method: "Suggested", matchedAt: "16 Aug 2026 · 10:03", matchedBy: "Administrator", idempotencyKey: "fixture-bank-match-0005" },
  { id: "BM-2026-0006", sessionId: "BANK-REC-2026-0001", statementLineId: "BSL-0007", bookEntryId: "PAY-IN-0044", amount: 3000, method: "Suggested", matchedAt: "16 Aug 2026 · 10:04", matchedBy: "Administrator", idempotencyKey: "fixture-bank-match-0006" },
  { id: "BM-2026-0007", sessionId: "BANK-REC-2026-0001", statementLineId: "BSL-0010", bookEntryId: "EXP-2026-0014", amount: 747.5, method: "Suggested", matchedAt: "16 Aug 2026 · 10:22", matchedBy: "Administrator", idempotencyKey: "fixture-bank-match-0007" },
];

export const phase2FinancialActivity: Phase2FinancialActivity[] = [
  { id: "fa-exp-14", date: "16 Aug 2026 · 10:18", title: "Expense posted", detail: "Riyadh Office Supply · Office expense · ARAMCO-24", amount: 747.5, direction: "out", reference: "EXP-2026-0014" },
  { id: "fa-reimb-1", date: "16 Aug 2026 · 10:10", title: "Employee reimbursement paid", detail: "Abdul Azeem · EXP-2026-0012 · Office cash", amount: 100, direction: "out", reference: "REIMB-2026-0001" },
  { id: "fa-exp-13", date: "15 Aug 2026 · 18:43", title: "Expense posted", detail: "Aramco Fuel Station · Fuel & travel · ARAMCO-24", amount: 460, direction: "out", reference: "EXP-2026-0013" },
  { id: "fa-exp-12", date: "14 Aug 2026 · 17:18", title: "Employee expense posted", detail: "Riyadh Metro & Taxi · employee reimbursement payable", amount: 230, direction: "journal", reference: "EXP-2026-0012" },
  { id: "fa-money-12", date: "16 Aug 2026 · 08:48", title: "Bank transaction imported", detail: "Unidentified bank credit · Main bank · unmatched", amount: 12500, direction: "in", reference: "MNY-2026-0012" },
  { id: "fa-money-11", date: "15 Aug 2026 · 18:06", title: "Bank fee categorized", detail: "Monthly account and transfer charges · Bank fees", amount: 650, direction: "out", reference: "MNY-2026-0011" },
  { id: "fa-transfer-3", date: "12 Aug 2026 · 09:10", title: "Money transferred", detail: "Main bank · 1842 → Petty cash", amount: 2000, direction: "journal", reference: "TRF-2026-0003" },
  { id: "fa-1", date: "16 Aug 2026 · 09:38", title: "Sales invoice posted", detail: "Almarai Trading Co. · receivable, revenue and VAT", amount: 18250, direction: "journal", reference: "INV-B2B-2026-00184" },
  { id: "fa-2", date: "15 Aug 2026 · 14:20", title: "Customer payment received", detail: "Northline Contracting · Main bank", amount: 3000, direction: "in", reference: "PAY-IN-0044" },
  { id: "fa-3", date: "14 Aug 2026 · 11:42", title: "Supplier payment", detail: "Gulf Materials Ltd. · Main bank", amount: 8000, direction: "out", reference: "PAY-OUT-0028" },
  { id: "fa-4", date: "13 Aug 2026 · 16:05", title: "Supplier bill posted", detail: "Saudi Cement Co. · payable and input VAT", amount: 13800, direction: "journal", reference: "BILL-2026-00090" },
];

export const phase2CustomerPayments: Phase2CustomerPayment[] = [
  { id: "PAY-IN-0046", receiptId: "REC-CUS-00046", invoiceId: "INV-B2B-2026-00184", customer: "Almarai Trading Co.", receivedDate: "15 Aug 2026", amount: 10000, accountId: "bank-main", method: "Bank transfer", reference: "ALM-TRX-8841", notes: "Part payment received against invoice.", idempotencyKey: "fixture-pay-in-0046" },
  { id: "PAY-IN-0045", receiptId: "REC-CUS-00045", invoiceId: "INV-B2C-2026-00391", customer: "Saudi Build Group", receivedDate: "12 Aug 2026", amount: 27440, accountId: "bank-main", method: "Bank transfer", reference: "SBG-391", notes: "Invoice settled in full.", idempotencyKey: "fixture-pay-in-0045" },
  { id: "PAY-IN-0044", receiptId: "REC-CUS-00044", invoiceId: "INV-B2B-2026-00182", customer: "Northline Contracting", receivedDate: "15 Aug 2026", amount: 3000, accountId: "bank-main", method: "Bank transfer", reference: "NLC-778", notes: "Part payment received after due date.", idempotencyKey: "fixture-pay-in-0044" },
];

export const phase2SupplierPayments: Phase2SupplierPayment[] = [
  { id: "PAY-OUT-0028", billId: "BILL-2026-00091", supplier: "Gulf Materials Ltd.", paidDate: "14 Aug 2026", amount: 8000, accountId: "bank-main", method: "Bank transfer", reference: "GM-44918-P1", notes: "Part payment to supplier.", idempotencyKey: "fixture-pay-out-0028" },
  { id: "PAY-OUT-0027", billId: "BILL-2026-00083", supplier: "Eastern Equipment", paidDate: "3 Aug 2026", amount: 18000, accountId: "bank-main", method: "Bank transfer", reference: "EE-1088-SETTLED", notes: "Bill settled in full.", idempotencyKey: "fixture-pay-out-0027" },
];


export const phase2VatSettings: Phase2VatAccountingSettings = {
  registered: true,
  vatNumber: "310122393500003",
  registrationEffectiveDate: "1 Jan 2024",
  defaultRate: 15,
  cadence: "Quarterly",
  taxBasis: "Accrual",
  outputVatAccount: "Output VAT",
  inputVatAccount: "Input VAT",
  filingAuthority: "ZATCA",
  filingMethod: "External portal",
  requireClosedPeriodsBeforeFinalize: true,
};

export const phase2VatReturns: Phase2VatReturn[] = [
  {
    id: "VAT-2026-Q3", label: "Q3 2026", from: "1 Jul 2026", to: "30 Sep 2026", dueDate: "31 Oct 2026", cadence: "Quarterly", status: "Review",
    note: "Current VAT return workspace. Source VAT remains live until the return is finalized.", reviewStartedAt: "16 Aug 2026 · 14:20", reviewStartedBy: "Administrator",
  },
  {
    id: "VAT-2026-Q2", label: "Q2 2026", from: "1 Apr 2026", to: "30 Jun 2026", dueDate: "31 Jul 2026", cadence: "Quarterly", status: "Filed",
    note: "Filed historical return retained as an immutable preparation snapshot.", finalizedAt: "24 Jul 2026 · 16:10", finalizedBy: "Administrator", filedAt: "27 Jul 2026", filedBy: "Administrator",
    filingReference: "VAT-Q2-2026-0001", filingEvidenceName: "zatca-vat-q2-2026-confirmation.pdf",
    snapshot: { outputVat: 48120, inputVat: 31875, outputAdjustments: 0, inputAdjustments: 0, netVat: 16245, sourceCount: 64, generatedAt: "24 Jul 2026 · 16:10" },
  },
];

export const phase2VatAdjustments: Phase2VatAdjustment[] = [
  {
    id: "VAT-ADJ-0001", returnId: "VAT-2026-Q3", date: "9 Aug 2026", kind: "Input VAT", vatEffect: 120, taxableEffect: 800,
    reference: "VAT-REVIEW-IMP-081", reason: "Imported VAT evidence is under finance review before inclusion in the return.", status: "Draft",
    createdAt: "16 Aug 2026 · 14:26", createdBy: "Administrator", idempotencyKey: "fixture-vat-adjustment-0001",
  },
];

export const phase2FixedAssetClasses: Phase2FixedAssetClass[] = [
  { id: "asset-class-equipment", code: "FA-EQP", name: "Machinery & equipment", assetAccount: "Equipment", accumulatedDepreciationAccount: "Accumulated depreciation · Equipment", depreciationExpenseAccount: "Depreciation expense · Equipment", defaultUsefulLifeMonths: 60, defaultResidualRate: 0.05, depreciationMethod: "Straight line", active: true },
  { id: "asset-class-vehicles", code: "FA-VEH", name: "Vehicles", assetAccount: "Vehicles", accumulatedDepreciationAccount: "Accumulated depreciation · Vehicles", depreciationExpenseAccount: "Depreciation expense · Vehicles", defaultUsefulLifeMonths: 60, defaultResidualRate: 0.1, depreciationMethod: "Straight line", active: true },
  { id: "asset-class-it", code: "FA-IT", name: "IT equipment", assetAccount: "Computer equipment", accumulatedDepreciationAccount: "Accumulated depreciation · Computer equipment", depreciationExpenseAccount: "Depreciation expense · Computer equipment", defaultUsefulLifeMonths: 36, defaultResidualRate: 0.05, depreciationMethod: "Straight line", active: true },
  { id: "asset-class-furniture", code: "FA-FUR", name: "Furniture & fixtures", assetAccount: "Furniture & fixtures", accumulatedDepreciationAccount: "Accumulated depreciation · Furniture & fixtures", depreciationExpenseAccount: "Depreciation expense · Furniture & fixtures", defaultUsefulLifeMonths: 60, defaultResidualRate: 0.05, depreciationMethod: "Straight line", active: true },
];

export const phase2FixedAssets: Phase2FixedAsset[] = [
  {
    id: "FA-2026-0001", assetNumber: "AST-0001", name: "Site generator set", classId: "asset-class-equipment", status: "Active",
    acquisitionDate: "4 Jul 2026", placedInServiceDate: "5 Jul 2026", firstDepreciationDate: "31 Jul 2026", acquisitionCost: 15652.17, residualValue: 652.17, usefulLifeMonths: 60, depreciationMethod: "Straight line",
    sourceType: "Supplier bill", sourceReference: "BILL-2026-00083", supplier: "Eastern Equipment", serialNumber: "GEN-EE-1088", location: "NEOM-04 · Civil Works Package", notes: "Capitalized from the posted Eastern Equipment supplier bill. The asset register links to the existing Equipment debit and does not repost acquisition cost.",
    dimensions: { projectId: "project-neom", costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-western" },
    createdAt: "5 Jul 2026 · 10:20", createdBy: "Administrator", activatedAt: "5 Jul 2026 · 10:24", activatedBy: "Administrator",
  },
];

export const phase2DepreciationRuns: Phase2DepreciationRun[] = [
  { id: "DEP-2026-0001", reference: "DEP-2026-0001", periodId: "period-2026-07", date: "31 Jul 2026", status: "Posted", lines: [{ assetId: "FA-2026-0001", amount: 250, months: 1, assetClassId: "asset-class-equipment", location: "RYD-12 · Main site", dimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-riyadh" } }], createdAt: "31 Jul 2026 · 16:30", createdBy: "Administrator", postedAt: "31 Jul 2026 · 16:36", postedBy: "Administrator", idempotencyKey: "fixture-dep-2026-07" },
];

export const phase2FixedAssetTransfers: Phase2FixedAssetTransfer[] = [
  { id: "FAT-2026-0001", assetId: "FA-2026-0001", date: "5 Aug 2026", fromLocation: "RYD-12 · Main site", toLocation: "NEOM-04 · Civil Works Package", fromDimensions: { projectId: "project-riyadh", costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-riyadh" }, toDimensions: { projectId: "project-neom", costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-western" }, reason: "Transferred with the equipment team to the NEOM civil works package.", createdAt: "5 Aug 2026 · 08:40", createdBy: "Administrator", idempotencyKey: "fixture-asset-transfer-0001" },
];

export const phase2FixedAssetDisposals: Phase2FixedAssetDisposal[] = [];

export const phase2AccountingSchedules: Phase2AccountingSchedule[] = [
  {
    id: "SCH-2026-0001", reference: "SCH-2026-0001", name: "Annual business-systems support", kind: "Prepayment", status: "Active", frequency: "Monthly",
    startDate: "31 Jul 2026", nextPostingDate: "31 Aug 2026", endDate: "30 Jun 2027", amount: 1000, totalAmount: 12000, debitAccount: "Subscriptions & support expense", creditAccount: "Prepaid expenses",
    sourceReference: "BILL-2026-00082", description: "Recognize the annual Cloud Business Systems support contract over twelve monthly periods.", reverseNextPeriod: false,
    dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" }, createdAt: "1 Jul 2026 · 10:20", createdBy: "Administrator", activatedAt: "1 Jul 2026 · 10:28", activatedBy: "Administrator",
  },
  {
    id: "SCH-2026-0002", reference: "SCH-2026-0002", name: "Head-office rent accrual", kind: "Recurring", status: "Active", frequency: "Monthly",
    startDate: "31 Jul 2026", nextPostingDate: "31 Aug 2026", amount: 8500, debitAccount: "Office expense", creditAccount: "Accrued expenses", sourceReference: "LEASE-RYD-HQ-2026",
    description: "Prepare the monthly head-office rent accrual for accountant review; settlement remains a separate source transaction.", reverseNextPeriod: false,
    dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" }, createdAt: "20 Jul 2026 · 13:10", createdBy: "Administrator", activatedAt: "20 Jul 2026 · 13:16", activatedBy: "Administrator",
  },
  {
    id: "SCH-2026-0003", reference: "SCH-2026-0003", name: "Month-end utilities estimate", kind: "Accrual", status: "Active", frequency: "Monthly",
    startDate: "31 Aug 2026", nextPostingDate: "31 Aug 2026", amount: 1350, debitAccount: "Utilities expense", creditAccount: "Accrued expenses", sourceReference: "UTIL-ESTIMATE",
    description: "Accrue the estimated month-end utility cost, then prepare an automatic reversal for the first day of the next month.", reverseNextPeriod: true,
    dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" }, createdAt: "2 Aug 2026 · 09:10", createdBy: "Administrator", activatedAt: "2 Aug 2026 · 09:18", activatedBy: "Administrator",
  },
];

export const phase2AccountingSchedulePostings: Phase2AccountingSchedulePosting[] = [
  {
    id: "SPOST-2026-0001", scheduleId: "SCH-2026-0001", reference: "SPOST-2026-0001", postingDate: "31 Jul 2026", postingKind: "Scheduled", status: "Posted", amount: 1000,
    description: "Recognize the annual Cloud Business Systems support contract over twelve monthly periods.",
    lines: [
      { account: "Subscriptions & support expense", debit: 1000, credit: 0, dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
      { account: "Prepaid expenses", debit: 0, credit: 1000, dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
    ],
    preparedAt: "31 Jul 2026 · 16:02", preparedBy: "Administrator", postedAt: "31 Jul 2026 · 16:08", postedBy: "Administrator", idempotencyKey: "fixture-schedule-prepayment-jul",
  },
  {
    id: "SPOST-2026-0002", scheduleId: "SCH-2026-0002", reference: "SPOST-2026-0002", postingDate: "31 Jul 2026", postingKind: "Scheduled", status: "Posted", amount: 8500,
    description: "Prepare the monthly head-office rent accrual for accountant review; settlement remains a separate source transaction.",
    lines: [
      { account: "Office expense", debit: 8500, credit: 0, dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
      { account: "Accrued expenses", debit: 0, credit: 8500, dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
    ],
    preparedAt: "31 Jul 2026 · 16:10", preparedBy: "Administrator", postedAt: "31 Jul 2026 · 16:14", postedBy: "Administrator", idempotencyKey: "fixture-schedule-rent-jul",
  },
];

export const phase2AccountingControls: Phase2AccountingControls = {
  settings: {
    baseCurrency: "SAR",
    accountingBasis: "Accrual",
    fiscalYearStartMonth: 1,
    fiscalYearStartDay: 1,
    currentFiscalYear: 2026,
    manualJournalsEnabled: true,
    requireBalancedManualJournals: true,
    lockClosedPeriods: true,
    updatedAt: "16 Aug 2026 · 09:45",
    updatedBy: "Administrator",
  },
  dimensions: [
    { id: "cc-site-admin", kind: "Cost center", code: "CC-SITE-ADM", name: "Site administration", active: true, description: "Site-office and project administration costs." },
    { id: "cc-site-transport", kind: "Cost center", code: "CC-SITE-TRN", name: "Site transport", active: true, description: "Site vehicles, fuel and local logistics." },
    { id: "cc-engineering", kind: "Cost center", code: "CC-ENG", name: "Engineering", active: true, description: "Engineering, design coordination and technical support." },
    { id: "cc-administration", kind: "Cost center", code: "CC-ADMIN", name: "Administration", active: true, description: "Head-office administration and shared overhead." },
    { id: "dept-projects", kind: "Department", code: "DEP-PROJ", name: "Projects", active: true, description: "Project delivery and site operations." },
    { id: "dept-engineering", kind: "Department", code: "DEP-ENG", name: "Engineering", active: true, description: "Engineering and technical services." },
    { id: "dept-finance", kind: "Department", code: "DEP-FIN", name: "Finance", active: true, description: "Finance, accounting and treasury." },
    { id: "dept-administration", kind: "Department", code: "DEP-ADM", name: "Administration", active: true, description: "Corporate administration." },
    { id: "branch-riyadh", kind: "Branch", code: "BR-RYD", name: "Riyadh", active: true, description: "Riyadh office and central-region operations." },
    { id: "branch-eastern", kind: "Branch", code: "BR-EST", name: "Eastern Region", active: true, description: "Dhahran, Dammam and Eastern Province operations." },
    { id: "branch-western", kind: "Branch", code: "BR-WST", name: "Western Region", active: true, description: "Jeddah, Yanbu and western-region operations." },
    { id: "loc-riyadh-hq", kind: "Location", code: "LOC-RYD-HQ", name: "Riyadh Head Office", active: true, description: "Corporate office location used for management cost reporting." },
    { id: "loc-eastern-office", kind: "Location", code: "LOC-EST-OFF", name: "Eastern Region Office", active: true, description: "Eastern-region office location used for shared-service reporting." },
    { id: "service-contracting", kind: "Custom", customKey: "service-line", code: "SL-CON", name: "Contracting", active: true, description: "Contracting and project-delivery service line." },
    { id: "service-shared", kind: "Custom", customKey: "service-line", code: "SL-SHARED", name: "Shared Services", active: true, description: "Corporate and shared-service activity." },
  ],
  dimensionMappings: [
    { id: "map-inventory-cc-site", sourceModule: "Inventory", sourceDimensionId: "inventory-cost-center", sourceDimensionLabel: "Cost Center", sourceValueId: "inventory-cc-site-ops", sourceValueLabel: "Site Operations", targetKind: "Cost center", targetId: "cc-site-admin", active: true },
    { id: "map-inventory-cc-office", sourceModule: "Inventory", sourceDimensionId: "inventory-cost-center", sourceDimensionLabel: "Cost Center", sourceValueId: "inventory-cc-office", sourceValueLabel: "Office Operations", targetKind: "Cost center", targetId: "cc-administration", active: true },
    { id: "map-payroll-branch-riyadh", sourceModule: "Payroll", sourceDimensionId: "payroll-branch", sourceDimensionLabel: "Branch & Office", sourceValueId: "riyadh-office", sourceValueLabel: "Riyadh Office", targetKind: "Branch", targetId: "branch-riyadh", active: true },
    { id: "map-payroll-dept-projects", sourceModule: "Payroll", sourceDimensionId: "payroll-department", sourceDimensionLabel: "Department", sourceValueId: "dept-projects", sourceValueLabel: "Projects", targetKind: "Department", targetId: "dept-projects", active: true },
    { id: "map-payroll-dept-finance", sourceModule: "Payroll", sourceDimensionId: "payroll-department", sourceDimensionLabel: "Department", sourceValueId: "dept-finance", sourceValueLabel: "Finance", targetKind: "Department", targetId: "dept-finance", active: true },
    { id: "map-payroll-dept-admin", sourceModule: "Payroll", sourceDimensionId: "payroll-department", sourceDimensionLabel: "Department", sourceValueId: "dept-administration", sourceValueLabel: "Administration", targetKind: "Department", targetId: "dept-administration", active: true },
    { id: "map-payroll-dept-engineering", sourceModule: "Payroll", sourceDimensionId: "payroll-department", sourceDimensionLabel: "Department", sourceValueId: "dept-engineering", sourceValueLabel: "Engineering", targetKind: "Department", targetId: "dept-engineering", active: true },
  ],
  allocationRules: [
    {
      id: "alloc-shared-admin", name: "Shared administration allocation", source: "Expense", description: "Allocate common head-office costs across operating cost centers for management reporting.", active: true, updatedAt: "2026-08-22T10:15:00.000Z", updatedBy: "Administrator",
      lines: [
        { id: "alloc-shared-admin-1", percentage: 40, dimensions: { costCenterId: "cc-site-admin", departmentId: "dept-projects", branchId: "branch-riyadh" } },
        { id: "alloc-shared-admin-2", percentage: 35, dimensions: { costCenterId: "cc-engineering", departmentId: "dept-engineering", branchId: "branch-riyadh" } },
        { id: "alloc-shared-admin-3", percentage: 25, dimensions: { costCenterId: "cc-administration", departmentId: "dept-administration", branchId: "branch-riyadh" } },
      ],
    },
  ],
  chartOfAccounts: [
    { id: "coa-1000", code: "1000", name: "Main bank · 1842", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Primary operating bank account. Use Money for cash postings." },
    { id: "coa-1010", code: "1010", name: "Office cash", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Office cash account. Use Money for cash postings." },
    { id: "coa-1020", code: "1020", name: "Petty cash", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Petty cash account. Use Money for cash postings." },
    { id: "coa-1100", code: "1100", name: "Accounts receivable", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Sales subledger control account." },
    { id: "coa-1150", code: "1150", name: "Unreconciled payments", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Temporary clearing for imported money-out transactions." },
    { id: "coa-1200", code: "1200", name: "Inventory asset", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Integrated Inventory control account." },
    { id: "coa-1210", code: "1210", name: "Inventory receipt clearing", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Links supplier bills and immutable stock receipts without double posting." },
    { id: "coa-1220", code: "1220", name: "Purchases clearing / payable", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Standalone Inventory purchase clearing." },
    { id: "coa-5050", code: "5050", name: "Inventory purchases", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Inventory-purchase expense used when Inventory remains standalone from Accounting." },
    { id: "coa-1300", code: "1300", name: "Input VAT", accountClass: "Asset", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Recoverable VAT control account derived from posted supplier bills." },
    { id: "coa-1400", code: "1400", name: "Prepaid expenses", accountClass: "Asset", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Prepaid service and insurance balances released through controlled Accounting Schedules." },
    { id: "coa-1500", code: "1500", name: "Equipment", accountClass: "Asset", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Equipment and capital purchases." },
    { id: "coa-1510", code: "1510", name: "Vehicles", accountClass: "Asset", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Capitalized company vehicles." },
    { id: "coa-1520", code: "1520", name: "Computer equipment", accountClass: "Asset", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Capitalized computers and IT hardware." },
    { id: "coa-1530", code: "1530", name: "Furniture & fixtures", accountClass: "Asset", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Capitalized furniture and fixtures." },
    { id: "coa-1590", code: "1590", name: "Accumulated depreciation · Equipment", accountClass: "Contra asset", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Fixed Assets subledger contra account for machinery and equipment." },
    { id: "coa-1591", code: "1591", name: "Accumulated depreciation · Vehicles", accountClass: "Contra asset", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Fixed Assets subledger contra account for vehicles." },
    { id: "coa-1592", code: "1592", name: "Accumulated depreciation · Computer equipment", accountClass: "Contra asset", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Fixed Assets subledger contra account for IT equipment." },
    { id: "coa-1593", code: "1593", name: "Accumulated depreciation · Furniture & fixtures", accountClass: "Contra asset", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Fixed Assets subledger contra account for furniture and fixtures." },
    { id: "coa-2000", code: "2000", name: "Accounts payable", accountClass: "Liability", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Purchases subledger control account." },
    { id: "coa-2050", code: "2050", name: "Unreconciled receipts", accountClass: "Liability", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Temporary clearing for imported money-in transactions." },
    { id: "coa-2060", code: "2060", name: "Employee reimbursements payable", accountClass: "Liability", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Employee-paid business expenses awaiting reimbursement." },
    { id: "coa-2100", code: "2100", name: "Output VAT", accountClass: "Liability", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "VAT liability control account derived from issued Phase 2 sales documents." },
    { id: "coa-2150", code: "2150", name: "Customer advances", accountClass: "Liability", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Customer prepayment liability cleared when a referenced final sales invoice is posted." },
    { id: "coa-2200", code: "2200", name: "Accrued expenses", accountClass: "Liability", normalBalance: "Credit", system: false, active: true, manualPostingAllowed: true, description: "Approved period-end accruals." },
    { id: "coa-3000", code: "3000", name: "Opening balance equity", accountClass: "Equity", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Offset for explicit opening-balance migration entries." },
    { id: "coa-3200", code: "3200", name: "Retained earnings", accountClass: "Equity", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Accumulated profit or loss transferred only through the controlled fiscal-year close workflow." },
    { id: "coa-3100", code: "3100", name: "Owner / capital", accountClass: "Equity", normalBalance: "Credit", system: false, active: true, manualPostingAllowed: true, description: "Owner or capital movements." },
    { id: "coa-4000", code: "4000", name: "Sales revenue", accountClass: "Revenue", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Revenue derived from posted Phase 2 sales invoices." },
    { id: "coa-4010", code: "4010", name: "Sales returns", accountClass: "Contra revenue", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Credit-note and sales-return control account." },
    { id: "coa-4100", code: "4100", name: "Other income", accountClass: "Revenue", normalBalance: "Credit", system: false, active: true, manualPostingAllowed: true, description: "Non-sales operating income." },
    { id: "coa-5000", code: "5000", name: "Project material cost / WIP", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Integrated Inventory material issues to project cost or work in progress." },
    { id: "coa-5100", code: "5100", name: "Site services", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Project and site service costs." },
    { id: "coa-5200", code: "5200", name: "Bank fees", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Bank and transfer charges." },
    { id: "coa-5300", code: "5300", name: "Inventory adjustment loss", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Approved negative Inventory reconciliation differences." },
    { id: "coa-5310", code: "5310", name: "Inventory adjustment gain", accountClass: "Revenue", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Approved positive Inventory reconciliation differences." },
    { id: "coa-5400", code: "5400", name: "Utilities expense", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Utilities and site service accruals." },
    { id: "coa-5450", code: "5450", name: "Subscriptions & support expense", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Periodic recognition of prepaid software, support and service contracts." },
    { id: "coa-5500", code: "5500", name: "Office expense", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Office operating costs." },
    { id: "coa-5510", code: "5510", name: "Fuel & travel", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Fuel, transport and travel costs." },
    { id: "coa-5520", code: "5520", name: "Petty cash expense", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Small operating expenses paid through petty cash." },
    { id: "coa-5600", code: "5600", name: "Professional services", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Professional and consultancy services." },
    { id: "coa-5700", code: "5700", name: "Purchases / expense", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Fallback purchase expense account when a more specific category is not selected." },
    { id: "coa-5800", code: "5800", name: "Depreciation expense · Equipment", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Periodic depreciation posted by Fixed Assets." },
    { id: "coa-5810", code: "5810", name: "Depreciation expense · Vehicles", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Periodic vehicle depreciation posted by Fixed Assets." },
    { id: "coa-5820", code: "5820", name: "Depreciation expense · Computer equipment", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Periodic IT-equipment depreciation posted by Fixed Assets." },
    { id: "coa-5830", code: "5830", name: "Depreciation expense · Furniture & fixtures", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Periodic furniture depreciation posted by Fixed Assets." },
    { id: "coa-5950", code: "5950", name: "Loss on asset disposal", accountClass: "Expense", normalBalance: "Debit", system: true, active: true, manualPostingAllowed: false, description: "Loss recognized by the controlled Fixed Assets disposal workflow." },
    { id: "coa-4150", code: "4150", name: "Gain on asset disposal", accountClass: "Revenue", normalBalance: "Credit", system: true, active: true, manualPostingAllowed: false, description: "Gain recognized by the controlled Fixed Assets disposal workflow." },
    { id: "coa-5900", code: "5900", name: "Other expense", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Other approved operating costs." },
    { id: "coa-5910", code: "5910", name: "Other", accountClass: "Expense", normalBalance: "Debit", system: false, active: true, manualPostingAllowed: true, description: "Generic purchase expense category retained for legacy source compatibility." },
  ],
  openingBalanceBatches: [
    {
      id: "OB-2026-0001", reference: "OPEN-2026", date: "1 Jan 2026", description: "Explicit opening Bank/Cash balances migrated into the company ledger.", status: "Posted",
      lines: [
        { account: "Main bank · 1842", debit: 151960, credit: 0 },
        { account: "Office cash", debit: 5800, credit: 0 },
        { account: "Petty cash", debit: 200, credit: 0 },
        { account: "Opening balance equity", debit: 0, credit: 157960 },
      ],
      createdAt: "1 Jan 2026 · 08:00", createdBy: "Administrator", postedAt: "1 Jan 2026 · 08:03", postedBy: "Administrator",
    },
  ],
  periods: [
    { id: "period-2026-01", label: "January 2026", from: "2026-01-01", to: "2026-01-31", status: "Closed", note: "Historical period closed after migration review.", closedAt: "3 Feb 2026 · 10:10", closedBy: "Administrator" },
    { id: "period-2026-02", label: "February 2026", from: "2026-02-01", to: "2026-02-28", status: "Closed", note: "Historical period closed after month-end review.", closedAt: "4 Mar 2026 · 10:18", closedBy: "Administrator" },
    { id: "period-2026-03", label: "March 2026", from: "2026-03-01", to: "2026-03-31", status: "Closed", note: "Historical period closed after month-end review.", closedAt: "5 Apr 2026 · 09:44", closedBy: "Administrator" },
    { id: "period-2026-04", label: "April 2026", from: "2026-04-01", to: "2026-04-30", status: "Closed", note: "Historical period closed after month-end review.", closedAt: "5 May 2026 · 10:06", closedBy: "Administrator" },
    { id: "period-2026-05", label: "May 2026", from: "2026-05-01", to: "2026-05-31", status: "Closed", note: "Historical period closed after month-end review.", closedAt: "4 Jun 2026 · 10:22", closedBy: "Administrator" },
    { id: "period-2026-06", label: "June 2026", from: "2026-06-01", to: "2026-06-30", status: "Closed", note: "Q2 close completed before VAT filing review.", closedAt: "5 Jul 2026 · 11:12", closedBy: "Administrator" },
    { id: "period-2026-07", label: "July 2026", from: "2026-07-01", to: "2026-07-31", status: "Closed", note: "Month-end review completed and closed.", lockedAt: "5 Aug 2026 · 09:15", lockedBy: "Administrator", closedAt: "5 Aug 2026 · 09:42", closedBy: "Administrator" },
    { id: "period-2026-08", label: "August 2026", from: "2026-08-01", to: "2026-08-31", status: "Open", note: "Current accounting period." },
    { id: "period-2026-09", label: "September 2026", from: "2026-09-01", to: "2026-09-30", status: "Open", note: "Future period available for approved postings." },
    { id: "period-2026-10", label: "October 2026", from: "2026-10-01", to: "2026-10-31", status: "Open", note: "Future period available for approved postings." },
    { id: "period-2026-11", label: "November 2026", from: "2026-11-01", to: "2026-11-30", status: "Open", note: "Future period available for approved postings." },
    { id: "period-2026-12", label: "December 2026", from: "2026-12-01", to: "2026-12-31", status: "Open", note: "Fiscal-year final period." },
  ],
  periodCloseRecords: [
    {
      id: "CLOSE-2026-07", periodId: "period-2026-07", status: "Closed", startedAt: "5 Aug 2026 · 08:50", startedBy: "Administrator", lockedAt: "5 Aug 2026 · 09:15", lockedBy: "Administrator", closedAt: "5 Aug 2026 · 09:42", closedBy: "Administrator", journalDifference: 0,
      checklistSnapshot: [
        { id: "journal", label: "Journal control", status: "Ready", detail: "Posted debits and credits reconciled to SAR 0.00 difference." },
        { id: "bank", label: "Bank reconciliation", status: "Ready", detail: "July bank statement was reconciled and finalized." },
        { id: "ar", label: "Accounts Receivable", status: "Ready", detail: "Customer subledger reconciled to Accounts Receivable." },
        { id: "ap", label: "Accounts Payable", status: "Ready", detail: "Supplier subledger reconciled to Accounts Payable." },
        { id: "vat", label: "VAT source review", status: "Ready", detail: "July VAT sources were reviewed for the active Q3 return." },
        { id: "fixed-assets", label: "Fixed-asset depreciation", status: "Ready", detail: "July depreciation was posted through the Fixed Assets subledger before close." },
        { id: "schedules", label: "Accounting schedules", status: "Ready", detail: "July recurring rent and prepaid-support recognition were posted before close." },
        { id: "drafts", label: "Draft journals", status: "Ready", detail: "No unresolved July accounting drafts remained." },
        { id: "clearing", label: "Clearing accounts", status: "Ready", detail: "Temporary clearing balances were reviewed." },
        { id: "trial-balance", label: "Trial Balance", status: "Ready", detail: "Trial Balance was balanced before close." },
      ],
    },
  ],
  periodReopenEvents: [],
  fiscalYearCloses: [
    { id: "FY-CLOSE-2026", fiscalYear: 2026, from: "2026-01-01", to: "2026-12-31", status: "Open", note: "Fiscal year remains open until every 2026 accounting period is closed and year-end controls are complete." },
  ],
  manualJournals: [
    {
      id: "MJ-2026-0001", reference: "MJ-2026-0001", date: "31 Jul 2026", description: "Accrue July utilities before period close.", status: "Posted",
      lines: [{ account: "Utilities expense", debit: 1200, credit: 0 }, { account: "Accrued expenses", debit: 0, credit: 1200 }],
      createdAt: "31 Jul 2026 · 17:20", createdBy: "Administrator", postedAt: "31 Jul 2026 · 17:28", postedBy: "Administrator", isReversal: false, idempotencyKey: "fixture-manual-0001",
    },
    {
      id: "MJ-2026-0002", reference: "MJ-2026-0002", date: "16 Aug 2026", description: "Draft professional-services accrual awaiting review.", status: "Draft",
      lines: [{ account: "Office expense", debit: 450, credit: 0 }, { account: "Accrued expenses", debit: 0, credit: 450 }],
      createdAt: "16 Aug 2026 · 09:42", createdBy: "Administrator", isReversal: false, idempotencyKey: "fixture-manual-0002",
    },
  ],
  schedules: phase2AccountingSchedules,
  schedulePostings: phase2AccountingSchedulePostings,
  approvalPolicies: [
    { id: "approval-policy-bill", action: "Post supplier bill", enabled: true, threshold: 25000, requiredRole: "Finance Manager", description: "Large supplier bills require finance-manager review before posting to Accounts Payable." },
    { id: "approval-policy-supplier-payment", action: "Record supplier payment", enabled: true, threshold: 10000, requiredRole: "Finance Manager", description: "Supplier payments at or above SAR 10,000 require finance-manager approval." },
    { id: "approval-policy-expense", action: "Post expense", enabled: true, threshold: 5000, requiredRole: "Finance Manager", description: "Higher-value direct expenses require finance-manager approval before posting." },
    { id: "approval-policy-manual-journal", action: "Post manual journal", enabled: true, threshold: null, requiredRole: "Finance Manager", description: "Every manual journal requires a finance-manager review because it bypasses a source subledger." },
    { id: "approval-policy-reopen", action: "Reopen accounting period", enabled: true, threshold: null, requiredRole: "Workspace Owner", description: "Reopening closed books requires workspace-owner authority and a retained reason." },
    { id: "approval-policy-year-close", action: "Close fiscal year", enabled: true, threshold: null, requiredRole: "Workspace Owner", description: "Fiscal-year close requires workspace-owner authority after all monthly periods and year-end controls are complete." },
    { id: "approval-policy-vat", action: "Finalize VAT return", enabled: true, threshold: null, requiredRole: "Workspace Owner", description: "VAT return finalization freezes the return snapshot and requires workspace-owner approval." },
    { id: "approval-policy-asset-disposal", action: "Dispose fixed asset", enabled: true, threshold: 10000, requiredRole: "Finance Manager", description: "Material fixed-asset disposals require finance-manager review before derecognition." },
  ],
  approvalRequests: [
    {
      id: "APR-2026-0001", action: "Record supplier payment", sourceId: "BILL-2026-00091", sourceReference: "BILL-2026-00091 · GM-44918", amount: 10000, status: "Pending", requiredRole: "Finance Manager", requestedBy: "Accountant", requestedByRole: "Accountant", requestedAt: "16 Aug 2026 · 14:05", reason: "Second payment on Gulf Materials invoice; approval required before treasury release.",
      command: { kind: "Record supplier payment", billId: "BILL-2026-00091", amount: 10000, accountId: "bank-main", paidDate: "16 Aug 2026", method: "Bank transfer", reference: "GM-44918-P2", notes: "Approval-controlled supplier payment.", idempotencyKey: "approval-fixture-pay-0001" },
    },
    {
      id: "APR-2026-0002", action: "Post manual journal", sourceId: "MJ-2026-0002", sourceReference: "MJ-2026-0002", amount: 450, status: "Pending", requiredRole: "Finance Manager", requestedBy: "Accountant", requestedByRole: "Accountant", requestedAt: "16 Aug 2026 · 14:12", reason: "Professional-services accrual prepared for August close review.",
      command: { kind: "Post manual journal", journalId: "MJ-2026-0002" },
    },
  ],
};

function fixturePartySnapshot(party: Phase2Party, capturedAt: string) {
  return {
    partyId: party.id,
    legalName: party.legalName,
    displayName: party.displayName,
    vatNumber: party.vatNumber,
    registrationNumber: party.registrationNumber,
    buyerIdType: party.buyerIdType,
    buyerId: party.buyerId,
    address: party.address,
    city: party.city,
    district: party.district,
    buildingNumber: party.buildingNumber,
    postalCode: party.postalCode,
    additionalNumber: party.additionalNumber,
    country: party.country,
    countryCode: party.countryCode,
    capturedAt,
  };
}

export function createPhase2AccountingPrototypeData(): Phase2AccountingPrototypeData {
  const parties = phase2Parties.map((item) => ({ ...item, roles: [...item.roles] }));
  const partyByName = (name: string) => parties.find((party) => party.legalName.toLocaleLowerCase() === name.trim().toLocaleLowerCase());
  const invoices = phase2EInvoices.map((item) => {
    const party = partyByName(item.party);
    return {
      ...item,
      partyId: item.partyId ?? party?.id,
      partySnapshot: item.partySnapshot ?? (party ? fixturePartySnapshot(party, item.issuedAt ?? item.finalizedAt ?? item.issueDate) : undefined),
      dimensions: item.dimensions ? { ...item.dimensions } : undefined,
    };
  });
  const supplierBills = phase2SupplierBills.map((item) => {
    const party = partyByName(item.supplier);
    return {
      ...item,
      supplierPartyId: item.supplierPartyId ?? party?.id,
      supplierSnapshot: item.supplierSnapshot ?? (party ? fixturePartySnapshot(party, item.issueDate) : undefined),
      inventoryReceiptRefs: [...item.inventoryReceiptRefs],
      dimensions: item.dimensions ? { ...item.dimensions } : undefined,
    };
  });
  const customerPayments = phase2CustomerPayments.map((item) => {
    const invoice = invoices.find((invoice) => invoice.id === item.invoiceId);
    return { ...item, customerPartyId: item.customerPartyId ?? invoice?.partyId ?? partyByName(item.customer)?.id };
  });
  const supplierPayments = phase2SupplierPayments.map((item) => {
    const bill = supplierBills.find((bill) => bill.id === item.billId);
    return { ...item, supplierPartyId: item.supplierPartyId ?? bill?.supplierPartyId ?? partyByName(item.supplier)?.id };
  });

  return {
    parties,
    invoices,
    submissionEvents: phase2SubmissionEvents.map((item) => ({ ...item })),
    supplierBills,
    moneyAccounts: phase2MoneyAccounts.map((item) => ({ ...item })),
    moneyTransactions: phase2MoneyTransactions.map((item) => ({ ...item, dimensions: item.dimensions ? { ...item.dimensions } : undefined })),
    moneyAllocations: phase2MoneyAllocations.map((item) => ({ ...item })),
    bankReconciliationSessions: phase2BankReconciliationSessions.map((item) => ({ ...item })),
    bankStatementLines: phase2BankStatementLines.map((item) => ({ ...item })),
    bankStatementMatches: phase2BankStatementMatches.map((item) => ({ ...item })),
    bankOutstandingBookItems: phase2BankOutstandingBookItems.map((item) => ({ ...item })),
    financialActivity: phase2FinancialActivity.map((item) => ({ ...item })),
    customerPayments,
    supplierPayments,
    expenses: phase2Expenses.map((item) => ({ ...item, dimensions: item.dimensions ? { ...item.dimensions } : undefined })),
    expenseReimbursements: phase2ExpenseReimbursements.map((item) => ({ ...item })),
    expenseCategoryPolicies: phase2ExpenseCategoryPolicies.map((item) => ({ ...item })),
    recurringExpenseTemplates: phase2RecurringExpenseTemplates.map((item) => ({ ...item, dimensions: item.dimensions ? { ...item.dimensions } : undefined })),
    fixedAssetClasses: phase2FixedAssetClasses.map((item) => ({ ...item })),
    fixedAssets: phase2FixedAssets.map((item) => ({ ...item, dimensions: item.dimensions ? { ...item.dimensions } : undefined })),
    depreciationRuns: phase2DepreciationRuns.map((item) => ({ ...item, lines: item.lines.map((line) => ({ ...line, dimensions: line.dimensions ? { ...line.dimensions } : undefined })) })),
    fixedAssetTransfers: phase2FixedAssetTransfers.map((item) => ({ ...item, fromDimensions: item.fromDimensions ? { ...item.fromDimensions } : undefined, toDimensions: item.toDimensions ? { ...item.toDimensions } : undefined })),
    fixedAssetDisposals: phase2FixedAssetDisposals.map((item) => ({ ...item, dimensions: item.dimensions ? { ...item.dimensions } : undefined })),
    vatSettings: { ...phase2VatSettings },
    vatReturns: phase2VatReturns.map((item) => ({ ...item, snapshot: item.snapshot ? { ...item.snapshot } : undefined })),
    vatAdjustments: phase2VatAdjustments.map((item) => ({ ...item })),
    accountingControls: {
      settings: { ...phase2AccountingControls.settings },
      chartOfAccounts: phase2AccountingControls.chartOfAccounts.map((item) => ({ ...item })),
      dimensions: phase2AccountingControls.dimensions.map((item) => ({ ...item })),
      dimensionMappings: phase2AccountingControls.dimensionMappings.map((item) => ({ ...item })),
      allocationRules: phase2AccountingControls.allocationRules.map((item) => ({ ...item, lines: item.lines.map((line) => ({ ...line, dimensions: { ...line.dimensions, custom: line.dimensions.custom ? { ...line.dimensions.custom } : undefined } })) })),
      openingBalanceBatches: phase2AccountingControls.openingBalanceBatches.map((item) => ({ ...item, lines: item.lines.map((line) => ({ ...line })) })),
      periods: phase2AccountingControls.periods.map((item) => ({ ...item })),
      periodCloseRecords: phase2AccountingControls.periodCloseRecords.map((item) => ({ ...item, checklistSnapshot: item.checklistSnapshot?.map((check) => ({ ...check })) })),
      periodReopenEvents: phase2AccountingControls.periodReopenEvents.map((item) => ({ ...item })),
      fiscalYearCloses: phase2AccountingControls.fiscalYearCloses.map((item) => ({ ...item })),
      manualJournals: phase2AccountingControls.manualJournals.map((item) => ({ ...item, lines: item.lines.map((line) => ({ ...line })) })),
      schedules: phase2AccountingControls.schedules.map((item) => ({ ...item, dimensions: item.dimensions ? { ...item.dimensions } : undefined })),
      schedulePostings: phase2AccountingControls.schedulePostings.map((item) => ({ ...item, lines: item.lines.map((line) => ({ ...line, dimensions: line.dimensions ? { ...line.dimensions } : undefined })) })),
      approvalPolicies: phase2AccountingControls.approvalPolicies.map((item) => ({ ...item })),
      approvalRequests: phase2AccountingControls.approvalRequests.map((item) => ({ ...item, command: { ...item.command } })),
    },
  };
}
