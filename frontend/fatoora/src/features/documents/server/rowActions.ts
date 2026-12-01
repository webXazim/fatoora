import type { DocumentReadRow } from "./types";

export function canChangeGeneralDocument(row: Pick<DocumentReadRow, "rawStatus" | "documentMode" | "isLocked">): boolean {
  const mode = row.documentMode?.trim().toLowerCase() ?? "general";
  return !row.isLocked && !mode.includes("phase2") && !mode.includes("zatca") &&
    ["draft", "pending_approval", "approved", "rejected"].includes(row.rawStatus.trim().toLowerCase());
}
