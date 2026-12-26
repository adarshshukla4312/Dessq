import type { ComponentType } from "react";
import {
  Archive,
  BookOpen,
  Cpu,
  Database,
  EyeOff,
  Filter,
  GitBranch,
  Inbox,
  Layers,
  Mic,
  Scale,
  Shield,
  Split,
  Ticket,
  Volume2,
} from "lucide-react";
import type { ApiSpan } from "@/lib/api";

export type StageIconComponent = ComponentType<{
  className?: string;
  strokeWidth?: number;
  "aria-hidden"?: boolean | "true" | "false";
}>;

export interface BrandedSpanMeta {
  label: string;
  liveCaption: string;
  group: string;
  kind: "agent" | "model" | "tool" | "io";
  Icon: StageIconComponent;
  shortMeta: string;
  explanation: string;
  why: string;
}

export function formatDurationMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return "0 ms";
  if (ms < 0) return "0 ms";
  if (ms >= 10_000) return `${(ms / 1000).toFixed(1)}s`;
  if (ms >= 1_000) return `${(ms / 1000).toFixed(2)}s`;
  return `${Math.round(ms)} ms`;
}

export function formatCountLabel(count: number, singular: string, plural: string): string {
  return `${count.toLocaleString("en-US")} ${count === 1 ? singular : plural}`;
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const time = Date.parse(iso);
  if (Number.isNaN(time)) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - time) / 1000));
  if (diffSec < 45) return "Just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return new Date(time).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
  });
}

export function brandModelName(model: string | null | undefined): string | null {
  if (!model) return null;
  const lower = model.toLowerCase();
  if (lower.includes("conversations") || lower.includes("fast")) return "Dessq Fast";
  if (lower.includes("deepseek") || lower === "sarvam-105b" || lower.includes("complex")) {
    return "Dessq Deep";
  }
  return "Dessq Model";
}

function mcpToolLabel(operation: string): { label: string; shortMeta: string; explanation: string } {
  const lower = operation.toLowerCase();
  if (lower.includes("leave_balance")) {
    return {
      label: "Dessq Vault · Leave",
      shortMeta: "Leave balance",
      explanation: "Read leave days from the employee directory with read-only access.",
    };
  }
  if (lower.includes("profile")) {
    return {
      label: "Dessq Vault · Profile",
      shortMeta: "Profile lookup",
      explanation: "Read the employee profile record with read-only database access.",
    };
  }
  if (lower.includes("it_assets") || lower.includes("assets")) {
    return {
      label: "Dessq Vault · Assets",
      shortMeta: "Assigned gear",
      explanation: "Read laptops and hardware assigned to this employee.",
    };
  }
  if (lower.includes("tickets")) {
    return {
      label: "Dessq Vault · Tickets",
      shortMeta: "Ticket history",
      explanation: "Checked existing helpdesk tickets for this employee.",
    };
  }
  if (lower.includes("directory")) {
    return {
      label: "Dessq Vault · Directory",
      shortMeta: "Team directory",
      explanation: "Read department directory details from read-only records.",
    };
  }
  return {
    label: "Dessq Vault",
    shortMeta: "Record lookup",
    explanation: "Ran a read-only lookup against the HR and IT database.",
  };
}

function summarizeShortMeta(span: ApiSpan, fallback: string): string {
  if (span.status === "error") return "Stopped";
  const attrs = span.attributes ?? {};
  if (span.component === "guardrail.input.prompt_guard") {
    return attrs.blocked === true ? "Blocked" : "Safe";
  }
  if (span.component === "guardrail.input.decision") {
    const verdict = typeof attrs.verdict === "string" ? attrs.verdict : "";
    if (verdict.includes("block")) return "Blocked";
    if (verdict.includes("out_of_scope")) return "Out of scope";
    if (attrs.complexity_tier === "complex") return "Deep route";
    if (attrs.complexity_tier === "simple") return "Fast route";
  }
  if (span.component === "rag.pgvector") {
    const count = attrs.result_count ?? attrs.chunks ?? attrs.count;
    if (typeof count === "number") return formatCountLabel(count, "match", "matches");
  }
  if (span.component === "guardrail.retrieval.decision") {
    const kept = attrs.kept_chunks ?? attrs.kept;
    if (typeof kept === "number") return `${kept} kept`;
    if (attrs.answerable === false) return "No match";
  }
  if (span.component === "guardrail.output.pii_ner") {
    const count = attrs.redactions ?? attrs.redaction_count;
    if (typeof count === "number") return count > 0 ? `${count} masked` : "Clean";
  }
  if (span.component === "guardrail.output.decision") {
    if (attrs.passed === false || attrs.audit_passed === false) return "Flagged";
    return "Verified";
  }
  if (span.component === "ticket.service" && typeof attrs.ticket_id === "string") {
    return attrs.ticket_id;
  }
  if (span.component === "voice.stt.deepgram" && typeof attrs.confidence === "number") {
    return `${Math.round(attrs.confidence * 100)}% clear`;
  }
  return fallback;
}

/**
 * Maps every real Dessq backend (component, operation) pair to a calm, branded
 * primary label, crisp Lucide icon, and plain humanized 2-sentence explanation.
 * Technical names stay tucked inside the collapsed Technical details drawer.
 */
export function describeSpan(span: ApiSpan): BrandedSpanMeta {
  const c = span.component;
  const op = span.operation;

  switch (c) {
    case "api.gateway":
      return {
        label: "Dessq Intake",
        liveCaption: "Receiving your question…",
        group: "Intake",
        kind: "io",
        Icon: Inbox,
        shortMeta: summarizeShortMeta(span, op.includes("voice") ? "Voice turn" : "Received"),
        explanation: op.includes("voice")
          ? "Received your spoken question and started a tracked voice session."
          : "Received your message and started a tracked helpdesk request.",
        why: "Every request gets its own trace so each decision stays transparent.",
      };
    case "agent.langgraph":
      return {
        label: "Dessq Flow",
        liveCaption: "Coordinating steps…",
        group: "Flow",
        kind: "agent",
        Icon: GitBranch,
        shortMeta: summarizeShortMeta(span, "Completed"),
        explanation: "Coordinated the safety checks, policy lookups, and final reply.",
        why: "A single workflow keeps text and voice answers consistent.",
      };
    case "guardrail.input.prompt_guard": {
      const blocked = span.status === "error" || span.attributes?.blocked === true;
      return {
        label: "Dessq Shield",
        liveCaption: "Checking Dessq Shield…",
        group: "Safety",
        kind: "tool",
        Icon: Shield,
        shortMeta: blocked ? "Blocked" : "Safe",
        explanation: blocked
          ? "Caught an attempt to bypass helpdesk rules and stopped the request before any lookup ran."
          : "Checked your message for unsafe instructions before continuing.",
        why: "Fast local screening keeps bad requests from touching records or models.",
      };
    }
    case "guardrail.input.decision":
      return {
        label: "Dessq Gate",
        liveCaption: "Checking Dessq Gate…",
        group: "Routing",
        kind: "model",
        Icon: Split,
        shortMeta: summarizeShortMeta(span, "In scope"),
        explanation: "Confirmed this request belongs in HR or IT helpdesk and picked the right path.",
        why: "Simple lookups take the fast lane; multi-step questions get deeper reasoning.",
      };
    case "rag.embedder":
      return {
        label: "Dessq Index",
        liveCaption: "Indexing question…",
        group: "Memory",
        kind: "model",
        Icon: Layers,
        shortMeta: summarizeShortMeta(span, op.includes("doc") ? "Documents" : "Indexed"),
        explanation: op.includes("doc")
          ? "Prepared policy documents so employees can search them by meaning."
          : "Converted your question into a searchable signal for policy lookup.",
        why: "Meaning-based search finds the right rule even when wording differs.",
      };
    case "rag.pgvector":
      return {
        label: "Dessq Memory",
        liveCaption: "Searching Dessq Memory…",
        group: "Memory",
        kind: "tool",
        Icon: BookOpen,
        shortMeta: summarizeShortMeta(span, op.includes("ingest") ? "Updated" : "Searched"),
        explanation: op.includes("ingest")
          ? "Stored policy sections in Dessq's searchable handbook."
          : "Searched HR and IT policies for sections matching your question.",
        why: "Blending meaning and exact keywords keeps citations accurate.",
      };
    case "guardrail.retrieval.decision":
      return {
        label: "Dessq Judge",
        liveCaption: "Checking policy match…",
        group: "Memory",
        kind: "model",
        Icon: Scale,
        shortMeta: summarizeShortMeta(span, "Ranked"),
        explanation: "Scored matching policy excerpts to confirm they actually answer your question.",
        why: "Weak matches stop early so Dessq never guesses a policy.",
      };
    case "guardrail.tool.decision":
      return {
        label: "Dessq Tool Gate",
        liveCaption: "Checking record access…",
        group: "Safety",
        kind: "tool",
        Icon: Filter,
        shortMeta: summarizeShortMeta(span, "Approved"),
        explanation: "Verified the requested record lookup is safe and within scope.",
        why: "Every database or ticket call is checked before it runs.",
      };
    case "mcp.client":
    case "mcp.server.postgres":
    case "db.postgres": {
      const tool = mcpToolLabel(op);
      return {
        label: tool.label,
        liveCaption: "Reading Dessq Vault…",
        group: "Records",
        kind: "tool",
        Icon: Database,
        shortMeta: summarizeShortMeta(span, tool.shortMeta),
        explanation: tool.explanation,
        why: "Dessq Vault only has read-only access to employee records.",
      };
    }
    case "agent.llm.sarvam": {
      const isDeep =
        op.toLowerCase().includes("deepseek") ||
        op.toLowerCase() === "invoke_sarvam-105b" ||
        op.toLowerCase().includes("complex");
      return {
        label: isDeep ? "Dessq Deep" : "Dessq Fast",
        liveCaption: isDeep ? "Writing with Dessq Deep…" : "Writing with Dessq Fast…",
        group: "Answer",
        kind: "model",
        Icon: Cpu,
        shortMeta: summarizeShortMeta(span, "Drafted"),
        explanation: isDeep
          ? "Combined policy rules and employee records into one structured answer."
          : "Drafted a short, direct answer using only verified facts.",
        why: isDeep
          ? "Complex questions use deeper reasoning to connect multiple steps."
          : "Straightforward questions stay quick and concise.",
      };
    }
    case "guardrail.output.pii_ner":
      return {
        label: "Dessq Redact",
        liveCaption: "Checking privacy…",
        group: "Privacy",
        kind: "tool",
        Icon: EyeOff,
        shortMeta: summarizeShortMeta(span, "Clean"),
        explanation: "Scanned the draft reply to mask personal details while keeping work IDs intact.",
        why: "Phone numbers, emails, addresses, and IDs stay protected automatically.",
      };
    case "guardrail.output.decision":
      return {
        label: "Dessq Redact · Review",
        liveCaption: "Reviewing final reply…",
        group: "Privacy",
        kind: "model",
        Icon: EyeOff,
        shortMeta: summarizeShortMeta(span, "Verified"),
        explanation: "Double-checked the reply for leftover personal details or internal leaks.",
        why: "A second privacy check catches anything missed on the first pass.",
      };
    case "ticket.service":
    case "ticket.monday":
      return {
        label: "Dessq Desk",
        liveCaption: "Opening ticket…",
        group: "Desk",
        kind: "tool",
        Icon: Ticket,
        shortMeta: summarizeShortMeta(span, "Saved"),
        explanation: "Saved a support ticket linked directly to this request.",
        why: "Issues requiring follow-up stay tracked until resolved.",
      };
    case "voice.archive":
      return {
        label: "Dessq Archive",
        liveCaption: op.includes("in") ? "Saving voice note…" : "Archiving reply…",
        group: "Voice",
        kind: "io",
        Icon: Archive,
        shortMeta: summarizeShortMeta(span, op.includes("in") ? "Saved input" : "Saved reply"),
        explanation: op.includes("in")
          ? "Saved your voice clip before transcribing it."
          : "Saved the spoken reply for playback and quality checks.",
        why: "Archived clips let the team verify transcription accuracy over time.",
      };
    case "voice.stt.deepgram":
      return {
        label: "Dessq Ear",
        liveCaption: "Listening with Dessq Ear…",
        group: "Voice",
        kind: "model",
        Icon: Mic,
        shortMeta: summarizeShortMeta(span, "Transcribed"),
        explanation: "Turned your spoken question into text for the helpdesk.",
        why: "Spoken questions follow the exact same safety rules as typed ones.",
      };
    case "voice.tts.deepgram":
      return {
        label: "Dessq Voice",
        liveCaption: "Preparing spoken reply…",
        group: "Voice",
        kind: "model",
        Icon: Volume2,
        shortMeta: summarizeShortMeta(span, "Audio ready"),
        explanation: "Read the verified reply aloud into smooth, natural speech.",
        why: "Only the final checked answer is ever turned into audio.",
      };
    default:
      return {
        label: "Dessq Step",
        liveCaption: "Working on your request…",
        group: "System",
        kind: "tool",
        Icon: Layers,
        shortMeta: summarizeShortMeta(span, "Done"),
        explanation: "Completed an internal helpdesk processing step.",
        why: "Tracked for transparency and debugging.",
      };
  }
}

export interface LaidApiSpan extends ApiSpan {
  start_offset_ms: number;
  end_offset_ms: number;
  depth: number;
  meta: BrandedSpanMeta;
}

/**
 * Computes normalized waterfall start/end offsets from real ISO timestamps
 * (`started_at`/`ended_at`) and lays spans out in parent-child DFS order.
 */
export function layoutApiSpans(spans: ApiSpan[]): {
  rows: LaidApiSpan[];
  totalMs: number;
} {
  if (spans.length === 0) return { rows: [], totalMs: 1 };

  const parsed = spans.map((s) => {
    const startMs = Date.parse(s.started_at);
    const endMs = Date.parse(s.ended_at);
    const hasTimes = Number.isFinite(startMs) && Number.isFinite(endMs);
    return {
      span: s,
      startMs: hasTimes ? startMs : 0,
      endMs: hasTimes ? Math.max(startMs, endMs) : Math.max(0, s.duration_ms || 0),
    };
  });

  const minStart = Math.min(...parsed.map((p) => p.startMs));
  const withOffsets = parsed.map((p) => {
    const start_offset_ms = Math.max(0, p.startMs - minStart);
    const dur = Math.max(p.span.duration_ms || 0, p.endMs - p.startMs);
    return {
      ...p.span,
      start_offset_ms,
      end_offset_ms: start_offset_ms + dur,
      meta: describeSpan(p.span),
    };
  });

  const children = new Map<string, typeof withOffsets>();
  const ids = new Set(withOffsets.map((s) => s.span_id));
  for (const s of withOffsets) {
    const key =
      s.parent_span_id && s.parent_span_id !== s.span_id && ids.has(s.parent_span_id)
        ? s.parent_span_id
        : "";
    const list = children.get(key);
    if (list) list.push(s);
    else children.set(key, [s]);
  }

  const out: LaidApiSpan[] = [];
  const seen = new Set<string>();
  const walk = (parent: string, depth: number) => {
    const kids = (children.get(parent) ?? [])
      .slice()
      .sort((a, b) => a.start_offset_ms - b.start_offset_ms);
    for (const kid of kids) {
      if (seen.has(kid.span_id)) continue;
      seen.add(kid.span_id);
      out.push({ ...kid, depth });
      walk(kid.span_id, depth + 1);
    }
  };
  walk("", 0);
  for (const s of withOffsets) {
    if (!seen.has(s.span_id)) {
      out.push({ ...s, depth: 0 });
    }
  }

  const totalMs = Math.max(
    1,
    out.reduce((max, s) => Math.max(max, s.end_offset_ms), 0)
  );
  return { rows: out, totalMs };
}

export function humanTraceStatus(status: string | null | undefined): string {
  switch (status) {
    case "ok":
      return "Completed";
    case "blocked":
      return "Blocked";
    case "refused":
      return "Not answered";
    case "error":
      return "Failed";
    case "in_progress":
      return "Running";
    default:
      return "Done";
  }
}

export function humanVerdictSummary(
  status: string | null | undefined,
  verdict: string | null | undefined,
  queryPreview: string | null | undefined
): string {
  if (status === "blocked") {
    return "Stopped a request that tried to bypass helpdesk rules.";
  }
  if (verdict === "refuse_out_of_scope") {
    return "Politely declined a question outside HR and IT support.";
  }
  if (verdict === "refuse_unanswerable") {
    return "No matching policy was found, so Dessq avoided guessing.";
  }
  if (status === "error") {
    return "A processing step failed before finishing the reply.";
  }
  if (queryPreview && !queryPreview.startsWith("[voice upload:")) {
    const clean = queryPreview.trim();
    return clean.length > 96 ? `${clean.slice(0, 94).trim()}…` : clean;
  }
  return "Completed your helpdesk request with verified steps.";
}
