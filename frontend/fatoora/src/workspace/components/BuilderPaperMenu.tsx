import { Check, ChevronUp, FileText, Settings2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

export type PaperOption = { value: string; label: string; description: string; disabled?: boolean };

export default function BuilderPaperMenu({ id, value, options, disabled, onChange, manageUrl }: {
  id: string;
  value: string;
  options: PaperOption[];
  disabled: boolean;
  onChange: (value: string) => void;
  manageUrl?: string;
}) {
  const menuId = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [direction, setDirection] = useState("up");
  const [focused, setFocused] = useState(0);
  const selected = options.find((option) => option.value === value);
  function close() { setOpen(false); trigger.current?.focus(); }
  function show() {
    const rect = trigger.current?.getBoundingClientRect();
    setDirection(rect && rect.top < 300 && window.innerHeight - rect.bottom > rect.top ? "down" : "up");
    setFocused(Math.max(0, options.findIndex((option) => option.value === value && !option.disabled)));
    setOpen(true);
  }
  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLButtonElement>(`[data-paper-index="${focused}"]`)?.focus();
  }, [open, focused]);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
  return <div ref={root} className="ui-v2-builder-paper-menu" data-direction={direction}
    onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false); }}
    onKeyDown={(event) => {
      if (!open) return;
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
      if (["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) {
        event.preventDefault();
        const available = options.map((option, index) => option.disabled ? -1 : index).filter((index) => index >= 0);
        const position = available.indexOf(focused);
        const next = event.key === "Home" ? 0 : event.key === "End" ? available.length - 1 : (position + (event.key === "ArrowUp" ? -1 : 1) + available.length) % available.length;
        if (available[next] !== undefined) setFocused(available[next]);
      }
    }}>
    <button ref={trigger} id={id} type="button" className="ui-v2-builder-paper-trigger" aria-label="Paper"
      aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? menuId : undefined} disabled={disabled}
      onClick={() => open ? close() : show()}
      onKeyDown={(event) => { if (!open && ["ArrowUp", "ArrowDown"].includes(event.key)) { event.preventDefault(); show(); } }}>
      <FileText size={15} aria-hidden="true" /><span>{selected?.label ?? "Choose paper"}</span><ChevronUp size={14} aria-hidden="true" />
    </button>
    {open ? <div className="ui-v2-builder-paper-popover">
      <div className="ui-v2-builder-paper-heading">Paper for this document</div>
      <div id={menuId} role="listbox" aria-label="Paper options" className="ui-v2-builder-paper-options">
        {options.map((option, index) => <button key={option.value} type="button" role="option"
          aria-selected={option.value === value} disabled={option.disabled} tabIndex={index === focused ? 0 : -1}
          data-paper-index={index} data-builder-value-change="true" className="ui-v2-builder-paper-option"
          onFocus={() => setFocused(index)} onClick={() => { onChange(option.value); close(); }}>
          <span><strong>{option.label}</strong><small>{option.description}</small></span>
          {option.value === value ? <Check size={16} aria-hidden="true" /> : null}
        </button>)}
      </div>
      {manageUrl ? <Link className="ui-v2-builder-paper-manage" to={manageUrl} onClick={() => setOpen(false)}><Settings2 size={15} />Manage letterheads</Link> : null}
    </div> : null}
  </div>;
}
