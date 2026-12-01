type LoadingFallbackProps = {
  title?: string;
  description?: string;
};

export default function LoadingFallback({
  title = "Loading workspace",
  description = "Preparing the page and its latest data.",
}: LoadingFallbackProps) {
  return (
    <div className="ops-state-page" role="status" aria-live="polite">
      <div className="ops-state-card">
        <span className="ops-state-mark">DG</span>
        <strong>{title}</strong>
        <span>{description}</span>
      </div>
    </div>
  );
}
