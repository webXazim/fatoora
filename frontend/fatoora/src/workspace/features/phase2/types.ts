export type Phase2InvoiceProfile = "Standard" | "Simplified";
export type Phase2InvoiceDocumentTypeCode = "388" | "386" | "381" | "383";
export type Phase2VatCategory = "S" | "Z" | "E" | "O";
export type Phase2TaxTreatmentSnapshot = {
  category: Phase2VatCategory;
  rate: number;
  reasonCode?: string;
  reasonText?: string;
};
export type Phase2InvoiceLineSnapshot = Phase2TaxTreatmentSnapshot & {
  description: string;
  quantity: number;
  unitPrice: number;
  discount: number;
  discountType?: "%" | "#";
  unitCode?: string;
  taxable: number;
  vat: number;
};
export type Phase2DocumentAdjustmentSnapshot = Phase2TaxTreatmentSnapshot & {
  label: string;
  kind: "Charge" | "Allowance";
  amount: number;
  vat: number;
};
export type Phase2TaxBreakdownSnapshot = Phase2TaxTreatmentSnapshot & {
  taxable: number;
  vat: number;
};
export type Phase2BillingReference = {
  invoiceId: string;
  issueDate: string;
  documentTypeCode: "388" | "386";
};

export type Phase2AdjustmentEvidenceCategory =
  | "Return receipt"
  | "Customer acknowledgement"
  | "Cancellation / termination document"
  | "Price-change approval"
  | "Discount approval"
  | "Contract / addendum"
  | "Delivery / return document"
  | "Internal approval"
  | "Customer correspondence"
  | "Tax review"
  | "Other";
export type Phase2AdjustmentEvidencePolicyLevel = "Optional" | "Recommended" | "Required internally";
export type Phase2AdjustmentEvidenceState = "Draft" | "Retained";
export type Phase2AdjustmentEvidenceRetentionScope = "Issuance snapshot" | "Post-issuance audit";
export type Phase2AdjustmentEvidenceRecord = {
  id: string;
  category: Phase2AdjustmentEvidenceCategory;
  title: string;
  referenceNumber?: string;
  evidenceDate?: string;
  description?: string;
  filename: string;
  sizeBytes: number;
  mimeType: string;
  uploadedAt: string;
  uploadedBy: string;
  state: Phase2AdjustmentEvidenceState;
  retentionScope: Phase2AdjustmentEvidenceRetentionScope;
  retainedAt?: string;
  reasonCodeSnapshot?: string;
  sourceInvoiceIds?: string[];
};

export type Phase2PrepaymentReference = {
  invoiceId: string;
  issueDate: string;
  issueTime?: string;
  documentTypeCode: "386";
  amountApplied: number;
  taxableApplied?: number;
  vatApplied?: number;
};
export type Phase2InvoiceTransactionFlags = {
  thirdParty: boolean;
  nominal: boolean;
  export: boolean;
  summary: boolean;
  selfBilled: boolean;
};
export type Phase2DocumentTechnicalEvidence = {
  issueTime: string;
  documentUuid: string;
  invoiceCounterValue: number;
  previousInvoiceHashSuffix: string;
  invoiceHashSuffix: string;
  xmlStatus: "Draft" | "Finalized" | "Issued" | "Cleared";
  validationStatus: "Pending" | "Passed";
  cryptographicStampStatus: "Pending clearance" | "EGS stamped" | "ZATCA cleared";
  qrStatus: "Pending clearance" | "Generated";
};

export type Phase2CustomerDeliveryChannel = "Email" | "Secure link" | "Print" | "Download";
export type Phase2CustomerDeliveryArtifact = "PDF" | "PDF + XML" | "XML" | "Secure customer page";
export type Phase2CustomerDeliveryRecordStatus = "Sent" | "Delivered" | "Opened" | "Printed" | "Downloaded" | "Failed";
export type Phase2CustomerDeliveryRecord = {
  id: string;
  channel: Phase2CustomerDeliveryChannel;
  artifact: Phase2CustomerDeliveryArtifact;
  status: Phase2CustomerDeliveryRecordStatus;
  recipient?: string;
  recipientName?: string;
  message?: string;
  occurredAt: string;
  actor: string;
  includeXml: boolean;
  secureLinkSuffix?: string;
  detail: string;
};

export type Phase2CustomerDelivery = {
  status: "Locked" | "Available" | "Shared" | "Printed";
  channel?: "Email" | "Portal" | "Print" | "Other";
  occurredAt?: string;
};

export type Phase2SubmissionAction = "Clearance" | "Reporting";
export type Phase2SubmissionIssueKind = "Business correction" | "Technical retry";
export type Phase2SubmissionResponseOutcome = "Accepted" | "Accepted with warnings" | "Rejected" | "Transport failure" | "Pending";
export type Phase2ComplianceStatus = "Cleared" | "Reported" | "Needs review" | "Pending";
export type Phase2PaymentStatus = "Unpaid" | "Partial" | "Paid" | "Overdue";
export type Phase2PostingStatus = "Posted" | "Pending" | "Reversed";
export type Phase2PaymentMethod = "Bank transfer" | "Cash" | "Card" | "Other";
export type Phase2MoneyTransactionType = "Money in" | "Money out" | "Transfer";
export type Phase2MoneyTransactionSource = "Manual" | "Imported";
export type Phase2MoneyReconciliationStatus = "Unmatched" | "Partially matched" | "Matched" | "Not required";
export type Phase2MoneyLinkType = "Sales invoice" | "Supplier bill";

export type Phase2PartyRole = "Customer" | "Supplier";
export type Phase2PartyIdentityStatus = "Verified" | "Needs review";

export type Phase2PartyIdentitySnapshot = {
  partyId: string;
  legalName: string;
  legalNameAr?: string;
  displayName: string;
  vatNumber: string;
  registrationNumber?: string;
  buyerIdType?: "TIN" | "CRN" | "MOM" | "MLS" | "SAG" | "NAT" | "GCC" | "IQA" | "PAS" | "OTH";
  buyerId?: string;
  address: string;
  city: string;
  district?: string;
  buildingNumber?: string;
  postalCode?: string;
  additionalNumber?: string;
  country: string;
  countryCode?: string;
  capturedAt: string;
};

export type Phase2DimensionKind = "Cost center" | "Department" | "Branch" | "Location" | "Custom";

export type Phase2AccountingDimension = {
  id: string;
  kind: Phase2DimensionKind;
  code: string;
  name: string;
  active: boolean;
  description: string;
  /** Optional grouping key used when kind=Custom (for example Region or Service Line). */
  customKey?: string;
  parentId?: string;
};

export type Phase2DimensionAssignment = {
  projectId?: string;
  costCenterId?: string;
  departmentId?: string;
  branchId?: string;
  locationId?: string;
  /** Custom accounting dimensions are stored by custom key so future dimensions do not require a schema rewrite. */
  custom?: Record<string, string>;
};

export type AccountingDimensionMappingSource = "Inventory" | "Payroll";

export type AccountingDimensionMapping = {
  id: string;
  sourceModule: AccountingDimensionMappingSource;
  sourceDimensionId: string;
  sourceDimensionLabel: string;
  sourceValueId: string;
  sourceValueLabel: string;
  targetKind: "Project" | Phase2DimensionKind;
  targetId: string;
  active: boolean;
};

export type AccountingAllocationRuleSource = "Expense" | "Payroll" | "Inventory" | "Manual journal";

export type AccountingAllocationRuleLine = {
  id: string;
  percentage: number;
  dimensions: Phase2DimensionAssignment;
};

export type AccountingAllocationRule = {
  id: string;
  name: string;
  source: AccountingAllocationRuleSource;
  description: string;
  active: boolean;
  lines: AccountingAllocationRuleLine[];
  updatedAt: string;
  updatedBy: string;
};

export type Phase2Party = {
  id: string;
  legalName: string;
  legalNameAr?: string;
  displayName: string;
  commercialName?: string;
  roles: Phase2PartyRole[];
  vatNumber: string;
  registrationNumber?: string;
  identityStatus?: Phase2PartyIdentityStatus;
  buyerIdType?: "TIN" | "CRN" | "MOM" | "MLS" | "SAG" | "NAT" | "GCC" | "IQA" | "PAS" | "OTH";
  buyerId?: string;
  email: string;
  phone: string;
  address: string;
  city: string;
  district?: string;
  buildingNumber?: string;
  postalCode?: string;
  additionalNumber?: string;
  country: string;
  countryCode?: string;
  paymentTermsDays: number;
  customerReference?: string;
  supplierReference?: string;
  contactName?: string;
  active: boolean;
  notes: string;
  updatedAt?: string;
  updatedBy?: string;
};

export type Phase2BankReconciliationSessionStatus = "In progress" | "Reconciled";
export type Phase2BankStatementLineStatus = "Open" | "Excluded";
export type Phase2BankMatchMethod = "Suggested" | "Manual" | "Combined" | "Created from statement";
export type Phase2BankBookEntryKind = "Money transaction" | "Customer payment" | "Supplier payment" | "Expense" | "Expense reimbursement" | "Transfer";

export type Phase2AccountClass = "Asset" | "Contra asset" | "Liability" | "Equity" | "Revenue" | "Contra revenue" | "Expense";
export type Phase2NormalBalance = "Debit" | "Credit";
export type Phase2AccountingBasis = "Accrual";

export type Phase2AccountingRole = "Accountant" | "Finance Manager" | "Workspace Owner";
export type Phase2ApprovalAction =
  | "Post supplier bill"
  | "Record supplier payment"
  | "Post expense"
  | "Post manual journal"
  | "Reopen accounting period"
  | "Close fiscal year"
  | "Finalize VAT return"
  | "Dispose fixed asset";
export type Phase2ApprovalStatus = "Pending" | "Approved" | "Rejected" | "Executed" | "Cancelled";

export type Phase2ApprovalPolicy = {
  id: string;
  action: Phase2ApprovalAction;
  enabled: boolean;
  threshold: number | null;
  requiredRole: Exclude<Phase2AccountingRole, "Accountant">;
  description: string;
};

export type Phase2ApprovalCommand =
  | { kind: "Post supplier bill"; billId: string; inventoryIntegrated: boolean }
  | { kind: "Record supplier payment"; supplierPartyId?: string; billId?: string; amount: number; allocations?: Array<{ billId: string; amount: number }>; accountId: string; paidDate: string; method: Phase2PaymentMethod; reference: string; notes: string; idempotencyKey: string }
  | { kind: "Post expense"; expenseId: string }
  | { kind: "Post manual journal"; journalId: string }
  | { kind: "Reopen accounting period"; periodId: string; reason: string }
  | { kind: "Close fiscal year"; fiscalYear: number }
  | { kind: "Finalize VAT return"; returnId: string }
  | { kind: "Dispose fixed asset"; assetId: string; date: string; proceedsSource: "Phase 2 sales invoice" | "Write-off"; salesInvoiceId?: string; reason: string; idempotencyKey: string };

export type Phase2ApprovalRequest = {
  id: string;
  action: Phase2ApprovalAction;
  sourceId: string;
  sourceReference: string;
  amount: number;
  status: Phase2ApprovalStatus;
  requiredRole: Exclude<Phase2AccountingRole, "Accountant">;
  requestedBy: string;
  requestedByUserId?: string;
  requestedByRole: Phase2AccountingRole;
  requestedAt: string;
  reason: string;
  command: Phase2ApprovalCommand;
  approvedBy?: string;
  approvedByUserId?: string;
  approvedByRole?: Phase2AccountingRole;
  approvedAt?: string;
  rejectedBy?: string;
  rejectedByUserId?: string;
  rejectedByRole?: Phase2AccountingRole;
  rejectedAt?: string;
  decisionNote?: string;
  executedAt?: string;
  executedBy?: string;
  executedByUserId?: string;
};
export type Phase2AccountingPeriodStatus = "Open" | "Locked" | "Closed";
export type Phase2ManualJournalStatus = "Draft" | "Posted";
export type Phase2OpeningBalanceStatus = "Draft" | "Validated" | "Posted";
export type Phase2PeriodCloseStatus = "In review" | "Locked" | "Closed" | "Reopened";
export type Phase2FiscalYearCloseStatus = "Open" | "Review" | "Closed";

export type Phase2ChartAccount = {
  id: string;
  code: string;
  name: string;
  accountClass: Phase2AccountClass;
  normalBalance: Phase2NormalBalance;
  system: boolean;
  active: boolean;
  manualPostingAllowed: boolean;
  description: string;
};

export type Phase2AccountingSettings = {
  baseCurrency: string;
  accountingBasis: Phase2AccountingBasis;
  fiscalYearStartMonth: number;
  fiscalYearStartDay: number;
  currentFiscalYear: number;
  manualJournalsEnabled: boolean;
  requireBalancedManualJournals: boolean;
  lockClosedPeriods: boolean;
  updatedAt: string;
  updatedBy: string;
};

export type Phase2OpeningBalanceBatch = {
  id: string;
  reference: string;
  date: string;
  description: string;
  status: Phase2OpeningBalanceStatus;
  lines: Phase2JournalLine[];
  createdAt: string;
  createdBy: string;
  revision?: number;
  sourceReference?: string;
  validationHash?: string;
  validatedAt?: string;
  validatedBy?: string;
  postedAt?: string;
  postedBy?: string;
  postingBatchId?: string;
  postingReference?: string;
  autoBalanceAmount?: number;
};

export type Phase2AccountingPeriod = {
  id: string;
  label: string;
  from: string;
  to: string;
  status: Phase2AccountingPeriodStatus;
  note: string;
  lockedAt?: string;
  lockedBy?: string;
  closedAt?: string;
  closedBy?: string;
};

export type Phase2PeriodCloseRecord = {
  id: string;
  periodId: string;
  status: Phase2PeriodCloseStatus;
  startedAt: string;
  startedBy: string;
  checklistSnapshot?: Array<{ id: string; label: string; status: "Ready" | "Needs review" | "Blocked" | "Not applicable"; detail: string }>;
  journalDifference?: number;
  trialBalanceDifference?: number;
  warningCount?: number;
  warningAcknowledgedAt?: string;
  warningAcknowledgedBy?: string;
  lockedAt?: string;
  lockedBy?: string;
  closedAt?: string;
  closedBy?: string;
};

export type Phase2PeriodReopenEvent = {
  id: string;
  periodId: string;
  reopenedAt: string;
  reopenedBy: string;
  reason: string;
};

export type Phase2FiscalYearClose = {
  id: string;
  fiscalYear: number;
  from: string;
  to: string;
  status: Phase2FiscalYearCloseStatus;
  note: string;
  retainedEarningsAmount?: number;
  closingJournalId?: string;
  trialBalanceDifference?: number;
  closingLineCount?: number;
  periodSnapshot?: Array<{ periodId: string; label: string; status: Phase2AccountingPeriodStatus; closedAt?: string; closedBy?: string }>;
  reviewedAt?: string;
  reviewedBy?: string;
  closedAt?: string;
  closedBy?: string;
};

export type Phase2ManualJournal = {
  id: string;
  reference: string;
  date: string;
  description: string;
  memo?: string;
  attachments?: string[];
  status: Phase2ManualJournalStatus;
  lines: Phase2JournalLine[];
  createdAt: string;
  createdBy: string;
  updatedAt?: string;
  updatedBy?: string;
  postedAt?: string;
  postedBy?: string;
  isReversal: boolean;
  reversalOfId?: string;
  reversedById?: string;
  correctionOfReference?: string;
  idempotencyKey: string;
  isYearEndClose?: boolean;
};


export type Phase2AccountingScheduleKind = "Recurring" | "Prepayment" | "Accrual";
export type Phase2AccountingScheduleFrequency = "Monthly" | "Quarterly" | "Annual" | "One-time";
export type Phase2AccountingScheduleStatus = "Draft" | "Active" | "Paused" | "Completed";
export type Phase2AccountingSchedulePostingStatus = "Prepared" | "Posted";
export type Phase2AccountingSchedulePostingKind = "Scheduled" | "Accrual reversal" | "Correction reversal";

export type Phase2AccountingSchedule = {
  id: string;
  reference: string;
  name: string;
  kind: Phase2AccountingScheduleKind;
  status: Phase2AccountingScheduleStatus;
  frequency: Phase2AccountingScheduleFrequency;
  startDate: string;
  endDate?: string;
  nextPostingDate?: string;
  amount: number;
  totalAmount?: number;
  debitAccount: string;
  creditAccount: string;
  sourceReference: string;
  description: string;
  reverseNextPeriod: boolean;
  dimensions?: Phase2DimensionAssignment;
  createdAt: string;
  createdBy: string;
  activatedAt?: string;
  activatedBy?: string;
};

export type Phase2AccountingSchedulePosting = {
  id: string;
  scheduleId: string;
  reference: string;
  postingDate: string;
  postingKind: Phase2AccountingSchedulePostingKind;
  status: Phase2AccountingSchedulePostingStatus;
  amount: number;
  description: string;
  lines: Phase2JournalLine[];
  preparedAt: string;
  preparedBy: string;
  postedAt?: string;
  postedBy?: string;
  reversalOfId?: string;
  reversedById?: string;
  idempotencyKey: string;
};

export type Phase2AccountingControls = {
  settings: Phase2AccountingSettings;
  chartOfAccounts: Phase2ChartAccount[];
  dimensions: Phase2AccountingDimension[];
  dimensionMappings: AccountingDimensionMapping[];
  allocationRules: AccountingAllocationRule[];
  openingBalanceBatches: Phase2OpeningBalanceBatch[];
  periods: Phase2AccountingPeriod[];
  periodCloseRecords: Phase2PeriodCloseRecord[];
  periodReopenEvents: Phase2PeriodReopenEvent[];
  fiscalYearCloses: Phase2FiscalYearClose[];
  manualJournals: Phase2ManualJournal[];
  schedules: Phase2AccountingSchedule[];
  schedulePostings: Phase2AccountingSchedulePosting[];
  approvalPolicies: Phase2ApprovalPolicy[];
  approvalRequests: Phase2ApprovalRequest[];
};

export type Phase2SubmissionContext = {
  environment: "Production";
  deviceId: string;
  deviceName: string;
  credentialSuffix: string;
  credentialStatus: string;
  taxpayerLegalName?: string;
  taxpayerVatNumber?: string;
  branchId?: string;
  branchName?: string;
  branchSellerId?: string;
};

export type Phase2EInvoice = {
  id: string;
  displayId?: string;
  type: string;
  party: string;
  partyId?: string;
  partySnapshot?: Phase2PartyIdentitySnapshot;
  issueDate: string;
  dueDate: string;
  supplyDate?: string;
  supplyEndDate?: string;
  transactionCompletedAt?: string;
  currency?: string;
  exchangeRate?: number;
  documentTypeCode?: Phase2InvoiceDocumentTypeCode;
  paymentMeansCode?: "1" | "10" | "30" | "42" | "48";
  transactionFlags?: Phase2InvoiceTransactionFlags;
  tableSettings?: { quantityLabel: string; priceLabel: string };
  lineSnapshot?: Phase2InvoiceLineSnapshot[];
  adjustmentSnapshot?: Phase2DocumentAdjustmentSnapshot[];
  taxBreakdown?: Phase2TaxBreakdownSnapshot[];
  prepaymentReferences?: Phase2PrepaymentReference[];
  prepaidAmount?: number;
  payableAmount?: number;
  taxable: number;
  vat: number;
  total: number;
  paid: number;
  balance: number;
  profile: Phase2InvoiceProfile;
  submissionAction: Phase2SubmissionAction;
  complianceStatus: Phase2ComplianceStatus;
  paymentStatus: Phase2PaymentStatus;
  accountingStatus: Phase2PostingStatus;
  accountingPostedAt?: string;
  accountingPostedBy?: string;
  accountingReference?: string;
  documentStatus: "Draft" | "Finalized" | "Issued" | "Needs attention";
  draftCreatedAt?: string;
  draftUpdatedAt?: string;
  draftContext?: { branchId?: string; deviceId?: string };
  draftAdjustmentInputs?: Array<{
    type: "shipping_charges" | "convenience_fee" | "courier_charges" | "deduction" | "delivery_charges" | "gratuity" | "retention" | "round_off" | "other_charges" | "discount";
    amountType: "%" | "#";
    amount: number;
    taxCategory: Phase2VatCategory;
    vatRate: number;
    taxExemptionReasonCode: string;
    taxExemptionReason: string;
  }>;
  reference?: string;
  terms?: string;
  notes?: string;
  sourceDraftId?: string;
  correctionOfRejectedId?: string;
  finalizedAt?: string;
  finalizationContext?: Phase2SubmissionContext;
  technical?: Phase2DocumentTechnicalEvidence;
  customerDelivery?: Phase2CustomerDelivery;
  customerDeliveryHistory?: Phase2CustomerDeliveryRecord[];
  issuedAt?: string;
  reportingDueAt?: string;
  reportedAt?: string;
  accountingSign?: 1 | -1;
  relatedInvoiceId?: string;
  billingReferences?: Phase2BillingReference[];
  sourceDocumentTypeCode?: "388" | "386";
  adjustmentReasonCode?: string;
  adjustmentReasonReference?: string;
  adjustmentEvidencePolicy?: Phase2AdjustmentEvidencePolicyLevel;
  adjustmentEvidence?: Phase2AdjustmentEvidenceRecord[];
  dimensions?: Phase2DimensionAssignment;
};

export type Phase2SubmissionEvent = {
  id: string;
  invoiceId: string;
  action: Phase2SubmissionAction | "Validation" | "Accounting" | "Payment" | "Delivery";
  status: string;
  tone: "success" | "warning" | "danger" | "neutral";
  occurredAt: string;
  detail: string;
  attempt?: number;
  issueKind?: Phase2SubmissionIssueKind;
  retryable?: boolean;
  code?: string;
  responseOutcome?: Phase2SubmissionResponseOutcome;
  httpStatus?: number;
  zatcaRequestId?: string;
  warningCodes?: string[];
  warningDetails?: string[];
  deliveryIdentitySuffix?: string;
  payloadFingerprintSuffix?: string;
  retainedPayload?: boolean;
  nextRetryAt?: string;
  submissionContext?: Phase2SubmissionContext;
};

export type Phase2SupplierInvoiceSource = "Manual" | "Upload" | "Electronic import";
export type Phase2SupplierBillDocumentStatus = "Inbox" | "Posted" | "Needs review";
export type Phase2InventoryLinkStatus = "Not inventory" | "Needs receipt link" | "Linked";
export type Phase2PurchasePostingMode = "Direct" | "Inventory standalone" | "Inventory clearing";

export type Phase2SupplierBill = {
  id: string;
  supplierInvoiceNumber: string;
  supplier: string;
  supplierPartyId?: string;
  supplierSnapshot?: Phase2PartyIdentitySnapshot;
  supplierVatNumber: string;
  issueDate: string;
  receivedDate: string;
  dueDate: string;
  taxable: number;
  vat: number;
  total: number;
  paid: number;
  balance: number;
  status: Phase2PaymentStatus;
  accountingStatus: Phase2PostingStatus;
  documentStatus: Phase2SupplierBillDocumentStatus;
  source: Phase2SupplierInvoiceSource;
  category: string;
  project: string;
  attachmentName: string;
  inventoryRelated: boolean;
  inventoryLinkStatus: Phase2InventoryLinkStatus;
  inventoryReceiptRefs: string[];
  purchasePostingMode: Phase2PurchasePostingMode | null;
  notes: string;
  dimensions?: Phase2DimensionAssignment;
};


export type Phase2ExpenseStatus = "Draft" | "Needs review" | "Submitted" | "Approved" | "Posted" | "Reversed";
export type Phase2ExpensePaymentMode = "Company paid" | "Employee paid";
export type Phase2ExpenseVatTreatment = "Recoverable input VAT" | "Non-recoverable VAT" | "No VAT";
export type Phase2ExpenseSource = "Manual" | "Receipt upload" | "Recurring template";
export type Phase2ExpenseReimbursementStatus = "Posted" | "Reversed";
export type Phase2ExpenseFrequency = "Monthly" | "Quarterly" | "Annual";

export type Phase2Expense = {
  id: string;
  date: string;
  merchant: string;
  merchantVatNumber: string;
  supplierInvoiceNumber: string;
  category: string;
  description: string;
  taxable: number;
  vat: number;
  total: number;
  vatTreatment: Phase2ExpenseVatTreatment;
  paymentMode: Phase2ExpensePaymentMode;
  accountId?: string;
  method: Phase2PaymentMethod;
  employeeName?: string;
  project: string;
  costCenter: string;
  receiptName: string;
  receiptNumber: string;
  notes: string;
  source: Phase2ExpenseSource;
  recurringTemplateId?: string;
  status: Phase2ExpenseStatus;
  submittedAt?: string;
  approvedAt?: string;
  approvedBy?: string;
  postedAt?: string;
  postedBy?: string;
  reversalDate?: string;
  reversedAt?: string;
  reversedBy?: string;
  reversalReason?: string;
  idempotencyKey: string;
  /** Server-authoritative immutable posting batch id used by Upgrade 83 journal drill-through. */
  journalEntryId?: string;
  dimensions?: Phase2DimensionAssignment;
};

export type Phase2ExpenseReimbursement = {
  id: string;
  expenseId: string;
  employeeName: string;
  date: string;
  amount: number;
  accountId: string;
  method: Phase2PaymentMethod;
  reference: string;
  notes: string;
  status: Phase2ExpenseReimbursementStatus;
  reversedAt?: string;
  reversedBy?: string;
  reversalDate?: string;
  reversalReason?: string;
  idempotencyKey: string;
};

export type Phase2ExpenseCategoryPolicy = {
  id: string;
  accountName: string;
  receiptRequired: boolean;
  defaultVatTreatment: Phase2ExpenseVatTreatment;
  approvalThreshold: number | null;
  active: boolean;
  notes: string;
};

export type Phase2RecurringExpenseTemplate = {
  id: string;
  name: string;
  merchant: string;
  category: string;
  description: string;
  taxable: number;
  vat: number;
  vatTreatment: Phase2ExpenseVatTreatment;
  accountId: string;
  method: Phase2PaymentMethod;
  frequency: Phase2ExpenseFrequency;
  nextExpenseDate: string;
  project: string;
  costCenter: string;
  notes: string;
  active: boolean;
  lastGeneratedAt?: string;
  dimensions?: Phase2DimensionAssignment;
};

export type Phase2MoneyAccount = {
  id: string;
  name: string;
  type: "Bank" | "Cash";
  balance: number;
  currency: "SAR";
  ledgerAccountId: string;
  bankName?: string;
  accountNumber?: string;
  iban?: string;
  branchId?: string;
  reconciliationRequired: boolean;
  active: boolean;
  notes?: string;
};

export type Phase2MoneyTransaction = {
  id: string;
  type: Phase2MoneyTransactionType;
  date: string;
  amount: number;
  accountId: string;
  counterAccountId?: string;
  counterparty: string;
  description: string;
  category: string;
  reference: string;
  method: Phase2PaymentMethod;
  source: Phase2MoneyTransactionSource;
  reconciliationStatus: Phase2MoneyReconciliationStatus;
  linkedType?: Phase2MoneyLinkType;
  linkedId?: string;
  notes: string;
  idempotencyKey: string;
  /** Server-authoritative immutable posting batch id used by Upgrade 83 journal drill-through. */
  journalEntryId?: string;
  dimensions?: Phase2DimensionAssignment;
};

export type Phase2BankReconciliationSession = {
  id: string;
  accountId: string;
  statementName: string;
  periodFrom: string;
  periodTo: string;
  openingStatementBalance: number;
  closingStatementBalance: number;
  status: Phase2BankReconciliationSessionStatus;
  importedAt: string;
  importedBy: string;
  finalizedAt?: string;
  finalizedBy?: string;
  finalizationNote?: string;
  controlSnapshot?: Phase2BankReconciliationControlSnapshot;
  idempotencyKey: string;
};

export type Phase2BankStatementLine = {
  id: string;
  sessionId: string;
  date: string;
  description: string;
  reference: string;
  amount: number;
  statementBalance?: number;
  status: Phase2BankStatementLineStatus;
  excludedReason?: string;
  sourceRow: number;
};

export type Phase2BankStatementMatch = {
  id: string;
  sessionId: string;
  statementLineId: string;
  bookEntryId: string;
  amount: number;
  method: Phase2BankMatchMethod;
  matchedAt: string;
  matchedBy: string;
  idempotencyKey: string;
};


export type Phase2BankOutstandingBookItem = {
  id: string;
  sessionId: string;
  bookEntryId: string;
  amount: number;
  reason: string;
  acknowledgedAt: string;
  acknowledgedBy: string;
};

export type Phase2BankReconciliationControlSnapshot = {
  statementBalance: number;
  bookBalance: number;
  outstandingBookAmount: number;
  adjustedStatementBalance: number;
  adjustedDifference: number;
  matchedLines: number;
  excludedLines: number;
  outstandingBookItems: number;
  totalStatementLines: number;
};

export type Phase2MoneyAllocation = {
  id: string;
  transactionId: string;
  targetType: Phase2MoneyLinkType;
  targetId: string;
  amount: number;
  allocatedDate: string;
  idempotencyKey: string;
};

export type Phase2FinancialActivity = {
  id: string;
  date: string;
  title: string;
  detail: string;
  amount: number;
  direction: "in" | "out" | "journal";
  reference: string;
};

export type Phase2CustomerPayment = {
  id: string;
  receiptId?: string;
  invoiceId: string;
  customer: string;
  customerPartyId?: string;
  receivedDate: string;
  amount: number;
  accountId: string;
  method: Phase2PaymentMethod;
  reference: string;
  notes: string;
  idempotencyKey: string;
  sourceTransactionId?: string;
};

export type Phase2SupplierPayment = {
  id: string;
  disbursementId?: string;
  /** Full cash disbursement. Allocation rows keep `amount` as the bill-applied portion. */
  disbursementAmount?: number;
  /** Remaining supplier advance retained by the server after this disbursement. */
  unappliedAmount?: number;
  /** Retained lifecycle state for server-authoritative payment history. */
  lifecycleStatus?: "Active" | "Reversed";
  billId: string;
  supplier: string;
  supplierPartyId?: string;
  paidDate: string;
  amount: number;
  accountId: string;
  method: Phase2PaymentMethod;
  reference: string;
  notes: string;
  idempotencyKey: string;
  sourceTransactionId?: string;
};

export type Phase2JournalLine = {
  account: string;
  debit: number;
  credit: number;
  dimensions?: Phase2DimensionAssignment;
};

export type Phase2JournalEntry = {
  reference: string;
  date: string;
  description: string;
  lines: Phase2JournalLine[];
};



export type Phase2FixedAssetStatus = "Draft" | "Active" | "Fully depreciated" | "Disposed";
export type Phase2FixedAssetSourceType = "Supplier bill" | "Existing ledger";
export type Phase2DepreciationMethod = "Straight line";
export type Phase2DepreciationRunStatus = "Draft" | "Posted";

export type Phase2FixedAssetClass = {
  id: string;
  code: string;
  name: string;
  assetAccount: string;
  accumulatedDepreciationAccount: string;
  depreciationExpenseAccount: string;
  defaultUsefulLifeMonths: number;
  defaultResidualRate: number;
  depreciationMethod: Phase2DepreciationMethod;
  active: boolean;
};

export type Phase2FixedAsset = {
  id: string;
  assetNumber: string;
  name: string;
  classId: string;
  status: Phase2FixedAssetStatus;
  acquisitionDate: string;
  placedInServiceDate: string;
  firstDepreciationDate: string;
  acquisitionCost: number;
  residualValue: number;
  usefulLifeMonths: number;
  depreciationMethod: Phase2DepreciationMethod;
  sourceType: Phase2FixedAssetSourceType;
  sourceReference: string;
  supplier: string;
  serialNumber: string;
  location: string;
  notes: string;
  dimensions?: Phase2DimensionAssignment;
  createdAt: string;
  createdBy: string;
  activatedAt?: string;
  activatedBy?: string;
  disposedAt?: string;
};

export type Phase2DepreciationRunLine = {
  assetId: string;
  amount: number;
  months: number;
  /** Snapshot protects posted history when an asset later moves between projects/branches. */
  assetClassId?: string;
  dimensions?: Phase2DimensionAssignment;
  location?: string;
};

export type Phase2DepreciationRun = {
  id: string;
  reference: string;
  periodId: string;
  date: string;
  status: Phase2DepreciationRunStatus;
  lines: Phase2DepreciationRunLine[];
  createdAt: string;
  createdBy: string;
  postedAt?: string;
  postedBy?: string;
  idempotencyKey: string;
  /** Server-authoritative immutable posting batch used for journal drill-through. */
  journalEntryId?: string;
};

export type Phase2FixedAssetDisposal = {
  id: string;
  assetId: string;
  date: string;
  proceeds: number;
  proceedsSource: "Phase 2 sales invoice" | "Write-off";
  salesInvoiceId?: string;
  accumulatedDepreciation: number;
  netBookValue: number;
  gainLoss: number;
  reason: string;
  /** Posting snapshots prevent later master-data changes from rewriting history. */
  assetClassId?: string;
  dimensions?: Phase2DimensionAssignment;
  location?: string;
  createdAt: string;
  createdBy: string;
  idempotencyKey: string;
  /** Server-authoritative immutable disposal posting batch used for journal drill-through. */
  journalEntryId?: string;
};

export type Phase2FixedAssetTransfer = {
  id: string;
  assetId: string;
  date: string;
  fromLocation: string;
  toLocation: string;
  fromDimensions?: Phase2DimensionAssignment;
  toDimensions?: Phase2DimensionAssignment;
  reason: string;
  createdAt: string;
  createdBy: string;
  idempotencyKey: string;
};

export type Phase2VatFilingCadence = "Monthly" | "Quarterly";
export type Phase2VatReturnStatus = "Open" | "Review" | "Ready" | "Finalized" | "Filed";
export type Phase2VatAdjustmentKind = "Output VAT" | "Input VAT";
export type Phase2VatAdjustmentStatus = "Draft" | "Approved";

export type Phase2VatAccountingSettings = {
  registered: boolean;
  vatNumber: string;
  registrationEffectiveDate: string;
  defaultRate: number;
  cadence: Phase2VatFilingCadence;
  taxBasis: "Accrual";
  outputVatAccount: string;
  inputVatAccount: string;
  filingAuthority: "ZATCA";
  filingMethod: "External portal";
  requireClosedPeriodsBeforeFinalize: boolean;
};

export type Phase2VatReturnSnapshot = {
  outputVat: number;
  inputVat: number;
  outputAdjustments: number;
  inputAdjustments: number;
  netVat: number;
  sourceCount: number;
  generatedAt: string;
};

export type Phase2VatReturn = {
  id: string;
  revision?: number;
  label: string;
  from: string;
  to: string;
  dueDate: string;
  cadence: Phase2VatFilingCadence;
  status: Phase2VatReturnStatus;
  note: string;
  reviewStartedAt?: string;
  reviewStartedBy?: string;
  readyAt?: string;
  readyBy?: string;
  finalizedAt?: string;
  finalizedBy?: string;
  filedAt?: string;
  filedBy?: string;
  filingReference?: string;
  filingEvidenceName?: string;
  snapshot?: Phase2VatReturnSnapshot;
};

export type Phase2VatAdjustment = {
  id: string;
  revision?: number;
  returnId: string;
  date: string;
  kind: Phase2VatAdjustmentKind;
  vatEffect: number;
  taxableEffect: number;
  reference: string;
  reason: string;
  status: Phase2VatAdjustmentStatus;
  createdAt: string;
  createdBy: string;
  approvedAt?: string;
  approvedBy?: string;
  idempotencyKey: string;
};

export type Phase2AccountingPrototypeData = {
  parties: Phase2Party[];
  invoices: Phase2EInvoice[];
  submissionEvents: Phase2SubmissionEvent[];
  supplierBills: Phase2SupplierBill[];
  moneyAccounts: Phase2MoneyAccount[];
  moneyTransactions: Phase2MoneyTransaction[];
  moneyAllocations: Phase2MoneyAllocation[];
  bankReconciliationSessions: Phase2BankReconciliationSession[];
  bankStatementLines: Phase2BankStatementLine[];
  bankStatementMatches: Phase2BankStatementMatch[];
  bankOutstandingBookItems: Phase2BankOutstandingBookItem[];
  financialActivity: Phase2FinancialActivity[];
  customerPayments: Phase2CustomerPayment[];
  supplierPayments: Phase2SupplierPayment[];
  expenses: Phase2Expense[];
  expenseReimbursements: Phase2ExpenseReimbursement[];
  expenseCategoryPolicies: Phase2ExpenseCategoryPolicy[];
  recurringExpenseTemplates: Phase2RecurringExpenseTemplate[];
  fixedAssetClasses: Phase2FixedAssetClass[];
  fixedAssets: Phase2FixedAsset[];
  depreciationRuns: Phase2DepreciationRun[];
  fixedAssetTransfers: Phase2FixedAssetTransfer[];
  fixedAssetDisposals: Phase2FixedAssetDisposal[];
  accountingControls: Phase2AccountingControls;
  vatSettings: Phase2VatAccountingSettings;
  vatReturns: Phase2VatReturn[];
  vatAdjustments: Phase2VatAdjustment[];
};
