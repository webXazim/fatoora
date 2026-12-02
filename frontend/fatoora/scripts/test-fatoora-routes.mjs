import assert from "node:assert/strict";
import test from "node:test";
import { buildFatooraPath, parseFatooraRoute } from "../src/app/routes.ts";
import { phase2OnboardingProgress } from "../src/features/zatca/onboardingProgress.ts";

test("retained Phase 1 links resolve to the invoice workspace", () => {
  const route = parseFatooraRoute("/documents/register/invoice-123");
  assert.equal(route.activeNav, "document-detail");
  assert.equal(route.selectedGeneralDocumentId, "invoice-123");
  assert.equal(buildFatooraPath(route), "/phase-1/register/invoice-123");
});

test("Phase 2 simulation stays isolated when opening a draft or a submission attempt", () => {
  for (const href of [
    "/zatca/simulation/builder/zatca-b2c/unit/egs-1",
    "/zatca/simulation/e-invoicing/invoice-123",
    "/zatca/simulation/submissions/invoice-123/attempts/attempt-1",
  ]) {
    const route = parseFatooraRoute(href);
    assert.equal(route.phase2DraftEnvironment, "simulation");
    assert.equal(buildFatooraPath(route), href);
  }
});

test("retired product URLs resolve to Phase 1", () => {
  for (const href of ["/accounting", "/payroll/internal", "/inventory/items", "/ui-prototype"]) {
    assert.equal(buildFatooraPath(parseFatooraRoute(href)), "/phase-1");
  }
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
