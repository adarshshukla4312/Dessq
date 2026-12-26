import { formatDurationMs } from "@/lib/dessqBrand";
import { cn } from "@/lib/utils";

export function BlockedNotice({
  verdict,
  message,
  durationMs,
}: {
  verdict: string | null | undefined;
  message: string;
  durationMs?: number;
}) {
  const isBlocked =
    verdict === "block_injection" ||
    verdict === "block_abuse" ||
    verdict === "block_output_leak";
  const isUnanswerable = verdict === "refuse_unanswerable";

  const title = isBlocked
    ? "I can't help with that request"
    : isUnanswerable
      ? "I couldn't find a matching policy"
      : "That's outside HR and IT support";

  const footer = isBlocked
    ? "Stopped by Dessq Shield"
    : isUnanswerable
      ? "Dessq Judge found no policy match"
      : "Dessq Gate kept focus on HR and IT";

  return (
    <div
      role="alert"
      className="min-w-0 rounded-[12px] border border-hairline bg-surface-card px-5 py-4"
    >
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <span
            aria-hidden="true"
            className={cn(
              "size-1.5 shrink-0 rounded-full",
              isBlocked ? "bg-semantic-error" : "bg-muted-soft"
            )}
          />
          <span className="truncate font-sans text-[14.5px] font-medium leading-snug text-ink">
            {title}
          </span>
        </div>
        {typeof durationMs === "number" && durationMs > 0 && (
          <span className="shrink-0 font-sans text-[12.5px] text-muted-text tabular-nums">
            {formatDurationMs(durationMs)}
          </span>
        )}
      </div>

      <p
        dir="auto"
        className="mt-2.5 max-w-[68ch] whitespace-pre-line break-words [overflow-wrap:anywhere] font-sans text-[14.5px] leading-[1.6] text-body-strong"
      >
        {message}
      </p>

      <p className="mt-3 border-t border-hairline-soft pt-2.5 font-sans text-[12.5px] text-muted-text">
        {footer}
      </p>
    </div>
  );
}
