import "./PrototypeFormDrawer.helpers";
import { AlertTriangle, LoaderCircle, X } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
  type FormEventHandler,
  type ReactNode,
} from "react";

import PrototypeButton from "./PrototypeButton";

type DrawerSize = "compact" | "standard" | "wide";
type CloseReason = "close" | "cancel" | "backdrop" | "escape";

type PrototypeFormDrawerProps = {
  eyebrow?: string;
  title: string;
  description?: string;
  onClose: () => void;
  onSubmit?: FormEventHandler<HTMLFormElement>;
  children: ReactNode;
  footer: ReactNode;
  context?: ReactNode;
  size?: DrawerSize;
  ariaLabel?: string;
  dirty?: boolean;
  submitting?: boolean;
  validationErrors?: string[];
  initialFocusSelector?: string;
};

type DrawerBehaviorContextValue = {
  requestClose: (reason?: CloseReason) => void;
  submitting: boolean;
};

const DrawerBehaviorContext = createContext<DrawerBehaviorContextValue | null>(null);

function focusableElements(root: HTMLElement | null) {
  if (!root) return [] as HTMLElement[];
  return Array.from(root.querySelectorAll<HTMLElement>(
    'button:not([disabled]), [href], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
  )).filter((element) => !element.hasAttribute("hidden") && element.getAttribute("aria-hidden") !== "true");
}

function focusFirstProblem(form: HTMLFormElement | null) {
  if (!form) return;
  const target = form.querySelector<HTMLElement>('[aria-invalid="true"], :invalid');
  if (!target) return;
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "center", behavior: "smooth" });
}

export default function PrototypeFormDrawer({
  eyebrow,
  title,
  description,
  onClose,
  onSubmit,
  children,
  footer,
  context,
  size = "standard",
  ariaLabel,
  dirty = false,
  submitting = false,
  validationErrors = [],
  initialFocusSelector,
}: PrototypeFormDrawerProps) {
  const drawerRef = useRef<HTMLElement>(null);
  const discardId = useId().replace(/:/g, "");
  const formRef = useRef<HTMLFormElement>(null);
  const discardRef = useRef<HTMLElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const [confirmDiscard, setConfirmDiscard] = useState(false);

  const requestClose: (reason?: CloseReason) => void = useCallback(() => {
    if (submitting) return;
    if (dirty) {
      setConfirmDiscard(true);
      return;
    }
    onClose();
  }, [dirty, onClose, submitting]);

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previousOverflow; };
  }, []);

  useEffect(() => {
    previousFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const timer = window.setTimeout(() => {
      const explicit = initialFocusSelector ? drawerRef.current?.querySelector<HTMLElement>(initialFocusSelector) : null;
      const firstInvalid = formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
      const first = explicit ?? firstInvalid ?? focusableElements(drawerRef.current)[0];
      first?.focus({ preventScroll: true });
    }, 0);
    return () => {
      window.clearTimeout(timer);
      previousFocusRef.current?.focus?.({ preventScroll: true });
    };
  }, [initialFocusSelector]);

  useEffect(() => {
    if (!validationErrors.length) return;
    const timer = window.setTimeout(() => focusFirstProblem(formRef.current), 0);
    return () => window.clearTimeout(timer);
  }, [validationErrors]);

  useEffect(() => {
    if (!dirty || submitting) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty, submitting]);

  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      const activeRoot = confirmDiscard ? discardRef.current : drawerRef.current;
      if (event.key === "Escape") {
        event.preventDefault();
        if (confirmDiscard) setConfirmDiscard(false);
        else requestClose("escape");
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusableElements(activeRoot);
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
    }
    document.addEventListener("keydown", keydown);
    return () => document.removeEventListener("keydown", keydown);
  }, [confirmDiscard, requestClose]);

  useEffect(() => {
    if (!confirmDiscard) return;
    const timer = window.setTimeout(() => focusableElements(discardRef.current)[0]?.focus(), 0);
    return () => window.clearTimeout(timer);
  }, [confirmDiscard]);

  const behavior = useMemo(() => ({ requestClose, submitting }), [requestClose, submitting]);

  return (
    <DrawerBehaviorContext.Provider value={behavior}>
      <div
        className="ui-v2-form-drawer-layer"
        role="presentation"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) requestClose("backdrop");
        }}
      >
        <aside
          ref={drawerRef}
          className={`ui-v2-form-drawer ui-v2-form-drawer--${size}`}
          role="dialog"
          aria-modal="true"
          aria-label={ariaLabel ?? title}
          aria-busy={submitting || undefined}
        >
          <header className="ui-v2-form-drawer__header">
            <div className="ui-v2-form-drawer__heading">
              {eyebrow ? <span>{eyebrow}</span> : null}
              <h2>{title}</h2>
              {description ? <p>{description}</p> : null}
            </div>
            <PrototypeButton iconOnly size="sm" variant="quiet" onClick={() => requestClose("close")} aria-label="Close" disabled={submitting}>
              <X size={16} />
            </PrototypeButton>
          </header>

          <form ref={formRef} className="ui-v2-form-drawer__form" onSubmit={onSubmit} noValidate>
            <div className="ui-v2-form-drawer__body">
              {validationErrors.length ? <PrototypeFormErrorSummary errors={validationErrors} /> : null}
              {context ? <div className="ui-v2-form-drawer__context">{context}</div> : null}
              {children}
            </div>
            <footer className="ui-v2-form-drawer__footer">{footer}</footer>
          </form>
        </aside>

        {confirmDiscard ? (
          <div className="ui-v2-form-discard-layer" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setConfirmDiscard(false); }}>
            <section ref={discardRef} className="ui-v2-form-discard-dialog" role="alertdialog" aria-modal="true" aria-labelledby={`${discardId}-title`} aria-describedby={`${discardId}-copy`}>
              <span className="ui-v2-form-discard-dialog__icon"><AlertTriangle size={18} /></span>
              <div className="ui-v2-form-discard-dialog__copy">
                <h3 id={`${discardId}-title`}>Discard unsaved changes?</h3>
                <p id={`${discardId}-copy`}>Changes in this form have not been saved. Keep editing or discard them and close the form.</p>
              </div>
              <div className="ui-v2-form-discard-dialog__actions">
                <PrototypeButton onClick={() => setConfirmDiscard(false)}>Keep editing</PrototypeButton>
                <PrototypeButton variant="danger" onClick={onClose}>Discard changes</PrototypeButton>
              </div>
            </section>
          </div>
        ) : null}
      </div>
    </DrawerBehaviorContext.Provider>
  );
}

export function PrototypeFormSection({
  title,
  description,
  children,
  className = "",
}: {
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`ui-v2-form-section ${className}`.trim()}>
      <header className="ui-v2-form-section__header">
        <h3>{title}</h3>
        {description ? <p>{description}</p> : null}
      </header>
      <div className="ui-v2-form-section__content">{children}</div>
    </section>
  );
}

export function PrototypeFormSectionNav({ ariaLabel, children }: { ariaLabel: string; children: ReactNode }) {
  return <nav className="ui-v2-form-section-nav" aria-label={ariaLabel}>{children}</nav>;
}

export function PrototypeFormFooter({ note, children }: { note?: ReactNode; children: ReactNode }) {
  return (
    <div className={`ui-v2-form-footer${note ? " has-note" : ""}`}>
      {note ? <div className="ui-v2-form-footer__note">{note}</div> : null}
      <div className="ui-v2-form-footer__actions">{children}</div>
    </div>
  );
}

export function PrototypeFormCancelButton({ children = "Cancel", onClick, ...props }: Omit<ComponentProps<typeof PrototypeButton>, "children"> & { children?: ReactNode }) {
  const behavior = useContext(DrawerBehaviorContext);
  return <PrototypeButton {...props} type="button" disabled={behavior?.submitting || props.disabled} onClick={(event) => { onClick?.(event); if (!event.defaultPrevented) behavior?.requestClose("cancel"); }}>{children}</PrototypeButton>;
}

export function PrototypeFormSubmitButton({ children, submittingLabel = "Saving…", submitting: explicitSubmitting, variant = "primary", ...props }: ComponentProps<typeof PrototypeButton> & { submittingLabel?: ReactNode; submitting?: boolean }) {
  const behavior = useContext(DrawerBehaviorContext);
  const submitting = explicitSubmitting ?? Boolean(behavior?.submitting);
  return (
    <PrototypeButton {...props} type="submit" variant={variant} disabled={submitting || props.disabled}>
      {submitting ? <><LoaderCircle className="ui-v2-form-submit-spinner" size={14} />{submittingLabel}</> : children}
    </PrototypeButton>
  );
}

export function PrototypeFormErrorSummary({ errors }: { errors: string[] }) {
  if (!errors.length) return null;
  return (
    <div className="ui-v2-form-error-summary" role="alert" aria-live="assertive">
      <AlertTriangle size={16} />
      <div>
        <strong>{errors.length === 1 ? "1 item needs attention" : `${errors.length} items need attention`}</strong>
        <ul>{errors.slice(0, 4).map((error) => <li key={error}>{error}</li>)}</ul>
      </div>
    </div>
  );
}

export function PrototypeFormContext({ icon, title, meta, trailing }: { icon?: ReactNode; title: ReactNode; meta?: ReactNode; trailing?: ReactNode }) {
  return (
    <div className="ui-v2-form-context">
      {icon ? <span className="ui-v2-form-context__icon">{icon}</span> : null}
      <div className="ui-v2-form-context__copy"><strong>{title}</strong>{meta ? <small>{meta}</small> : null}</div>
      {trailing ? <div className="ui-v2-form-context__trailing">{trailing}</div> : null}
    </div>
  );
}

export function PrototypeFormNotice({ icon, title, children, tone = "neutral" }: { icon?: ReactNode; title?: ReactNode; children?: ReactNode; tone?: "neutral" | "info" | "warning" | "danger" | "success" }) {
  return (
    <div className={`ui-v2-form-notice is-${tone}${icon ? " has-icon" : ""}`}>
      {icon ? <span className="ui-v2-form-notice__icon">{icon}</span> : null}
      <div><strong>{title}</strong>{children ? <span>{children}</span> : null}</div>
    </div>
  );
}

export type PrototypeFormSubmissionIssue = {
  kind: "validation" | "conflict" | "server";
  title: string;
  message: string;
};
