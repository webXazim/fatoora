export type BusinessProfileSettings = {
  legalName: string;
  legalNameAr?: string;
  registeredAddress?: string;
  displayName: string;
  crNumber: string;
  vatNumber: string;
  businessEmail: string;
  phone: string;
  website: string;
  country: string;
  currency: string;
  timezone: string;
  language: string;
  dateFormat: string;
  fiscalYearStart: string;
};

const PROFILE_KEY = "a2docs.prototype.businessProfile.v1";
const PROFILE_DRAFT_KEY = "a2docs.prototype.businessProfileDraft.v1";

const seededProfiles: Record<string, Partial<BusinessProfileSettings>> = {
  a2tdev: {
    legalName: "A2T Development Company",
    displayName: "A2TDEV",
    crNumber: "1010928104",
    vatNumber: "310122393500003",
    businessEmail: "finance@a2tdev.com",
    phone: "+966 11 000 0000",
    website: "a2tdev.com",
  },
  northstar: {
    legalName: "Northstar Contracting Establishment",
    displayName: "Northstar Contracting",
    crNumber: "1011472208",
    vatNumber: "311902755100003",
    businessEmail: "accounts@northstar.example",
    phone: "+966 11 400 2208",
    website: "northstar.example",
  },
};

function profileKey(businessId: string) {
  return `${PROFILE_KEY}.${businessId || "a2tdev"}`;
}


function profileDraftKey(businessId: string) {
  return `${PROFILE_DRAFT_KEY}.${businessId || "a2tdev"}`;
}

export function loadBusinessProfileDraft(businessId: string, savedProfile: BusinessProfileSettings): BusinessProfileSettings {
  if (typeof window === "undefined") return savedProfile;
  try {
    const raw = window.localStorage.getItem(profileDraftKey(businessId));
    return raw ? { ...savedProfile, ...(JSON.parse(raw) as Partial<BusinessProfileSettings>) } : savedProfile;
  } catch {
    return savedProfile;
  }
}

export function persistBusinessProfileDraft(businessId: string, profile: BusinessProfileSettings) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(profileDraftKey(businessId), JSON.stringify(profile));
}

export function clearBusinessProfileDraft(businessId: string) {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(profileDraftKey(businessId));
}

export function defaultBusinessProfile(businessId: string, businessName: string): BusinessProfileSettings {
  const seed = seededProfiles[businessId] ?? {};
  return {
    legalName: seed.legalName ?? businessName,
    displayName: seed.displayName ?? businessName,
    crNumber: seed.crNumber ?? "",
    vatNumber: seed.vatNumber ?? "",
    businessEmail: seed.businessEmail ?? "",
    phone: seed.phone ?? "",
    website: seed.website ?? "",
    country: "Saudi Arabia",
    currency: "SAR",
    timezone: "Asia/Riyadh",
    language: "English + Arabic",
    dateFormat: "DD MMM YYYY",
    fiscalYearStart: "January",
  };
}

export function loadBusinessProfile(businessId: string, businessName: string): BusinessProfileSettings {
  const fallback = defaultBusinessProfile(businessId, businessName);
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage.getItem(profileKey(businessId));
    return raw ? { ...fallback, ...(JSON.parse(raw) as Partial<BusinessProfileSettings>) } : fallback;
  } catch {
    return fallback;
  }
}

export function persistBusinessProfile(businessId: string, profile: BusinessProfileSettings) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(profileKey(businessId), JSON.stringify(profile));
  clearBusinessProfileDraft(businessId);
}
