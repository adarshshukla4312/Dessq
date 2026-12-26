import * as React from "react";
import { ChevronDown, ChevronLeft, ChevronRight, Pause, Play } from "lucide-react";
import type { ApiSpan } from "@/lib/api";
import {
  formatDurationMs,
  humanTraceStatus,
  layoutApiSpans,
  type LaidApiSpan,
} from "@/lib/dessqBrand";
import { cn } from "@/lib/utils";

/* ────────────────────────────────────────────────────────────────────────────
 * Distilled Hero DAG Waterfall
 * - Crisp 14px strokeWidth={1.5} stage icon BEFORE every stage name
 * - Calm stone tonal bars (muted rose strictly for blocked/error spans)
 * - Zero green icons, zero blinking dots, zero duplicate COMPLETED pills
 * - Single calm explanation block + collapsed Technical details disclosure
 * ──────────────────────────────────────────────────────────────────────────── */

interface RowHandle {
  el: HTMLElement;
  bar: HTMLElement | null;
  meta: HTMLElement | null;
  dur: HTMLElement | null;
  span: LaidApiSpan;
  lastP: number;
  lastState: string;
  lastMeta: string;
  lastDur: string;
}

const NICE_TICKS = [10, 25, 50, 100, 250, 500, 1000, 2000, 2500, 5000, 10_000, 30_000, 60_000];
const clamp = (v: number, lo: number, hi: number) => (v < lo ? lo : v > hi ? hi : v);

const useIsomorphicLayoutEffect =
  typeof window === "undefined" ? React.useEffect : React.useLayoutEffect;

interface SpanRowProps {
  span: LaidApiSpan;
  index: number;
  total: number;
  selected: boolean;
  onSelect: (span: LaidApiSpan) => void;
  register: (index: number, handle: RowHandle | null) => void;
}

const SpanRow = React.memo(function SpanRow({
  span,
  index,
  total,
  selected,
  onSelect,
  register,
}: SpanRowProps) {
  const isModelOrAgent = span.meta.kind === "agent" || span.meta.kind === "model";
  const isError = span.status === "error" || span.meta.shortMeta === "Blocked";
  const isSkipped = span.status === "cached";
  const settled = isError ? "error" : "done";

  const durMs = Math.max(0, span.end_offset_ms - span.start_offset_ms);
  const safeTotal = Math.max(1, total);
  const left = `${(span.start_offset_ms / safeTotal) * 100}%`;
  const width = durMs > 0 ? `${Math.max(0.5, (durMs / safeTotal) * 100)}%` : "0%";
  const durText = formatDurationMs(span.duration_ms || durMs);

  const barFillClass = isError
    ? "bg-[#b86b6b]"
    : isSkipped
      ? "border border-dashed border-hairline-strong bg-transparent"
      : isModelOrAgent
        ? "bg-body-strong/75"
        : "bg-muted-soft/45";

  const Icon = span.meta.Icon;

  return (
    <div
      ref={(node) => {
        register(
          index,
          node
            ? {
                el: node,
                bar: node.querySelector<HTMLElement>("[data-part='bar']"),
                meta: node.querySelector<HTMLElement>("[data-part='meta']"),
                dur: node.querySelector<HTMLElement>("[data-part='dur']"),
                span,
                lastP: 1,
                lastState: settled,
                lastMeta: span.meta.shortMeta,
                lastDur: durText,
              }
            : null
        );
      }}
      data-selected={selected ? "true" : undefined}
      className={cn(
        "group/row relative flex min-h-[44px] items-center px-[var(--pad)] transition-colors duration-150 [@media(pointer:fine)]:h-[var(--row)] [@media(pointer:fine)]:min-h-0",
        "hover:bg-canvas-soft active:bg-surface-strong data-[selected=true]:bg-surface-strong"
      )}
    >
      {span.depth > 0 && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 left-[var(--pad)]"
        >
          {Array.from({ length: span.depth }, (_, d) => (
            <span
              key={d}
              className="absolute inset-y-0 w-px bg-hairline-strong/80"
              style={{ left: `${d * 10 + 8}px` }}
            />
          ))}
        </div>
      )}

      <button
        type="button"
        onClick={() => onSelect(span)}
        aria-label={`${span.meta.label}, ${span.meta.shortMeta}, ${durText}`}
        className="flex min-h-[44px] w-[186px] shrink-0 cursor-pointer select-none items-center gap-2 rounded-[6px] py-1 pr-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ink @md/trace:w-[236px] @md/trace:pr-3 [@media(pointer:fine)]:min-h-0"
        style={{ paddingLeft: `${span.depth * 10 + 6}px` }}
      >
        <Icon
          aria-hidden="true"
          strokeWidth={1.5}
          className={cn(
            "size-3.5 shrink-0 transition-colors duration-150",
            isError ? "text-semantic-error" : selected ? "text-ink" : "text-muted-text"
          )}
        />
        <span
          className={cn(
            "truncate font-sans text-[13px] leading-snug whitespace-nowrap",
            isSkipped ? "text-muted-text" : selected ? "font-medium text-ink" : "text-ink"
          )}
        >
          {span.meta.label}
        </span>
      </button>

      <div className="relative h-full flex-1">
        <div
          onClick={() => onSelect(span)}
          className="absolute top-1/2 h-2 min-w-[6px] -translate-y-1/2 cursor-pointer overflow-hidden rounded-full"
          style={{ left, width }}
        >
          {!isSkipped && (
            <span aria-hidden="true" className="absolute inset-0 bg-hairline-soft" />
          )}
          <span
            data-part="bar"
            aria-hidden="true"
            className={cn("absolute inset-0 origin-left rounded-full", barFillClass)}
            style={{ transform: "scaleX(1)" }}
          />
        </div>
      </div>

      <div
        onClick={() => onSelect(span)}
        className="flex min-h-[44px] w-[66px] shrink-0 cursor-pointer select-none items-center justify-end gap-3 pl-2 @md/trace:w-[192px] @md/trace:pl-3 [@media(pointer:fine)]:min-h-0"
      >
        <span
          data-part="meta"
          className="hidden truncate font-sans text-[12px] text-muted-text @md/trace:inline"
        >
          {span.meta.shortMeta}
        </span>
        <span
          data-part="dur"
          className="shrink-0 font-mono text-[12px] text-body tabular-nums"
        >
          {durText}
        </span>
      </div>
    </div>
  );
});

export interface TraceWaterfallProps {
  traceId: string;
  status: string;
  summaryLine: string;
  totalDurationMs?: number | null;
  spans: ApiSpan[];
  channel?: string;
  routedModel?: string | null;
  errorMessage?: string | null;
  className?: string;
}

export function TraceWaterfall({
  traceId,
  status,
  summaryLine,
  totalDurationMs,
  spans,
  channel,
  routedModel,
  errorMessage,
  className,
}: TraceWaterfallProps) {
  const { rows: rawRows, totalMs } = React.useMemo(() => layoutApiSpans(spans), [spans]);
  const rows = React.useMemo(() => {
    const byId = new Map(rawRows.map((r) => [r.span_id, r]));
    return rawRows.filter((r) => {
      if (r.parent_span_id) {
        const parent = byId.get(r.parent_span_id);
        if (parent && parent.component === r.component) return false;
      }
      return true;
    });
  }, [rawRows]);
  const total = Math.max(1, totalDurationMs ?? 0, totalMs);

  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [techOpen, setTechOpen] = React.useState(false);
  const [playing, setPlaying] = React.useState(false);
  const [speed, setSpeed] = React.useState<number>(0.5);

  React.useEffect(() => {
    setSelectedId(rows[0]?.span_id ?? null);
    setTechOpen(false);
  }, [traceId, rows.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const selectedIndex = Math.max(
    0,
    rows.findIndex((r) => r.span_id === selectedId)
  );
  const selectedSpan = rows[selectedIndex] ?? rows[0] ?? null;

  const rootRef = React.useRef<HTMLDivElement>(null);
  const playheadRef = React.useRef<HTMLDivElement>(null);
  const sliderFillRef = React.useRef<HTMLDivElement>(null);
  const sliderThumbRef = React.useRef<HTMLDivElement>(null);
  const clockRef = React.useRef<HTMLSpanElement>(null);
  const rowsRef = React.useRef<(RowHandle | null)[]>([]);
  const timeRef = React.useRef(total);
  const playingRef = React.useRef(false);
  const seekRef = React.useRef<(ms: number) => void>(() => {});
  const runRef = React.useRef<() => void>(() => {});
  const haltRef = React.useRef<() => void>(() => {});

  const opts = React.useRef({ speed, total });
  useIsomorphicLayoutEffect(() => {
    opts.current = { speed, total };
  });

  const registerRow = React.useCallback((index: number, handle: RowHandle | null) => {
    rowsRef.current[index] = handle;
  }, []);

  const ticks = React.useMemo(() => {
    const step = NICE_TICKS.find((t) => total / t <= 5) ?? total / 4;
    const out: number[] = [];
    for (let t = step; t < total * 0.92; t += step) {
      if (t / total >= 0.14) out.push(t);
    }
    return out;
  }, [total]);

  useIsomorphicLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    let raf = 0;
    let last = 0;
    let lastRatio = "";

    const paint = () => {
      const t = timeRef.current;
      const o = opts.current;
      const rNum = clamp(t / o.total, 0, 1);
      const r = rNum.toFixed(5);
      if (r !== lastRatio) {
        const pct = `${(rNum * 100).toFixed(3)}%`;
        if (playheadRef.current) playheadRef.current.style.transform = `translateX(${pct})`;
        if (sliderFillRef.current) sliderFillRef.current.style.transform = `scaleX(${r})`;
        if (sliderThumbRef.current) sliderThumbRef.current.style.transform = `translateX(${pct})`;
        lastRatio = r;
      }

      for (const row of rowsRef.current) {
        if (!row) continue;
        const dur = Math.max(0, row.span.end_offset_ms - row.span.start_offset_ms);
        const p =
          dur > 0
            ? clamp((t - row.span.start_offset_ms) / dur, 0, 1)
            : t >= row.span.start_offset_ms
              ? 1
              : 0;
        if (p !== row.lastP) {
          if (row.bar) row.bar.style.transform = `scaleX(${p.toFixed(4)})`;
          row.lastP = p;
        }
        const state = t < row.span.start_offset_ms ? "queued" : p < 1 ? "running" : "done";
        const durText =
          state === "queued"
            ? ""
            : formatDurationMs(state === "running" ? dur * p : row.span.duration_ms || dur);
        if (row.dur && durText !== row.lastDur) {
          row.dur.textContent = durText;
          row.lastDur = durText;
        }
        const meta = state === "queued" ? "" : row.span.meta.shortMeta;
        if (row.meta && meta !== row.lastMeta) {
          row.meta.textContent = meta;
          row.lastMeta = meta;
        }
      }

      if (clockRef.current) {
        clockRef.current.textContent = `${(t / 1000).toFixed(2)}s / ${(o.total / 1000).toFixed(2)}s`;
      }
    };

    const frame = (now: number) => {
      raf = 0;
      const dt = Math.min(now - (last || now), 100);
      last = now;
      timeRef.current += dt * opts.current.speed;
      if (timeRef.current >= opts.current.total) {
        timeRef.current = opts.current.total;
        playingRef.current = false;
        setPlaying(false);
      }
      paint();
      if (playingRef.current) raf = requestAnimationFrame(frame);
    };

    const start = () => {
      if (raf || !playingRef.current) return;
      last = 0;
      raf = requestAnimationFrame(frame);
    };
    const halt = () => {
      cancelAnimationFrame(raf);
      raf = 0;
    };

    runRef.current = start;
    haltRef.current = halt;
    seekRef.current = (ms: number) => {
      timeRef.current = clamp(ms, 0, opts.current.total);
      last = 0;
      paint();
    };

    timeRef.current = opts.current.total;
    paint();

    return () => {
      halt();
    };
  }, [traceId]);

  useIsomorphicLayoutEffect(() => {
    rowsRef.current.length = rows.length;
    timeRef.current = total;
    seekRef.current(total);
  }, [rows, total]);

  const togglePlay = () => {
    const next = !playingRef.current;
    if (next && timeRef.current >= total) timeRef.current = 0;
    playingRef.current = next;
    setPlaying(next);
    seekRef.current(timeRef.current);
    if (next) runRef.current();
    else haltRef.current();
  };

  const scrubFrom = (clientX: number, el: HTMLElement) => {
    const rect = el.getBoundingClientRect();
    if (rect.width > 0) {
      seekRef.current(((clientX - rect.left) / rect.width) * total);
    }
  };

  const isAlert = status === "blocked" || status === "error";
  const trackBox =
    "absolute left-[calc(var(--pad)+186px)] right-[calc(var(--pad)+66px)] @md/trace:left-[calc(var(--pad)+236px)] @md/trace:right-[calc(var(--pad)+192px)]";

  return (
    <div className={cn("space-y-6", className)}>
      {/* Single calm unboxed summary line */}
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2 border-b border-hairline pb-4">
        <p
          dir="auto"
          className="min-w-0 max-w-[68ch] break-words [overflow-wrap:anywhere] font-sans text-[15px] leading-[1.5] text-ink"
        >
          {summaryLine}
        </p>
        <div className="flex shrink-0 items-center gap-2 font-sans text-[13px] text-muted-text tabular-nums">
          {isAlert && (
            <span
              aria-hidden="true"
              className="size-1.5 shrink-0 rounded-full bg-semantic-error"
            />
          )}
          <span>{humanTraceStatus(status)}</span>
          <span aria-hidden="true">·</span>
          <span>{formatDurationMs(total)}</span>
        </div>
      </div>

      {/* Hero full-width DAG waterfall */}
      <div
        ref={rootRef}
        className="@container/trace overflow-hidden rounded-[16px] border border-hairline bg-surface-card"
        style={
          {
            "--pad": "16px",
            "--row": "38px",
          } as React.CSSProperties
        }
      >
        {/* Time ruler */}
        <div className="relative h-8 border-b border-hairline bg-canvas-soft">
          <div className={cn(trackBox, "inset-y-0")}>
            <span className="absolute top-1/2 left-0 -translate-y-1/2 whitespace-nowrap font-mono text-[11px] text-muted-text tabular-nums">
              0 ms
            </span>
            {ticks.map((t) => (
              <span
                key={t}
                className="hidden @md/trace:inline absolute top-1/2 -translate-x-1/2 -translate-y-1/2 whitespace-nowrap font-mono text-[11px] text-muted-text tabular-nums"
                style={{ left: `${(t / total) * 100}%` }}
              >
                {formatDurationMs(t)}
              </span>
            ))}
            <span className="@md/trace:hidden absolute top-1/2 right-0 -translate-y-1/2 whitespace-nowrap font-mono text-[11px] text-muted-text tabular-nums">
              {formatDurationMs(total)}
            </span>
          </div>
        </div>

        {/* Rows */}
        <div className="relative">
          {rows.length === 0 ? (
            <p className="px-4 py-8 text-center font-sans text-[14px] text-muted-text">
              No span records were stored for this trace.
            </p>
          ) : (
            rows.map((span, idx) => (
              <SpanRow
                key={span.span_id}
                span={span}
                index={idx}
                total={total}
                selected={selectedSpan?.span_id === span.span_id}
                onSelect={(s) => setSelectedId(s.span_id)}
                register={registerRow}
              />
            ))
          )}

          {/* Vertical playhead */}
          <div className={cn(trackBox, "pointer-events-none inset-y-0 overflow-hidden")}>
            <div ref={playheadRef} className="absolute inset-y-0 w-px bg-hairline-strong" />
          </div>
        </div>

        {/* Calm matte playback bar */}
        <div className="flex items-center gap-3 border-t border-hairline bg-canvas-soft px-4 py-2.5">
          <button
            type="button"
            onClick={togglePlay}
            aria-label={playing ? "Pause replay" : "Replay trace"}
            className="grid size-8 shrink-0 cursor-pointer place-items-center rounded-full border border-hairline-strong bg-surface-strong text-ink transition-colors hover:border-ink/40"
          >
            {playing ? (
              <Pause aria-hidden="true" strokeWidth={1.5} className="size-3.5" />
            ) : (
              <Play aria-hidden="true" strokeWidth={1.5} className="size-3.5 translate-x-[0.5px]" />
            )}
          </button>

          <div
            role="slider"
            tabIndex={0}
            aria-label="Trace playback position"
            aria-valuemin={0}
            aria-valuemax={Math.round(total)}
            aria-valuenow={Math.round(total)}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId);
              scrubFrom(e.clientX, e.currentTarget);
            }}
            onPointerMove={(e) => {
              if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                scrubFrom(e.clientX, e.currentTarget);
              }
            }}
            onPointerUp={(e) => {
              if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                e.currentTarget.releasePointerCapture(e.pointerId);
              }
            }}
            onKeyDown={(e) => {
              const step = total / 40;
              if (e.key === "ArrowRight") seekRef.current(timeRef.current + step);
              else if (e.key === "ArrowLeft") seekRef.current(timeRef.current - step);
              else if (e.key === "Home") seekRef.current(0);
              else if (e.key === "End") seekRef.current(total);
              else return;
              e.preventDefault();
            }}
            className="relative flex h-6 flex-1 cursor-pointer items-center outline-none"
          >
            <div className="relative h-1 w-full overflow-hidden rounded-full bg-hairline-strong">
              <div
                ref={sliderFillRef}
                className="absolute inset-0 origin-left rounded-full bg-body-strong/80"
                style={{ transform: "scaleX(1)" }}
              />
            </div>
            <div
              ref={sliderThumbRef}
              className="pointer-events-none absolute top-1/2 left-0 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-ink"
            />
          </div>

          <button
            type="button"
            onClick={() => setSpeed((s) => (s === 0.5 ? 1 : s === 1 ? 0.25 : 0.5))}
            className="h-7 shrink-0 cursor-pointer rounded-full border border-hairline bg-transparent px-2.5 font-mono text-[11.5px] text-body tabular-nums transition-colors hover:border-hairline-strong hover:text-ink"
          >
            {speed}×
          </button>

          <span
            ref={clockRef}
            className="hidden shrink-0 font-mono text-[11.5px] text-muted-text tabular-nums sm:inline"
          >
            {(total / 1000).toFixed(2)}s / {(total / 1000).toFixed(2)}s
          </span>
        </div>
      </div>

      {/* Single calm step explanation + collapsed Technical details */}
      {selectedSpan && (
        <section
          aria-label="Selected step explanation"
          className="rounded-[16px] border border-hairline bg-surface-card p-5 sm:p-6"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2.5">
              <selectedSpan.meta.Icon
                aria-hidden="true"
                strokeWidth={1.5}
                className={cn(
                  "size-4 shrink-0",
                  selectedSpan.status === "error"
                    ? "text-semantic-error"
                    : "text-muted-text"
                )}
              />
              <h3 className="truncate font-sans text-[16px] font-medium text-ink">
                {selectedSpan.meta.label}
              </h3>
              <span className="shrink-0 font-mono text-[12.5px] text-muted-text tabular-nums">
                {formatDurationMs(selectedSpan.duration_ms)}
              </span>
            </div>

            <div className="flex items-center gap-2">
              <span className="font-mono text-[12px] text-muted-text tabular-nums">
                {selectedIndex + 1} / {rows.length}
              </span>
              <button
                type="button"
                aria-label="Previous step"
                disabled={selectedIndex <= 0}
                onClick={() => setSelectedId(rows[selectedIndex - 1]?.span_id ?? null)}
                className="grid size-8 cursor-pointer place-items-center rounded-full border border-hairline text-body transition-colors hover:border-hairline-strong hover:text-ink disabled:cursor-not-allowed disabled:opacity-35"
              >
                <ChevronLeft aria-hidden="true" strokeWidth={1.5} className="size-4" />
              </button>
              <button
                type="button"
                aria-label="Next step"
                disabled={selectedIndex >= rows.length - 1}
                onClick={() => setSelectedId(rows[selectedIndex + 1]?.span_id ?? null)}
                className="grid size-8 cursor-pointer place-items-center rounded-full border border-hairline text-body transition-colors hover:border-hairline-strong hover:text-ink disabled:cursor-not-allowed disabled:opacity-35"
              >
                <ChevronRight aria-hidden="true" strokeWidth={1.5} className="size-4" />
              </button>
            </div>
          </div>

          <p className="mt-3 max-w-[68ch] font-sans text-[15px] leading-[1.58] text-body-strong">
            {selectedSpan.meta.explanation} {selectedSpan.meta.why}
          </p>

          {(selectedSpan.root_cause || errorMessage) && selectedSpan.status === "error" && (
            <p className="mt-2 font-sans text-[13.5px] text-semantic-error">
              {selectedSpan.root_cause || errorMessage}
            </p>
          )}

          {/* Collapsed Technical details */}
          <div className="mt-4 border-t border-hairline-soft pt-3">
            <button
              type="button"
              aria-expanded={techOpen}
              onClick={() => setTechOpen((v) => !v)}
              className="inline-flex cursor-pointer select-none items-center gap-1.5 font-sans text-[13px] font-medium text-muted-text transition-colors hover:text-ink"
            >
              <span>Technical details</span>
              <ChevronDown
                aria-hidden="true"
                strokeWidth={1.5}
                className={cn(
                  "size-3.5 transition-transform duration-150",
                  techOpen && "rotate-180"
                )}
              />
            </button>

            {techOpen && (
              <div className="mt-4 space-y-4">
                <dl className="grid gap-x-8 gap-y-2.5 text-[13px] sm:grid-cols-2">
                  {[
                    ["operation", selectedSpan.operation],
                    ["component", selectedSpan.component],
                    ["trace_id", traceId],
                    ["span_id", selectedSpan.span_id],
                    ["parent_span_id", selectedSpan.parent_span_id ?? "root (null)"],
                    ["channel", channel ?? "—"],
                    ["routed_model", routedModel ?? "—"],
                    [
                      "upstream_status",
                      selectedSpan.upstream_status !== null
                        ? String(selectedSpan.upstream_status)
                        : "—",
                    ],
                    ["error_code", selectedSpan.error_code ?? "—"],
                    ["upstream_request_id", selectedSpan.upstream_request_id ?? "—"],
                  ].map(([k, v]) => (
                    <div key={k} className="flex items-baseline justify-between gap-4 border-b border-hairline-soft pb-2">
                      <dt className="font-sans text-muted-text">{k}</dt>
                      <dd
                        className={cn(
                          "min-w-0 break-all text-right font-mono text-[12px] text-ink",
                          k === "error_code" && selectedSpan.error_code && "text-semantic-error"
                        )}
                      >
                        {v}
                      </dd>
                    </div>
                  ))}
                </dl>

                {selectedSpan.attributes &&
                  Object.keys(selectedSpan.attributes).length > 0 && (
                    <pre className="overflow-x-auto rounded-[10px] border border-hairline bg-canvas p-3.5 font-mono text-[12px] leading-[1.55] text-body">
                      {JSON.stringify(selectedSpan.attributes, null, 2)}
                    </pre>
                  )}
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
