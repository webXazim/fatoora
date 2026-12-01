import type { ReactNode } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  CloudOff,
  Clock3,
  LoaderCircle,
  LockKeyhole,
  RefreshCw,
  RotateCcw,
  SearchX,
  ShieldAlert,
} from "lucide-react";

import { presentBackendError } from "../../app/backend/serverState";
import { normalizeBackendError, type BackendRequestError } from "../../app/backend/errors";
import PrototypeButton from "./PrototypeButton";

export type PrototypeStateTone = "neutral" | "info" | "warning" | "danger" | "success";

export function PrototypeStateBanner({
  tone = "neutral",
  icon,
  title,
  description,
  children,
  action,
  meta,
  busy = false,
}: {
  tone?: PrototypeStateTone;
  icon?: ReactNode;
  title: string;
  description?: string;
  children?: ReactNode;
  action?: ReactNode;
  meta?: ReactNode;
  busy?: boolean;
}) {
  return (
    <div
      className={`ui-v2-state-banner ui-v2-state-banner--${tone}${busy ? " is-busy" : ""}`}
      role={tone === "danger" ? "alert" : "status"}
      aria-live={tone === "danger" ? "assertive" : "polite"}
      aria-busy={busy || undefined}
    >
      <span>{icon ?? (busy ? <LoaderCircle size={17} className="is-spinning" /> : null)}</span>
      <div>
        <strong>{title}</strong>
        <p>{description ?? children}</p>
        {meta ? <small className="ui-v2-state-banner__meta">{meta}</small> : null}
      </div>
      {action}
    </div>
  );
}

function errorIcon(kind: BackendRequestError["kind"]): ReactNode {
  if (kind === "authentication" || kind === "permission") return <LockKeyhole size={17} />;
  if (kind === "not-found") return <SearchX size={17} />;
  if (kind === "conflict") return <RotateCcw size={17} />;
  if (kind === "validation") return <ShieldAlert size={17} />;
  if (kind === "network") return <CloudOff size={17} />;
  return <AlertTriangle size={17} />;
}

export function PrototypeBackendErrorBanner({
  error,
  onRetry,
  onReviewLatest,
  onBack,
}: {
  error: unknown;
  onRetry?: () => void;
  onReviewLatest?: () => void;
  onBack?: () => void;
}) {
  const normalizedError = normalizeBackendError(error);
  const presentation = presentBackendError(normalizedError);
  const diagnosticMeta = [
    normalizedError.status ? `HTTP ${normalizedError.status}` : "",
    normalizedError.code && normalizedError.code !== normalizedError.kind ? normalizedError.code : "",
    normalizedError.requestId ? `Request ${normalizedError.requestId}` : "",
    normalizedError.currentRevision ? `Latest revision ${normalizedError.currentRevision}` : "",
  ].filter(Boolean).join(" · ");
  const action = presentation.shouldReviewLatest && onReviewLatest
    ? <PrototypeButton size="sm" onClick={onReviewLatest}><RotateCcw size={13} />{presentation.actionLabel}</PrototypeButton>
    : presentation.canRetry && onRetry
      ? <PrototypeButton size="sm" onClick={onRetry}><RefreshCw size={13} />{presentation.actionLabel}</PrototypeButton>
      : onBack && presentation.actionLabel
        ? <PrototypeButton size="sm" variant="secondary" onClick={onBack}>{presentation.actionLabel}</PrototypeButton>
        : undefined;

  return (
    <PrototypeStateBanner
      tone={presentation.tone}
      icon={errorIcon(normalizedError.kind)}
      title={presentation.title}
      description={presentation.description}
      meta={diagnosticMeta || undefined}
      action={action}
    />
  );
}

export function PrototypeOperationState({
  state,
  submittingLabel = "Saving changes…",
  waitingLabel = "Waiting for a connection",
  successLabel = "Changes saved",
  successDescription = "The server confirmed this operation.",
}: {
  state: "submitting" | "waiting-for-connection" | "success";
  submittingLabel?: string;
  waitingLabel?: string;
  successLabel?: string;
  successDescription?: string;
}) {
  if (state === "submitting") {
    return <PrototypeStateBanner tone="neutral" busy icon={<LoaderCircle size={17} className="is-spinning" />} title={submittingLabel} description="Keep this page open until the server confirms the result." />;
  }
  if (state === "waiting-for-connection") {
    return <PrototypeStateBanner tone="neutral" icon={<Clock3 size={17} />} title={waitingLabel} description="The same request will continue when connectivity returns. Do not submit it again." />;
  }
  return <PrototypeStateBanner tone="success" icon={<CheckCircle2 size={17} />} title={successLabel} description={successDescription} />;
}

export function PrototypeProgressState({
  title,
  description,
  value,
  status = "running",
  action,
}: {
  title: string;
  description: string;
  value: number;
  status?: "running" | "success" | "error";
  action?: ReactNode;
}) {
  const progress = Math.max(0, Math.min(100, Math.round(value)));
  const tone: PrototypeStateTone = status === "error" ? "danger" : status === "success" ? "success" : "neutral";
  const icon = status === "success"
    ? <CheckCircle2 size={17} />
    : status === "error"
      ? <AlertTriangle size={17} />
      : <LoaderCircle size={17} className="is-spinning" />;

  return (
    <div className={`ui-v2-state-progress ui-v2-state-progress--${tone}`} role={status === "error" ? "alert" : "status"} aria-live="polite">
      <span className="ui-v2-state-progress__icon">{icon}</span>
      <div className="ui-v2-state-progress__copy">
        <div className="ui-v2-state-progress__heading"><strong>{title}</strong><span>{progress}%</span></div>
        <p>{description}</p>
        <div className="ui-v2-state-progress__track" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress} aria-label={title}>
          <span style={{ width: `${progress}%` }} />
        </div>
      </div>
      {action}
    </div>
  );
}
