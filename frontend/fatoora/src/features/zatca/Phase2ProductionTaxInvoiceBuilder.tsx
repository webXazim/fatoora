import { ShieldCheck } from "lucide-react";

import type { BusinessAccount, Document, Phase2Lane } from "../documents/types";
import { useBuilderOutputPreferences } from "../documents/server";
import Phase2ProductionTaxInvoiceEditor from "./Phase2ProductionTaxInvoiceEditor";
import type { Phase2AccountingPrototypeData } from "../../workspace/features/phase2/types";
import type { Phase2DevicePrototypeData } from "../../workspace/features/phase2/phase2DeviceLifecycle";
import type { Phase2IssuingStructureData } from "../../workspace/features/phase2/phase2IssuingStructure";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import { Phase2ProductionError, Phase2ProductionLoading } from "./Phase2ProductionBoundary";
import { mapDocumentToPhase2Invoice, usePhase2ProductionDraft, type Phase2IntegrationProfile } from "./server";

function productionVariant(lane: Phase2Lane, definitionCode?: string, prepayment = false) {
  if (definitionCode === "credit_note") return lane === "b2c" ? "zatca-b2c-credit" as const : "zatca-b2b-credit" as const;
  if (definitionCode === "debit_note") return lane === "b2c" ? "zatca-b2c-debit" as const : "zatca-b2b-debit" as const;
  if (prepayment) return lane === "b2c" ? "zatca-prepayment-b2c" as const : "zatca-prepayment-b2b" as const;
  return lane === "b2c" ? "zatca-b2c" as const : "zatca-b2b" as const;
}

type Props = {
  business: BusinessAccount;
  lane: Phase2Lane;
  profiles: Phase2IntegrationProfile[];
  issuingStructure: Phase2IssuingStructureData;
  deviceData: Phase2DevicePrototypeData;
  invoices: Phase2AccountingPrototypeData["invoices"];
  existingDocument?: Document | null;
  requestedPrepayment?: boolean;
  environment?: "production" | "simulation" | "sandbox";
  requestedProfileId?: string;
  onBack: () => void;
  onSaved: (documentId: string) => void;
  onValidationQueued?: (documentId: string) => void;
};

export default function Phase2ProductionTaxInvoiceBuilder({ business, lane, profiles, issuingStructure, deviceData, invoices, existingDocument, requestedPrepayment = false, environment = "production", requestedProfileId = "", onBack, onSaved, onValidationQueued }: Props) {
  const existingMetadata = existingDocument?.metadata && typeof existingDocument.metadata === "object" ? existingDocument.metadata : {};
  const lockedCorrectionProfileId = existingDocument && ["credit_note", "debit_note"].includes(existingDocument.definition_code)
    ? String(existingMetadata.zatca_profile_id || existingMetadata.integration_profile_id || "").trim()
    : "";
  const boundProfileId = lockedCorrectionProfileId || (!existingDocument ? requestedProfileId : "");
  const draftProfiles = boundProfileId ? profiles.filter((profile) => profile.id === boundProfileId) : profiles;
  const draft = usePhase2ProductionDraft({ enabled: true, business, lane, profiles: draftProfiles, existingDocument, environment });
  const outputPreferences = useBuilderOutputPreferences(existingDocument, existingDocument?.definition_code || "vat_invoice", true);
  if (draft.isLoading) return <Phase2ProductionLoading />;
  if (draft.error) return <Phase2ProductionError message={draft.error instanceof Error ? draft.error.message : "Phase 2 draft master data could not be loaded."} />;
  if (!draft.definition) return <Phase2ProductionError message={`The ${(existingDocument?.definition_code || "vat_invoice").replace(/_/g, " ")} definition is not enabled for this Phase 2 lane.`} />;
  if (lockedCorrectionProfileId && !draftProfiles.length) return <Phase2ProductionError message="This correction draft is bound to a ZATCA profile/EGS that is no longer available. Restore that profile before continuing; the correction cannot be reassigned in the browser." />;
  if (requestedProfileId && !draftProfiles.some((profile) => profile.id === requestedProfileId && profile.environment === environment)) return <Phase2ProductionError message="The selected test unit is no longer available in this environment. Return to the test workspace and choose an active unit." />;
  if (!draft.seller) return <Phase2ProductionError message="No active seller party is configured for this business. Configure the seller master before preparing Phase 2 drafts." />;

  const existingInvoice = existingDocument ? mapDocumentToPhase2Invoice(existingDocument) : undefined;
  const existingTypeCode = existingDocument?.input_payload && typeof existingDocument.input_payload === "object" ? String((existingDocument.input_payload as Record<string, unknown>).document_type_code || "") : "";
  const prepayment = requestedPrepayment || existingTypeCode === "386";
  const visibleInvoices = invoices;
  const productionProfiles = draftProfiles.filter((profile) => String(profile.environment || "").toLowerCase() === environment);
  const productionUnitIds = new Set(productionProfiles.map((profile) => profile.device_id || profile.id));
  const productionDevices = deviceData.devices.filter((device) => productionUnitIds.has(device.id)).map((device) => {
    if (environment === "production") return device;
    const profile = productionProfiles.find((candidate) => (candidate.device_id || candidate.id) === device.id);
    const ready = Boolean(profile?.is_active && profile?.phase2_enabled && profile?.production_csid_reference_masked && profile?.onboarding_status === "enabled");
    return { ...device, status: ready ? "Active" as const : "Verification required" as const, verification: ready ? "Verified" as const : "Required" as const, productionEnabled: ready, compliancePassed: ready, complianceAccess: { status: ready ? "Active" as const : "Not issued" as const }, credential: ready ? { id: profile!.id, suffix: environment, status: "Active" as const, issuedAt: profile?.onboarded_at || "" } : undefined };
  });
  const productionBranchIds = new Set(productionDevices.map((device) => device.branchId));
  const productionIssuingStructure = { ...issuingStructure, branches: issuingStructure.branches.filter((branch) => productionBranchIds.has(branch.id)) };
  const productionDeviceData = { ...deviceData, devices: productionDevices };

  return (
    <div className="ui-v2-page-stack" data-zatca-production-draft="server-authoritative">
      <section className="ui-v2-section">
        <div className="ui-v2-section__header">
          <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ShieldCheck size={16} /> {environment === "production" ? "Production Phase 2" : environment === "sandbox" ? "ZATCA Integration Sandbox" : "FATOORA simulation"} validation boundary</h2><p className="ui-v2-body">Save remains isolated to the Phase 2 Rust workspace. Type-code 386 prepayments, applied prepayment references, and document-level VAT adjustments are revalidated when the server freezes the snapshot. Credit/debit notes keep their immutable source billing reference.</p></div>
          <PrototypeStatus tone={draft.isSaving || draft.isValidating ? "warning" : "neutral"}>{draft.isValidating ? "Validating" : draft.isSaving ? "Saving" : "Draft + validate"}</PrototypeStatus>
        </div>
      </section>
      <Phase2ProductionTaxInvoiceEditor
        variant={productionVariant(lane, existingDocument?.definition_code, prepayment)}
        autosaveScope={`${business.id}:${lane}:${environment}${boundProfileId ? `:${boundProfileId}` : ""}:${existingDocument?.definition_code || "vat_invoice"}`}
        onBack={onBack}
        phase2PrimaryAllowed={!draft.isSaving && !draft.isValidating}
        phase2PrimaryRequirement="a saved, mutable Phase 2 draft"
        phase2PrimaryLabel="Validate XML & signing"
        outputPreferences={outputPreferences}
        phase2IssuingStructure={productionIssuingStructure}
        phase2DeviceData={productionDeviceData}
        phase2Parties={draft.phase2Parties}
        phase2SellersByUnit={draft.phase2SellersByUnit}
        phase2Invoices={visibleInvoices}
        existingPhase2Invoice={existingInvoice}
        onPhase2DraftSave={async (payload) => {
          const saved = await draft.save(payload);
          onSaved(saved.id);
          return saved.id;
        }}
        onPhase2Submit={async (payload) => {
          const saved = await draft.save(payload);
          await draft.validate({ documentId: saved.id, payload });
          onValidationQueued?.(saved.id);
        }}
      />
    </div>
  );
}
