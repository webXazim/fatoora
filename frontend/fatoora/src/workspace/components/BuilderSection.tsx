import type { ReactNode } from "react";

type Props = {
  title?: string;
  children: ReactNode;
  className?: string;
  id?: string;
};

export default function BuilderSection({ title, children, className, id }: Props) {
  return (
    <section
      id={id}
      aria-label={title}
      className={["ui-v2-builder-section", className ?? ""].filter(Boolean).join(" ")}
    >
      <div className="ui-v2-builder-section__body">{children}</div>
    </section>
  );
}
