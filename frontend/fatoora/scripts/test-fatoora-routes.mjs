import assert from "node:assert/strict";
import test from "node:test";
import { buildFatooraPath, parseFatooraRoute } from "../src/app/routes.ts";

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
