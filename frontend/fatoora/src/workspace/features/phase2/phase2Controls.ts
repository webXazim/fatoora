import { parsePrototypeDate } from "./selectors";
import type {
  Phase2AccountClass,
  Phase2AccountingPrototypeData,
  Phase2AccountingSettings,
  Phase2ChartAccount,
  Phase2JournalLine,
  Phase2ManualJournal,
  Phase2NormalBalance,
  Phase2OpeningBalanceBatch,
} from "./types";

const EPSILON = 0.005;
const ACTOR = "Administrator";
const NOW_LABEL = "16 Aug 2026";

function money(value: number) {
  return Number(value.toFixed(2));
}

function normalizeText(value: string) {
  return value.trim().replace(/\s+/g, " ");
}

function timestamp(value: string) {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const parsed = Date.parse(`${value}T00:00:00`);
    return Number.isFinite(parsed) ? parsed : Number.NaN;
  }
  return parsePrototypeDate(value)?.getTime() ?? Number.NaN;
}

function journalTotals(lines: Phase2JournalLine[]) {
  return {
    debit: money(lines.reduce((sum, line) => sum + line.debit, 0)),
    credit: money(lines.reduce((sum, line) => sum + line.credit, 0)),
  };
}

function validateLines(lines: Phase2JournalLine[]) {
  if (lines.length < 2) throw new Error("A journal needs at least two lines.");
  for (const line of lines) {
    if (!normalizeText(line.account)) throw new Error("Choose an account for every journal line.");
    if (!Number.isFinite(line.debit) || !Number.isFinite(line.credit) || line.debit < 0 || line.credit < 0) throw new Error("Journal amounts must be valid non-negative numbers.");
    if (line.debit > EPSILON && line.credit > EPSILON) throw new Error("A journal line can contain either a debit or a credit, not both.");
    if (line.debit <= EPSILON && line.credit <= EPSILON) throw new Error("Every journal line needs a debit or credit amount.");
  }
  const totals = journalTotals(lines);
  if (Math.abs(totals.debit - totals.credit) > EPSILON) throw new Error(`Journal is out of balance by ${Math.abs(totals.debit - totals.credit).toFixed(2)} SAR.`);
  if (totals.debit <= EPSILON) throw new Error("Journal total must be greater than zero.");
  return totals;
}

function nextNumber(values: string[], prefix: string) {
  const max = values.reduce((current, value) => {
    const match = value.match(/(\d+)$/);
    return Math.max(current, match ? Number(match[1]) : 0);
  }, 0);
  return `${prefix}${String(max + 1).padStart(4, "0")}`;
}

function accountByName(data: Phase2AccountingPrototypeData, name: string) {
  return data.accountingControls.chartOfAccounts.find((account) => account.name === name);
}

function validateKnownAccounts(data: Phase2AccountingPrototypeData, lines: Phase2JournalLine[], manualOnly: boolean) {
  for (const line of lines) {
    const account = accountByName(data, line.account);
    if (!account) throw new Error(`${line.account} is not in the Chart of Accounts.`);
    if (!account.active) throw new Error(`${line.account} is inactive.`);
    if (manualOnly && !account.manualPostingAllowed) throw new Error(`${line.account} is controlled by a source module and cannot be posted through Manual Journals.`);
  }
}

export function getPhase2PeriodForDate(data: Phase2AccountingPrototypeData, date: string) {
  const value = timestamp(date);
  if (!Number.isFinite(value)) return undefined;
  return data.accountingControls.periods.find((period) => {
    const from = timestamp(period.from);
    const to = timestamp(period.to);
    return Number.isFinite(from) && Number.isFinite(to) && value >= from && value <= to;
  });
}

export function assertPhase2PostingDateOpen(data: Phase2AccountingPrototypeData, date: string) {
  if (!parsePrototypeDate(date)) throw new Error("Enter a valid accounting date.");
  if (!data.accountingControls.settings.lockClosedPeriods) return;
  const period = getPhase2PeriodForDate(data, date);
  if (!period) throw new Error("No accounting period is configured for this posting date.");
  if (period.status !== "Open") throw new Error(`${period.label} is ${period.status.toLowerCase()}. New postings must use an open period.`);
}

export type CreateChartAccountInput = {
  code: string;
  name: string;
  accountClass: Phase2AccountClass;
  normalBalance: Phase2NormalBalance;
  manualPostingAllowed: boolean;
  description: string;
};

export function createPhase2ChartAccount(data: Phase2AccountingPrototypeData, input: CreateChartAccountInput) {
  const code = normalizeText(input.code);
  const name = normalizeText(input.name);
  if (!/^\d{4,6}$/.test(code)) throw new Error("Account code must contain 4–6 digits.");
  if (!name) throw new Error("Enter an account name.");
  if (data.accountingControls.chartOfAccounts.some((account) => account.code === code)) throw new Error("This account code already exists.");
  if (data.accountingControls.chartOfAccounts.some((account) => account.name.toLowerCase() === name.toLowerCase())) throw new Error("This account name already exists.");
  const account: Phase2ChartAccount = {
    id: `coa-custom-${code}`,
    code,
    name,
    accountClass: input.accountClass,
    normalBalance: input.normalBalance,
    system: false,
    active: true,
    manualPostingAllowed: input.manualPostingAllowed,
    description: normalizeText(input.description),
  };
  return {
    account,
    data: {
      ...data,
      accountingControls: {
        ...data.accountingControls,
        chartOfAccounts: [...data.accountingControls.chartOfAccounts, account].sort((a, b) => a.code.localeCompare(b.code)),
      },
    },
  };
}

export function setPhase2ChartAccountActive(data: Phase2AccountingPrototypeData, accountId: string, active: boolean) {
  const account = data.accountingControls.chartOfAccounts.find((item) => item.id === accountId);
  if (!account) throw new Error("Account not found.");
  if (account.system && !active) throw new Error("System control accounts cannot be deactivated.");
  if (!active) {
    const usedByOpening = data.accountingControls.openingBalanceBatches.some((batch) => batch.status === "Posted" && batch.lines.some((line) => line.account === account.name));
    const usedByManual = data.accountingControls.manualJournals.some((journal) => journal.status === "Posted" && journal.lines.some((line) => line.account === account.name));
    const usedByPurchases = data.supplierBills.some((bill) => bill.accountingStatus === "Posted" && (bill.category === account.name || (bill.category === "" && account.name === "Purchases / expense")));
    const usedByMoney = data.moneyTransactions.some((transaction) => transaction.reconciliationStatus === "Not required" && transaction.category === account.name);
    const usedByExpenses = data.expenses.some((expense) => (expense.status === "Posted" || expense.status === "Reversed") && expense.category === account.name);
    const usedBySchedules = data.accountingControls.schedules.some((schedule) => schedule.debitAccount === account.name || schedule.creditAccount === account.name)
      || data.accountingControls.schedulePostings.some((posting) => posting.status === "Posted" && posting.lines.some((line) => line.account === account.name));
    if (usedByOpening || usedByManual || usedByPurchases || usedByMoney || usedByExpenses || usedBySchedules) throw new Error("This account has posted history or an accounting schedule dependency and must remain active in the Chart of Accounts.");
  }
  const updated = { ...account, active };
  return {
    account: updated,
    data: {
      ...data,
      accountingControls: {
        ...data.accountingControls,
        chartOfAccounts: data.accountingControls.chartOfAccounts.map((item) => item.id === accountId ? updated : item),
      },
    },
  };
}

export function updatePhase2AccountingSettings(data: Phase2AccountingPrototypeData, patch: Pick<Phase2AccountingSettings, "fiscalYearStartMonth" | "fiscalYearStartDay" | "manualJournalsEnabled" | "requireBalancedManualJournals" | "lockClosedPeriods">) {
  if (!Number.isInteger(patch.fiscalYearStartMonth) || patch.fiscalYearStartMonth < 1 || patch.fiscalYearStartMonth > 12) throw new Error("Fiscal-year start month must be between 1 and 12.");
  if (!Number.isInteger(patch.fiscalYearStartDay) || patch.fiscalYearStartDay < 1 || patch.fiscalYearStartDay > 28) throw new Error("Fiscal-year start day must be between 1 and 28.");
  const settings: Phase2AccountingSettings = { ...data.accountingControls.settings, ...patch, updatedAt: NOW_LABEL, updatedBy: ACTOR };
  return { settings, data: { ...data, accountingControls: { ...data.accountingControls, settings } } };
}

export type CreateOpeningBalanceInput = {
  date: string;
  description: string;
  lines: Phase2JournalLine[];
};

export function createPhase2OpeningBalanceDraft(data: Phase2AccountingPrototypeData, input: CreateOpeningBalanceInput) {
  if (!parsePrototypeDate(input.date)) throw new Error("Enter a valid opening-balance date.");
  const description = normalizeText(input.description);
  if (!description) throw new Error("Describe the opening balance or migration source.");
  const lines = input.lines.map((line) => ({ ...line, account: normalizeText(line.account), debit: money(line.debit), credit: money(line.credit) }));
  validateLines(lines);
  validateKnownAccounts(data, lines, false);
  const id = nextNumber(data.accountingControls.openingBalanceBatches.map((batch) => batch.id), "OB-2026-");
  const batch: Phase2OpeningBalanceBatch = {
    id,
    reference: id.replace("OB-", "OPEN-"),
    date: input.date,
    description,
    status: "Draft",
    lines,
    createdAt: NOW_LABEL,
    createdBy: ACTOR,
  };
  return { batch, data: { ...data, accountingControls: { ...data.accountingControls, openingBalanceBatches: [batch, ...data.accountingControls.openingBalanceBatches] } } };
}

export function postPhase2OpeningBalance(data: Phase2AccountingPrototypeData, batchId: string) {
  const batch = data.accountingControls.openingBalanceBatches.find((item) => item.id === batchId);
  if (!batch) throw new Error("Opening-balance batch not found.");
  if (batch.status === "Posted") return { data, batch };
  assertPhase2PostingDateOpen(data, batch.date);
  validateLines(batch.lines);
  validateKnownAccounts(data, batch.lines, false);
  const posted: Phase2OpeningBalanceBatch = { ...batch, status: "Posted", postedAt: NOW_LABEL, postedBy: ACTOR };
  return { batch: posted, data: { ...data, accountingControls: { ...data.accountingControls, openingBalanceBatches: data.accountingControls.openingBalanceBatches.map((item) => item.id === batch.id ? posted : item) } } };
}

export type CreateManualJournalInput = {
  date: string;
  description: string;
  memo?: string;
  attachments?: string[];
  correctionOfReference?: string;
  lines: Phase2JournalLine[];
  idempotencyKey: string;
};

export type UpdateManualJournalInput = Omit<CreateManualJournalInput, "idempotencyKey">;

export function createPhase2ManualJournalDraft(data: Phase2AccountingPrototypeData, input: CreateManualJournalInput) {
  const existing = data.accountingControls.manualJournals.find((journal) => journal.idempotencyKey === input.idempotencyKey);
  if (existing) return { data, journal: existing };
  if (!data.accountingControls.settings.manualJournalsEnabled) throw new Error("Manual journals are disabled in Accounting Settings.");
  if (!parsePrototypeDate(input.date)) throw new Error("Enter a valid journal date.");
  const description = normalizeText(input.description);
  if (!description) throw new Error("Enter a journal description.");
  const lines = input.lines.map((line) => ({ ...line, account: normalizeText(line.account), debit: money(line.debit), credit: money(line.credit) }));
  if (data.accountingControls.settings.requireBalancedManualJournals) validateLines(lines);
  else if (lines.length < 2) throw new Error("A journal needs at least two lines.");
  validateKnownAccounts(data, lines, true);
  const id = nextNumber(data.accountingControls.manualJournals.map((journal) => journal.id), "MJ-2026-");
  const journal: Phase2ManualJournal = {
    id,
    reference: id,
    date: input.date,
    description,
    memo: normalizeText(input.memo ?? ""),
    attachments: [...new Set((input.attachments ?? []).map(normalizeText).filter(Boolean))],
    correctionOfReference: normalizeText(input.correctionOfReference ?? "") || undefined,
    status: "Draft",
    lines,
    createdAt: NOW_LABEL,
    createdBy: ACTOR,
    updatedAt: NOW_LABEL,
    updatedBy: ACTOR,
    isReversal: false,
    idempotencyKey: input.idempotencyKey,
  };
  return { journal, data: { ...data, accountingControls: { ...data.accountingControls, manualJournals: [journal, ...data.accountingControls.manualJournals] } } };
}

export function updatePhase2ManualJournalDraft(data: Phase2AccountingPrototypeData, journalId: string, input: UpdateManualJournalInput) {
  const journal = data.accountingControls.manualJournals.find((item) => item.id === journalId);
  if (!journal) throw new Error("Manual journal not found.");
  if (journal.status !== "Draft") throw new Error("Posted journals are immutable. Create a reversal or correcting journal instead.");
  if (!parsePrototypeDate(input.date)) throw new Error("Enter a valid journal date.");
  const description = normalizeText(input.description);
  if (!description) throw new Error("Enter a journal description.");
  const lines = input.lines.map((line) => ({ ...line, account: normalizeText(line.account), debit: money(line.debit), credit: money(line.credit) }));
  if (data.accountingControls.settings.requireBalancedManualJournals) validateLines(lines);
  else if (lines.length < 2) throw new Error("A journal needs at least two lines.");
  validateKnownAccounts(data, lines, true);
  const updated: Phase2ManualJournal = {
    ...journal,
    date: input.date,
    description,
    memo: normalizeText(input.memo ?? ""),
    attachments: [...new Set((input.attachments ?? []).map(normalizeText).filter(Boolean))],
    correctionOfReference: normalizeText(input.correctionOfReference ?? "") || undefined,
    lines,
    updatedAt: NOW_LABEL,
    updatedBy: ACTOR,
  };
  return { journal: updated, data: { ...data, accountingControls: { ...data.accountingControls, manualJournals: data.accountingControls.manualJournals.map((item) => item.id === journal.id ? updated : item) } } };
}

export function deletePhase2ManualJournalDraft(data: Phase2AccountingPrototypeData, journalId: string) {
  const journal = data.accountingControls.manualJournals.find((item) => item.id === journalId);
  if (!journal) throw new Error("Manual journal not found.");
  if (journal.status !== "Draft") throw new Error("Posted journals cannot be deleted.");
  const approval = data.accountingControls.approvalRequests.find((item) => item.action === "Post manual journal" && item.sourceId === journal.id && (item.status === "Pending" || item.status === "Approved"));
  if (approval) throw new Error("Resolve the journal approval workflow before deleting this draft.");
  return { data: { ...data, accountingControls: { ...data.accountingControls, manualJournals: data.accountingControls.manualJournals.filter((item) => item.id !== journalId) } } };
}

export function postPhase2ManualJournal(data: Phase2AccountingPrototypeData, journalId: string) {
  const journal = data.accountingControls.manualJournals.find((item) => item.id === journalId);
  if (!journal) throw new Error("Manual journal not found.");
  if (journal.status === "Posted") return { data, journal };
  assertPhase2PostingDateOpen(data, journal.date);
  validateLines(journal.lines);
  validateKnownAccounts(data, journal.lines, true);
  const posted: Phase2ManualJournal = { ...journal, status: "Posted", updatedAt: NOW_LABEL, updatedBy: ACTOR, postedAt: NOW_LABEL, postedBy: ACTOR };
  return { journal: posted, data: { ...data, accountingControls: { ...data.accountingControls, manualJournals: data.accountingControls.manualJournals.map((item) => item.id === journal.id ? posted : item) } } };
}

export function reversePhase2ManualJournal(data: Phase2AccountingPrototypeData, journalId: string, reversalDate: string, reason: string) {
  const original = data.accountingControls.manualJournals.find((item) => item.id === journalId);
  if (!original) throw new Error("Manual journal not found.");
  if (original.status !== "Posted") throw new Error("Only posted manual journals can be reversed.");
  if (original.isYearEndClose) throw new Error("Fiscal-year closing journals are controlled by the year-end close workflow and cannot be reversed as ordinary manual journals.");
  if (original.isReversal) throw new Error("A reversal journal cannot be reversed again.");
  if (original.reversedById) {
    const existing = data.accountingControls.manualJournals.find((item) => item.id === original.reversedById);
    if (existing) return { data, journal: existing };
  }
  const reversalTimestamp = timestamp(reversalDate);
  const originalTimestamp = timestamp(original.date);
  if (!Number.isFinite(reversalTimestamp)) throw new Error("Enter a valid reversal date.");
  if (reversalTimestamp < originalTimestamp) throw new Error("Reversal date cannot be before the original journal date.");
  assertPhase2PostingDateOpen(data, reversalDate);
  const description = normalizeText(reason);
  if (!description) throw new Error("Enter a reversal reason.");
  const id = nextNumber(data.accountingControls.manualJournals.map((journal) => journal.id), "MJ-2026-");
  const reversal: Phase2ManualJournal = {
    id,
    reference: id,
    date: reversalDate,
    description: `Reversal of ${original.reference} · ${description}`,
    status: "Posted",
    lines: original.lines.map((line) => ({ ...line, debit: line.credit, credit: line.debit })),
    memo: `System reversal of ${original.reference}. ${description}`,
    correctionOfReference: original.reference,
    createdAt: NOW_LABEL,
    createdBy: ACTOR,
    updatedAt: NOW_LABEL,
    updatedBy: ACTOR,
    postedAt: NOW_LABEL,
    postedBy: ACTOR,
    isReversal: true,
    reversalOfId: original.id,
    idempotencyKey: `reverse:${original.id}`,
  };
  return {
    journal: reversal,
    data: {
      ...data,
      accountingControls: {
        ...data.accountingControls,
        manualJournals: [reversal, ...data.accountingControls.manualJournals.map((item) => item.id === original.id ? { ...item, reversedById: reversal.id } : item)],
      },
    },
  };
}

export function getPhase2AccountingControlSummary(data: Phase2AccountingPrototypeData) {
  const controls = data.accountingControls;
  return {
    activeAccounts: controls.chartOfAccounts.filter((account) => account.active).length,
    systemAccounts: controls.chartOfAccounts.filter((account) => account.system).length,
    manualAccounts: controls.chartOfAccounts.filter((account) => account.active && account.manualPostingAllowed).length,
    postedOpeningBatches: controls.openingBalanceBatches.filter((batch) => batch.status === "Posted").length,
    draftOpeningBatches: controls.openingBalanceBatches.filter((batch) => batch.status === "Draft").length,
    postedManualJournals: controls.manualJournals.filter((journal) => journal.status === "Posted").length,
    draftManualJournals: controls.manualJournals.filter((journal) => journal.status === "Draft").length,
    activeSchedules: controls.schedules.filter((schedule) => schedule.status === "Active").length,
    draftSchedules: controls.schedules.filter((schedule) => schedule.status === "Draft").length,
    preparedSchedulePostings: controls.schedulePostings.filter((posting) => posting.status === "Prepared").length,
    openPeriods: controls.periods.filter((period) => period.status === "Open").length,
    lockedPeriods: controls.periods.filter((period) => period.status === "Locked").length,
    closedPeriods: controls.periods.filter((period) => period.status === "Closed").length,
  };
}

export function getPhase2ManualPostingAccounts(data: Phase2AccountingPrototypeData) {
  return data.accountingControls.chartOfAccounts.filter((account) => account.active && account.manualPostingAllowed).sort((a, b) => a.code.localeCompare(b.code));
}
