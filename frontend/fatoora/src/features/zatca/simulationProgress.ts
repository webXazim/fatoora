import type { Document } from "../documents/types";
import type { Phase2IntegrationProfile, Phase2ProductionSetupReadModel } from "./server/types";

// Evidence belongs to one business, environment and EGS. Another test unit or a
// compliance sample must never satisfy a taxpayer's end-to-end invoice test.
export function simulationProgress(businessId: string, profile: Phase2IntegrationProfile | null | undefined, setup: Phase2ProductionSetupReadModel | undefined, documents: Document[], environment: "sandbox" | "simulation" = "simulation") {
  const scoped = profile?.business === businessId && profile.environment === environment;
  const currentSetup = scoped && setup?.profile.id === profile?.id && setup.profile.environment === environment && setup.profile.business === businessId ? setup : undefined;
  const coverage = currentSetup?.readiness.steps?.find((step) => step.key === "compliance_checks")?.data;
  const checksPassed = coverage?.complete === true;
  const credentialReady = Boolean(scoped && profile?.is_active && profile.phase2_enabled && profile.transport_mode === "live"
    && profile.onboarding_status === "enabled" && profile.production_csid_reference_masked && profile.production_secret_reference_masked && profile.production_certificate_reference_masked
    && ["active", "renewal_due"].includes(profile.production_credential_status || "")
    && Date.parse(profile.certificate_expires_at || "") > Date.now());
  const invoiceType = String(coverage?.invoice_type || "1100");
  const requiredProfiles = [invoiceType[0] === "1" ? "standard" : "", invoiceType[1] === "1" ? "simplified" : ""].filter(Boolean);
  const accepted = documents.filter((document) => scoped && document.business === businessId && document.zatca_environment === environment
    && String(document.metadata?.zatca_profile_id || document.metadata?.integration_profile_id || "") === profile?.id
    && document.metadata?.zatca_compliance_sample !== true && document.metadata?.zatca_compliance_only !== true
    && document.definition_code === "vat_invoice" && Boolean(document.zatca_submission_reference)
    && ["phase2_accepted", "accepted", "cleared", "reported"].includes(String(document.zatca_status || "").toLowerCase()));
  const invoiceTests = requiredProfiles.map((invoiceProfile) => {
    const document = accepted.find(document => (document.invoice_profile || (document.phase2_lane === "b2c" ? "simplified" : "standard")) === invoiceProfile);
    return { invoiceProfile, complete: Boolean(document), reportedInsteadOfCleared: invoiceProfile === "standard" && document?.metadata?.zatca_clearance_disabled_reported === true };
  });
  return { checksPassed, credentialReady, invoiceTests, complete: credentialReady && checksPassed && invoiceTests.length > 0 && invoiceTests.every((test) => test.complete) };
}
