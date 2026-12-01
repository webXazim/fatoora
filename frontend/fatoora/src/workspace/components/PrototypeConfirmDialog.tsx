import { AlertTriangle } from "lucide-react";
import { useEffect, useId, useRef } from "react";

import PrototypeButton from "./PrototypeButton";

type Props = {
  open: boolean;
  title: string;
  description: string;
  confirmLabel: string;
  cancelLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
  tone?: "danger" | "primary";
  busy?: boolean;
};

export default function PrototypeConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  cancelLabel = "Cancel",
  onConfirm,
  onCancel,
  tone = "danger",
  busy = false,
}: Props) {
  const id = useId().replace(/:/g, "");
  const dialogRef = useRef<HTMLElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return undefined;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const timer = window.setTimeout(() => confirmRef.current?.focus({ preventScroll: true }), 0);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) {
        event.preventDefault();
        onCancel();
        return;
      }
      if (event.key !== "Tab") return;
      const items = Array.from(dialogRef.current?.querySelectorAll<HTMLElement>("button:not([disabled])") ?? []);
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown);
      previous?.focus?.({ preventScroll: true });
    };
  }, [busy, onCancel, open]);

  if (!open) return null;

  return (
    <div className="ui-v2-form-discard-layer" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onCancel(); }}>
      <section
        ref={dialogRef}
        className="ui-v2-form-discard-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        aria-describedby={`${id}-description`}
        aria-busy={busy || undefined}
      >
        <span className="ui-v2-form-discard-dialog__icon"><AlertTriangle size={18} /></span>
        <div className="ui-v2-form-discard-dialog__copy">
          <h3 id={`${id}-title`}>{title}</h3>
          <p id={`${id}-description`}>{description}</p>
        </div>
        <div className="ui-v2-form-discard-dialog__actions">
          <PrototypeButton type="button" onClick={onCancel} disabled={busy}>{cancelLabel}</PrototypeButton>
          <PrototypeButton ref={confirmRef} type="button" variant={tone === "danger" ? "danger" : "primary"} onClick={onConfirm} disabled={busy}>{confirmLabel}</PrototypeButton>
        </div>
      </section>
    </div>
  );
}
