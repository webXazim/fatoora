import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { apiClient } from "../../../api/client";
import { createBackendQuery, backendQueryKey } from "../../../app/backend/query";
import { useBackendRuntime } from "../../../app/backend/runtime.helpers";
import { BackendRequestError, normalizeBackendError } from "../../../app/backend/errors";
import { createRequestId } from "../../../shared/utils/idempotency";
import type { Phase2PartyDraft } from "../../../workspace/features/phase2/phase2Parties";
import type { Phase2PartyRole } from "../../../workspace/features/phase2/types";
import type { Phase2Party as Phase2PartyShape } from "../../../workspace/features/phase2/types";
import type { BusinessParty, DocumentDefinition, DocumentSequence } from "../types";
import type { GeneralDocumentWorkflowRegistry } from "./types";

const GENERAL_WORKSPACE = "general";

function hasAuthoritativeBusinessId(value: string | null): value is string {
  return Boolean(value && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value));
}

export type ServerBusinessParty = BusinessParty & { document_count?: number };

type PartyMetadata = Record<string, unknown>;

function stringMeta(metadata: PartyMetadata | undefined, key: string): string {
  const value = metadata?.[key];
  return typeof value === "string" ? value : "";
}

function numberMeta(metadata: PartyMetadata | undefined, key: string, fallback = 0): number {
  const raw = metadata?.[key];
  if (raw === undefined || raw === null || raw === "") return fallback;
  const value = Number(raw);
  return Number.isFinite(value) ? value : fallback;
}

function partyRoles(party: ServerBusinessParty): Phase2PartyRole[] {
  if (party.accounting_customer === true) {
    return ["Customer"];
  }
  if (party.accounting_supplier === true) {
    return ["Supplier"];
  }
  // Read-only compatibility for legacy rows while the single-role migration is
  // rolling out. Ambiguous historical `both` rows resolve to Customer.
  const normalized = party.kind.trim().toLowerCase();
  if (normalized === "seller") return ["Supplier"];
  return ["Customer"];
}

export function mapServerPartyToPhase2Party(party: ServerBusinessParty): Phase2PartyShape {
  const metadata = party.metadata ?? {};
  const buyerIdType = stringMeta(metadata, "buyer_id_type");
  const validBuyerIdType = ["TIN", "CRN", "MOM", "MLS", "SAG", "NAT", "GCC", "IQA", "PAS", "OTH"].includes(buyerIdType)
    ? buyerIdType as Phase2PartyShape["buyerIdType"]
    : undefined;
  return {
    id: party.id,
    legalName: party.legal_name?.trim() || party.name,
    legalNameAr: party.legal_name_ar?.trim() || party.name_ar?.trim() || undefined,
    displayName: party.name,
    commercialName: stringMeta(metadata, "commercial_name") || undefined,
    roles: partyRoles(party),
    vatNumber: party.vat_number ?? "",
    registrationNumber: party.commercial_registration_number || stringMeta(metadata, "registration_number") || undefined,
    identityStatus: stringMeta(metadata, "identity_status") === "Needs review" ? "Needs review" : "Verified",
    buyerIdType: validBuyerIdType,
    buyerId: stringMeta(metadata, "buyer_id") || undefined,
    email: party.email ?? "",
    phone: party.phone ?? "",
    address: party.address ?? "",
    city: party.city ?? "",
    district: stringMeta(metadata, "district") || undefined,
    buildingNumber: stringMeta(metadata, "building_number") || undefined,
    postalCode: party.postal_code ?? "",
    additionalNumber: stringMeta(metadata, "additional_number") || undefined,
    country: party.country ?? "Saudi Arabia",
    countryCode: stringMeta(metadata, "country_code") || undefined,
    paymentTermsDays: numberMeta(metadata, "payment_terms_days", 30),
    customerReference: stringMeta(metadata, "customer_reference") || undefined,
    supplierReference: stringMeta(metadata, "supplier_reference") || undefined,
    contactName: stringMeta(metadata, "contact_name") || undefined,
    active: party.is_active !== false,
    notes: stringMeta(metadata, "notes"),
    updatedAt: party.updated_at,
    updatedBy: party.created_by_username,
  };
}

function kindFromRoles(roles: Phase2PartyRole[]): "buyer" | "directory" {
  // Customer implies a document buyer. Supplier does NOT imply a ZATCA seller;
  // seller identity is a separate Documents/ZATCA concern.
  return roles.includes("Customer") ? "buyer" : "directory";
}

function makePartyCode(requestId: string): string {
  return `PTY-${requestId.replace(/[^a-z0-9]/gi, "").slice(-12).toUpperCase()}`;
}

export function partyDraftToServerPayload(draft: Phase2PartyDraft, existing?: ServerBusinessParty, requestId = createRequestId("party")) {
  const priorMetadata = existing?.metadata ?? {};
  return {
    kind: existing?.kind ?? kindFromRoles(draft.roles),
    code: existing?.code || makePartyCode(requestId),
    accounting_customer: draft.roles.includes("Customer"),
    accounting_supplier: draft.roles.includes("Supplier"),
    name: draft.displayName.trim() || draft.legalName.trim(),
    name_ar: draft.legalNameAr?.trim() || "",
    legal_name: draft.legalName.trim(),
    legal_name_ar: draft.legalNameAr?.trim() || "",
    vat_number: draft.vatNumber.trim(),
    commercial_registration_number: (draft.registrationNumber || draft.buyerId || "").trim(),
    email: draft.email.trim(),
    phone: draft.phone.trim(),
    address: draft.address.trim(),
    city: draft.city.trim(),
    country: draft.country.trim() || "Saudi Arabia",
    postal_code: draft.postalCode?.trim() || "",
    is_active: draft.active,
    is_default: existing?.is_default ?? false,
    metadata: {
      ...priorMetadata,
      commercial_name: draft.commercialName?.trim() || "",
      buyer_id_type: draft.buyerIdType || "",
      buyer_id: draft.buyerId?.trim() || "",
      registration_number: draft.registrationNumber?.trim() || "",
      contact_name: draft.contactName?.trim() || "",
      payment_terms_days: draft.paymentTermsDays,
      customer_reference: draft.customerReference?.trim() || "",
      supplier_reference: draft.supplierReference?.trim() || "",
      district: draft.district?.trim() || "",
      building_number: draft.buildingNumber?.trim() || "",
      additional_number: draft.additionalNumber?.trim() || "",
      country_code: draft.countryCode?.trim().toUpperCase() || "",
      notes: draft.notes.trim(),
      runtime_owner: "rust",
      ui_contract: "documents-party-master-v1",
    },
  };
}

export function useGeneralDocumentDefinitions() {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId);
  const descriptor = enabled ? createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.definitions",
    path: "document-definitions/",
    params: { workspace: GENERAL_WORKSPACE },
  }) : null;
  return useQuery<DocumentDefinition[], BackendRequestError>({
    queryKey: descriptor ? backendQueryKey(descriptor) : ["backend", "pending-business", "documents", "documents.definitions"],
    enabled,
    queryFn: async ({ signal }) => {
      if (!descriptor) throw new BackendRequestError({ message: "An authoritative business is required before loading document definitions.", kind: "validation", code: "business_context_required" });
      try { return await runtime.query<DocumentDefinition[]>(descriptor, signal); }
      catch (error) { throw normalizeBackendError(error); }
    },
    staleTime: 5 * 60_000,
  });
}

export function useGeneralParties() {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId);
  const descriptor = enabled ? createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "parties.list",
    path: "parties/",
    params: { ordering: "name" },
  }) : null;
  const query = useQuery<ServerBusinessParty[], BackendRequestError>({
    queryKey: descriptor ? backendQueryKey(descriptor) : ["backend", "pending-business", "documents", "parties.list"],
    enabled,
    queryFn: async ({ signal }) => {
      if (!descriptor) throw new BackendRequestError({ message: "An authoritative business is required before loading parties.", kind: "validation", code: "business_context_required" });
      try { return await runtime.query<ServerBusinessParty[]>(descriptor, signal); }
      catch (error) { throw normalizeBackendError(error); }
    },
    staleTime: 30_000,
  });
  const parties = useMemo(() => query.data ?? [], [query.data]);
  const phase2Parties = useMemo(() => parties.map(mapServerPartyToPhase2Party), [parties]);
  return { ...query, enabled, parties, phase2Parties };
}

export function useGeneralDocumentSequences() {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId);
  const descriptor = enabled ? createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "sequences.list",
    path: "document-sequences/",
  }) : null;
  return useQuery<DocumentSequence[], BackendRequestError>({
    queryKey: descriptor ? backendQueryKey(descriptor) : ["backend", "pending-business", "documents", "sequences.list"],
    enabled,
    queryFn: async ({ signal }) => {
      if (!descriptor) throw new BackendRequestError({ message: "An authoritative business is required before loading document sequences.", kind: "validation", code: "business_context_required" });
      try { return await runtime.query<DocumentSequence[]>(descriptor, signal); }
      catch (error) { throw normalizeBackendError(error); }
    },
    staleTime: 30_000,
  });
}

function requireAuthoritativeBusinessId(value: string | null): string {
  if (!hasAuthoritativeBusinessId(value)) {
    throw new BackendRequestError({ message: "An authoritative business is required before changing Documents master data.", kind: "validation", code: "business_context_required" });
  }
  return value;
}

function mutationHeaders(businessId: string | null, requestId: string) {
  return {
    ...(businessId ? { "X-Business-ID": businessId } : {}),
    "X-Request-ID": requestId,
    "Idempotency-Key": requestId,
  };
}

export function useGeneralPartyMutations() {
  const runtime = useBackendRuntime();
  const queryClient = useQueryClient();
  const listQueryKey = runtime.businessId
    ? backendQueryKey(createBackendQuery({ domain: "documents", businessId: runtime.businessId, name: "parties.list", path: "parties/", params: { ordering: "name" } }))
    : (["backend", "missing-business", "documents", "parties.list"] as const);
  const invalidate = () => queryClient.invalidateQueries({ queryKey: listQueryKey });

  const save = useMutation<ServerBusinessParty, BackendRequestError, { draft: Phase2PartyDraft; existing?: ServerBusinessParty }>({
    mutationFn: async ({ draft, existing }) => {
      const businessId = requireAuthoritativeBusinessId(runtime.businessId);
      const requestId = createRequestId(existing ? "party-update" : "party-create");
      const payload = partyDraftToServerPayload(draft, existing, requestId);
      try {
        const response = existing
          ? await apiClient.patch<ServerBusinessParty>(`parties/${encodeURIComponent(existing.id)}/`, payload, { headers: mutationHeaders(businessId, requestId) })
          : await apiClient.post<ServerBusinessParty>("parties/", payload, { headers: mutationHeaders(businessId, requestId) });
        return response.data;
      } catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: () => { void invalidate(); },
  });

  const archive = useMutation<ServerBusinessParty, BackendRequestError, ServerBusinessParty>({
    mutationFn: async (existing) => {
      const businessId = requireAuthoritativeBusinessId(runtime.businessId);
      const requestId = createRequestId("party-archive");
      try {
        const response = await apiClient.patch<ServerBusinessParty>(`parties/${encodeURIComponent(existing.id)}/`, { is_active: false }, { headers: mutationHeaders(businessId, requestId) });
        return response.data;
      } catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: () => { void invalidate(); },
  });

  return { save, archive };
}

export function useGeneralSequenceMutations() {
  const runtime = useBackendRuntime();
  const queryClient = useQueryClient();
  const listQueryKey = runtime.businessId
    ? backendQueryKey(createBackendQuery({ domain: "documents", businessId: runtime.businessId, name: "sequences.list", path: "document-sequences/" }))
    : (["backend", "missing-business", "documents", "sequences.list"] as const);
  const update = useMutation<DocumentSequence, BackendRequestError, { sequence: DocumentSequence; prefix: string; nextNumber: number; resetYearly: boolean }>({
    mutationFn: async ({ sequence, prefix, nextNumber, resetYearly }) => {
      const businessId = requireAuthoritativeBusinessId(runtime.businessId);
      const requestId = createRequestId("sequence-update");
      try {
        const response = await apiClient.patch<DocumentSequence>(`document-sequences/${encodeURIComponent(sequence.id)}/`, {
          prefix: prefix.trim(),
          last_number: Math.max(0, nextNumber - 1),
          reset_yearly: resetYearly,
          metadata: { ...(sequence.metadata ?? {}), runtime_owner: "rust", ui_contract: "documents-numbering-v1" },
        }, { headers: mutationHeaders(businessId, requestId) });
        return response.data;
      } catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: listQueryKey }); },
  });
  return { update };
}

export function useGeneralDocumentWorkflowRegistry() {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId);
  const descriptor = enabled ? createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.workflow-registry",
    path: "documents/workflow-registry/",
  }) : null;
  return useQuery<GeneralDocumentWorkflowRegistry, BackendRequestError>({
    queryKey: descriptor ? backendQueryKey(descriptor) : ["backend", "pending-business", "documents", "documents.workflow-registry"],
    enabled,
    queryFn: async ({ signal }) => {
      if (!descriptor) throw new BackendRequestError({ message: "An authoritative business is required before loading document workflows.", kind: "validation", code: "business_context_required" });
      try { return await runtime.query<GeneralDocumentWorkflowRegistry>(descriptor, signal); }
      catch (error) { throw normalizeBackendError(error); }
    },
    staleTime: 5 * 60_000,
  });
}
