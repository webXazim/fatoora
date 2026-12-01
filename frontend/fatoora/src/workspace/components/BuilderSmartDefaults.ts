type DocumentDefaults = {
  currency?: string;
};

type StoredBuilderDefaults = {
  currency?: string;
  documents?: Record<string, DocumentDefaults>;
};

const STORAGE_KEY = "ui-v2-business-document-defaults";

function readDefaults(): StoredBuilderDefaults {
  if (typeof window === "undefined") return {};
  try {
    const parsed = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || "{}") as StoredBuilderDefaults;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

/**
 * Prototype seam for business-scoped document defaults.
 * Business Administration/backend settings can populate the same contract later;
 * builders stay usable with a predictable fallback when no override exists.
 */
export function getDocumentCurrencyDefault(
  documentKey: string,
  allowed: readonly string[] = ["SAR", "USD", "AED", "EUR"],
  fallback = "SAR",
) {
  const defaults = readDefaults();
  const candidate = defaults.documents?.[documentKey]?.currency || defaults.currency || fallback;
  return allowed.includes(candidate) ? candidate : fallback;
}
export function getLocalDateInputValue(offsetDays = 0) {
  const date = new Date();
  date.setHours(12, 0, 0, 0);
  date.setDate(date.getDate() + offsetDays);
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}
