import { createPhase2AccountingPrototypeData } from "./fixtures";
import type {
  Phase2AccountingPrototypeData,
  Phase2CustomerPayment,
  Phase2EInvoice,
  Phase2JournalEntry,
  Phase2MoneyReconciliationStatus,
  Phase2MoneyTransactionType,
  Phase2SupplierBill,
  Phase2SupplierPayment,
} from "./types";

const monthIndexes: Record<string, number> = {
  Jan: 0, Feb: 1, Mar: 2, Apr: 3, May: 4, Jun: 5,
  Jul: 6, Aug: 7, Sep: 8, Oct: 9, Nov: 10, Dec: 11,
};

export const PHASE2_PROTOTYPE_TODAY = new Date(2026, 7, 16);

export function formatSar(amount: number) {
  return `SAR ${amount.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function parsePrototypeDate(value: string) {
  const normalized = value.trim();
  const match = normalized.match(/^(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})$/);
  if (match) {
    const month = monthIndexes[match[2]];
    if (month === undefined) return null;
    return new Date(Number(match[3]), month, Number(match[1]));
  }
  const iso = normalized.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!iso) return null;
  const result = new Date(Number(iso[1]), Number(iso[2]) - 1, Number(iso[3]));
  return Number.isNaN(result.getTime()) ? null : result;
}

export function getPostedSupplierBills(data: Phase2AccountingPrototypeData) {
  return data.supplierBills.filter((bill) => bill.accountingStatus === "Posted" && bill.documentStatus === "Posted");
}


function phase2AppliedPrepayment(invoice: Phase2EInvoice) {
  const refs = invoice.prepaymentReferences ?? [];
  let taxable = 0;
  let vat = 0;
  for (const ref of refs) {
    if (typeof ref.taxableApplied === "number" || typeof ref.vatApplied === "number") {
      const refVat = ref.vatApplied ?? Math.max(0, ref.amountApplied - (ref.taxableApplied ?? 0));
      const refTaxable = ref.taxableApplied ?? Math.max(0, ref.amountApplied - refVat);
      taxable += refTaxable;
      vat += refVat;
      continue;
    }
    const grossRatio = invoice.total > 0 ? Math.min(1, Math.max(0, ref.amountApplied / invoice.total)) : 0;
    taxable += invoice.taxable * grossRatio;
    vat += invoice.vat * grossRatio;
  }
  return { taxable: Number(taxable.toFixed(2)), vat: Number(vat.toFixed(2)), total: Number((taxable + vat).toFixed(2)) };
}

function phase2RevenueAmount(invoice: Phase2EInvoice) {
  if (invoice.documentTypeCode === "386" || invoice.sourceDocumentTypeCode === "386") return 0;
  return invoice.taxable * (invoice.accountingSign ?? 1);
}

function phase2OutputVatAmount(invoice: Phase2EInvoice) {
  const sign = invoice.accountingSign ?? 1;
  if (sign < 0) return invoice.vat * sign;
  if (invoice.documentTypeCode === "386" || invoice.sourceDocumentTypeCode === "386") return invoice.vat;
  const applied = phase2AppliedPrepayment(invoice);
  return Number((invoice.vat - applied.vat).toFixed(2));
}

export function getPhase2AccountingSummary(data: Phase2AccountingPrototypeData = createPhase2AccountingPrototypeData()) {
  const postedInvoices = getPostedSalesInvoices(data);
  const postedBills = getPostedSupplierBills(data);
  const receivables = postedInvoices.filter((invoice) => (invoice.accountingSign ?? 1) > 0).reduce((sum, invoice) => sum + invoice.balance, 0);
  const overdueReceivables = postedInvoices.filter((invoice) => (invoice.accountingSign ?? 1) > 0 && invoice.paymentStatus === "Overdue").reduce((sum, invoice) => sum + invoice.balance, 0);
  const payables = postedBills.reduce((sum, bill) => sum + bill.balance, 0);
  const overduePayables = postedBills.filter((bill) => bill.status === "Overdue").reduce((sum, bill) => sum + bill.balance, 0);
  const cash = data.moneyAccounts.reduce((sum, account) => sum + account.balance, 0);
  const salesExVat = postedInvoices.reduce((sum, invoice) => sum + phase2RevenueAmount(invoice), 0);
  const outputVat = postedInvoices.reduce((sum, invoice) => sum + phase2OutputVatAmount(invoice), 0);
  const purchasesExVat = postedBills.reduce((sum, bill) => sum + bill.taxable, 0);
  const postedExpenses = data.expenses.filter((expense) => expense.status === "Posted");
  const expenseSpend = postedExpenses.reduce((sum, expense) => sum + expense.taxable + (expense.vatTreatment === "Recoverable input VAT" ? 0 : expense.vat), 0);
  const expenseInputVat = postedExpenses.filter((expense) => expense.vatTreatment === "Recoverable input VAT").reduce((sum, expense) => sum + expense.vat, 0);
  const inputVat = postedBills.reduce((sum, bill) => sum + bill.vat, 0) + expenseInputVat;
  const netVat = outputVat - inputVat;

  return { cash, receivables, overdueReceivables, payables, overduePayables, salesExVat, purchasesExVat, expenseSpend, outputVat, inputVat, expenseInputVat, netVat };
}

export function getPostedSalesInvoices(data: Phase2AccountingPrototypeData) {
  return data.invoices.filter((invoice) => invoice.accountingStatus === "Posted" && invoice.documentStatus === "Issued");
}

export function getSalesSummary(data: Phase2AccountingPrototypeData) {
  const positiveInvoices = getPostedSalesInvoices(data).filter((invoice) => (invoice.accountingSign ?? 1) > 0);
  const creditNotes = getPostedSalesInvoices(data).filter((invoice) => (invoice.accountingSign ?? 1) < 0);
  const openReceivables = positiveInvoices.reduce((sum, invoice) => sum + invoice.balance, 0);
  const overdue = positiveInvoices.filter((invoice) => invoice.paymentStatus === "Overdue").reduce((sum, invoice) => sum + invoice.balance, 0);
  const collected = data.customerPayments.reduce((sum, payment) => sum + payment.amount, 0);
  const credits = creditNotes.filter((invoice) => invoice.sourceDocumentTypeCode !== "386").reduce((sum, invoice) => sum + invoice.total, 0);
  const grossSales = positiveInvoices.filter((invoice) => invoice.documentTypeCode !== "386" && invoice.sourceDocumentTypeCode !== "386").reduce((sum, invoice) => sum + invoice.total, 0);
  const netSales = grossSales - credits;
  return { openReceivables, overdue, collected, credits, grossSales, netSales };
}

export type ReceivableAgingBucket = "Current" | "1–30" | "31–60" | "61–90" | "90+";

export function getReceivableAging(data: Phase2AccountingPrototypeData, today = PHASE2_PROTOTYPE_TODAY) {
  const buckets: Record<ReceivableAgingBucket, number> = { Current: 0, "1–30": 0, "31–60": 0, "61–90": 0, "90+": 0 };
  for (const invoice of getPostedSalesInvoices(data)) {
    if ((invoice.accountingSign ?? 1) < 0 || invoice.balance <= 0) continue;
    const due = parsePrototypeDate(invoice.dueDate);
    if (!due || due >= today) { buckets.Current += invoice.balance; continue; }
    const days = Math.max(1, Math.ceil((today.getTime() - due.getTime()) / 86400000));
    if (days <= 30) buckets["1–30"] += invoice.balance;
    else if (days <= 60) buckets["31–60"] += invoice.balance;
    else if (days <= 90) buckets["61–90"] += invoice.balance;
    else buckets["90+"] += invoice.balance;
  }
  return buckets;
}

export type Phase2CustomerBalance = {
  partyId?: string; customer: string; invoiced: number; credits: number; payments: number; balance: number; overdue: number; openInvoices: number;
};

export function getCustomerBalances(data: Phase2AccountingPrototypeData): Phase2CustomerBalance[] {
  const map = new Map<string, Phase2CustomerBalance>();
  const ensure = (key: string, customer: string, partyId?: string) => {
    const existing = map.get(key);
    if (existing) return existing;
    const next: Phase2CustomerBalance = { partyId, customer, invoiced: 0, credits: 0, payments: 0, balance: 0, overdue: 0, openInvoices: 0 };
    map.set(key, next);
    return next;
  };
  for (const invoice of getPostedSalesInvoices(data)) {
    const partyId = invoice.partyId ?? invoice.partySnapshot?.partyId;
    const master = partyId ? data.parties.find((party) => party.id === partyId) : undefined;
    const customer = master?.displayName ?? invoice.partySnapshot?.displayName ?? invoice.party;
    const row = ensure(partyId ? `party:${partyId}` : `legacy:${invoice.party.toLowerCase()}`, customer, partyId);
    if ((invoice.accountingSign ?? 1) < 0) row.credits += invoice.total;
    else {
      row.invoiced += invoice.total;
      row.balance += invoice.balance;
      if (invoice.balance > 0) row.openInvoices += 1;
      if (invoice.paymentStatus === "Overdue") row.overdue += invoice.balance;
    }
  }
  for (const payment of data.customerPayments) {
    const partyId = payment.customerPartyId;
    const master = partyId ? data.parties.find((party) => party.id === partyId) : undefined;
    ensure(partyId ? `party:${partyId}` : `legacy:${payment.customer.toLowerCase()}`, master?.displayName ?? payment.customer, partyId).payments += payment.amount;
  }
  return [...map.values()].sort((a, b) => b.balance - a.balance || a.customer.localeCompare(b.customer));
}

export function getInvoicePayments(data: Phase2AccountingPrototypeData, invoiceId: string) {
  return data.customerPayments.filter((payment) => payment.invoiceId === invoiceId);
}

export function getInvoiceAdjustments(data: Phase2AccountingPrototypeData, invoiceId: string) {
  return data.invoices.filter((invoice) => (invoice.relatedInvoiceId === invoiceId || invoice.billingReferences?.some((reference) => reference.invoiceId === invoiceId)) && (invoice.type === "Credit Note" || invoice.type === "Debit Note") && invoice.accountingStatus === "Posted");
}

export function getInvoiceCreditNotes(data: Phase2AccountingPrototypeData, invoiceId: string) {
  return getInvoiceAdjustments(data, invoiceId).filter((invoice) => invoice.type === "Credit Note");
}

export type Phase2MoneyRow = {
  id: string;
  type: Phase2MoneyTransactionType;
  date: string;
  accountId: string;
  counterAccountId?: string;
  accountName: string;
  counterAccountName: string;
  counterparty: string;
  description: string;
  amount: number;
  direction: "in" | "out" | "transfer";
  source: "Customer payment" | "Supplier payment" | "Expense" | "Expense reimbursement" | "Manual" | "Imported";
  reconciliationStatus: Phase2MoneyReconciliationStatus;
  linkedType?: "Sales invoice" | "Supplier bill";
  linkedId?: string;
  allocationCount: number;
  allocatedAmount: number;
  remainingAmount: number;
  reference: string;
  category: string;
};

function phase2MoneyAccountName(data: Phase2AccountingPrototypeData, accountId?: string) {
  if (!accountId) return "—";
  return data.moneyAccounts.find((account) => account.id === accountId)?.name ?? "Unknown account";
}

export function getPhase2MoneyRows(data: Phase2AccountingPrototypeData): Phase2MoneyRow[] {
  const rows: Phase2MoneyRow[] = [];
  for (const transaction of data.moneyTransactions) {
    const allocations = data.moneyAllocations.filter((allocation) => allocation.transactionId === transaction.id);
    const allocatedAmount = allocations.reduce((sum, allocation) => sum + allocation.amount, 0);
    rows.push({
      id: transaction.id,
      type: transaction.type,
      date: transaction.date,
      accountId: transaction.accountId,
      counterAccountId: transaction.counterAccountId,
      accountName: phase2MoneyAccountName(data, transaction.accountId),
      counterAccountName: phase2MoneyAccountName(data, transaction.counterAccountId),
      counterparty: transaction.counterparty,
      description: transaction.description,
      amount: transaction.amount,
      direction: transaction.type === "Money in" ? "in" : transaction.type === "Money out" ? "out" : "transfer",
      source: transaction.source,
      reconciliationStatus: transaction.reconciliationStatus,
      linkedType: allocations.length === 1 ? allocations[0].targetType : transaction.linkedType,
      linkedId: allocations.length === 1 ? allocations[0].targetId : transaction.linkedId,
      allocationCount: allocations.length,
      allocatedAmount,
      remainingAmount: Math.max(0, Number((transaction.amount - allocatedAmount).toFixed(2))),
      reference: transaction.reference || transaction.id,
      category: transaction.category,
    });
  }
  for (const payment of data.customerPayments) {
    if (payment.sourceTransactionId) continue;
    rows.push({ id: payment.id, type: "Money in", date: payment.receivedDate, accountId: payment.accountId, accountName: phase2MoneyAccountName(data, payment.accountId), counterAccountName: "—", counterparty: payment.customer, description: `Customer receipt · ${payment.invoiceId}`, amount: payment.amount, direction: "in", source: "Customer payment", reconciliationStatus: "Matched", linkedType: "Sales invoice", linkedId: payment.invoiceId, allocationCount: 1, allocatedAmount: payment.amount, remainingAmount: 0, reference: payment.reference || payment.id, category: "Accounts receivable" });
  }
  for (const payment of data.supplierPayments) {
    if (payment.sourceTransactionId) continue;
    rows.push({ id: payment.id, type: "Money out", date: payment.paidDate, accountId: payment.accountId, accountName: phase2MoneyAccountName(data, payment.accountId), counterAccountName: "—", counterparty: payment.supplier, description: `Supplier payment · ${payment.billId}`, amount: payment.amount, direction: "out", source: "Supplier payment", reconciliationStatus: "Matched", linkedType: "Supplier bill", linkedId: payment.billId, allocationCount: 1, allocatedAmount: payment.amount, remainingAmount: 0, reference: payment.reference || payment.id, category: "Accounts payable" });
  }
  for (const expense of data.expenses) {
    if (expense.paymentMode !== "Company paid" || !["Posted", "Reversed"].includes(expense.status) || !expense.accountId) continue;
    rows.push({ id: expense.id, type: "Money out", date: expense.date, accountId: expense.accountId, accountName: phase2MoneyAccountName(data, expense.accountId), counterAccountName: "—", counterparty: expense.merchant, description: expense.description || `Expense · ${expense.category}`, amount: expense.total, direction: "out", source: "Expense", reconciliationStatus: "Not required", allocationCount: 0, allocatedAmount: 0, remainingAmount: 0, reference: expense.receiptNumber || expense.supplierInvoiceNumber || expense.id, category: expense.category });
  }
  for (const reimbursement of data.expenseReimbursements) {
    rows.push({ id: reimbursement.id, type: "Money out", date: reimbursement.date, accountId: reimbursement.accountId, accountName: phase2MoneyAccountName(data, reimbursement.accountId), counterAccountName: "—", counterparty: reimbursement.employeeName, description: `Employee reimbursement · ${reimbursement.expenseId}`, amount: reimbursement.amount, direction: "out", source: "Expense reimbursement", reconciliationStatus: "Not required", allocationCount: 0, allocatedAmount: 0, remainingAmount: 0, reference: reimbursement.reference || reimbursement.id, category: "Employee reimbursements payable" });
  }
  return rows.sort((left, right) => (parsePrototypeDate(right.date)?.getTime() ?? 0) - (parsePrototypeDate(left.date)?.getTime() ?? 0) || right.id.localeCompare(left.id));
}

export function getPhase2MoneySummary(data: Phase2AccountingPrototypeData) {
  const rows = getPhase2MoneyRows(data);
  const totalCash = data.moneyAccounts.filter((account) => account.active).reduce((sum, account) => sum + account.balance, 0);
  const moneyIn = rows.filter((row) => row.direction === "in").reduce((sum, row) => sum + row.amount, 0);
  const moneyOut = rows.filter((row) => row.direction === "out").reduce((sum, row) => sum + row.amount, 0);
  const unmatched = rows.filter((row) => row.reconciliationStatus === "Unmatched" || row.reconciliationStatus === "Partially matched");
  return { totalCash, moneyIn, moneyOut, unmatchedCount: unmatched.length, unmatchedAmount: unmatched.reduce((sum, row) => sum + row.remainingAmount, 0) };
}

export function getOpenMoneyReconciliationTargets(data: Phase2AccountingPrototypeData, type: "Money in" | "Money out"): Phase2EInvoice[] | Phase2SupplierBill[] {
  if (type === "Money in") return getPostedSalesInvoices(data).filter((invoice) => (invoice.accountingSign ?? 1) > 0 && invoice.balance > 0.005);
  return getPostedSupplierBills(data).filter((bill) => bill.balance > 0.005);
}

export function buildInvoiceJournalEntry(invoice: Phase2EInvoice): Phase2JournalEntry {
  const sign = invoice.accountingSign ?? 1;
  const prepaymentDocument = invoice.documentTypeCode === "386" || invoice.sourceDocumentTypeCode === "386";
  if (sign < 0) {
    return { reference: invoice.id, date: invoice.issueDate, description: `Credit note posted for ${invoice.party}`, lines: [
      { account: prepaymentDocument ? "Customer advances" : "Sales returns", debit: invoice.taxable, credit: 0 },
      { account: "Output VAT", debit: invoice.vat, credit: 0 },
      { account: "Accounts receivable", debit: 0, credit: invoice.total },
    ] };
  }
  if (prepaymentDocument) {
    return { reference: invoice.id, date: invoice.issueDate, description: `${invoice.type === "Debit Note" ? "Prepayment debit note" : "Prepayment tax invoice"} posted for ${invoice.party}`, lines: [
      { account: "Accounts receivable", debit: invoice.total, credit: 0 },
      { account: "Customer advances", debit: 0, credit: invoice.taxable },
      { account: "Output VAT", debit: 0, credit: invoice.vat },
    ] };
  }
  const applied = phase2AppliedPrepayment(invoice);
  const receivable = invoice.payableAmount ?? Math.max(0, Number((invoice.total - (invoice.prepaidAmount ?? 0)).toFixed(2)));
  const lines = [
    { account: "Accounts receivable", debit: receivable, credit: 0 },
    ...(applied.taxable > 0 ? [{ account: "Customer advances", debit: applied.taxable, credit: 0 }] : []),
    ...(applied.vat > 0 ? [{ account: "Output VAT", debit: applied.vat, credit: 0 }] : []),
    { account: "Sales revenue", debit: 0, credit: invoice.taxable },
    { account: "Output VAT", debit: 0, credit: invoice.vat },
  ];
  return { reference: invoice.id, date: invoice.issueDate, description: `${invoice.type === "Debit Note" ? "Debit note" : "Sales invoice"} posted for ${invoice.party}`, lines };
}

export function buildPaymentJournalEntry(payment: Phase2CustomerPayment, accountName: string): Phase2JournalEntry {
  return { reference: payment.receiptId ?? payment.id, date: payment.receivedDate, description: `Customer receipt allocated from ${payment.customer} to ${payment.invoiceId}`, lines: [
    { account: accountName, debit: payment.amount, credit: 0 }, { account: "Accounts receivable", debit: 0, credit: payment.amount },
  ] };
}

export function getPurchasesSummary(data: Phase2AccountingPrototypeData) {
  const posted = getPostedSupplierBills(data);
  const openPayables = posted.reduce((sum, bill) => sum + bill.balance, 0);
  const overdue = posted.filter((bill) => bill.status === "Overdue").reduce((sum, bill) => sum + bill.balance, 0);
  const paid = data.supplierPayments.reduce((sum, payment) => sum + payment.amount, 0);
  const inputVat = posted.reduce((sum, bill) => sum + bill.vat, 0);
  const taxable = posted.reduce((sum, bill) => sum + bill.taxable, 0);
  const inbox = data.supplierBills.filter((bill) => bill.documentStatus === "Inbox" || bill.accountingStatus === "Pending").length;
  const inventoryNeedsLink = posted.filter((bill) => bill.inventoryRelated && bill.inventoryLinkStatus === "Needs receipt link").length;
  return { openPayables, overdue, paid, inputVat, taxable, inbox, inventoryNeedsLink };
}

export type PayableAgingBucket = "Current" | "1–30" | "31–60" | "61–90" | "90+";

export function getPayableAging(data: Phase2AccountingPrototypeData, today = PHASE2_PROTOTYPE_TODAY) {
  const buckets: Record<PayableAgingBucket, number> = { Current: 0, "1–30": 0, "31–60": 0, "61–90": 0, "90+": 0 };
  for (const bill of getPostedSupplierBills(data)) {
    if (bill.balance <= 0) continue;
    const due = parsePrototypeDate(bill.dueDate);
    if (!due || due >= today) { buckets.Current += bill.balance; continue; }
    const days = Math.max(1, Math.ceil((today.getTime() - due.getTime()) / 86400000));
    if (days <= 30) buckets["1–30"] += bill.balance;
    else if (days <= 60) buckets["31–60"] += bill.balance;
    else if (days <= 90) buckets["61–90"] += bill.balance;
    else buckets["90+"] += bill.balance;
  }
  return buckets;
}

export type Phase2SupplierBalance = {
  partyId?: string; supplier: string; billed: number; payments: number; balance: number; overdue: number; openBills: number;
};

export function getSupplierBalances(data: Phase2AccountingPrototypeData): Phase2SupplierBalance[] {
  const map = new Map<string, Phase2SupplierBalance>();
  const ensure = (key: string, supplier: string, partyId?: string) => {
    const existing = map.get(key);
    if (existing) return existing;
    const next: Phase2SupplierBalance = { partyId, supplier, billed: 0, payments: 0, balance: 0, overdue: 0, openBills: 0 };
    map.set(key, next);
    return next;
  };
  for (const bill of getPostedSupplierBills(data)) {
    const partyId = bill.supplierPartyId ?? bill.supplierSnapshot?.partyId;
    const master = partyId ? data.parties.find((party) => party.id === partyId) : undefined;
    const supplier = master?.displayName ?? bill.supplierSnapshot?.displayName ?? bill.supplier;
    const row = ensure(partyId ? `party:${partyId}` : `legacy:${bill.supplier.toLowerCase()}`, supplier, partyId);
    row.billed += bill.total;
    row.balance += bill.balance;
    if (bill.balance > 0) row.openBills += 1;
    if (bill.status === "Overdue") row.overdue += bill.balance;
  }
  for (const payment of data.supplierPayments) {
    const partyId = payment.supplierPartyId;
    const master = partyId ? data.parties.find((party) => party.id === partyId) : undefined;
    ensure(partyId ? `party:${partyId}` : `legacy:${payment.supplier.toLowerCase()}`, master?.displayName ?? payment.supplier, partyId).payments += payment.amount;
  }
  return [...map.values()].sort((a, b) => b.balance - a.balance || a.supplier.localeCompare(b.supplier));
}

export function getBillPayments(data: Phase2AccountingPrototypeData, billId: string) {
  return data.supplierPayments.filter((payment) => payment.billId === billId);
}

export function buildSupplierBillJournalEntry(bill: Phase2SupplierBill, inventoryIntegrated = false): Phase2JournalEntry {
  const postingMode = bill.purchasePostingMode ?? (bill.inventoryRelated ? (inventoryIntegrated ? "Inventory clearing" : "Inventory standalone") : "Direct");
  const purchaseAccount = postingMode === "Inventory clearing"
    ? "Inventory receipt clearing"
    : postingMode === "Inventory standalone"
      ? "Inventory purchases"
      : bill.category || "Purchases / expense";
  return {
    reference: bill.id,
    date: bill.issueDate,
    description: `Supplier bill posted for ${bill.supplier}`,
    lines: [
      { account: purchaseAccount, debit: bill.taxable, credit: 0 },
      { account: "Input VAT", debit: bill.vat, credit: 0 },
      { account: "Accounts payable", debit: 0, credit: bill.total },
    ],
  };
}

export function buildSupplierPaymentJournalEntry(payment: Phase2SupplierPayment, accountName: string): Phase2JournalEntry {
  return {
    reference: payment.id,
    date: payment.paidDate,
    description: `Supplier payment to ${payment.supplier}`,
    lines: [
      { account: "Accounts payable", debit: payment.amount, credit: 0 },
      { account: accountName, debit: 0, credit: payment.amount },
    ],
  };
}
