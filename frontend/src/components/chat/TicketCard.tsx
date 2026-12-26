import { Ticket } from "lucide-react";
import type { ApiTicket } from "@/lib/api";

function formatSentenceCase(value: string | undefined | null): string {
  if (!value) return "Open";
  const lower = value.trim().toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

/**
 * Calm hairline ticket card — zero green dots, zero uppercase priority pills, zero DB footer.
 */
export function TicketCard({
  ticket,
  onOpen,
}: {
  ticket: ApiTicket;
  onOpen?: (ticket: ApiTicket) => void;
}) {
  const category = ticket.category === "HR" ? "HR" : "IT";
  const priority = formatSentenceCase(ticket.priority);

  return (
    <div className="min-w-0 rounded-[12px] border border-hairline bg-surface-card px-4 py-3.5 transition-colors duration-150 hover:border-hairline-strong">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <Ticket
            aria-hidden="true"
            strokeWidth={1.5}
            className="size-3.5 shrink-0 text-muted-text"
          />
          <code className="font-mono text-[12.5px] font-medium text-ink">
            {ticket.ticket_id}
          </code>
          <span className="truncate font-sans text-[12.5px] text-muted-text">
            {category} · {priority}
          </span>
        </div>
        <span className="shrink-0 font-sans text-[12.5px] text-muted-text">
          {formatSentenceCase(ticket.status)}
        </span>
      </div>

      <p
        dir="auto"
        className="mt-1.5 break-words [overflow-wrap:anywhere] font-sans text-[14px] font-medium leading-snug text-ink"
      >
        {ticket.subject}
      </p>

      {ticket.description && (
        <p
          dir="auto"
          className="mt-1 line-clamp-2 break-words [overflow-wrap:anywhere] font-sans text-[13px] leading-[1.5] text-body"
        >
          {ticket.description}
        </p>
      )}

      {onOpen && (
        <button
          type="button"
          onClick={() => onOpen(ticket)}
          className="mt-2.5 cursor-pointer font-sans text-[12.5px] font-medium text-body transition-colors hover:text-ink"
        >
          View in Tickets →
        </button>
      )}
    </div>
  );
}
