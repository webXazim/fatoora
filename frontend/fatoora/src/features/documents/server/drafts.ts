import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useBackendRuntime } from "../../../app/backend/runtime.helpers";
import { useCreateDocument, useDocument, useUpdateDocument } from "../hooks";
import type { CreateDocumentPayload, Document, DocumentOutputPreferenceInput, UpdateDocumentPayload } from "../types";
import { useGeneralDocumentDefinitions, useGeneralParties } from "./masterData";
import { useBusinessProfile } from "../../business-admin/server/profile";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const EDITABLE_GENERAL_STATUSES = new Set(["draft", "pending_approval", "approved", "rejected"]);

function isEditableGeneralDocument(document: Document | undefined): document is Document {
  return Boolean(document && !document.is_locked && EDITABLE_GENERAL_STATUSES.has(String(document.status).trim().toLowerCase()));
}

export function generalDocumentDraftPointerKey(businessId: string, definitionCode: string) {
  return `a2docs.serverDraft.${businessId}.${definitionCode}.v1`;
}

function readPointer(businessId: string | null, definitionCode: string): string {
  if (typeof window === "undefined" || !businessId || !UUID_RE.test(businessId)) return "";
  return window.sessionStorage.getItem(generalDocumentDraftPointerKey(businessId, definitionCode)) || "";
}

export function rememberGeneralDocumentDraftPointer(businessId: string, definitionCode: string, documentId: string): void {
  if (typeof window === "undefined" || !UUID_RE.test(businessId) || !UUID_RE.test(documentId)) return;
  window.sessionStorage.setItem(generalDocumentDraftPointerKey(businessId, definitionCode), documentId);
}

export function forgetGeneralDocumentDraftPointer(businessId: string, definitionCode: string): void {
  if (typeof window === "undefined" || !UUID_RE.test(businessId)) return;
  window.sessionStorage.removeItem(generalDocumentDraftPointerKey(businessId, definitionCode));
}


function finiteNumber(value: unknown, fallback = 0): number {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : fallback;
}

function canonicalLineItem(row: unknown, invoiceLike: boolean): Record<string, unknown> {
  const source = row && typeof row === "object" ? row as Record<string, unknown> : {};
  const quantity = finiteNumber(source.quantity, 0);
  const unitPrice = finiteNumber(source.unitPrice ?? source.unit_price, 0);
  const discount = Math.max(0, finiteNumber(source.discount ?? source.discount_value ?? source.discount_amount, 0));
  const discountType = String(source.discountType ?? source.discount_type ?? "#") === "%" ? "%" : "#";
  const base = Math.max(0, quantity) * Math.max(0, unitPrice);
  const discountAmount = discountType === "%" ? base * Math.min(discount, 100) / 100 : Math.min(discount, base);
  const vatRate = Math.max(0, finiteNumber(source.vatRate ?? source.vat_rate ?? source.tax_rate, 0));
  const rawCategory = String(source.taxCategory ?? source.vat_category ?? "standard").trim().toLowerCase();
  const vatCategory = ({ s: "standard", z: "zero_rated", e: "exempt", o: "out_of_scope" } as Record<string, string>)[rawCategory] ?? rawCategory;
  const item: Record<string, unknown> = {
    ...source,
    description: String(source.description ?? ""),
    quantity,
    unit_price: unitPrice,
    vat_rate: vatRate,
    vat_category: vatCategory,
    tax_exemption_reason_code: String(source.taxExemptionReasonCode ?? source.tax_exemption_reason_code ?? ""),
    tax_exemption_reason: String(source.taxExemptionReason ?? source.tax_exemption_reason ?? ""),
    unit_type: String(source.unitType ?? source.unit_type ?? source.unit ?? "EA"),
  };
  if (invoiceLike) {
    item.discount_value = discount;
    item.discount_type = discountType;
  } else {
    item.discount_amount = Number(discountAmount.toFixed(6));
    item.discount_value = discount;
    item.discount_type = discountType;
  }
  delete item.unitPrice;
  delete item.vatRate;
  delete item.discountType;
  return item;
}

export function prepareAuthoritativePayload(definitionCode: string, raw: Record<string, unknown>): Record<string, unknown> {
  const payload = { ...raw };
  const invoiceLike = ["vat_invoice", "credit_note", "debit_note"].includes(definitionCode);
  const lineItems = Array.isArray(payload.line_items) ? payload.line_items : Array.isArray(payload.items) ? payload.items : null;
  if (lineItems) {
    const canonicalItems = lineItems.map((row) => definitionCode === "delivery_note" ? { ...(row as Record<string, unknown>) } : canonicalLineItem(row, invoiceLike));
    // Keep the UI-facing alias and the runtime canonical key identical. Builders
    // rehydrate line_items while normalization/rendering consume items.
    payload.line_items = canonicalItems;
    payload.items = canonicalItems;
  }
  if (Array.isArray(payload.adjustments)) {
    payload.adjustments = payload.adjustments.map((row) => {
      const source = row && typeof row === "object" ? row as Record<string, unknown> : {};
      const amount = Math.abs(finiteNumber(source.amount, 0));
      if (amount <= 0) return null;
      const category = String(source.taxCategory ?? source.vat_category ?? "standard").trim().toLowerCase();
      const standardRated = ["", "s", "standard", "standard_rated", "standard-rated"].includes(category);
      const amountType = String(source.amountType ?? source.amount_type ?? source.value_type ?? "#") === "%" ? "%" : "#";
      return {
        ...source,
        type: String(source.type ?? "other_charges"),
        amountType,
        amount_type: amountType,
        value_type: amountType,
        // Preserve what the editor displays. For percentages the runtime also
        // records the calculated money value in `amount`.
        value: amount,
        amount,
        vat_category: standardRated ? "standard" : ({ z: "zero_rated", e: "exempt", o: "out_of_scope" } as Record<string, string>)[category] ?? category,
        vat_rate: standardRated ? 15 : 0,
        tax_exemption_reason_code: String(source.taxExemptionReasonCode ?? source.tax_exemption_reason_code ?? ""),
        tax_exemption_reason: String(source.taxExemptionReason ?? source.tax_exemption_reason ?? ""),
      };
    }).filter((row) => row !== null);
  }
  if (["receipt_voucher", "payment_voucher"].includes(definitionCode) && Array.isArray(payload.allocations)) {
    payload.allocations = payload.allocations.map((row) => {
      const source = row && typeof row === "object" ? row as Record<string, unknown> : {};
      const amount = finiteNumber(definitionCode === "receipt_voucher" ? source.allocated ?? source.amount : source.payment ?? source.amount, 0);
      return { ...source, amount };
    });
  }
  if (payload.totals && typeof payload.totals === "object") {
    payload.client_preview_totals = payload.totals;
    delete payload.totals;
  }
  return payload;
}

export type GeneralDraftSaveOptions = {
  forceCreate?: boolean;
};

export type GeneralDraftSaveInput = {
  documentNumber?: string;
  title?: string;
  issueDate?: string | null;
  dueDate?: string | null;
  currency?: string;
  buyerPartyId?: string | null;
  sellerPartyId?: string | null;
  payload: Record<string, unknown>;
  uiState?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  outputPreference?: DocumentOutputPreferenceInput;
};

export function useGeneralDocumentDraft(definitionCode: string) {
  const runtime = useBackendRuntime();
  const definitions = useGeneralDocumentDefinitions();
  const parties = useGeneralParties();
  const businessProfile = useBusinessProfile(runtime.businessId, runtime.mode === "server");
  const createMutation = useCreateDocument();
  const updateMutation = useUpdateDocument();
  const [documentId, setDocumentId] = useState(() => readPointer(runtime.businessId, definitionCode));
  const [hydrationTarget, setHydrationTarget] = useState(documentId);
  const contextRef = useRef(`${runtime.businessId}:${definitionCode}`);
  const authoritativeDocumentRef = useRef<Document | undefined>(undefined);
  const pointerGenerationRef = useRef(0);
  const [pointerGeneration, setPointerGeneration] = useState(0);
  const saveQueueRef = useRef<Promise<unknown>>(Promise.resolve());

  useEffect(() => {
    const context = `${runtime.businessId}:${definitionCode}`;
    if (contextRef.current === context) return;
    contextRef.current = context;
    pointerGenerationRef.current += 1;
    setPointerGeneration(pointerGenerationRef.current);
    authoritativeDocumentRef.current = undefined;
    const pointer = readPointer(runtime.businessId, definitionCode);
    setHydrationTarget(pointer);
    setDocumentId(pointer);
  }, [runtime.businessId, definitionCode]);

  const detailQuery = useDocument(documentId || undefined);
  const definition = useMemo(
    () => (definitions.data ?? []).find((item) => item.code === definitionCode && item.is_enabled !== false),
    [definitionCode, definitions.data],
  );

  const currentDocument = detailQuery.data as Document | undefined;
  const editableDocument = isEditableGeneralDocument(currentDocument) ? currentDocument : undefined;

  useEffect(() => {
    if (editableDocument && (!authoritativeDocumentRef.current ||
      editableDocument.id !== authoritativeDocumentRef.current.id ||
      String(editableDocument.updated_at) >= String(authoritativeDocumentRef.current.updated_at))) {
      authoritativeDocumentRef.current = editableDocument;
    }
  }, [editableDocument]);

  useEffect(() => {
    if (!documentId || !currentDocument) return;
    if (isEditableGeneralDocument(currentDocument)) return;
    if (runtime.businessId && typeof window !== "undefined") {
      window.sessionStorage.removeItem(generalDocumentDraftPointerKey(runtime.businessId, definitionCode));
    }
    pointerGenerationRef.current += 1;
    setPointerGeneration(pointerGenerationRef.current);
    setHydrationTarget("");
    authoritativeDocumentRef.current = undefined;
    setDocumentId("");
  }, [currentDocument, definitionCode, documentId, runtime.businessId]);

  const remember = useCallback((id: string) => {
    setDocumentId(id);
    if (runtime.businessId && UUID_RE.test(runtime.businessId) && typeof window !== "undefined") {
      window.sessionStorage.setItem(generalDocumentDraftPointerKey(runtime.businessId, definitionCode), id);
    }
  }, [definitionCode, runtime.businessId]);

  const acceptServerDocument = useCallback((document: Document) => {
    if (!isEditableGeneralDocument(document)) return;
    // Preview/download results must not restore an old editor identity after a
    // business switch or a new-copy action, or replace a newer saved revision.
    const current = authoritativeDocumentRef.current;
    if (contextRef.current !== `${runtime.businessId}:${definitionCode}` || current?.id !== document.id) return;
    if (String(document.updated_at) < String(current.updated_at)) return;
    authoritativeDocumentRef.current = document;
    remember(document.id);
  }, [definitionCode, remember, runtime.businessId]);

  const clearPointer = useCallback(() => {
    pointerGenerationRef.current += 1;
    setPointerGeneration(pointerGenerationRef.current);
    setHydrationTarget("");
    authoritativeDocumentRef.current = undefined;
    if (runtime.businessId && UUID_RE.test(runtime.businessId) && typeof window !== "undefined") {
      window.sessionStorage.removeItem(generalDocumentDraftPointerKey(runtime.businessId, definitionCode));
    }
    setDocumentId("");
  }, [definitionCode, runtime.businessId]);

  const performSave = useCallback(async (input: GeneralDraftSaveInput, options: GeneralDraftSaveOptions = {}): Promise<Document> => {
    if (contextRef.current !== `${runtime.businessId}:${definitionCode}`) {
      throw new Error("The business changed before this draft could be saved.");
    }
    if (runtime.mode !== "server" || !runtime.businessId || !UUID_RE.test(runtime.businessId)) {
      throw new Error("An authoritative business is required before saving a production document draft.");
    }
    if (!definition) throw new Error(`Document definition '${definitionCode}' is not enabled for this business.`);

    const saveGeneration = pointerGenerationRef.current;
    const current = options.forceCreate ? undefined : authoritativeDocumentRef.current;
    const metadata = {
      ...(current?.metadata ?? {}),
      ...(input.metadata ?? {}),
      runtime_owner: "rust",
      workspace_area: "general",
      ui_contract: String(input.metadata?.ui_contract ?? "documents-builder-v1"),
    };

    let saved: Document;
    if (current?.id) {
      const payload: UpdateDocumentPayload = {
        title: input.title ?? current.title ?? "",
        document_number: input.documentNumber ?? current.document_number ?? "",
        issue_date: input.issueDate ?? null,
        due_date: input.dueDate ?? null,
        currency: input.currency ?? current.currency ?? "SAR",
        seller_party: input.sellerPartyId === undefined ? current.seller_party ?? null : input.sellerPartyId,
        buyer_party: input.buyerPartyId === undefined ? current.buyer_party ?? null : input.buyerPartyId,
        input_payload: prepareAuthoritativePayload(definitionCode, input.payload),
        ui_state: input.uiState ?? {},
        metadata,
        output_preference: input.outputPreference,
      };
      saved = await updateMutation.mutateAsync({ id: current.id, payload, expectedRevision: current.updated_at });
    } else {
      const payload: CreateDocumentPayload = {
        definition: definition.id,
        payload: prepareAuthoritativePayload(definitionCode, input.payload),
        seller_party_id: input.sellerPartyId ?? null,
        buyer_party_id: input.buyerPartyId ?? null,
        title: input.title ?? definition.name,
        document_number: input.documentNumber ?? "",
        issue_date: input.issueDate ?? null,
        due_date: input.dueDate ?? null,
        currency: input.currency ?? "SAR",
        ui_state: input.uiState ?? {},
        metadata,
        output_preference: input.outputPreference,
        workspace_area: "general",
      };
      saved = await createMutation.mutateAsync(payload);
    }
    // A save started before clearPointer() belongs to the previous editor
    // generation. Return its server result to the caller, but never let that
    // stale completion reclaim the active draft pointer for a newly opened copy.
    if (pointerGenerationRef.current === saveGeneration) {
      authoritativeDocumentRef.current = saved;
      remember(saved.id);
    }
    return saved;
  }, [createMutation, definition, definitionCode, remember, runtime.businessId, runtime.mode, updateMutation]);

  const save = useCallback((input: GeneralDraftSaveInput, options: GeneralDraftSaveOptions = {}): Promise<Document> => {
    // Save, Preview and Download can be invoked back-to-back. Serialize them so
    // each update reads the revision returned by the preceding authoritative
    // save instead of sending two PATCH requests with the same If-Match value.
    const generation = pointerGenerationRef.current;
    const queued = saveQueueRef.current
      .catch(() => undefined)
      .then(() => {
        if (generation !== pointerGenerationRef.current) throw new Error("The business or document changed before this save started.");
        return performSave(input, options);
      });
    saveQueueRef.current = queued;
    return queued;
  }, [performSave]);

  const customerOptions = useMemo(() => [
    { value: "", name: "Select customer", meta: "Search or create a party" },
    ...parties.parties
      .filter((party) => party.is_active !== false && (party.accounting_customer === true || party.kind === "buyer"))
      .map((party) => ({
        value: party.id,
        name: party.name,
        meta: party.vat_number ? `VAT ${party.vat_number}` : [party.city, party.country].filter(Boolean).join(" · ") || "Customer master",
      })),
  ], [parties.parties]);

  const supplierOptions = useMemo(() => [
    { value: "", name: "Select supplier", meta: "Search or create a party" },
    ...parties.parties
      .filter((party) => party.is_active !== false && (party.accounting_supplier === true || party.kind === "seller"))
      .map((party) => ({
        value: party.id,
        name: party.name,
        meta: party.vat_number ? `VAT ${party.vat_number}` : [party.city, party.country].filter(Boolean).join(" · ") || "Supplier master",
      })),
  ], [parties.parties]);

  const businessOption = useMemo(() => ({
    value: "",
    name: businessProfile.data?.profile.legalName || businessProfile.data?.profile.displayName || "Active business",
    meta: businessProfile.data?.profile.vatNumber ? `VAT ${businessProfile.data.profile.vatNumber} · Business profile` : "Business profile",
  }), [businessProfile.data]);
  const sellerOptions = useMemo(() => [businessOption, ...supplierOptions.filter((option) => option.value)], [businessOption, supplierOptions]);
  // A PO buyer is the issuing legal entity, which may also be a seller in the
  // party master. Its trading role does not change its identity on this order.
  const partyOptions = useMemo(() => [{ value: "", name: "Select party", meta: "Party master" }, ...parties.parties
    .filter((party) => party.is_active !== false)
    .map((party) => ({ value: party.id, name: party.name,
      meta: party.vat_number ? `VAT ${party.vat_number}` : [party.city, party.country].filter(Boolean).join(" · ") || "Party master" }))], [parties.parties]);
  const buyerOptions = useMemo(() => [businessOption, ...partyOptions.filter((option) => option.value)], [businessOption, partyOptions]);
  const issuerLegalName = businessProfile.data?.profile.legalName?.trim() ?? "";
  const issuerOptions = useMemo(() => [{
    value: "", name: issuerLegalName || "Complete business legal name",
    meta: issuerLegalName ? businessOption.meta : "Set the legal name in Business profile or select a party",
  }, ...partyOptions.filter((option) => option.value)], [issuerLegalName, businessOption.meta, partyOptions]);
  const issuerReady = (partyId: string) => partyId
    ? parties.parties.some((party) => party.id === partyId && party.is_active !== false)
    : Boolean(issuerLegalName);


  return {
    productionMode: runtime.mode === "server",
    enabled: runtime.mode === "server" && Boolean(runtime.businessId && UUID_RE.test(runtime.businessId)),
    documentId,
    document: editableDocument,
    hydrationDocument: editableDocument?.id === hydrationTarget ? editableDocument : undefined,
    autosaveScope: `${runtime.businessId}:${definitionCode}:${hydrationTarget || "new"}:${pointerGeneration}`,
    autosaveReady: Boolean(definition) && !definitions.isPending && !(documentId && detailQuery.isPending) && !definitions.error && !detailQuery.error,
    definition,
    customerOptions,
    supplierOptions,
    sellerOptions,
    businessOption,
    buyerOptions,
    partyOptions,
    issuerOptions,
    issuerReady,
    issuerLoading: businessProfile.isPending || parties.isPending,
    parties: parties.parties,
    partiesLoading: parties.isPending,
    definitionLoading: definitions.isPending,
    documentLoading: Boolean(documentId) && detailQuery.isPending,
    saving: createMutation.isPending || updateMutation.isPending,
    save,
    acceptServerDocument,
    clearPointer,
    loadError: definitions.error ?? detailQuery.error ?? null,
    error: definitions.error ?? parties.error ?? detailQuery.error ?? createMutation.error ?? updateMutation.error ?? null,
  };
}
