import { LoaderCircle } from "lucide-react";
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";

type Variant = "primary" | "secondary" | "quiet" | "danger";
type Size = "sm" | "md" | "lg";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  children: ReactNode;
  variant?: Variant;
  size?: Size;
  iconOnly?: boolean;
  busy?: boolean;
  busyLabel?: ReactNode;
};

const PrototypeButton = forwardRef<HTMLButtonElement, Props>(function PrototypeButton({
  children,
  variant = "secondary",
  size = "md",
  iconOnly = false,
  busy = false,
  busyLabel,
  className,
  type = "button",
  ...props
}, ref) {
  const classes = [
    "ui-v2-button",
    `ui-v2-button--${variant}`,
    size !== "md" ? `ui-v2-button--${size}` : "",
    iconOnly ? "ui-v2-icon-button" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  const disabled = props.disabled || busy;

  return (
    <button ref={ref} className={classes} type={type} {...props} disabled={disabled} aria-busy={busy || undefined} data-busy={busy || undefined}>
      {busy ? <LoaderCircle size={14} className="ui-v2-button__spinner is-spinning" aria-hidden="true" /> : null}
      {busy && busyLabel !== undefined ? busyLabel : children}
    </button>
  );
});

export default PrototypeButton;
