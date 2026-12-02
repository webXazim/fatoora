import {
  downloadDocumentArtifactBlobApi,
  generateDocumentOutputApi,
  previewDocumentBlobApi,
} from "../api";
import type { Document, PreviewDocumentFormat } from "../types";
import { assertGeneralDocumentOutputReady } from "./outputValidation";
import { documentDownloadFilename } from "../filenames";

export type GeneralBuilderFieldSnapshot = Record<string, string>;

const GLOBAL_FIELD_ATTR = "data-builder-global-key";
const FIELD_ATTR = "data-builder-field-key";
const UNCONTROLLED_ATTR = "data-builder-uncontrolled";

function normalizeKeyPart(value: string) {
  return value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "field";
}

function sectionKey(element: Element): string {
  const section = element.closest(".ui-v2-structured-builder-section");
  const heading = section?.querySelector(".ui-v2-structured-builder-section__heading h2")?.textContent || "document";
  return normalizeKeyPart(heading);
}

function elementKey(element: HTMLElement): string {
  const globalKey = element.getAttribute(GLOBAL_FIELD_ATTR);
  if (globalKey) return globalKey;
  const raw = element.getAttribute(FIELD_ATTR) || element.getAttribute("name") || element.getAttribute("aria-label") || "field";
  return `${sectionKey(element)}::${normalizeKeyPart(raw)}`;
}

function builderRoot(): HTMLElement | null {
  if (typeof document === "undefined") return null;
  return document.querySelector<HTMLElement>(".ui-v2-builder-form");
}

function controlValue(element: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement): string | null {
  if (element instanceof HTMLInputElement && ["checkbox", "radio"].includes(element.type)) {
    return element.checked ? element.value || "true" : null;
  }
  return element.value ?? "";
}

export function captureGeneralBuilderFields(root: HTMLElement | null = builderRoot()): GeneralBuilderFieldSnapshot {
  if (!root) return {};
  const fields: GeneralBuilderFieldSnapshot = {};
  const controls = root.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(
    `[${GLOBAL_FIELD_ATTR}], [${FIELD_ATTR}][${UNCONTROLLED_ATTR}="true"]`,
  );
  controls.forEach((control) => {
    const value = controlValue(control);
    if (value !== null) fields[elementKey(control)] = value;
  });
  return fields;
}

/** Persist display text separately so select values still rehydrate correctly. */
export function captureGeneralBuilderLabels(root: HTMLElement | null = builderRoot()): GeneralBuilderFieldSnapshot {
  const labels: GeneralBuilderFieldSnapshot = {};
  root?.querySelectorAll<HTMLSelectElement>(`select[${FIELD_ATTR}][${UNCONTROLLED_ATTR}="true"]`).forEach((control) => {
    if (control.value) labels[elementKey(control)] = control.selectedOptions[0]?.textContent?.trim() || control.value;
  });
  return labels;
}

export function openGeneralDocumentPreviewWindow(): Window {
  const preview = window.open("about:blank", "_blank");
  if (!preview) throw new Error("The browser blocked the PDF preview window. Allow pop-ups for this site and try again.");
  preview.opener = null;
  return preview;
}

export function builderFieldsFromDocument(documentRecord?: Document | null): GeneralBuilderFieldSnapshot {
  const raw = documentRecord?.ui_state?.builder_fields;
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const result: GeneralBuilderFieldSnapshot = {};
  Object.entries(raw as Record<string, unknown>).forEach(([key, value]) => {
    if (typeof value === "string") result[key] = value;
    else if (value !== undefined && value !== null) result[key] = JSON.stringify(value);
  });
  return result;
}

export function buildGeneralBuilderUiState(
  base: Record<string, unknown> = {},
  documentRecord?: Document | null,
): Record<string, unknown> {
  const fields = captureGeneralBuilderFields();
  return {
    ...(documentRecord?.ui_state ?? {}),
    ...base,
    builder_fields: {
      ...builderFieldsFromDocument(documentRecord),
      ...fields,
    },
    builder_output_fields: Object.keys(fields),
    builder_output_labels: captureGeneralBuilderLabels(),
    builder_authority: "general-documents-builder-upgrade101",
  };
}

export function hydrateGeneralBuilderFields(documentRecord?: Document | null, root: HTMLElement | null = builderRoot()) {
  if (!root || !documentRecord) return;
  const fields = builderFieldsFromDocument(documentRecord);
  const controls = root.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(
    `[${FIELD_ATTR}][${UNCONTROLLED_ATTR}="true"]`,
  );
  controls.forEach((control) => {
    const key = elementKey(control);
    if (!(key in fields)) return;
    control.value = fields[key] ?? "";
  });
  root.dispatchEvent(new CustomEvent("cs-docs:builder-hydrated", { bubbles: true }));
}

export function scheduleGeneralBuilderHydration(documentRecord?: Document | null) {
  if (typeof window === "undefined" || !documentRecord) return;
  window.requestAnimationFrame(() => hydrateGeneralBuilderFields(documentRecord));
}

export function downloadGeneralBuilderBlob(blob: Blob, filename: string) {
  if (typeof window === "undefined") return;
  const url = URL.createObjectURL(blob);
  const anchor = window.document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  window.document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function generateAndPreviewGeneralDocument(
  documentRecord: Document,
  format: PreviewDocumentFormat = "pdf",
  preparedWindow?: Window | null,
): Promise<Document> {
  // Preview is intentionally non-promoting so it cannot replace the durable
  // customer-facing artifact. Artifact promotion is output metadata only and
  // does not advance the source-document revision.
  assertGeneralDocumentOutputReady(documentRecord);
  const blob = await previewDocumentBlobApi(documentRecord.id, format);
  if (typeof window !== "undefined") {
    const url = URL.createObjectURL(blob);
    const preview = preparedWindow ?? window.open("about:blank", "_blank");
    if (!preview) {
      URL.revokeObjectURL(url);
      throw new Error("The browser blocked the PDF preview window. Allow pop-ups for this site and try again.");
    }
    preview.opener = null;
    preview.location.replace(url);
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }
  return documentRecord;
}

export async function generateAndDownloadGeneralDocument(
  documentRecord: Document,
  format: PreviewDocumentFormat = "pdf",
): Promise<Document> {
  assertGeneralDocumentOutputReady(documentRecord);
  const generated = await generateDocumentOutputApi(documentRecord.id, format, documentRecord.updated_at);
  const blob = await downloadDocumentArtifactBlobApi(documentRecord.id, generated.artifact_id);
  downloadGeneralBuilderBlob(blob, documentDownloadFilename(generated.document, format));
  return generated.document;
}
