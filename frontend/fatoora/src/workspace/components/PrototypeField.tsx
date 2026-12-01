import { omitProperties } from "../../shared/utils/objects";
import { useId, type InputHTMLAttributes, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";

type Common = {
  label: string;
  help?: string;
  error?: string;
  required?: boolean;
  className?: string;
};

type TextInputProps = Common & InputHTMLAttributes<HTMLInputElement> & { kind?: "input" };
type SelectProps = Common & Omit<SelectHTMLAttributes<HTMLSelectElement>, "children"> & {
  kind: "select";
  options: Array<{ label: string; value: string }>;
};
type TextareaProps = Common & TextareaHTMLAttributes<HTMLTextAreaElement> & { kind: "textarea" };

type Props = TextInputProps | SelectProps | TextareaProps;

export default function PrototypeField(props: Props) {
  const generatedId = useId();
  const controlId = props.id ?? `ui-v2-field-${generatedId.replace(/:/g, "")}`;
  const helpId = props.help ? `${controlId}-help` : undefined;
  const errorId = props.error ? `${controlId}-error` : undefined;
  const describedBy = [props["aria-describedby"], errorId ?? helpId].filter(Boolean).join(" ") || undefined;
  const rootClass = ["ui-v2-field", props.error ? "ui-v2-field--error" : "", props.className ?? ""]
    .filter(Boolean)
    .join(" ");

  const builderFieldKey = props.name ? String(props.name) : props.label;
  const builderUncontrolled = props.value === undefined;

  let control;
  if (props.kind === "textarea") {
    const textareaProps = omitProperties(props, ["label","help","error","required","className","kind"]);
    control = <textarea id={controlId} className="ui-v2-textarea" data-builder-field-key={builderFieldKey} data-builder-uncontrolled={builderUncontrolled ? "true" : "false"} required={props.required} aria-invalid={Boolean(props.error) || undefined} aria-describedby={describedBy} {...textareaProps} />;
  } else if (props.kind === "select") {
    const options = props.options;
    const selectProps = omitProperties(props, ["label", "help", "error", "required", "className", "kind", "options"]);
    control = (
      <select id={controlId} className="ui-v2-select" data-builder-field-key={builderFieldKey} data-builder-uncontrolled={builderUncontrolled ? "true" : "false"} required={props.required} aria-invalid={Boolean(props.error) || undefined} aria-describedby={describedBy} {...selectProps}>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    );
  } else {
    const inputProps = omitProperties(props, ["label","help","error","required","className","kind"]);
    control = <input id={controlId} className="ui-v2-input" data-builder-field-key={builderFieldKey} data-builder-uncontrolled={builderUncontrolled ? "true" : "false"} required={props.required} aria-invalid={Boolean(props.error) || undefined} aria-describedby={describedBy} {...inputProps} />;
  }

  return (
    <div className={rootClass}>
      <div className="ui-v2-field__label-row">
        <label className="ui-v2-field__label" htmlFor={controlId}>
          {props.label} {props.required ? <span className="ui-v2-field__required" aria-hidden="true">*</span> : null}
          {props.required ? <span className="ui-v2-sr-only"> required</span> : null}
        </label>
      </div>
      {control}
      {props.error ? (
        <span id={errorId} className="ui-v2-field__error" role="alert">{props.error}</span>
      ) : props.help ? (
        <span id={helpId} className="ui-v2-field__help">{props.help}</span>
      ) : null}
    </div>
  );
}
