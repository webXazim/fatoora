import type { ButtonHTMLAttributes, ReactNode } from "react";

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  children: ReactNode;
  loading?: boolean;
}

const Button = ({ children, className, disabled, loading = false, ...props }: Props) => {
  const resolvedClassName = ["shared-button", loading ? "shared-button--loading" : "", className]
    .filter(Boolean)
    .join(" ");

  return (
    <button
      className={resolvedClassName}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {children}
    </button>
  );
};

export default Button;
