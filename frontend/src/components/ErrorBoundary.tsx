import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Card, CardContent } from "@/components/ui/Card";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

/** Catches unexpected render errors in a route and keeps the rest of the shell usable. */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Unhandled UI error", error, info.componentStack);
  }

  private handleReset = (): void => {
    this.setState({ hasError: false });
  };

  render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }
    return (
      <Card className="border-rose-200 bg-rose-50/70" role="alert">
        <CardContent className="flex flex-col items-center gap-3 px-6 py-12 text-center">
          <AlertTriangle className="h-6 w-6 text-rose-600" aria-hidden="true" />
          <div>
            <p className="text-sm font-semibold text-rose-900">
              Something went wrong while rendering this page
            </p>
            <p className="mx-auto mt-1 max-w-md text-sm text-rose-700">
              Your data is stored on the server and was not modified. Try rendering the page again
              or reload the application.
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <Button variant="outline" size="sm" onClick={this.handleReset}>
              <RefreshCw className="h-3.5 w-3.5" />
              Try again
            </Button>
            <Button size="sm" onClick={() => window.location.reload()}>
              Reload page
            </Button>
          </div>
        </CardContent>
      </Card>
    );
  }
}
