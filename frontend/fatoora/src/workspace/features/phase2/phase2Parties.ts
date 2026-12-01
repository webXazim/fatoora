import type { Phase2Party } from "./types";

export type Phase2PartyDraft = Omit<Phase2Party, "id" | "updatedAt" | "updatedBy"> & { id?: string };

export type Phase2PartyIdentityConflict = {
  partyId: string;
  partyName: string;
  field: "VAT number" | "Registration / buyer ID";
  value: string;
  sameLegalName: boolean;
};

function normalizePhase2PartyName(value: string) {
  return value.trim().replace(/\s+/g, " ").toLocaleLowerCase();
}

function normalizePhase2PartyIdentifier(value: string | undefined) {
  return (value ?? "").trim().replace(/[\s-]+/g, "").toUpperCase();
}

export function getPhase2Party(parties: Phase2Party[], partyId: string) {
  return parties.find((party) => party.id === partyId);
}

export function getPhase2PartyIdentityConflicts(parties: Phase2Party[], draft: Pick<Phase2Party, "legalName" | "vatNumber" | "registrationNumber" | "buyerId">, currentPartyId?: string): Phase2PartyIdentityConflict[] {
  const vat = normalizePhase2PartyIdentifier(draft.vatNumber);
  const registration = normalizePhase2PartyIdentifier(draft.registrationNumber || draft.buyerId);
  const legalName = normalizePhase2PartyName(draft.legalName);
  const conflicts: Phase2PartyIdentityConflict[] = [];
  for (const party of parties) {
    if (party.id === currentPartyId) continue;
    const sameLegalName = normalizePhase2PartyName(party.legalName) === legalName;
    if (vat && normalizePhase2PartyIdentifier(party.vatNumber) === vat) {
      conflicts.push({ partyId: party.id, partyName: party.displayName, field: "VAT number", value: vat, sameLegalName });
    }
    const otherRegistration = normalizePhase2PartyIdentifier(party.registrationNumber || party.buyerId);
    if (registration && otherRegistration && otherRegistration === registration) {
      conflicts.push({ partyId: party.id, partyName: party.displayName, field: "Registration / buyer ID", value: registration, sameLegalName });
    }
  }
  return conflicts;
}

export function validatePhase2PartyDraft(parties: Phase2Party[], draft: Phase2PartyDraft, currentPartyId?: string) {
  const legalName = draft.legalName.trim();
  if (!legalName) throw new Error("Legal name is required.");
  if (draft.roles.length !== 1) throw new Error("Select exactly one party type: Customer or Supplier.");
  const vat = normalizePhase2PartyIdentifier(draft.vatNumber);
  const countryCode = (draft.countryCode || "").toUpperCase();
  if (vat && countryCode === "SA" && !/^\d{15}$/.test(vat)) throw new Error("Saudi VAT numbers must contain 15 digits.");
  const conflicts = getPhase2PartyIdentityConflicts(parties, draft, currentPartyId);
  const blocking = conflicts[0];
  if (blocking) throw new Error(`${blocking.field} ${blocking.value} already belongs to ${blocking.partyName}. Open that party instead of creating a duplicate legal identity.`);
  return conflicts;
}
