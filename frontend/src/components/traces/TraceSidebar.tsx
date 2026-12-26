import * as React from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { GitBranch, X } from "lucide-react";
import { TraceWaterfall } from "@/components/traces/TraceWaterfall";
import { fetchTraceDetail, type ApiSpan, type TraceDetail } from "@/lib/api";
import {
  formatDurationMs,
  formatRelativeTime,
  humanTraceStatus,
  humanVerdictSummary,
} from "@/lib/dessqBrand";

export interface InlineTraceSeed {
  traceId: string;
  status: string;
  queryPreview: string;
  channel: string;
  routedModel: string | null;
  guardrailVerdict: string | null;
  totalDurationMs: number;
  spans: ApiSpan[];
}

export interface TraceSidebarProps {
  traceId: string | null;
  seed: InlineTraceSeed | null;
  onClose: () => void;
}

const EASE_OUT: [number, number, number, number] = [0.22, 1, 0.36, 1];

export function TraceSidebar({ traceId, seed, onClose }: TraceSidebarProps) {
  const open = Boolean(traceId);
  const reduce = Boolean(useReducedMotion());
  const [detail, setDetail] = React.useState<TraceDetail | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const panelRef = React.useRef<HTMLElement>(null);
  const prevFocusRef = React.useRef<HTMLElement | null>(null);
  const onCloseRef = React.useRef(onClose);
  onCloseRef.current = onClose;

  React.useEffect(() => {
    if (!open) return;
    prevFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const focusTimer = window.setTimeout(() => {
      panelRef.current?.focus({ preventScroll: true });
    }, 40);

    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        onCloseRef.current();
      }
    };
    window.addEventListener("keydown", onKeyDown);

    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = prevOverflow;
      const toRestore = prevFocusRef.current;
      prevFocusRef.current = null;
      window.requestAnimationFrame(() => {
        toRestore?.focus();
      });
    };
  }, [open]);

  React.useEffect(() => {
    if (!traceId) {
      setDetail(null);
      setError(null);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);
    setDetail(null);

    fetchTraceDetail(traceId)
      .then((res) => {
        if (!cancelled) setDetail(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof Error ? err.message : "Couldn't load execution details."
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [traceId]);

  const activeSeed = seed && seed.traceId === traceId ? seed : null;
  const activeTrace =
    detail ??
    (activeSeed
      ? {
          trace_id: activeSeed.traceId,
          session_id: null,
          channel: activeSeed.channel,
          status: activeSeed.status,
          query_preview: activeSeed.queryPreview,
          routed_model: activeSeed.routedModel,
          complexity_tier: null,
          guardrail_verdict: activeSeed.guardrailVerdict,
          total_duration_ms: activeSeed.totalDurationMs,
          failed_component: null,
          error_code: null,
          error_message: null,
          created_at: new Date().toISOString(),
          completed_at: null,
          spans: activeSeed.spans,
        }
      : null);

  if (typeof document === "undefined") return null;

  return createPortal(
    <AnimatePresence>
      {open && (
        <div
          className="fixed inset-0 z-50 flex justify-end"
          role="dialog"
          aria-modal="true"
          aria-label="Execution trace"
        >
          {/* Blurred & darkened focus backdrop */}
          <motion.div
            key="trace-backdrop"
            aria-hidden="true"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduce ? 0.08 : 0.2, ease: EASE_OUT }}
            onClick={onClose}
            className="absolute inset-0 bg-[#050403]/74 backdrop-blur-md"
          />

          {/* Slide-over right sidebar */}
          <motion.aside
            ref={panelRef}
            key="trace-panel"
            tabIndex={-1}
            initial={reduce ? { opacity: 0 } : { x: "100%" }}
            animate={reduce ? { opacity: 1 } : { x: 0 }}
            exit={reduce ? { opacity: 0 } : { x: "100%" }}
            transition={{ duration: reduce ? 0.1 : 0.28, ease: EASE_OUT }}
            className="relative z-10 flex h-full w-full flex-col border-l border-hairline bg-canvas shadow-[0_0_48px_rgba(0,0,0,0.55)] focus:outline-none sm:w-[70vw]"
          >
            <header className="flex h-16 shrink-0 items-center justify-between gap-3 border-b border-hairline bg-canvas px-4 sm:px-6">
              <div className="flex min-w-0 items-center gap-2.5">
                <GitBranch
                  aria-hidden="true"
                  strokeWidth={1.5}
                  className="size-4 shrink-0 text-muted-text"
                />
                <h2 className="truncate font-sans text-[15px] font-medium text-ink">
                  Execution trace
                </h2>
                {activeTrace && (
                  <span className="hidden shrink-0 font-mono text-[12px] text-muted-text tabular-nums sm:inline">
                    {humanTraceStatus(activeTrace.status)} ·{" "}
                    {formatDurationMs(activeTrace.total_duration_ms)}
                  </span>
                )}
              </div>

              <button
                type="button"
                onClick={onClose}
                aria-label="Close execution trace"
                className="grid size-9 shrink-0 cursor-pointer place-items-center rounded-full border border-hairline bg-transparent text-body transition-colors hover:border-hairline-strong hover:text-ink"
              >
                <X aria-hidden="true" strokeWidth={1.5} className="size-4" />
              </button>
            </header>

            <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
              {activeTrace ? (
                <>
                  <TraceWaterfall
                    traceId={activeTrace.trace_id}
                    status={activeTrace.status}
                    summaryLine={humanVerdictSummary(
                      activeTrace.status,
                      activeTrace.guardrail_verdict,
                      activeTrace.query_preview
                    )}
                    totalDurationMs={activeTrace.total_duration_ms}
                    spans={activeTrace.spans}
                    channel={activeTrace.channel}
                    routedModel={activeTrace.routed_model}
                    errorMessage={activeTrace.error_message}
                  />
                  <p className="mt-5 font-sans text-[12px] text-muted-text">
                    {formatRelativeTime(activeTrace.created_at) || "Just now"} ·{" "}
                    {activeTrace.channel === "voice" ? "Voice" : "Text"}
                  </p>
                </>
              ) : loading ? (
                <p className="py-12 font-sans text-[14px] text-muted-text">
                  Loading execution trace…
                </p>
              ) : error ? (
                <div
                  role="alert"
                  className="rounded-[12px] border border-hairline bg-surface-card px-5 py-4 font-sans text-[14px] text-body"
                >
                  {error}
                </div>
              ) : (
                <p className="py-12 font-sans text-[14px] text-muted-text">
                  No trace details available for this request.
                </p>
              )}
            </div>
          </motion.aside>
        </div>
      )}
    </AnimatePresence>,
    document.body
  );
}
