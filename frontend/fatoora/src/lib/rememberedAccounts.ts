export type RememberedAccount = {
  provider: string;
  email: string;
  name: string;
  lastUsedAt: string;
  currentSession?: boolean;
};

const STORAGE_KEY = "crescentsphere:remembered-sign-in-accounts:v1";
const MAX_ACCOUNTS_PER_PROVIDER = 5;

function readAll(): RememberedAccount[] {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || "[]") as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is RememberedAccount => Boolean(item && typeof item === "object" && typeof (item as RememberedAccount).provider === "string" && typeof (item as RememberedAccount).email === "string" && typeof (item as RememberedAccount).name === "string" && typeof (item as RememberedAccount).lastUsedAt === "string"));
  } catch { return []; }
}

function writeAll(accounts: RememberedAccount[]) { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(accounts)); }

export function getRememberedAccounts(provider: string): RememberedAccount[] {
  return readAll().filter((account) => account.provider === provider).sort((left, right) => right.lastUsedAt.localeCompare(left.lastUsedAt)).slice(0, MAX_ACCOUNTS_PER_PROVIDER);
}

export function rememberAccount(account: Omit<RememberedAccount, "lastUsedAt">) {
  const email = account.email.trim().toLowerCase();
  if (!email) return;
  const remaining = readAll().filter((item) => !(item.provider === account.provider && item.email.toLowerCase() === email));
  const next = [{ ...account, email, name: account.name.trim() || email, lastUsedAt: new Date().toISOString() }, ...remaining];
  writeAll([...next.filter((item) => item.provider === account.provider).slice(0, MAX_ACCOUNTS_PER_PROVIDER), ...next.filter((item) => item.provider !== account.provider)]);
}

export function forgetRememberedAccount(provider: string, email: string) {
  writeAll(readAll().filter((item) => !(item.provider === provider && item.email.toLowerCase() === email.toLowerCase())));
}
