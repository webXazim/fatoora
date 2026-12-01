import { BookOpenText, ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import RichTextEditor from "../../shared/components/RichTextEditor";
import type { BuilderRichTextTemplate } from "./BuilderContentTemplates";

function BuilderTemplateMenu({
  templates,
  onSelect,
  label = "Use template",
}: {
  templates?: BuilderRichTextTemplate[];
  onSelect: (content: string) => void;
  label?: string;
}) {
  if (!templates?.length) return null;

  return (
    <details className="ui-v2-builder-template-menu">
      <summary><BookOpenText size={13} /> {label} <ChevronDown size={12} /></summary>
      <div className="ui-v2-builder-template-menu__panel">
        {templates.map((template) => (
          <button
            key={template.key}
            type="button"
            onClick={(event) => {
              onSelect(template.content);
              event.currentTarget.closest("details")?.removeAttribute("open");
              event.currentTarget.closest(".ui-v2-builder-form")?.dispatchEvent(new Event("input", { bubbles: true }));
            }}
          >
            <strong>{template.label}</strong>
            {template.description ? <small>{template.description}</small> : null}
          </button>
        ))}
      </div>
    </details>
  );
}

export function BuilderRichTextField({
  title,
  initial = "",
  placeholder = "Add optional notes.",
  templates,
  templateLabel,
  value: controlledValue,
  onChange,
}: {
  title: string;
  initial?: string;
  placeholder?: string;
  templates?: BuilderRichTextTemplate[];
  templateLabel?: string;
  value?: string;
  onChange?: (value: string) => void;
}) {
  const [value, setValue] = useState(initial);
  const persistedInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (controlledValue !== undefined) return;
    const root = persistedInput.current?.closest(".ui-v2-builder-form");
    const hydrate = () => setValue(persistedInput.current?.value ?? "");
    root?.addEventListener("cs-docs:builder-hydrated", hydrate);
    return () => root?.removeEventListener("cs-docs:builder-hydrated", hydrate);
  }, [controlledValue]);
  return (
    <div className="ui-v2-builder-rich-text ui-v2-builder-rich-text--compact">
      {controlledValue === undefined ? <input ref={persistedInput} type="hidden" data-builder-field-key={title} data-builder-uncontrolled="true" value={value} readOnly /> : null}
      <div className="ui-v2-builder-rich-text__heading ui-v2-builder-rich-text__heading--with-action">
        <div>
          <h3>{title}</h3>
        </div>
        <BuilderTemplateMenu templates={templates} onSelect={(next) => { setValue(next); onChange?.(next); }} label={templateLabel} />
      </div>
      <RichTextEditor
        className="ui-v2-document-rich-editor ui-v2-document-rich-editor--compact"
        label={title}
        value={controlledValue ?? value}
        onChange={(next) => { setValue(next); onChange?.(next); }}
        minRows={5}
        showHeader={false}
        compactLimits
        maxPlainTextLength={1600}
        maxLineCount={36}
        placeholder={placeholder}
      />
    </div>
  );
}

export function BuilderRichTextPair({
  termsTitle = "Terms",
  termsInitial = "",
  termsPlaceholder = "Add the terms that should appear on the document.",
  termsTemplates,
  notesTitle = "Notes",
  notesInitial = "",
  notesPlaceholder = "Add an optional note.",
  notesTemplates,
  termsValue,
  notesValue,
  onTermsChange,
  onNotesChange,
}: {
  termsTitle?: string;
  termsInitial?: string;
  termsPlaceholder?: string;
  termsTemplates?: BuilderRichTextTemplate[];
  notesTitle?: string;
  notesInitial?: string;
  notesPlaceholder?: string;
  notesTemplates?: BuilderRichTextTemplate[];
  termsValue?: string;
  notesValue?: string;
  onTermsChange?: (value: string) => void;
  onNotesChange?: (value: string) => void;
}) {
  const [terms, setTerms] = useState(termsInitial);
  const [notes, setNotes] = useState(notesInitial);

  return (
    <div className="ui-v2-builder-support-grid ui-v2-builder-support-grid--rich-text ui-v2-builder-support-grid--compact-rich-text">
      <div className="ui-v2-builder-rich-text ui-v2-builder-rich-text--compact">
        <div className="ui-v2-builder-rich-text__heading ui-v2-builder-rich-text__heading--with-action">
          <div>
            <h3>{termsTitle}</h3>
          </div>
          <BuilderTemplateMenu templates={termsTemplates} onSelect={setTerms} />
        </div>
        <RichTextEditor
          className="ui-v2-document-rich-editor ui-v2-document-rich-editor--compact"
          label={termsTitle}
          value={termsValue ?? terms}
          onChange={(value) => { setTerms(value); onTermsChange?.(value); }}
          minRows={5}
          showHeader={false}
          compactLimits
          maxPlainTextLength={1600}
          maxLineCount={36}
          placeholder={termsPlaceholder}
        />
      </div>
      <div className="ui-v2-builder-rich-text ui-v2-builder-rich-text--compact">
        <div className="ui-v2-builder-rich-text__heading ui-v2-builder-rich-text__heading--with-action">
          <div>
            <h3>{notesTitle}</h3>
          </div>
          <BuilderTemplateMenu templates={notesTemplates} onSelect={setNotes} />
        </div>
        <RichTextEditor
          className="ui-v2-document-rich-editor ui-v2-document-rich-editor--compact"
          label={notesTitle}
          value={notesValue ?? notes}
          onChange={(value) => { setNotes(value); onNotesChange?.(value); }}
          minRows={5}
          showHeader={false}
          compactLimits
          maxPlainTextLength={1600}
          maxLineCount={36}
          placeholder={notesPlaceholder}
        />
      </div>
    </div>
  );
}
