import type { ReactNode } from "react";

type Tone = "neutral" | "success" | "warning" | "danger" | "info";

type Props = {
  children: ReactNode;
  tone?: Tone;
};

export default function PrototypeStatus({ children, tone = "neutral" }: Props) {
  if (typeof children === "string" && children.trim().toLowerCase() === "editable") return null;
  return <span className={`ui-v2-status ui-v2-status--${tone}`}>{children}</span>;
}
