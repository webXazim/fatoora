import type { ReactNode } from "react";

type Props = {
  title: string;
  description?: string;
  children: ReactNode;
  aside?: ReactNode;
};

export default function ManagementFormSection({ title, description, children, aside }: Props) {
  return (
    <section className="ui-v2-management-section">
      <div className="ui-v2-management-section__heading">
        <div>
          <h2>{title}</h2>
          {description ? <p>{description}</p> : null}
        </div>
        {aside ? <div className="ui-v2-management-section__aside">{aside}</div> : null}
      </div>
      <div className="ui-v2-management-section__body">{children}</div>
    </section>
  );
}
