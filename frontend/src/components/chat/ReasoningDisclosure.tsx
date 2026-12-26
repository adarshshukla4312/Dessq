import * as React from "react";
import { ArrowRight, ChevronRight, Loader2 } from "lucide-react";
import type { ApiSpan } from "@/lib/api";
import { formatCountLabel, formatDurationMs, layoutApiSpans } from "@/lib/dessqBrand";
import { cn } from "@/lib/utils";

export interface ReasoningDisclosureProps {
  spans: ApiSpan[];
  status: string;
  totalDurationMs?: number;
  isRunning?: boolean;
  runningLabel?: string;
  onInspectTrace?: () => void;
}

const LIVE_LABELS = [
  "Checking Dessq Shield…",
  "Checking Dessq Gate…",
  "Searching Dessq Memory…",
  "Writing your answer…",
];

/**
 * Minimal editorial reasoning disclosure:
 * - While running: single quiet borderless line + elapsed tabular timer
 * - When settled: collapsed "Thought for 2.1s · 5 steps >" toggle
 * - When expanded: airy vertical hairline timeline with crisp 14px stage icons
 */
export function ReasoningDisclosure({
  spans,
  status,
  totalDurationMs,
  isRunning = false,
  runningLabel,
  onInspectTrace,
}: ReasoningDisclosureProps) {
  const [expanded, setExpanded] = React.useState(false);
  const [elapsedMs, setElapsedMs] = React.useState(0);
  const [phaseIdx, setPhaseIdx] = React.useState(0);

  React.useEffect(() => {
    if (!isRunning) {
      setElapsedMs(0);
      setPhaseIdx(0);
      return;
    }
    const start = performance.now();
    const timer = window.setInterval(() => {
      const diff = performance.now() - start;
      setElapsedMs(diff);
      if (diff > 5500) setPhaseIdx(3);
      else if (diff > 2200) setPhaseIdx(2);
      else if (diff > 650) setPhaseIdx(1);
      else setPhaseIdx(0);
    }, 100);
    return () => window.clearInterval(timer);
  }, [isRunning]);

  const { rows, totalMs } = React.useMemo(() => layoutApiSpans(spans), [spans]);
  const visibleSteps = React.useMemo(() => {
    const byId = new Map(rows.map((r) => [r.span_id, r]));
    return rows.filter((r) => {
      if (r.component === "api.gateway" || r.component === "agent.langgraph") {
        return false;
      }
      // Collapse duplicate child wrapper spans that share the exact same component as their parent
      if (r.parent_span_id) {
        const parent = byId.get(r.parent_span_id);
        if (parent && parent.component === r.component) return false;
      }
      return true;
    });
  }, [rows]);

  if (isRunning) {
    return (
      <div className="max-w-[68ch] py-1">
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2 text-body">
            <Loader2
              aria-hidden="true"
              strokeWidth={1.5}
              className="size-3.5 shrink-0 animate-spin text-muted-text motion-reduce:animate-none"
            />
            <span className="truncate font-sans text-[13.5px] leading-snug text-body">
              {runningLabel ?? LIVE_LABELS[phaseIdx]}
            </span>
          </div>
          <span className="shrink-0 font-mono text-[12px] text-muted-text tabular-nums">
            {(elapsedMs / 1000).toFixed(1)}s
          </span>
        </div>
        <div aria-hidden="true" className="mt-2 h-px w-full overflow-hidden bg-hairline">
          <div
            className="h-full bg-ink/30 transition-[width] duration-500 ease-out"
            style={{ width: `${Math.min(88, 22 + phaseIdx * 22)}%` }}
          />
        </div>
      </div>
    );
  }

  if (visibleSteps.length === 0 && !onInspectTrace) return null;

  const displayMs = totalDurationMs ?? totalMs;
  const isBlocked = status === "blocked";
  const isRefused = status === "refused";
  const isError = status === "error";

  const summaryText =
    isBlocked || isRefused
      ? `Checked in ${formatDurationMs(displayMs)}`
      : isError
        ? `Stopped after ${formatDurationMs(displayMs)}`
        : `Thought for ${formatDurationMs(displayMs)} · ${formatCountLabel(
            visibleSteps.length,
            "step",
            "steps"
          )}`;

  return (
    <div className="max-w-[70ch]">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
        className="inline-flex min-h-[28px] cursor-pointer select-none touch-manipulation items-center gap-1.5 rounded-full py-0.5 pr-2 font-sans text-[13px] font-medium leading-none text-muted-text transition-colors duration-150 hover:text-ink"
      >
        {(isBlocked || isError) && (
          <span
            aria-hidden="true"
            className="size-1.5 shrink-0 rounded-full bg-semantic-error"
          />
        )}
        <span>{summaryText}</span>
        <ChevronRight
          aria-hidden="true"
          strokeWidth={1.5}
          className={cn(
            "size-3.5 shrink-0 transition-transform duration-150 ease-out",
            expanded && "rotate-90"
          )}
        />
      </button>

      {expanded && (
        <div className="mt-2.5 ml-[6px] space-y-2.5 border-l border-hairline pl-4 pb-1">
          {visibleSteps.length > 0 && (
            <ol className="space-y-2.5">
              {visibleSteps.map((step) => {
                const Icon = step.meta.Icon;
                const errored = step.status === "error";
                return (
                  <li key={step.span_id} className="flex items-start justify-between gap-4">
                    <div className="flex min-w-0 flex-1 items-start gap-2.5">
                      <Icon
                        aria-hidden="true"
                        strokeWidth={1.5}
                        className={cn(
                          "mt-[2px] size-3.5 shrink-0",
                          errored ? "text-semantic-error" : "text-muted-text"
                        )}
                      />
                      <div className="min-w-0 flex-1">
                        <span
                          dir="auto"
                          className="break-words [overflow-wrap:anywhere] font-sans text-[13px] font-medium text-ink"
                        >
                          {step.meta.label}
                        </span>
                        <span
                          dir="auto"
                          className="ml-2 break-words [overflow-wrap:anywhere] font-sans text-[12.5px] text-muted-text"
                        >
                          {step.meta.shortMeta}
                        </span>
                      </div>
                    </div>
                    <span className="shrink-0 font-mono text-[11.5px] text-muted-text tabular-nums">
                      {formatDurationMs(step.duration_ms)}
                    </span>
                  </li>
                );
              })}
            </ol>
          )}

          {onInspectTrace && (
            <button
              type="button"
              onClick={onInspectTrace}
              className="inline-flex cursor-pointer select-none touch-manipulation items-center gap-1.5 pt-0.5 font-sans text-[12.5px] font-medium text-body transition-colors duration-150 hover:text-ink"
            >
              <span>Inspect execution DAG</span>
              <ArrowRight aria-hidden="true" strokeWidth={1.5} className="size-3.5" />
            </button>
          )}
        </div>
      )}
    </div>
  );
}
