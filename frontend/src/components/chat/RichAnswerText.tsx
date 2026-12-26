import * as React from "react";
import type { ApiCitation } from "@/lib/api";

const INLINE_TOKEN_RE =
  /(\*\*[^*\n]+\*\*|\*[^*\n]+\*|\[(?:HR|IT)-\d{3}\s§\d+\.\d+\]|\[REDACTED_(?:EMAIL|PHONE|ADDRESS|GOV_ID|FINANCIAL)\]|\b(?:E\d{3,5}|DSQ-\d{4}-\d{4,7}|AST-\d{4}|ACTIVE)\b)/g;

const RAW_TOOL_TAG_RE = /\s*\[(?:get_|list_|run_|create_|search_)[a-z0-9_]+\]/g;

function renderInlineTokens(
  text: string,
  citations: ApiCitation[],
  onSelectCitation?: (citation: ApiCitation) => void
): React.ReactNode {
  const cleaned = text.replace(RAW_TOOL_TAG_RE, "");
  const parts = cleaned.split(INLINE_TOKEN_RE);

  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={`${idx}-b`} className="font-semibold text-ink">
          {renderInlineTokens(part.slice(2, -2), citations, onSelectCitation)}
        </strong>
      );
    }

    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return (
        <em key={`${idx}-i`} className="italic text-body">
          {renderInlineTokens(part.slice(1, -1), citations, onSelectCitation)}
        </em>
      );
    }

    if (/^\[(?:HR|IT)-\d{3}\s§\d+\.\d+\]$/.test(part)) {
      const code = part.slice(1, -1);
      const match = citations.find(
        (c) => c.citation === part || `${c.doc_id} ${c.section_code}` === code
      );
      if (match && onSelectCitation) {
        return (
          <button
            key={`${idx}-${part}`}
            type="button"
            onClick={() => onSelectCitation(match)}
            className="mx-0.5 inline-flex cursor-pointer select-none touch-manipulation items-center rounded-full border border-hairline-strong bg-surface-strong px-2 py-0 font-mono text-[12px] font-medium leading-[1.45] text-ink transition-[background-color,border-color,transform] duration-150 hover:border-ink hover:bg-surface-card active:scale-[0.97]"
          >
            {code}
          </button>
        );
      }
      return (
        <span
          key={`${idx}-${part}`}
          className="mx-0.5 inline-flex items-center rounded-full border border-hairline-strong bg-surface-strong px-2 py-0 font-mono text-[12px] leading-[1.45] text-body-strong"
        >
          {code}
        </span>
      );
    }

    if (/^\[REDACTED_[A-Z_]+\]$/.test(part)) {
      return (
        <span
          key={`${idx}-${part}`}
          title="Masked by Dessq Redact"
          className="mx-0.5 inline-flex items-center rounded-[6px] border border-hairline-strong bg-surface-strong px-1.5 py-0 font-mono text-[12px] leading-[1.45] text-body-strong"
        >
          {part}
        </span>
      );
    }

    if (/^(?:E\d{3,5}|DSQ-\d{4}-\d{4,7}|AST-\d{4}|ACTIVE)$/.test(part)) {
      return (
        <code
          key={`${idx}-${part}`}
          className="rounded-[4px] border border-hairline bg-surface-card px-1 py-0.5 font-mono text-[13px] font-medium text-ink"
        >
          {part}
        </code>
      );
    }

    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

/**
 * Pure-React structured answer renderer (never uses raw HTML injection).
 * Handles mixed paragraphs, `- ` / `• ` bullet lists, **bold**, *italic*,
 * policy citation pills, redaction markers, and operational IDs cleanly.
 */
export function RichAnswerText({
  text,
  citations,
  onSelectCitation,
}: {
  text: string;
  citations: ApiCitation[];
  onSelectCitation?: (citation: ApiCitation) => void;
}) {
  const rawLines = text.split(/\r?\n/);
  const segments: Array<
    { kind: "p"; lines: string[] } | { kind: "ul"; items: string[] }
  > = [];

  for (const raw of rawLines) {
    const trimmed = raw.trim();
    if (!trimmed) {
      // Blank line closes current segment so adjacent paragraphs stay separated
      const last = segments[segments.length - 1];
      if (!last || last.kind !== "p" || last.lines.length > 0) {
        segments.push({ kind: "p", lines: [] });
      }
      continue;
    }

    const isBullet = trimmed.startsWith("- ") || trimmed.startsWith("• ");
    const last = segments[segments.length - 1];
    if (isBullet) {
      const item = trimmed.replace(/^[-•]\s+/, "");
      if (last && last.kind === "ul") {
        last.items.push(item);
      } else {
        segments.push({ kind: "ul", items: [item] });
      }
    } else if (last && last.kind === "p") {
      last.lines.push(trimmed);
    } else {
      segments.push({ kind: "p", lines: [trimmed] });
    }
  }

  const cleanSegments = segments.filter((s) =>
    s.kind === "p" ? s.lines.length > 0 : s.items.length > 0
  );

  return (
    <div className="space-y-2.5 break-words [overflow-wrap:anywhere] text-[15px] text-ink">
      {cleanSegments.map((seg, sIdx) => {
        if (seg.kind === "ul") {
          return (
            <ul key={sIdx} className="space-y-1.5 pl-0">
              {seg.items.map((item, lIdx) => (
                <li key={lIdx} className="flex items-start gap-2.5">
                  <span
                    aria-hidden="true"
                    className="mt-[0.62em] size-1 shrink-0 rounded-full bg-muted-soft"
                  />
                  <span dir="auto" className="min-w-0 flex-1 leading-[1.55]">
                    {renderInlineTokens(item, citations, onSelectCitation)}
                  </span>
                </li>
              ))}
            </ul>
          );
        }

        return (
          <p key={sIdx} dir="auto" className="whitespace-pre-line leading-[1.58]">
            {renderInlineTokens(seg.lines.join("\n"), citations, onSelectCitation)}
          </p>
        );
      })}
    </div>
  );
}
