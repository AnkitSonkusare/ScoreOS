import React from "react";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/Button";

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  state: ErrorBoundaryState = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, message: error.message };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-[60vh] flex-col items-center justify-center px-6 text-center">
          <div className="surface-panel max-w-md rounded-[var(--radius-lg)] p-6">
            <AlertTriangle className="mx-auto h-7 w-7 text-[var(--status-error)]" />
            <h2 className="mt-3 text-base font-semibold">Something went wrong</h2>
            <p className="mt-1.5 text-xs text-[var(--text-secondary)]">
              {this.state.message || "An unexpected UI error occurred."}
            </p>
            <Button
              variant="primary"
              className="mt-4"
              onClick={() => window.location.reload()}
            >
              Reload ScoreOS
            </Button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
