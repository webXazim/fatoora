import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

import BuilderSection from "./BuilderSection";

type Props = {
  title: string;
  children: ReactNode;
  className?: string;
  aside?: ReactNode;
  collapsible?: boolean;
  defaultOpen?: boolean;
  compact?: boolean;
};

export default function StructuredBuilderSection({
  title,
  children,
  className,
  aside,
  collapsible = false,
  defaultOpen = true,
  compact = false,
}: Props) {
  const classes = [
    "ui-v2-structured-builder-section",
    collapsible ? "ui-v2-structured-builder-section--collapsible" : "",
    compact ? "ui-v2-structured-builder-section--compact" : "",
    className ?? "",
  ].filter(Boolean).join(" ");

  if (collapsible) {
    return (
      <BuilderSection title={title} className={classes}>
        <details className="ui-v2-structured-builder-section__details" open={defaultOpen || undefined}>
          <summary className="ui-v2-structured-builder-section__summary">
            <div className="ui-v2-structured-builder-section__heading">
              <div>
                <h2>{title}</h2>
              </div>
              {aside ? <div className="ui-v2-structured-builder-section__aside">{aside}</div> : null}
            </div>
            <ChevronDown className="ui-v2-structured-builder-section__chevron" size={16} />
          </summary>
          <div className="ui-v2-structured-builder-section__content ui-v2-structured-builder-section__content--disclosed">{children}</div>
        </details>
      </BuilderSection>
    );
  }

  return (
    <BuilderSection title={title} className={classes}>
      <div className="ui-v2-structured-builder-section__heading">
        <div>
          <h2>{title}</h2>
        </div>
        {aside ? <div className="ui-v2-structured-builder-section__aside">{aside}</div> : null}
      </div>
      <div className="ui-v2-structured-builder-section__content">{children}</div>
    </BuilderSection>
  );
}
