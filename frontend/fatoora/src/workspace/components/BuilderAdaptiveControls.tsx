import "./BuilderAdaptiveControls.helpers";
import { Check, ChevronDown, Columns3, Plus } from "lucide-react";
import { useEffect, type ReactNode } from "react";

import { builderFieldsFromDocument, scheduleGeneralBuilderHydration } from "../../features/documents/server";
import type { Document } from "../../features/documents/types";




export type BuilderOptionalDetail = {
  key: string;
  label: string;
  group?: string;
};

export function BuilderAddDetails({
  items,
  activeKeys,
  onToggle,
  label = "Add details",
  document,
  productionMode = false,
}: {
  items: BuilderOptionalDetail[];
  activeKeys: ReadonlySet<string>;
  onToggle: (key: string, enabled: boolean) => void;
  label?: string;
  document?: Document | null;
  productionMode?: boolean;
}) {
  const groups = items.reduce<Record<string, BuilderOptionalDetail[]>>((acc, item) => {
    const group = item.group || "More details";
    (acc[group] ||= []).push(item);
    return acc;
  }, {});
  const activeCount = items.filter((item) => activeKeys.has(item.key)).length;

  useEffect(() => {
    if (!productionMode || !document) return;
    const raw = builderFieldsFromDocument(document)["__optional_details"];
    if (!raw) return;
    try {
      const stored = new Set(JSON.parse(raw) as string[]);
      items.forEach((item) => onToggle(item.key, stored.has(item.key)));
      scheduleGeneralBuilderHydration(document);
    } catch {
      // Ignore malformed historical UI state; production saves will replace it.
    }
  }, [document?.id, productionMode]);

  return (
    <>
      {productionMode ? <input type="hidden" data-builder-global-key="__optional_details" value={JSON.stringify(Array.from(activeKeys).sort())} readOnly /> : null}
      <details className="ui-v2-builder-add-details">
      <summary>
        <Plus size={14} aria-hidden="true" />
        <span>{label}</span>
        {activeCount ? <span className="ui-v2-builder-add-details__count">{activeCount}</span> : null}
        <ChevronDown className="ui-v2-builder-add-details__chevron" size={14} aria-hidden="true" />
      </summary>
      <div className="ui-v2-builder-add-details__panel">
        {Object.entries(groups).map(([group, groupItems]) => (
          <div className="ui-v2-builder-add-details__group" key={group}>
            <span className="ui-v2-builder-add-details__group-title">{group}</span>
            <div className="ui-v2-builder-add-details__options">
              {groupItems.map((item) => {
                const checked = activeKeys.has(item.key);
                return (
                  <label className="ui-v2-builder-add-details__option" key={item.key} data-selected={checked ? "true" : "false"}>
                    <input type="checkbox" checked={checked} onChange={(event) => onToggle(item.key, event.target.checked)} />
                    <span className="ui-v2-builder-add-details__check" aria-hidden="true">{checked ? <Check size={12} /> : null}</span>
                    <span className="ui-v2-builder-add-details__option-copy">
                      <strong>{item.label}</strong>
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      </details>
    </>
  );
}

export type BuilderColumnOption = {
  key: string;
  label: string;
  locked?: boolean;
};

export function BuilderColumnsMenu({
  items,
  visibleKeys,
  onToggle,
  children,
}: {
  items: BuilderColumnOption[];
  visibleKeys: ReadonlySet<string>;
  onToggle: (key: string, enabled: boolean) => void;
  children?: ReactNode;
}) {
  return (
    <div className="ui-v2-builder-table-toolbar">
      <div className="ui-v2-builder-table-toolbar__meta">{children}</div>
      <details className="ui-v2-builder-columns-menu">
        <summary><Columns3 size={14} /> Columns <ChevronDown size={13} /></summary>
        <div className="ui-v2-builder-columns-menu__panel">
          {items.map((item) => {
            const checked = visibleKeys.has(item.key);
            return (
              <label key={item.key}>
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={item.locked}
                  onChange={(event) => onToggle(item.key, event.target.checked)}
                />
                <span>{item.label}</span>
                {item.locked ? <small>Required</small> : null}
              </label>
            );
          })}
        </div>
      </details>
    </div>
  );
}
