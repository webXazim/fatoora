import { ArrowLeft } from "lucide-react";

import PrototypeStatus from "./PrototypeStatus";

type Props = {
  title: string;
  number: string;
  subtitle?: string;
  status?: string;
  context?: string;
  onBack: () => void;
  compact?: boolean;
};

export default function BuilderHeader({ title, number, subtitle, status = "Editable", context, onBack, compact = false }: Props) {
  return (
    <header className="ui-v2-builder-header" data-compact={compact ? "true" : "false"}>
      <div className="ui-v2-builder-header__main">
        <button type="button" className="ui-v2-back-link" onClick={onBack}>
          <ArrowLeft size={14} /> Documents
        </button>
        <div className="ui-v2-builder-header__title-row">
          <div className="ui-v2-builder-header__identity">
            <div className="ui-v2-builder-header__title-line">
              <h1>{title}</h1>
              <PrototypeStatus tone="neutral">{status}</PrototypeStatus>
            </div>
            <div className="ui-v2-builder-header__meta">
              <strong>{number}</strong>
              {context ? <><span aria-hidden="true">·</span><span>{context}</span></> : null}
              {subtitle ? <><span aria-hidden="true">·</span><span>{subtitle}</span></> : null}
            </div>
          </div>
        </div>
      </div>

    </header>
  );
}
