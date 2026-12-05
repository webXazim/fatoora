import { useLayoutEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { createDocumentApi, getBusinessPartiesApi, getDocumentApi, getDocumentDefinitionsApi, updateDocumentApi } from "../../documents/api";
import type { BusinessAccount, BusinessParty, Document, DocumentDefinition, Phase2Lane } from "../../documents/types";
import type { Phase2Party, Phase2VatCategory } from "../../../workspace/features/phase2/types";
import type { Phase2TaxInvoiceSubmitPayload } from "../Phase2ProductionTaxInvoiceEditor";
import { phase2ProfileBranchId } from "./mappers";
import type { Phase2IntegrationProfile } from "./types";
import { validatePhase2DocumentApi } from "./api";
import { ScopedSaveQueue } from "../scopedSaveQueue";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function partyRoles(party: BusinessParty): Phase2Party["roles"] {
  if (party.accounting_customer === true) return ["Customer"];
  if (party.accounting_supplier === true) return ["Supplier"];
  return party.kind === "seller" ? ["Supplier"] : ["Customer"];
}

function mapBusinessPartyToPhase2(party: BusinessParty): Phase2Party {
  const metadata = record(party.metadata);
  const buyerIdType = text(metadata.buyer_id_type || metadata.buyerIdType);
  const allowedBuyerIdTypes = new Set(["TIN", "CRN", "MOM", "MLS", "SAG", "NAT", "GCC", "IQA", "PAS", "OTH"]);
  return {
    id: party.id,
    legalName: party.legal_name?.trim() || party.name,
    displayName: party.name,
    roles: partyRoles(party),
    vatNumber: party.vat_number?.trim() || "",
    registrationNumber: party.commercial_registration_number?.trim() || undefined,
    buyerIdType: allowedBuyerIdTypes.has(buyerIdType) ? buyerIdType as Phase2Party["buyerIdType"] : undefined,
    buyerId: text(metadata.buyer_id || metadata.buyerId) || undefined,
    email: party.email?.trim() || "",
    phone: party.phone?.trim() || "",
    address: party.address?.trim() || text(metadata.street || metadata.address),
    city: party.city?.trim() || text(metadata.city),
    district: text(metadata.district) || undefined,
    buildingNumber: text(metadata.building_number || metadata.buildingNumber) || undefined,
    postalCode: party.postal_code?.trim() || text(metadata.postal_code || metadata.postalCode) || undefined,
    additionalNumber: text(metadata.additional_number || metadata.additionalNumber) || undefined,
    country: party.country?.trim() || text(metadata.country) || "Saudi Arabia",
    countryCode: text(metadata.country_code || metadata.countryCode) || (party.country === "Saudi Arabia" ? "SA" : undefined),
    paymentTermsDays: Number(metadata.payment_terms_days || metadata.paymentTermsDays || 0) || 0,
    active: party.is_active !== false,
    notes: text(metadata.notes),
    updatedAt: party.updated_at,
  };
}

function chooseSeller(parties: BusinessParty[], business: BusinessAccount | null, profile?: Phase2IntegrationProfile): BusinessParty | undefined {
  const sellers = parties.filter((party) => party.is_active !== false && party.kind === "seller");
  const profileMetadata = record(profile?.metadata);
  const configuredSellerId = text(profileMetadata.seller_party_id || profileMetadata.sellerPartyId);
  const targetVat = String(profile?.business_vat_number || business?.vat_number || "").replace(/\s+/g, "");
  return sellers.find((party) => configuredSellerId && party.id === configuredSellerId)
    ?? sellers.find((party) => targetVat && String(party.vat_number || "").replace(/\s+/g, "") === targetVat)
    ?? sellers.find((party) => party.is_default === true)
    ?? sellers[0];
}

function vatCategory(category: Phase2VatCategory): string {
  if (category === "Z") return "zero_rated";
  if (category === "E") return "exempt";
  if (category === "O") return "outside_scope";
  return "standard";
}

function laneProfile(lane: Phase2Lane): "standard" | "simplified" {
  return lane === "b2c" ? "simplified" : "standard";
}

function isPhase2Document(document: Document): boolean {
  return document.workspace_area === "phase2"
    || document.phase2_isolated === true
    || String(document.document_mode || "").startsWith("zatca_phase2");
}

function selectDefinition(definitions: DocumentDefinition[], code = "vat_invoice"): DocumentDefinition | undefined {
  return definitions.find((definition) => definition.code === code && definition.is_enabled !== false && definition.phase2_supported !== false);
}

function correctionBoundProfileId(document?: Document | null): string {
  if (!document || !["credit_note", "debit_note"].includes(document.definition_code)) return "";
  const metadata = record(document.metadata);
  return text(metadata.zatca_profile_id || metadata.integration_profile_id);
}

function selectProfile(profiles: Phase2IntegrationProfile[], payload: Phase2TaxInvoiceSubmitPayload, environment: "production" | "simulation" | "sandbox", existing?: Document | null): Phase2IntegrationProfile | undefined {
  const lockedProfileId = correctionBoundProfileId(existing);
  return profiles.find((profile) => String(profile.environment || "").toLowerCase() === environment
    && profile.is_active !== false
    && (!lockedProfileId || profile.id === lockedProfileId)
    && (profile.device_id === payload.unitId || profile.id === payload.unitId));
}

function buildItems(payload: Phase2TaxInvoiceSubmitPayload) {
  return payload.invoiceRows.map((row) => ({
    description: row.description.trim(),
    quantity: Number(row.quantity),
    unit_price: Number(row.unitPrice),
    discount_value: Number(row.discount || 0),
    discount_type: row.discountType || "#",
    vat_rate: Number(row.vatRate || 0),
    unit_type: row.unitType || row.unit_type || payload.tableSettings?.quantityLabel || "EA",
    vat_category: vatCategory(row.taxCategory || (row.vatRate === 15 ? "S" : "Z")),
    tax_exemption_reason_code: row.taxExemptionReasonCode || "",
    tax_exemption_reason: row.taxExemptionReason || "",
  }));
}

function buildInputPayload(payload: Phase2TaxInvoiceSubmitPayload, profile: Phase2IntegrationProfile, lane: Phase2Lane, environment: "production" | "simulation" | "sandbox", existing?: Document) {
  const existingInput = record(existing?.input_payload);
  const correctionReferenceKeys = ["reference_invoice_id", "reference_invoice_number", "reference_document_number", "source_document_id", "source_zatca_record_id", "billing_reference_id", "original_invoice_counter_value", "is_full_reversal"];
  const retainedCorrectionReferences = Object.fromEntries(correctionReferenceKeys.flatMap((key) => key in existingInput ? [[key, existingInput[key]]] : []));
  return {
    ...retainedCorrectionReferences,
    items: buildItems(payload),
    table_settings: {
      quantity_label: payload.tableSettings?.quantityLabel || payload.invoiceRows[0]?.unitType || payload.invoiceRows[0]?.unit_type || "Qty",
      price_label: payload.tableSettings?.priceLabel || "Rate",
    },
    adjustments: payload.adjustmentInputs.map((item) => ({
      type: item.type, amount_type: item.amountType, amount: Number(item.amount || 0),
      vat_category: vatCategory(item.taxCategory), vat_rate: Number(item.vatRate || 0),
      tax_exemption_reason_code: item.taxExemptionReasonCode || "", tax_exemption_reason: item.taxExemptionReason || "",
    })),
    prepayment_references: payload.prepaymentReferences.map((item) => ({
      invoice_id: item.invoiceId, issue_date: item.issueDate, issue_time: item.issueTime || null, document_type_code: "386",
      amount_applied: Number(item.amountApplied || 0), taxable_applied: Number(item.taxableApplied || 0), vat_applied: Number(item.vatApplied || 0),
    })),
    reference: payload.reference,
    terms: payload.terms,
    notes: payload.notes,
    supply_date: payload.supplyDate || null,
    supply_end_date: payload.supplyEndDate || null,
    transaction_completed_at: payload.transactionCompletedAt || null,
    payment_means_code: payload.paymentMeansCode,
    transaction_flags: { ...payload.transactionFlags },
    document_type_code: payload.documentTypeCode,
    invoice_profile: laneProfile(lane),
    phase2_lane: lane,
    workspace_area: "phase2",
    zatca_environment: environment,
    integration_profile_id: profile.id,
    branch_id: payload.branchId,
    device_id: profile.device_id || profile.id,
    exchange_rate: payload.exchangeRate || null,
    ...(payload.correctionReason ? { reason: payload.correctionReason, note_reason: payload.correctionReason, correction_reason: payload.correctionReason } : {}),
    tax_breakdown: payload.taxState.breakdown.map((row) => ({
      category: row.category,
      vat_rate: row.rate,
      taxable: row.taxable,
      vat: row.vat,
      tax_exemption_reason_code: row.reasonCode || "",
      tax_exemption_reason: row.reasonText || "",
    })),
  };
}

export function usePhase2ProductionDraft(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  lane: Phase2Lane;
  profiles: Phase2IntegrationProfile[];
  environment?: "production" | "simulation" | "sandbox";
  existingDocument?: Document | null;
}) {
  const queryClient = useQueryClient();
  const businessId = input.business?.id || "";
  const enabled = input.enabled && UUID_RE.test(businessId);
  const environment = input.environment ?? "production";
  const documentMode = environment === "production" ? "zatca_phase2_production" : "zatca_phase2_sandbox";

  const definitions = useQuery({
    queryKey: ["zatca", businessId, "phase2-draft-definitions", input.lane],
    queryFn: () => getDocumentDefinitionsApi({ workspace: "phase2", phase2Lane: input.lane }),
    enabled,
    staleTime: 60_000,
  });

  const parties = useQuery({
    queryKey: ["zatca", businessId, "phase2-draft-parties"],
    queryFn: () => getBusinessPartiesApi({ isActive: true, ordering: "name" }),
    enabled,
    staleTime: 30_000,
  });

  const [saveQueue] = useState(() => new ScopedSaveQueue());
  const savedIdentityRef = useRef({ scope: "", id: "" });
  const saveScope = `${businessId}:${input.lane}:${environment}:${input.existingDocument?.id || "new"}`;
  useLayoutEffect(() => {
    saveQueue.activate(saveScope);
    return () => { saveQueue.deactivate(); };
  }, [saveQueue, saveScope]);

  const mutation = useMutation({
    onMutate: () => saveQueue.capture(),
    mutationFn: async (payload: Phase2TaxInvoiceSubmitPayload) => {
      if (!enabled) throw new Error("The Phase 2 draft workspace is not available.");
      if (!input.existingDocument && !["388", "386"].includes(payload.documentTypeCode)) throw new Error("Credit and debit notes must start from the authoritative source-invoice correction workflow.");
      if (payload.prepayment !== (payload.documentTypeCode === "386")) throw new Error("Prepayment draft mode must remain bound to ZATCA InvoiceTypeCode 386.");
      if (payload.prepayment && payload.prepaymentReferences.length) throw new Error("A type-code 386 prepayment invoice cannot itself apply another prepayment.");
      const expectedProfile = input.lane === "b2c" ? "Simplified" : "Standard";
      if (payload.profile !== expectedProfile) throw new Error("The selected invoice profile does not match the authoritative Phase 2 lane.");

      const expectedDefinitionCode = input.existingDocument?.definition_code || "vat_invoice";
      const definition = selectDefinition(definitions.data ?? [], expectedDefinitionCode);
      if (!definition) throw new Error(`The ${expectedDefinitionCode.replace(/_/g, " ")} definition is not enabled for this Phase 2 lane.`);
      const profile = selectProfile(input.profiles, payload, environment, input.existingDocument);
      if (!profile) throw new Error(`Select an active ${environment} invoicing unit backed by a ZATCA integration profile.`);
      if (profile.phase2_enabled === false) throw new Error("The selected ZATCA integration profile is not enabled for Phase 2.");
      if (phase2ProfileBranchId(profile) !== payload.branchId) throw new Error("The selected invoicing unit does not belong to the selected issuing branch.");

      const partyRows = parties.data ?? [];
      const seller = chooseSeller(partyRows, input.business, profile);
      if (!seller) throw new Error("Configure an active seller party before saving Phase 2 drafts.");
      const buyer = payload.buyerPartyId ? partyRows.find((party) => party.id === payload.buyerPartyId && party.is_active !== false && party.kind === "buyer") : undefined;
      if (input.lane === "b2b" && !buyer) throw new Error("A saved active buyer is required for a Standard B2B Phase 2 draft.");

      const existingId = input.existingDocument?.id || payload.existingInvoiceId || (savedIdentityRef.current.scope === saveScope ? savedIdentityRef.current.id : "");
      const existing = existingId ? await getDocumentApi(existingId) : undefined;
      if (existing) {
        if (!isPhase2Document(existing)) throw new Error("A General Document cannot be converted into Phase 2 through the draft editor.");
        if (String(existing.status || "").toLowerCase() !== "draft") throw new Error("Only mutable Phase 2 drafts can be edited.");
        if (record(existing.metadata).zatca_snapshot_id || record(existing.metadata).zatca_snapshot_hash || existing.zatca_action_policy?.can_change_business_payload === false) throw new Error("This Phase 2 draft has been frozen for XML/signing validation and can no longer be edited.");
        if (!['vat_invoice', 'credit_note', 'debit_note'].includes(existing.definition_code)) throw new Error("This Phase 2 document type is not supported by the controlled production builder.");
        if (existing.definition_code === "credit_note" && payload.documentTypeCode !== "381") throw new Error("A Phase 2 credit note cannot change its document type.");
        if (existing.definition_code === "debit_note" && payload.documentTypeCode !== "383") throw new Error("A Phase 2 debit note cannot change its document type.");
        if (existing.definition_code === "vat_invoice") {
          const existingTypeCode = text(record(existing.input_payload).document_type_code || record(existing.input_payload).documentTypeCode) || "388";
          if (payload.documentTypeCode !== existingTypeCode) throw new Error("A Phase 2 VAT invoice draft cannot switch between regular (388) and prepayment (386) types through editing.");
        }
        if (existing.definition_code !== "vat_invoice") {
          const existingInput = record(existing.input_payload);
          const existingMetadata = record(existing.metadata);
          const sourceId = text(existingInput.reference_invoice_id || existingInput.source_document_id);
          const sourceNumber = text(existingInput.reference_invoice_number || existingInput.reference_document_number || existingInput.billing_reference_id);
          const lockedProfileId = text(existingMetadata.zatca_profile_id || existingMetadata.integration_profile_id);
          if (!sourceId || !sourceNumber) throw new Error("The correction draft is missing its authoritative source invoice billing reference.");
          if (!lockedProfileId || profile.id !== lockedProfileId) throw new Error("A Phase 2 correction note must remain bound to the source invoice ZATCA profile/EGS.");
          if (phase2ProfileBranchId(profile) !== payload.branchId) throw new Error("A Phase 2 correction note cannot switch away from its source issuing branch.");
          if (!payload.correctionReason?.trim()) throw new Error("A business reason is required for Phase 2 credit/debit notes.");
        }
        const existingLane: Phase2Lane = existing.phase2_lane === "b2c" || existing.invoice_profile === "simplified" ? "b2c" : "b2b";
        if (existingLane !== input.lane) throw new Error("An existing Phase 2 draft cannot switch between B2B and B2C lanes.");
      }

      const invoiceProfile = laneProfile(input.lane);
      const metadata = {
        ...(existing?.metadata || {}),
        runtime_owner: "rust",
        workspace_area: "phase2",
        phase2_isolated: true,
        phase2_lane: input.lane,
        zatca_environment: environment,
        invoice_profile: invoiceProfile,
        integration_profile_id: profile.id,
        ...(existing && existing.definition_code !== "vat_invoice" ? { zatca_profile_id: profile.id } : {}),
        branch_id: payload.branchId,
        device_id: profile.device_id || profile.id,
        ui_contract: `zatca-phase2-${environment}-draft-v1`,
        zatca_document_type_code: payload.documentTypeCode,
        prepayment_authority: payload.documentTypeCode === "386" ? "upgrade103-server-controlled" : undefined,
      };
      const inputPayload = buildInputPayload(payload, profile, input.lane, environment, existing);
      const uiState = {
        ...(existing?.ui_state || {}),
        phase2_lane: input.lane,
        integration_profile_id: profile.id,
        branch_id: payload.branchId,
        device_id: profile.device_id || profile.id,
        layout: payload.outputPreference.paper_layout,
        footer: payload.outputPreference.verification_footer,
        letterhead_selection: payload.outputPreference.letterhead_selection,
        letterhead_profile_id: payload.outputPreference.letterhead_profile_id ?? null,
        output_preferences_contract: "typed-v1-upgrade113",
      };

      if (existing) {
        return updateDocumentApi(existing.id, {
          title: existing.definition_code === "credit_note" ? `${input.lane === "b2c" ? "Simplified" : "Standard"} Credit Note` : existing.definition_code === "debit_note" ? `${input.lane === "b2c" ? "Simplified" : "Standard"} Debit Note` : payload.documentTypeCode === "386" ? `${input.lane === "b2c" ? "Simplified " : ""}Prepayment Tax Invoice` : input.lane === "b2c" ? "Simplified Tax Invoice" : "Standard Tax Invoice",
          issue_date: payload.issueDate || null,
          due_date: payload.dueDate || null,
          currency: payload.currency || "SAR",
          seller_party: seller.id,
          buyer_party: buyer?.id ?? null,
          input_payload: inputPayload,
          ui_state: uiState,
          metadata,
          workspace_area: "phase2",
          phase2_lane: input.lane,
          zatca_environment: environment,
          document_mode: documentMode,
          invoice_profile: invoiceProfile,
          output_preference: payload.outputPreference,
        }, existing.updated_at);
      }

      return createDocumentApi({
        definition: definition.id,
        seller_party_id: seller.id,
        buyer_party_id: buyer?.id ?? null,
        title: payload.documentTypeCode === "386" ? `${input.lane === "b2c" ? "Simplified " : ""}Prepayment Tax Invoice` : input.lane === "b2c" ? "Simplified Tax Invoice" : "Standard Tax Invoice",
        document_number: "",
        issue_date: payload.issueDate || null,
        due_date: payload.dueDate || null,
        currency: payload.currency || "SAR",
        payload: inputPayload,
        ui_state: uiState,
        metadata,
        workspace_area: "phase2",
        phase2_lane: input.lane,
        zatca_environment: environment,
        document_mode: documentMode,
        invoice_profile: invoiceProfile,
        output_preference: payload.outputPreference,
      });
    },
    onSuccess: async (document, _payload, context) => {
      if (!context || !saveQueue.owns(context)) return;
      savedIdentityRef.current = { scope: saveScope, id: document.id };
      queryClient.setQueryData(["zatca", businessId, "phase2-production-document-detail", document.id], { document, record: null });
      await queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-documents"] });
    },
  });

  const validation = useMutation({
    mutationFn: async (inputValue: { documentId: string; payload: Phase2TaxInvoiceSubmitPayload }) => {
      const profile = selectProfile(input.profiles, inputValue.payload, environment, input.existingDocument);
      if (!profile) throw new Error(`Select an active ${environment} invoicing unit before validation.`);
      const receipt = await validatePhase2DocumentApi(inputValue.documentId, profile.id);
      return { documentId: inputValue.documentId, receipt };
    },
    onSuccess: async ({ documentId }) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-document-detail", documentId] }),
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-documents"] }),
      ]);
    },
  });

  const rawParties = parties.data ?? [];
  return {
    enabled,
    definition: selectDefinition(definitions.data ?? [], input.existingDocument?.definition_code || "vat_invoice"),
    seller: chooseSeller(rawParties, input.business, input.profiles.find((profile) => String(profile.environment || "").toLowerCase() === environment)),
    phase2SellersByUnit: Object.fromEntries(input.profiles
      .filter((profile) => String(profile.environment || "").toLowerCase() === environment)
      .flatMap((profile) => {
        const seller = chooseSeller(rawParties, input.business, profile);
        return seller ? [[profile.device_id || profile.id, mapBusinessPartyToPhase2(seller)]] : [];
      })),
    phase2Parties: rawParties.filter((party) => party.kind === "buyer").map(mapBusinessPartyToPhase2),
    isLoading: enabled && (definitions.isLoading || parties.isLoading),
    error: definitions.error ?? parties.error ?? null,
    isSaving: mutation.isPending,
    isValidating: validation.isPending,
    save: (payload: Phase2TaxInvoiceSubmitPayload) => {
      return saveQueue.run(saveScope, () => mutation.mutateAsync(payload));
    },
    validate: validation.mutateAsync,
  };
}
