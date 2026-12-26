import * as React from "react";
import { RefreshCw, Search, Ticket } from "lucide-react";
import { fetchTickets, type ApiTicket } from "@/lib/api";
import { formatRelativeTime } from "@/lib/dessqBrand";
import { cn } from "@/lib/utils";

function sentenceCase(val: string | null | undefined): string {
  if (!val) return "";
  const lower = val.trim().replace(/_/g, " ").toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

export function TicketsView({
  highlightTicketId,
  onInspectTrace,
}: {
  highlightTicketId?: string | null;
  onInspectTrace: (traceId: string) => void;
}) {
  const [tickets, setTickets] = React.useState<ApiTicket[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [filter, setFilter] = React.useState<"ALL" | "HR" | "IT">("ALL");
  const [query, setQuery] = React.useState("");
  const [selectedId, setSelectedId] = React.useState<string | null>(highlightTicketId ?? null);

  const load = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchTickets({ limit: 100 });
      setTickets(res.tickets);
      if (highlightTicketId) {
        setSelectedId(highlightTicketId);
      } else if (!selectedId && res.tickets[0]) {
        setSelectedId(res.tickets[0].ticket_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load tickets.");
    } finally {
      setLoading(false);
    }
  }, [highlightTicketId, selectedId]);

  React.useEffect(() => {
    void load();
  }, [load]);

  const filtered = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    return tickets.filter((t) => {
      if (filter !== "ALL" && t.category.toUpperCase() !== filter) return false;
      if (!q) return true;
      return (
        t.ticket_id.toLowerCase().includes(q) ||
        t.employee_id.toLowerCase().includes(q) ||
        t.subject.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q)
      );
    });
  }, [tickets, filter, query]);

  const active =
    filtered.find((t) => t.ticket_id === selectedId) ?? filtered[0] ?? null;

  return (
    <div className="mx-auto max-w-[1200px] px-4 py-8 sm:px-6 sm:py-12">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-[36px] leading-[1.12] tracking-[-0.02em] text-ink sm:text-[44px]">
            Tickets
          </h1>
          <p className="mt-2 font-sans text-[15px] text-body">
            Open HR and IT requests logged through Dessq Desk.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-full border border-hairline bg-transparent px-3.5 font-sans text-[13px] font-medium text-body transition-colors hover:border-hairline-strong hover:text-ink"
        >
          <RefreshCw aria-hidden="true" strokeWidth={1.5} className={cn("size-3.5", loading && "animate-spin motion-reduce:animate-none")} />
          <span>Refresh</span>
        </button>
      </div>

      {/* Filters */}
      <div className="mt-6 flex flex-wrap items-center gap-3">
        <div className="relative min-w-[220px] flex-1 max-w-[360px]">
          <Search
            aria-hidden="true"
            strokeWidth={1.5}
            className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-muted-text"
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search ticket ID, employee, or subject…"
            className="h-10 w-full rounded-full border border-hairline bg-surface-card pr-4 pl-10 font-sans text-[14px] text-ink placeholder:text-muted-text focus:border-ink/40 focus:outline-none"
          />
        </div>

        <div className="inline-flex items-center gap-1 rounded-full border border-hairline bg-surface-card p-1">
          {(["ALL", "HR", "IT"] as const).map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setFilter(cat)}
              className={cn(
                "h-7 cursor-pointer rounded-full px-3 font-sans text-[12.5px] font-medium transition-colors",
                filter === cat ? "bg-surface-strong text-ink" : "text-body hover:text-ink"
              )}
            >
              {cat === "ALL" ? "All" : cat}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div role="alert" className="mt-6 rounded-[12px] border border-hairline bg-surface-card px-5 py-4 text-[14px] text-body">
          {error}
        </div>
      )}

      {loading && tickets.length === 0 ? (
        <p className="mt-10 font-sans text-[14px] text-muted-text">Loading tickets…</p>
      ) : filtered.length === 0 ? (
        <div className="mt-8 rounded-[16px] border border-hairline bg-surface-card px-6 py-12 text-center">
          <Ticket aria-hidden="true" strokeWidth={1.5} className="mx-auto size-5 text-muted-text" />
          <p className="mt-3 font-sans text-[15px] text-ink">No matching tickets</p>
          <p className="mt-1 font-sans text-[13.5px] text-muted-text">
            Try clearing your filter or ask Dessq in Chat to open a new request.
          </p>
        </div>
      ) : (
        <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
          <ul className="divide-y divide-hairline overflow-hidden rounded-[16px] border border-hairline bg-surface-card">
            {filtered.map((t) => {
              const selected = active?.ticket_id === t.ticket_id;
              return (
                <li key={t.ticket_id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(t.ticket_id)}
                    className={cn(
                      "w-full cursor-pointer px-5 py-4 text-left transition-colors hover:bg-canvas-soft",
                      selected && "bg-surface-strong"
                    )}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <code className="shrink-0 font-mono text-[12.5px] font-medium text-ink">
                          {t.ticket_id}
                        </code>
                        <span className="truncate font-sans text-[12.5px] text-muted-text">
                          {t.category} · {sentenceCase(t.priority)} · {t.employee_id}
                        </span>
                      </div>
                      <span className="shrink-0 font-sans text-[12.5px] text-muted-text">
                        {sentenceCase(t.status)}
                      </span>
                    </div>
                    <p className="mt-1.5 break-words [overflow-wrap:anywhere] font-sans text-[14.5px] font-medium text-ink">
                      {t.subject}
                    </p>
                  </button>
                </li>
              );
            })}
          </ul>

          {active && (
            <aside className="h-fit rounded-[16px] border border-hairline bg-surface-card p-6">
              <div className="flex items-center justify-between gap-3">
                <code className="font-mono text-[13px] font-medium text-ink">
                  {active.ticket_id}
                </code>
                <span className="font-sans text-[13px] text-muted-text">
                  {sentenceCase(active.status)}
                </span>
              </div>

              <h2 className="mt-3 break-words [overflow-wrap:anywhere] font-sans text-[17px] font-medium leading-snug text-ink">
                {active.subject}
              </h2>
              <p className="mt-2.5 break-words [overflow-wrap:anywhere] font-sans text-[14.5px] leading-[1.6] text-body">
                {active.description}
              </p>

              <dl className="mt-5 space-y-2.5 border-t border-hairline-soft pt-4 text-[13px]">
                <div className="flex justify-between gap-4">
                  <dt className="text-muted-text">Employee</dt>
                  <dd className="font-mono text-ink">{active.employee_id}</dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-muted-text">Team</dt>
                  <dd className="text-ink">{active.category}</dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-muted-text">Priority</dt>
                  <dd className="text-ink">{sentenceCase(active.priority)}</dd>
                </div>
                {active.created_at && (
                  <div className="flex justify-between gap-4">
                    <dt className="text-muted-text">Created</dt>
                    <dd className="text-ink">{formatRelativeTime(active.created_at)}</dd>
                  </div>
                )}
              </dl>

              {active.trace_id && (
                <button
                  type="button"
                  onClick={() => onInspectTrace(active.trace_id!)}
                  className="mt-5 inline-flex h-9 w-full cursor-pointer items-center justify-center rounded-full border border-hairline-strong bg-transparent px-4 font-sans text-[13px] font-medium text-ink transition-colors hover:bg-surface-strong"
                >
                  Inspect linked trace →
                </button>
              )}
            </aside>
          )}
        </div>
      )}
    </div>
  );
}
