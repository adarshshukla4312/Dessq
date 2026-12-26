import * as React from "react";
import {
  ArrowUp,
  GitBranch,
  Loader2,
  Mic,
  Plus,
  Square,
  Volume2,
} from "lucide-react";
import { DessqMascotMark } from "@/components/brand/DessqLogo";
import { BlockedNotice } from "@/components/chat/BlockedNotice";
import { ReasoningDisclosure } from "@/components/chat/ReasoningDisclosure";
import { RichAnswerText } from "@/components/chat/RichAnswerText";
import { SourcesDisclosure } from "@/components/chat/SourcesDisclosure";
import { TicketCard } from "@/components/chat/TicketCard";
const VoiceSpotlight = React.lazy(() =>
  import("@/components/chat/VoiceSpotlight").then((m) => ({
    default: m.VoiceSpotlight,
  }))
);
import {
  sendChatMessage,
  type ApiCitation,
  type ApiSpan,
  type ApiTicket,
  type ChatResponse,
  type VoiceTurnResponse,
} from "@/lib/api";
import { brandModelName, formatCountLabel } from "@/lib/dessqBrand";
import { useDessqSpeech } from "@/lib/speech";
import { cn } from "@/lib/utils";

export interface ChatTurn {
  id: string;
  userText: string;
  channel: "text" | "voice";
  status: string;
  answer: string;
  traceId: string | null;
  routedModel: string | null;
  guardrailVerdict: string | null;
  citations: ApiCitation[];
  tickets: ApiTicket[];
  redactionCount: number;
  spans: ApiSpan[];
  durationMs: number;
  sttConfidence?: number;
  audioUrl?: string | null;
  errorMessage?: string;
}

const HISTORY_STORAGE_KEY = "dessq-chat-history-v1";

const STARTER_PROMPTS = [
  "How many annual leave days carry forward?",
  "How many leave days does E102 have left?",
  "My WireGuard VPN keeps dropping — how do I fix it?",
  "What hardware is assigned to E105?",
];

function computeTotalDuration(spans: ApiSpan[]): number {
  const gateway = spans.find((s) => s.component === "api.gateway");
  if (gateway && gateway.duration_ms > 0) return gateway.duration_ms;
  const graph = spans.find((s) => s.component === "agent.langgraph");
  if (graph && graph.duration_ms > 0) return graph.duration_ms;
  return spans.reduce((max, s) => Math.max(max, s.duration_ms || 0), 0);
}

function readStoredTurns(): ChatTurn[] {
  try {
    const raw = localStorage.getItem(HISTORY_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as ChatTurn[]).slice(-30) : [];
  } catch {
    return [];
  }
}

function turnFromChatResponse(
  id: string,
  userText: string,
  channel: "text" | "voice",
  res: ChatResponse,
  extra?: Partial<ChatTurn>
): ChatTurn {
  return {
    id,
    userText,
    channel,
    status: res.status,
    answer: res.answer,
    traceId: res.trace_id,
    routedModel: res.routed_model,
    guardrailVerdict: res.guardrail_verdict,
    citations: res.citations ?? [],
    tickets: res.tickets_created ?? [],
    redactionCount: Array.isArray(res.pii_redactions) ? res.pii_redactions.length : 0,
    spans: res.spans ?? [],
    durationMs: computeTotalDuration(res.spans ?? []),
    ...extra,
  };
}

export function ChatView({
  sessionId,
  onNewChat,
  onInspectTrace,
  onOpenTickets,
}: {
  sessionId: string;
  onNewChat: () => void;
  onInspectTrace: (traceId: string, fallback?: ChatTurn) => void;
  onOpenTickets: (ticketId?: string) => void;
}) {
  const [turns, setTurns] = React.useState<ChatTurn[]>(readStoredTurns);
  const [draft, setDraft] = React.useState("");
  const [pendingQuery, setPendingQuery] = React.useState<string | null>(null);
  const [highlightedCitation, setHighlightedCitation] = React.useState<Record<string, string | null>>({});
  const [voiceOpen, setVoiceOpen] = React.useState(false);

  const speech = useDessqSpeech();
  const micBtnRef = React.useRef<HTMLButtonElement>(null);
  const endRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    try {
      localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(turns.slice(-30)));
    } catch {
      // Ignore quota errors
    }
  }, [turns]);

  React.useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, pendingQuery]);

  const handleReset = () => {
    speech.stop();
    setTurns([]);
    setDraft("");
    setPendingQuery(null);
    try {
      localStorage.removeItem(HISTORY_STORAGE_KEY);
    } catch {
      // Ignore
    }
    onNewChat();
  };

  const submitTextQuery = async (rawQuery: string) => {
    const query = rawQuery.trim();
    if (!query || pendingQuery) return;
    speech.stop();
    setDraft("");
    setPendingQuery(query);

    const turnId = crypto.randomUUID();
    try {
      const res = await sendChatMessage(query, sessionId);
      setTurns((prev) => [
        ...prev,
        turnFromChatResponse(turnId, query, "text", res),
      ]);
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : "Couldn't get a reply right now. Please try again.";
      setTurns((prev) => [
        ...prev,
        {
          id: turnId,
          userText: query,
          channel: "text",
          status: "error",
          answer: "",
          traceId: null,
          routedModel: null,
          guardrailVerdict: null,
          citations: [],
          tickets: [],
          redactionCount: 0,
          spans: [],
          durationMs: 0,
          errorMessage: message,
        },
      ]);
    } finally {
      setPendingQuery(null);
    }
  };

  const handleVoiceTurnComplete = (res: VoiceTurnResponse) => {
    const turn = turnFromChatResponse(
      crypto.randomUUID(),
      res.transcript || "Spoken question",
      "voice",
      res,
      {
        sttConfidence: res.stt_confidence,
        audioUrl: res.audio_url,
      }
    );
    setTurns((prev) => [...prev, turn]);
  };

  const handleVoiceClose = () => {
    setVoiceOpen(false);
    window.requestAnimationFrame(() => {
      micBtnRef.current?.focus();
    });
  };

  const onComposerKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submitTextQuery(draft);
    }
  };

  const handleSpeakToggle = (turn: ChatTurn) => {
    if (speech.speakingId === turn.id || speech.loadingId === turn.id) {
      speech.stop();
      return;
    }
    if (turn.audioUrl) {
      void speech.playAudioSource(turn.id, {
        audioUrl: turn.audioUrl,
        fallbackText: turn.answer,
      });
    } else {
      void speech.speakText(turn.id, turn.answer);
    }
  };

  return (
    <div className="mx-auto flex min-h-[calc(100dvh-64px)] max-w-[780px] flex-col px-4 pt-6 sm:px-6 sm:pt-10">
      {/* Compact top bar only when turns exist */}
      {turns.length > 0 && (
        <div className="mb-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <DessqMascotMark tone="auto" size={24} />
            <span className="font-sans text-[14px] font-medium text-ink">
              Dessq Helpdesk
            </span>
          </div>
          <button
            type="button"
            onClick={handleReset}
            className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-full border border-hairline bg-transparent px-3 font-sans text-[12.5px] font-medium text-body transition-colors hover:border-hairline-strong hover:text-ink"
          >
            <Plus aria-hidden="true" strokeWidth={1.5} className="size-3.5" />
            <span>New chat</span>
          </button>
        </div>
      )}

      {/* Conversation area */}
      <div className="flex-1 space-y-8 pb-10">
        {turns.length === 0 && !pendingQuery && (
          <div className="flex min-h-[52vh] flex-col items-center justify-center text-center">
            <DessqMascotMark tone="accent" size={56} className="mb-5" />
            <h1 className="font-display text-[36px] leading-[1.12] tracking-[-0.015em] text-ink sm:text-[46px]">
              How can I help?
            </h1>
            <p className="mt-3 max-w-[46ch] font-sans text-[15.5px] leading-[1.55] text-body">
              Ask about leave balances, HR policies, VPN setup, assigned hardware, or opening a support ticket.
            </p>
            <div className="mt-7 flex flex-wrap justify-center gap-2">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => void submitTextQuery(prompt)}
                  className="cursor-pointer rounded-full border border-hairline bg-surface-card px-4 py-2 font-sans text-[13.5px] text-body-strong transition-colors hover:border-hairline-strong hover:text-ink"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        )}

        {turns.map((turn) => {
          const isBlockedOrRefused =
            turn.status === "blocked" || turn.status === "refused";
          const isSpeaking = speech.speakingId === turn.id;
          const isLoadingAudio = speech.loadingId === turn.id;
          const modelBadge = brandModelName(turn.routedModel);

          return (
            <article key={turn.id} className="space-y-4">
              {/* User bubble */}
              <div className="flex flex-col items-end gap-1">
                {turn.channel === "voice" && (
                  <span className="inline-flex items-center gap-1 pr-1 font-sans text-[11.5px] text-muted-text">
                    <Mic aria-hidden="true" strokeWidth={1.5} className="size-3" />
                    <span>Voice</span>
                  </span>
                )}
                <div className="max-w-[85%] rounded-[18px] bg-surface-strong px-4 py-2.5 text-[15px] leading-[1.5] text-ink sm:max-w-[75%]">
                  <p dir="auto" className="break-words [overflow-wrap:anywhere]">
                    {turn.userText}
                  </p>
                </div>
              </div>

              {/* Assistant turn */}
              <div className="flex items-start gap-3">
                <DessqMascotMark
                  tone="auto"
                  size={20}
                  className="mt-1 shrink-0"
                />
                <div className="min-w-0 flex-1 space-y-3">
                  {turn.errorMessage ? (
                    <div
                      role="alert"
                      className="rounded-[12px] border border-hairline bg-surface-card px-5 py-4"
                    >
                      <div className="flex items-center gap-2">
                        <span
                          aria-hidden="true"
                          className="size-1.5 rounded-full bg-semantic-error"
                        />
                        <span className="font-sans text-[14.5px] font-medium text-ink">
                          Couldn't reach Dessq
                        </span>
                      </div>
                      <p className="mt-2 font-sans text-[14px] leading-[1.55] text-body">
                        {turn.errorMessage}
                      </p>
                      <button
                        type="button"
                        onClick={() => void submitTextQuery(turn.userText)}
                        className="mt-3 cursor-pointer font-sans text-[13px] font-medium text-ink underline underline-offset-4 hover:opacity-80"
                      >
                        Try again
                      </button>
                    </div>
                  ) : (
                    <>
                      <ReasoningDisclosure
                        spans={turn.spans}
                        status={turn.status}
                        totalDurationMs={turn.durationMs}
                        onInspectTrace={
                          turn.traceId
                            ? () => onInspectTrace(turn.traceId!, turn)
                            : undefined
                        }
                      />

                      {isBlockedOrRefused ? (
                        <BlockedNotice
                          verdict={turn.guardrailVerdict}
                          message={turn.answer}
                          durationMs={turn.durationMs}
                        />
                      ) : (
                        <RichAnswerText
                          text={turn.answer}
                          citations={turn.citations}
                          onSelectCitation={(c) =>
                            setHighlightedCitation((prev) => ({
                              ...prev,
                              [turn.id]: c.citation,
                            }))
                          }
                        />
                      )}

                      {/* Quiet action row: Speak + Trace + subtle model / redaction metadata */}
                      <div className="flex flex-wrap items-center gap-2 pt-0.5">
                        <button
                          type="button"
                          aria-pressed={isSpeaking}
                          aria-label={isSpeaking ? "Stop speaking" : "Speak response"}
                          onClick={() => handleSpeakToggle(turn)}
                          className={cn(
                            "inline-flex h-8 cursor-pointer select-none items-center gap-1.5 rounded-full border px-3 font-sans text-[12.5px] font-medium transition-colors",
                            isSpeaking
                              ? "border-ink/40 bg-surface-strong text-ink"
                              : "border-hairline bg-transparent text-body hover:border-hairline-strong hover:text-ink"
                          )}
                        >
                          {isLoadingAudio ? (
                            <Loader2
                              aria-hidden="true"
                              strokeWidth={1.5}
                              className="size-3.5 animate-spin motion-reduce:animate-none"
                            />
                          ) : isSpeaking ? (
                            <Square aria-hidden="true" strokeWidth={1.5} className="size-3" />
                          ) : (
                            <Volume2 aria-hidden="true" strokeWidth={1.5} className="size-3.5" />
                          )}
                          <span>{isSpeaking ? "Stop" : "Speak"}</span>
                        </button>

                        {turn.traceId && (
                          <button
                            type="button"
                            onClick={() => onInspectTrace(turn.traceId!, turn)}
                            className="inline-flex h-8 cursor-pointer select-none items-center gap-1.5 rounded-full border border-hairline bg-transparent px-3 font-sans text-[12.5px] font-medium text-body transition-colors hover:border-hairline-strong hover:text-ink"
                          >
                            <GitBranch aria-hidden="true" strokeWidth={1.5} className="size-3.5" />
                            <span>Trace</span>
                          </button>
                        )}

                        {(modelBadge || turn.redactionCount > 0) && (
                          <span className="pl-1 font-sans text-[12px] text-muted-text">
                            {[
                              modelBadge,
                              turn.redactionCount > 0
                                ? `${formatCountLabel(turn.redactionCount, "field", "fields")} masked`
                                : null,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        )}
                      </div>

                      {turn.citations.length > 0 && (
                        <SourcesDisclosure
                          citations={turn.citations}
                          highlightedCitation={highlightedCitation[turn.id] ?? null}
                          onClearHighlight={() =>
                            setHighlightedCitation((prev) => ({
                              ...prev,
                              [turn.id]: null,
                            }))
                          }
                        />
                      )}

                      {turn.tickets.length > 0 && (
                        <div className="space-y-2.5 pt-1">
                          {turn.tickets.map((ticket) => (
                            <TicketCard
                              key={ticket.ticket_id}
                              ticket={ticket}
                              onOpen={(t) => onOpenTickets(t.ticket_id)}
                            />
                          ))}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            </article>
          );
        })}

        {/* Pending live turn */}
        {pendingQuery && (
          <article className="space-y-4">
            <div className="flex justify-end">
              <div className="max-w-[85%] rounded-[18px] bg-surface-strong px-4 py-2.5 text-[15px] leading-[1.5] text-ink sm:max-w-[75%]">
                <p dir="auto" className="break-words [overflow-wrap:anywhere]">
                  {pendingQuery}
                </p>
              </div>
            </div>
            <div className="flex items-start gap-3">
              <DessqMascotMark tone="auto" size={20} className="mt-1 shrink-0" />
              <div className="min-w-0 flex-1">
                <ReasoningDisclosure
                  spans={[]}
                  status="in_progress"
                  isRunning
                />
              </div>
            </div>
          </article>
        )}

        <div ref={endRef} className="h-2 scroll-mb-36" />
      </div>

      {/* Sticky composer with smooth gradient fade backing */}
      <div className="sticky bottom-0 z-20 mt-auto bg-gradient-to-t from-canvas from-70% via-canvas/95 to-transparent pt-4 pb-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void submitTextQuery(draft);
          }}
          className="rounded-[16px] border border-hairline-strong bg-surface-card p-2.5 transition-colors focus-within:border-ink/40"
        >
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onComposerKeyDown}
            rows={1}
            disabled={Boolean(pendingQuery)}
            placeholder="Ask about leave, VPN, or tickets…"
            aria-label="Message Dessq"
            className="max-h-36 min-h-[44px] w-full resize-none bg-transparent px-2 pt-1.5 font-sans text-[16px] leading-[1.45] text-ink placeholder:text-muted-text focus:outline-none disabled:opacity-60"
          />
          <div className="mt-1.5 flex items-center justify-between gap-2 px-1">
            <span className="hidden font-sans text-[12px] text-muted-text sm:inline">
              Enter to send · Shift+Enter for new line
            </span>
            <div className="ml-auto flex items-center gap-2">
              <button
                ref={micBtnRef}
                type="button"
                aria-label="Open voice mode"
                onClick={() => {
                  speech.stop();
                  setVoiceOpen(true);
                }}
                className="grid size-9 cursor-pointer place-items-center rounded-full border border-hairline-strong bg-transparent text-ink transition-colors hover:bg-surface-strong"
              >
                <Mic aria-hidden="true" strokeWidth={1.5} className="size-4" />
              </button>
              <button
                type="submit"
                aria-label="Send message"
                disabled={!draft.trim() || Boolean(pendingQuery)}
                className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-full bg-primary px-4 font-sans text-[13.5px] font-medium text-on-primary transition-colors hover:bg-primary-active disabled:cursor-not-allowed disabled:opacity-40"
              >
                <span>Send</span>
                <ArrowUp aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
              </button>
            </div>
          </div>
        </form>
      </div>

      {voiceOpen && (
        <React.Suspense fallback={null}>
          <VoiceSpotlight
            open={voiceOpen}
            sessionId={sessionId}
            speech={speech}
            onClose={handleVoiceClose}
            onTurnComplete={handleVoiceTurnComplete}
          />
        </React.Suspense>
      )}
    </div>
  );
}
