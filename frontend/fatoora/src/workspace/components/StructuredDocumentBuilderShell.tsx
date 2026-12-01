import { useEffect, useState, type ReactNode } from "react";

import BuilderActions from "./BuilderActions";
import { useDocumentAutosave } from "../../features/documents/server/useDocumentAutosave";
import type { DocumentSaveOptions } from "../../features/documents/server/documentAutosave";
import BuilderHeader from "./BuilderHeader";
import { BuilderFeedback } from "./BuilderShared";
import PrototypeConfirmDialog from "./PrototypeConfirmDialog";

type ActionProps = {
  mode?: "general" | "zatca";
  savedLabel?: string;
  readinessLabel?: string;
  saveLabel?: string;
  previewLabel?: string;
  primaryLabel?: string;
  onSave?: (options?: DocumentSaveOptions) => unknown | Promise<unknown>;
  autosaveEnabled?: boolean;
  autosaveReady?: boolean;
  autosaveScope?: string;
  validationIssues?: readonly string[];
  loading?: boolean;
  onPreview?: () => unknown | Promise<unknown>;
  onPrimary?: () => unknown | Promise<unknown>;
  primaryDisabled?: boolean;
  primaryTitle?: string;
  preferences?: ReactNode;
};

type Props = {
  title: string;
  number: string;
  context: string;
  subtitle?: string;
  status?: string;
  feedback?: string;
  feedbackTone?: "success" | "warning";
  onFeedbackDismiss: () => void;
  onBack: () => void;
  children: ReactNode;
  actions: ActionProps;
  protectUnsavedChanges?: boolean;
};

export default function StructuredDocumentBuilderShell({
  title,
  number,
  context,
  subtitle,
  status = "Editable",
  feedback = "",
  feedbackTone = "success",
  onFeedbackDismiss,
  onBack,
  children,
  actions,
  protectUnsavedChanges = true,
}: Props) {
  const [exporting, setExporting] = useState(false);
  const [validationMessage, setValidationMessage] = useState("");
  const validationIssues = actions.validationIssues ?? [];
  const incomplete = validationIssues.length > 0;
  const autosave = useDocumentAutosave(actions.autosaveScope ?? title, actions.onSave, actions.autosaveEnabled ?? false, (actions.autosaveReady ?? true) && !incomplete && !exporting);
  const dirty = autosave.dirty;
  const [leaveConfirmOpen, setLeaveConfirmOpen] = useState(false);
  function validateAction() {
    if (!incomplete) { setValidationMessage(""); return true; }
    onFeedbackDismiss();
    setValidationMessage(validationIssues.map(issue => `• ${issue}`).join("\n"));
    return false;
  }
  const onSave = () => { if (!exporting && !actions.loading && validateAction()) void autosave.flush(true); };
  const changed = () => { setValidationMessage(""); autosave.changed(); };

  useEffect(() => {
    if (!protectUnsavedChanges || !dirty || typeof window === "undefined") return undefined;
    const preventAccidentalExit = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", preventAccidentalExit);
    return () => window.removeEventListener("beforeunload", preventAccidentalExit);
  }, [dirty, protectUnsavedChanges]);

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const saveWithKeyboard = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "s") return;
      event.preventDefault();
      onSave();
    };
    window.addEventListener("keydown", saveWithKeyboard);
    return () => window.removeEventListener("keydown", saveWithKeyboard);
  }, [onSave]);

  async function handleBack() {
    if (exporting) return;
    if (protectUnsavedChanges && dirty && !await autosave.flush()) {
      setLeaveConfirmOpen(true);
      return;
    }
    onBack();
  }

  function handleSave() { onSave(); }
  async function handleOutput(callback: ActionProps["onPreview"]) {
    if (!callback || exporting || actions.loading) return;
    if (!validateAction()) return;
    setExporting(true);
    // Invoke synchronously: previews reserve their tab while the click still
    // has browser user activation. The draft adapter serializes prior writes.
    try { await callback(); } finally { setExporting(false); }
  }
  const savedLabel = actions.autosaveEnabled
    ? incomplete && dirty && autosave.state !== "saving" ? "Complete required fields to autosave" : autosave.state === "error" ? "Save failed · Retry" : autosave.state === "saving" ? "Saving…" : autosave.state === "pending" ? "Saving soon…" : autosave.state === "saved" ? "All changes saved" : "Autosave on"
    : dirty ? "Pending changes" : actions.savedLabel;

  return (
    <div className="ui-v2-builder-page ui-v2-structured-document-builder" data-dirty={dirty ? "true" : "false"}>
      <BuilderHeader title={title} number={number} context={context} subtitle={subtitle} status={status} onBack={handleBack} compact />
      <BuilderFeedback tone={validationMessage ? "warning" : feedbackTone} title={validationMessage ? "Complete required fields" : undefined} onDismiss={() => { setValidationMessage(""); onFeedbackDismiss(); }}>{validationMessage || feedback}</BuilderFeedback>
      <div className="ui-v2-builder-form" aria-busy={actions.loading || exporting} inert={actions.loading || exporting || undefined}
        onChangeCapture={changed} onInputCapture={changed}
        onClickCapture={(event) => {
          const button = (event.target as HTMLElement).closest("button");
          if (button && !button.disabled && !button.hasAttribute("aria-expanded") && !button.hasAttribute("aria-haspopup") && !button.hasAttribute("data-builder-save-ignore")) changed();
        }}>{children}</div>
      <BuilderActions
        {...actions}
        onSave={handleSave}
        onPreview={() => { void handleOutput(actions.onPreview); }}
        onPrimary={() => { void handleOutput(actions.onPrimary); }}
        previewDisabled={actions.loading || exporting}
        preferencesDisabled={exporting}
        primaryDisabled={actions.primaryDisabled || actions.loading || exporting}
        savedLabel={exporting ? "Preparing document…" : savedLabel}
        saveState={incomplete && dirty && autosave.state !== "saving" ? "paused" : autosave.state === "idle" ? "saved" : autosave.state}
        saveDisabled={actions.loading || exporting || autosave.state === "saving"}
        saveLabel={!incomplete && autosave.state === "error" ? "Retry save" : actions.saveLabel}
        onPreferencesInteraction={changed}
        compact
      />
      <PrototypeConfirmDialog
        open={leaveConfirmOpen}
        title="Leave without saving?"
        description={incomplete ? "The draft is incomplete and your changes have not been saved. Keep editing, or discard the changes and leave the builder." : "The latest changes could not be saved. Keep editing and retry, or discard them and leave the builder."}
        confirmLabel="Discard and leave"
        cancelLabel="Keep editing"
        onCancel={() => setLeaveConfirmOpen(false)}
        onConfirm={() => { setLeaveConfirmOpen(false); onBack(); }}
      />
    </div>
  );
}
