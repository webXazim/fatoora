import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

function load(source, imports = {}) {
  const module = { exports: {} };
  const output = ts.transpileModule(readFileSync(source, "utf8"), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText;
  new Function("require", "module", "exports", output)((name) => {
    assert.ok(name in imports, `Unexpected runtime import: ${name}`);
    return imports[name];
  }, module, module.exports);
  return module.exports;
}
const { resolveFatooraAccess } = load("src/app/workspaceScope.ts");
const phases = ["documents", "zatca"];
const state = (product, overrides = {}) => ({
  product, commercialAccess: "inactive", businessAssignment: "active",
  userAuthorized: true, effectiveAccess: "read_only", ...overrides,
});

test("expired plans retain Phase 1 and Phase 2 invoice access in read-only mode", () => {
  const states = phases.map((product) => state(product));
  for (const phase of phases) assert.equal(resolveFatooraAccess(phase, states), "read_only");
});

for (const [field, value] of Object.entries({ userAuthorized: false, businessAssignment: "inactive", effectiveAccess: "none" })) {
  test("retained invoice access requires " + field, () => {
    for (const phase of phases) assert.equal(resolveFatooraAccess(phase, [state(phase, { [field]: value })]), "none");
  });
}

test("unsettled billing and retired product states leave the workspace closed", () => {
  assert.equal(resolveFatooraAccess("documents"), "none");
  assert.equal(resolveFatooraAccess("zatca", [state("inventory")]), "none");
});

test("Phase 2 can open onboarding with an active plan", () => {
  const states = [state("zatca", { commercialAccess: "active", effectiveAccess: "setup_only" })];
  assert.equal(resolveFatooraAccess("zatca", states), "active");
});

test("an expired generation request falls back to stored bytes after the server denies paid work", async () => {
  const calls = [];
  const blob = new Blob(["%PDF issued"]);
  const apiClient = {
    post: async (url) => { calls.push(["POST", url]); throw { response: { status: 402 } }; },
    get: async (url) => { calls.push(["GET", url]); return { data: blob }; },
  };
  const { previewDocumentBlobApi } = load("src/features/documents/api.ts", { "../../api/client": { apiClient } });
  assert.equal(await previewDocumentBlobApi("old-record"), blob);
  assert.deepEqual(calls, [["POST", "generation/jobs/"], ["GET", "documents/old-record/preview/?format=pdf"]]);
});
test("security denial cannot become a stored-file fallback", async () => {
  const apiClient = {
    post: async () => { throw { response: { status: 403, data: { detail: "Access revoked" } } }; },
    get: () => { throw new Error("Must not fall back after security denial"); },
  };
  const { previewDocumentBlobApi } = load("src/features/documents/api.ts", { "../../api/client": { apiClient } });
  await assert.rejects(previewDocumentBlobApi("revoked"), /Access revoked/);
});
test("active draft previews render the latest revision rather than reading an old artifact", async () => {
  const calls = [];
  const blob = new Blob(["%PDF latest draft"]);
  const apiClient = {
    post: async (url, body) => { calls.push(["POST", url]); assert.equal(body.preview_only, true); return { data: { job_id: "fresh-job" } }; },
    get: async (url) => {
      calls.push(["GET", url]);
      return url.startsWith("generation/jobs/") ? { data: { job_state: "succeeded", artifact_id: "new-artifact" } } : { data: blob };
    },
  };
  const { previewDocumentBlobApi } = load("src/features/documents/api.ts", { "../../api/client": { apiClient } });
  assert.equal(await previewDocumentBlobApi("live-draft"), blob);
  assert.deepEqual(calls, [["POST", "generation/jobs/"], ["GET", "generation/jobs/fresh-job/?wait_ms=5000"], ["GET", "documents/live-draft/preview/?format=pdf&artifact_id=new-artifact"]]);
});
