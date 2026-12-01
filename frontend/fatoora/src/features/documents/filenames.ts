import type { Document, DocumentArtifact, PreviewDocumentFormat } from "./types";

function safeComponent(value: string, fallback: string): string {
  return value.trim().replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^[_-]+|[_-]+$/g, "").slice(0, 80) || fallback;
}

/** User-facing names are independent of historical storage keys. */
export function documentDownloadFilename(
  document: Document,
  format: PreviewDocumentFormat,
  artifact?: DocumentArtifact,
): string {
  const label = document.definition_code?.trim()
    ? document.definition_code.trim().split("_").map((word) => word.toLowerCase() === "vat" ? "VAT" : word.charAt(0).toUpperCase() + word.slice(1).toLowerCase()).join(" ")
    : document.definition_name || "Document";
  // Prefer frozen artifact settings when downloading an earlier output.
  const storedOutput = artifact?.metadata?.output_snapshot ?? artifact?.metadata?.output;
  const output = storedOutput && typeof storedOutput === "object" && !Array.isArray(storedOutput)
    ? storedOutput as Record<string, unknown>
    : artifact ? undefined : document.output_preference;
  const suffix = format === "pdf" && output?.paper_layout === "letterhead"
    ? output.letterhead_selection === "blank" ? "-blank-letterhead" : "-letterhead"
    : "";
  return `${safeComponent(label, "Document")}_${safeComponent(document.document_number || "", document.id)}${suffix}.${format}`;
}
