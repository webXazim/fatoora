import { AlertCircle, Check, Download, Eye, LoaderCircle, Save, Send } from "lucide-react";
import type { ReactNode } from "react";

import PrototypeButton from "./PrototypeButton";

type Props = {
  mode?: "general" | "zatca";
  savedLabel?: string;
  readinessLabel?: string;
  saveLabel?: string;
  previewLabel?: string;
  primaryLabel?: string;
  saveState?: "saved" | "dirty" | "pending" | "saving" | "error" | "paused";
  saveDisabled?: boolean;
  onSave?: () => void;
  onPreview?: () => void;
  previewDisabled?: boolean;
  onPrimary?: () => void;
  primaryDisabled?: boolean;
  primaryTitle?: string;
  compact?: boolean;
  preferences?: ReactNode;
  preferencesDisabled?: boolean;
  onPreferencesInteraction?: () => void;
};

export default function BuilderActions({
  mode = "general",
  savedLabel = "Saved just now",
  readinessLabel,
  saveLabel = "Save",
  previewLabel = "Preview PDF",
  primaryLabel,
  saveState = "saved",
  saveDisabled = false,
  onSave,
  onPreview,
  previewDisabled = false,
  onPrimary,
  primaryDisabled = false,
  primaryTitle,
  compact = false,
  preferences,
  preferencesDisabled = false,
  onPreferencesInteraction,
}: Props) {
  const resolvedPrimaryLabel = primaryLabel || (mode === "zatca" ? "Submit to ZATCA" : "Download PDF");
  const PrimaryIcon = mode === "zatca" ? Send : Download;
  const SaveStateIcon = saveState === "paused" ? Save : saveState === "error" || saveState === "dirty" ? AlertCircle : saveState === "saving" || saveState === "pending" ? LoaderCircle : Check;

  return (
    <div className="ui-v2-builder-command-wrap" data-compact={compact ? "true" : "false"}>
      <div className="ui-v2-builder-command-bar" aria-label="Document actions">
        <div className="ui-v2-builder-command-bar__state" aria-live="polite">
          <span className="ui-v2-builder-save-state" data-state={saveState}><SaveStateIcon size={13} /> {savedLabel}</span>
          {readinessLabel ? <span className="ui-v2-builder-readiness"><span /> {readinessLabel}</span> : null}
        </div>
        {preferences ? <div className="ui-v2-builder-command-bar__preferences" inert={preferencesDisabled || undefined} onClickCapture={(event) => { if ((event.target as HTMLElement).closest("[data-builder-value-change]")) onPreferencesInteraction?.(); }} onChangeCapture={onPreferencesInteraction}>{preferences}</div> : null}
        <div className="ui-v2-builder-command-bar__actions">
          <PrototypeButton variant="secondary" onClick={onSave} disabled={saveDisabled} title="Save document · Ctrl/Cmd+S"><Save size={14} /> {saveLabel}</PrototypeButton>
          <PrototypeButton variant="secondary" onClick={onPreview} disabled={previewDisabled}><Eye size={14} /> {compact ? "Preview" : previewLabel}</PrototypeButton>
          <PrototypeButton variant="primary" onClick={onPrimary} disabled={primaryDisabled} title={primaryTitle}><PrimaryIcon size={14} /> {resolvedPrimaryLabel}</PrototypeButton>
        </div>
      </div>
    </div>
  );
}
