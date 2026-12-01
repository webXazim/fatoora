import { AlertTriangle, RefreshCw, ShieldCheck } from "lucide-react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";

export function Phase2ProductionLoading() {
  return (
    <div className="ui-v2-page-stack">
      <section className="ui-v2-section">
        <div className="ui-v2-section__header">
          <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Loading ZATCA Phase 2</h2><p className="ui-v2-body">Loading your business and e-invoicing setup…</p></div>
          <PrototypeStatus tone="neutral">Loading</PrototypeStatus>
        </div>
      </section>
    </div>
  );
}

export function Phase2ProductionError({ message, onRetry, retryLabel = "Retry" }: { message?: string; onRetry?: () => void; retryLabel?: string }) {
  return (
    <div className="ui-v2-page-stack">
      <section className="ui-v2-section">
        <div className="ui-v2-section__header">
          <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><AlertTriangle size={17} /> We couldn’t load e-invoicing</h2><p className="ui-v2-body">{message || "Please try again in a moment."}</p></div>
          {onRetry ? <PrototypeButton size="sm" variant="secondary" onClick={onRetry}><RefreshCw size={13} /> {retryLabel}</PrototypeButton> : null}
        </div>
      </section>
    </div>
  );
}

export function Phase2ProductionPending({ title = "This Phase 2 area is still protected" }: { title?: string }) {
  return (
    <div className="ui-v2-page-stack">
      <section className="ui-v2-section">
        <div className="ui-v2-section__header">
          <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ShieldCheck size={17} /> {title}</h2><p className="ui-v2-body">This production route remains fail-closed until its Rust/Django server workflow is migrated and release-gated. No local prototype state is being used.</p></div>
          <PrototypeStatus tone="neutral">Migration protected</PrototypeStatus>
        </div>
      </section>
    </div>
  );
}
