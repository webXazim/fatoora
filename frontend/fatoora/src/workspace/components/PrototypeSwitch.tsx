type PrototypeSwitchProps = {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label: string;
  title?: string;
  className?: string;
};

export default function PrototypeSwitch({ checked, onChange, disabled = false, label, title, className }: PrototypeSwitchProps) {
  return (
    <label
      className={["ui-v2-configuration-switch", className].filter(Boolean).join(" ")}
      data-enabled={checked ? "true" : "false"}
      data-disabled={disabled ? "true" : "false"}
      title={title}
    >
      <input
        type="checkbox"
        role="switch"
        aria-label={label}
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span className="ui-v2-configuration-switch__track" aria-hidden="true"><span /></span>
    </label>
  );
}
