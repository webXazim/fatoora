import { Component, type ErrorInfo, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import Button from "./Button";

type Props = { children: ReactNode; layout?: "page" | "section"; resetKey?: string };
type State = { error: Error | null; incidentId: string };

function createIncidentId() {
  return `UI-${Date.now().toString(36).toUpperCase()}`;
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, incidentId: "" };

  static getDerivedStateFromError(error: Error): State {
    return { error, incidentId: createIncidentId() };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    console.error("Application error boundary", { incidentId: this.state.incidentId, error, errorInfo });
  }

  componentDidUpdate(previous: Props): void {
    if (this.state.error && previous.resetKey !== this.props.resetKey) {
      this.setState({ error: null, incidentId: "" });
    }
  }

  render() {
    if (!this.state.error) return this.props.children;

    const Container = this.props.layout === "section" ? "section" : "main";
    return (
      <Container className={`ops-error-boundary ${this.props.layout === "section" ? "ops-error-boundary--section" : "ops-state-page"}`}>
        <div className="error-boundary-card">
          <div className="ops-state-card" role="alert">
            <h1>We couldn’t load this page</h1>
            <p>Please refresh and try again. If you just sent a request, check its status before sending it again.</p>
            <small>Support reference: {this.state.incidentId}</small>
            <div className="ops-state-actions">
              {typeof window !== "undefined" && window.history.length > 1 ? (
                <Button type="button" className="shared-button--secondary" onClick={() => window.history.back()}>Go back</Button>
              ) : null}
              <Button type="button" onClick={() => window.location.reload()}>Refresh page</Button>
            </div>
          </div>
        </div>
      </Container>
    );
  }
}

// A failed route must not keep its error screen after Back or a new navigation.
export function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const location = useLocation();
  return <ErrorBoundary resetKey={location.key}>{children}</ErrorBoundary>;
}
