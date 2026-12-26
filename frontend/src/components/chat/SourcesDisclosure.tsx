import * as React from "react";
import { BookOpen, ChevronDown } from "lucide-react";
import type { ApiCitation } from "@/lib/api";
import { formatCountLabel } from "@/lib/dessqBrand";
import { cn } from "@/lib/utils";

export function SourcesDisclosure({
  citations,
  highlightedCitation,
  onClearHighlight,
}: {
  citations: ApiCitation[];
  highlightedCitation?: string | null;
  onClearHighlight?: () => void;
}) {
  const [open, setOpen] = React.useState(false);

  React.useEffect(() => {
    if (highlightedCitation) setOpen(true);
  }, [highlightedCitation]);

  if (citations.length === 0) return null;

  return (
    <div className="pt-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          setOpen((v) => !v);
          if (open) onClearHighlight?.();
        }}
        className="inline-flex h-8 cursor-pointer select-none touch-manipulation items-center gap-1.5 rounded-full border border-hairline bg-surface-card px-3 font-sans text-[12.5px] font-medium text-body transition-colors duration-150 hover:border-hairline-strong hover:text-ink"
      >
        <BookOpen aria-hidden="true" strokeWidth={1.5} className="size-3.5 text-muted-text" />
        <span>{formatCountLabel(citations.length, "source", "sources")}</span>
        <ChevronDown
          aria-hidden="true"
          strokeWidth={1.5}
          className={cn(
            "size-3.5 text-muted-text transition-transform duration-150",
            open && "rotate-180"
          )}
        />
      </button>

      {open && (
        <ul className="mt-2.5 divide-y divide-hairline overflow-hidden rounded-[12px] border border-hairline bg-surface-card">
          {citations.map((c, idx) => {
            const key = c.citation || `${c.doc_id}-${c.section_code}-${idx}`;
            const isHighlighted = highlightedCitation === c.citation;
            const score =
              typeof c.rerank_score === "number"
                ? c.rerank_score
                : typeof c.cosine_similarity === "number"
                  ? c.cosine_similarity
                  : null;
            return (
              <li
                key={key}
                className={cn(
                  "px-4 py-3 transition-colors duration-150",
                  isHighlighted && "bg-surface-strong"
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="shrink-0 rounded-full bg-surface-strong px-2 py-0.5 font-mono text-[11.5px] font-medium text-ink">
                      {c.doc_id} {c.section_code}
                    </span>
                    <span className="truncate font-sans text-[13px] font-medium text-ink">
                      {c.title || c.section_heading || "Policy reference"}
                    </span>
                  </div>
                  {score !== null && (
                    <span className="shrink-0 font-mono text-[11.5px] text-muted-text tabular-nums">
                      {Math.round(score * 100)}% match
                    </span>
                  )}
                </div>
                {c.section_heading && c.title && (
                  <p className="mt-1 font-sans text-[12.5px] text-muted-text">
                    {c.section_heading}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
