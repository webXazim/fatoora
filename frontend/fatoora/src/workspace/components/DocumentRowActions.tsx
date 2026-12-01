import { Eye, Pencil, Trash2 } from "lucide-react";
import { canChangeGeneralDocument } from "../../features/documents/server/rowActions";
import type { useGeneralDocumentDeletion } from "../../features/documents/server/deletion";
import type { DocumentReadRow } from "../../features/documents/server/types";
import { BuilderFeedback } from "./BuilderShared";
import PrototypeButton from "./PrototypeButton";
import PrototypeConfirmDialog from "./PrototypeConfirmDialog";

export default function DocumentRowActions({ row, onEdit, onView, onDelete, disabled = false }: {
  row: DocumentReadRow;
  onEdit?: (documentId: string, definitionCode: string) => void;
  onView?: (documentId: string) => void;
  onDelete: (row: DocumentReadRow) => void;
  disabled?: boolean;
}) {
  const changeable = canChangeGeneralDocument(row);
  const label = `${row.type} ${row.number}`;
  return <div className="ui-v2-document-row-actions">
    {changeable && onEdit ? <PrototypeButton size="sm" variant="quiet" iconOnly title={`Edit ${label}`} aria-label={`Edit ${label}`} disabled={disabled} onClick={() => onEdit(row.backendId, row.definitionCode)}><Pencil size={16} aria-hidden="true" /></PrototypeButton> : onView ? <PrototypeButton size="sm" variant="quiet" iconOnly title={`View ${label}`} aria-label={`View ${label}`} disabled={disabled} onClick={() => onView(row.backendId)}><Eye size={16} aria-hidden="true" /></PrototypeButton> : null}
    <PrototypeButton size="sm" variant="quiet" iconOnly className="ui-v2-document-row-actions__delete" title={changeable ? `Delete ${label}` : "Finalized documents cannot be deleted"} aria-label={`Delete ${label}`} disabled={disabled || !changeable} onClick={() => onDelete(row)}><Trash2 size={16} aria-hidden="true" /></PrototypeButton>
  </div>;
}

export function DocumentDeleteFeedback({ deletion }: { deletion: ReturnType<typeof useGeneralDocumentDeletion> }) {
  const row = deletion.selected;
  return <>
    <PrototypeConfirmDialog open={Boolean(row)} title="Delete document?"
      description={row ? `Delete ${row.type} ${row.number}? This cannot be undone. Finalized or linked documents cannot be deleted.` : ""}
      confirmLabel={deletion.busy ? "Deleting…" : "Delete document"} cancelLabel="Keep document"
      busy={deletion.busy} onCancel={deletion.cancelDelete} onConfirm={() => { void deletion.confirmDelete(); }} />
    <BuilderFeedback tone={deletion.feedbackTone} onDismiss={deletion.dismissFeedback}>{deletion.feedback}</BuilderFeedback>
  </>;
}
