import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/features/documents/server/documentAutosave.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } });
const { DocumentAutosave } = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`);
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const deferred = () => { let resolve; const promise = new Promise((done) => { resolve = done; }); return { promise, resolve }; };
const validationSource = await readFile(new URL("../src/features/documents/server/invoiceValidation.ts", import.meta.url), "utf8");
const validationModule = ts.transpileModule(validationSource, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { vatInvoiceValidationIssues, documentBuilderErrorMessage } = await import(`data:text/javascript;base64,${Buffer.from(validationModule).toString("base64")}`);
const completeInvoice = () => ({ number: "INV-1", issueDate: "2026-10-16", dueDate: "", currency: "SAR", customer: "customer", customerAvailable: true, sellerAvailable: true,
  items: [{ description: "Service", quantity: 1, unitPrice: 100, discount: 0, vatRate: 15 }], total: 115 });

test("invoice validation identifies each missing field without a generic completeness message", () => {
  const input = { ...completeInvoice(), number: "", issueDate: "", customer: "", items: [{ description: "", quantity: 0, unitPrice: -1, discount: -1, vatRate: 101 }], total: 0 };
  const issues = vatInvoiceValidationIssues(input).join("\n");
  for (const field of ["Invoice number:", "Issue date:", "Customer:", "Item 1 description:", "Item 1 quantity:", "Item 1 rate:", "Item 1 discount:", "Item 1 VAT:", "Invoice total:"]) assert.ok(issues.includes(field), field);
  assert.deepEqual(vatInvoiceValidationIssues(completeInvoice()), []);
});

test("invoice validation checks calendar dates, unavailable parties, discounts and every item", () => {
  const input = completeInvoice();
  input.issueDate = "2026-02-31"; input.dueDate = "2026-02-30";
  input.customerAvailable = false; input.sellerAvailable = false;
  input.items.push({ description: "", quantity: 1, unitPrice: 10, discount: 101, discountType: "%", vatRate: 15 });
  const issues = vatInvoiceValidationIssues(input).join("\n");
  for (const field of ["Issue date:", "Due date:", "Customer:", "Seller:", "Item 2 description:", "Item 2 discount:"]) assert.ok(issues.includes(field), field);
  assert.match(vatInvoiceValidationIssues({ ...completeInvoice(), dueDate: "2026-10-15" }).join("\n"), /on or after/);
});

test("invoice autosave stays quiet while incomplete and resumes only after correction", async () => {
  const input = { ...completeInvoice(), number: "", customer: "" };
  let writes = 0;
  const saver = new DocumentAutosave(() => { writes++; return { id: "draft" }; }, 10);
  const edit = () => { saver.configure(true, vatInvoiceValidationIssues(input).length === 0); saver.changed(); };
  edit(); await delay(25); assert.equal(writes, 0); assert.notEqual(saver.snapshot.state, "error");
  input.number = "INV-1"; edit(); await delay(25); assert.equal(writes, 0);
  input.customer = "customer"; edit(); await delay(25); assert.equal(writes, 1);
  input.items[0].description = ""; edit(); await delay(25); assert.equal(writes, 1); assert.equal(saver.snapshot.dirty, true);
  input.items[0].description = "Revised service"; edit(); await delay(25); assert.equal(writes, 2); assert.equal(saver.snapshot.dirty, false);
  saver.pause();
});

test("server errors retain invoice field and item paths, while transport errors remain accurate", () => {
  const message = documentBuilderErrorMessage({ message: "Some values need attention.", fieldErrors: {
    document_number: ["This invoice number is already in use."], issue_date: ["Enter a valid date."], buyer_party: ["Select an active customer."], "input_payload.items.1.description": ["This field is required."],
  } });
  for (const detail of ["Invoice number: This invoice number is already in use.", "Issue date: Enter a valid date.", "Customer: Select an active customer.", "Item 2 · Description: This field is required."]) assert.ok(message.includes(detail), detail);
  assert.equal(documentBuilderErrorMessage({ message: "The server could not be reached." }), "The server could not be reached.");
});

test("rapid edits debounce into one automatic write", async () => {
  const calls = [];
  const saver = new DocumentAutosave((options) => { calls.push(options); return { id: "draft" }; }, 15);
  saver.configure(true, true);
  saver.changed(); saver.changed(); saver.changed();
  assert.equal(saver.snapshot.state, "pending");
  await delay(40);
  assert.deepEqual(calls, [{ automatic: true }]);
  assert.deepEqual(saver.snapshot, { state: "saved", dirty: false, error: "" });
  saver.pause();
});

test("edits during a slow write remain dirty and save in order", async () => {
  const first = deferred();
  const second = deferred();
  const writes = [];
  let text = "first";
  const saver = new DocumentAutosave(() => { writes.push(text); return writes.length === 1 ? first.promise : second.promise; }, 10);
  saver.configure(true, true);
  saver.changed();
  const flush = saver.flush();
  await delay(0);
  text = "newer text"; saver.changed();
  first.resolve({ id: "draft" });
  await delay(0);
  assert.deepEqual(writes, ["first", "newer text"]);
  assert.equal(saver.snapshot.dirty, true);
  assert.equal(saver.snapshot.state, "saving");
  second.resolve({ id: "draft" });
  assert.equal(await flush, true);
  assert.equal(saver.snapshot.dirty, false);
  saver.pause();
});

test("concurrent flushes serialize without duplicate writes", async () => {
  const pending = deferred(); let writes = 0;
  const saver = new DocumentAutosave(() => { writes++; return pending.promise; });
  saver.changed();
  const a = saver.flush(); const b = saver.flush(true);
  await delay(0); assert.equal(writes, 1);
  pending.resolve({ id: "draft" });
  assert.deepEqual(await Promise.all([a, b]), [true, true]);
  assert.equal(writes, 1);
});

test("failed writes keep edits and allow an explicit retry", async () => {
  let fail = true; let writes = 0;
  const saver = new DocumentAutosave(() => { writes++; if (fail) throw new Error("Offline"); return { id: "draft" }; }, 10);
  saver.configure(true, true); saver.changed();
  assert.equal(await saver.flush(), false);
  assert.deepEqual(saver.snapshot, { state: "error", dirty: true, error: "Offline" });
  await delay(25); assert.equal(writes, 1, "errors must not cause an endless request loop");
  fail = false;
  assert.equal(await saver.flush(true), true);
  assert.equal(saver.snapshot.dirty, false);
  saver.pause();
});

test("a builder returning null must not report a successful save", async () => {
  const saver = new DocumentAutosave(() => null);
  saver.changed(); assert.equal(await saver.flush(), false);
  assert.equal(saver.snapshot.state, "error"); assert.equal(saver.snapshot.dirty, true);
});

test("loading or invalid output prevents writes until ready", async () => {
  let writes = 0;
  const saver = new DocumentAutosave(() => { writes++; return { id: "draft" }; }, 10);
  saver.configure(true, false); saver.changed();
  assert.equal(await saver.flush(), false);
  await delay(25); assert.equal(writes, 0);
  saver.configure(true, true);
  await delay(25); assert.equal(writes, 1); assert.equal(saver.snapshot.dirty, false);
  saver.pause();
});

test("pausing cancels a scheduled save, resume persists pending edits", async () => {
  let writes = 0;
  const saver = new DocumentAutosave(() => { writes++; return { id: "draft" }; }, 10);
  saver.configure(true, true); saver.changed(); saver.pause();
  await delay(25); assert.equal(writes, 0); assert.equal(saver.snapshot.dirty, true);
  saver.resume(); await delay(25); assert.equal(writes, 1);
  saver.pause();
});
