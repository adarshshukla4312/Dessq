import * as React from "react";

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
    return {
      hasError: true,
      message: error.message || "Something went wrong while rendering this view.",
    };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="mx-auto max-w-[600px] px-4 py-16">
          <div className="rounded-[16px] border border-hairline bg-surface-card p-6">
            <h2 className="font-display text-[28px] leading-tight text-ink">
              Something went wrong
            </h2>
            <p className="mt-2 text-[15px] leading-[1.55] text-body">
              {this.state.message}
            </p>
            <button
              type="button"
              onClick={() => this.setState({ hasError: false, message: "" })}
              className="mt-5 inline-flex h-10 items-center rounded-full bg-primary px-5 text-[14px] font-medium text-on-primary transition-colors hover:bg-primary-active"
            >
              Reload view
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
