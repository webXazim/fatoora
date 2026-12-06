import assert from "node:assert/strict";
import test from "node:test";
import { buildFatooraPath, parseFatooraRoute } from "../src/app/routes.ts";
import { phase2OnboardingProgress } from "../src/features/zatca/onboardingProgress.ts";
import { simulationProgress } from "../src/features/zatca/simulationProgress.ts";

test("retained Phase 1 links resolve to the invoice workspace", () => {
  const route = parseFatooraRoute("/documents/register/invoice-123");
  assert.equal(route.activeNav, "document-detail");
  assert.equal(route.selectedGeneralDocumentId, "invoice-123");
  assert.equal(buildFatooraPath(route), "/phase-1/register/invoice-123");
});

test("Phase 2 sandbox and simulation keep their environment through every test route", () => {
  for (const environment of ["sandbox", "simulation"]) {
    for (const suffix of ["", "/builder/zatca-b2c/unit/egs-1", "/e-invoicing/invoice-123", "/submissions/invoice-123/attempts/attempt-1"]) {
      const href = `/zatca/${environment}${suffix}`;
      const route = parseFatooraRoute(href);
      assert.equal(route.phase2DraftEnvironment, environment);
      assert.equal(buildFatooraPath(route), href);
    }
  }
});

test("retired product URLs resolve to Phase 1", () => {
  for (const href of ["/accounting", "/payroll/internal", "/inventory/items", "/ui-prototype"]) {
    assert.equal(buildFatooraPath(parseFatooraRoute(href)), "/phase-1");
  }
});

test("a new test unit can rehearse after another unit passes without inheriting its evidence", () => {
  const profile = {
    id: "first-unit", business: "seller", environment: "sandbox", is_active: true,
    phase2_enabled: true, transport_mode: "live", onboarding_status: "enabled",
    production_csid_reference_masked: "issued", production_secret_reference_masked: "issued",
    production_certificate_reference_masked: "issued", production_credential_status: "active",
    certificate_expires_at: new Date(Date.now() + 60_000).toISOString(),
  };
  const readiness = { steps: [{ key: "compliance_checks", data: { complete: true, invoice_type: "1000" } }] };
  const invoice = {
    business: "seller", zatca_environment: "sandbox", metadata: { zatca_profile_id: profile.id },
    definition_code: "vat_invoice", zatca_submission_reference: "receipt", zatca_status: "cleared", invoice_profile: "standard",
  };
  assert.equal(simulationProgress("seller", profile, { profile, readiness }, [invoice], "sandbox").complete, true);
  const nextUnit = { ...profile, id: "second-unit" };
  assert.equal(simulationProgress("seller", nextUnit, { profile: nextUnit, readiness }, [invoice], "sandbox").complete, false);
  const nextInvoice = { ...invoice, metadata: { zatca_profile_id: nextUnit.id } };
  assert.equal(simulationProgress("seller", nextUnit, { profile: nextUnit, readiness }, [invoice, nextInvoice], "sandbox").complete, true);
  assert.equal(simulationProgress("seller", nextUnit, { profile: nextUnit, readiness }, [nextInvoice], "simulation").complete, false);
});

test("production setup uses current unit evidence and never borrows readiness from simulation", () => {
  const business = { id: "seller", legal_name: "Seller", vat_number: "310122393500003", commercial_registration_number: "1010000000" };
  const profile = { id: "production-unit", business: business.id, environment: "production", issuing_branch: "branch", is_active: true, phase2_enabled: true, solution_name: "CS Fatoora", device_id: "unit" };
  const branches = [{ id: "branch", status: "active" }];
  const steps = ["business_identity", "compliance_onboarding", "compliance_checks", "production_csid"].map((key) => ({ key, status: "complete" }));
  const setup = { profile, readiness: { status: "ready_for_business_use", steps } };
  assert.equal(phase2OnboardingProgress({ business, profile, branches, setup }).ready, true);
  assert.equal(phase2OnboardingProgress({ business, profile, branches, setup: { ...setup, profile: { ...profile, id: "another-unit" } } }).next.key, "connect");
  assert.equal(phase2OnboardingProgress({ business, profile: { ...profile, environment: "simulation" }, branches, setup }).next.key, "unit");
  assert.equal(phase2OnboardingProgress({ business, profile, branches: [], setup }).ready, false);
});
