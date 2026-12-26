import * as React from "react";
import { AppShell, type AppView } from "@/components/layout/AppShell";
import { ErrorBoundary } from "@/components/layout/ErrorBoundary";
import { ServerWakeBanner } from "@/components/layout/ServerWakeBanner";
import { getOrCreateSessionId, resetSessionId } from "@/lib/api";
import type { ChatTurn } from "@/views/ChatView";
import type { InlineTraceSeed } from "@/components/traces/TraceSidebar";

const ChatView = React.lazy(() =>
  import("@/views/ChatView").then((m) => ({ default: m.ChatView }))
);
const TicketsView = React.lazy(() =>
  import("@/views/TicketsView").then((m) => ({ default: m.TicketsView }))
);
const TraceSidebar = React.lazy(() =>
  import("@/components/traces/TraceSidebar").then((m) => ({
    default: m.TraceSidebar,
  }))
);

function parseHash(): { view: AppView; ticketId: string | null; traceId: string | null } {
  if (typeof window === "undefined") {
    return { view: "chat", ticketId: null, traceId: null };
  }
  const raw = window.location.hash.replace(/^#\/?/, "");
  if (raw.startsWith("traces/")) {
    return {
      view: "chat",
      ticketId: null,
      traceId: decodeURIComponent(raw.slice("traces/".length)) || null,
    };
  }
  if (raw.startsWith("tickets/")) {
    return {
      view: "tickets",
      ticketId: decodeURIComponent(raw.slice("tickets/".length)) || null,
      traceId: null,
    };
  }
  if (raw === "tickets") return { view: "tickets", ticketId: null, traceId: null };
  return { view: "chat", ticketId: null, traceId: null };
}

export function App() {
  const initial = React.useMemo(parseHash, []);

  const [view, setView] = React.useState<AppView>(initial.view);
  const [ticketId, setTicketId] = React.useState<string | null>(initial.ticketId);
  const [activeTraceId, setActiveTraceId] = React.useState<string | null>(initial.traceId);
  const [traceSeed, setTraceSeed] = React.useState<InlineTraceSeed | null>(null);
  const [sessionId, setSessionId] = React.useState<string>(getOrCreateSessionId);

  React.useEffect(() => {
    const onHashChange = () => {
      const parsed = parseHash();
      setView(parsed.view);
      setTicketId(parsed.ticketId);
      if (parsed.traceId) setActiveTraceId(parsed.traceId);
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const navigate = React.useCallback((next: AppView, id?: string | null) => {
    setView(next);
    setActiveTraceId(null);
    if (next === "tickets") {
      setTicketId(id ?? null);
      window.location.hash = id ? `tickets/${encodeURIComponent(id)}` : "tickets";
    } else {
      setTicketId(null);
      window.location.hash = "chat";
    }
  }, []);

  const handleInspectTrace = React.useCallback(
    (id: string, fallback?: ChatTurn) => {
      if (fallback) {
        setTraceSeed({
          traceId: id,
          status: fallback.status,
          queryPreview: fallback.userText,
          channel: fallback.channel,
          routedModel: fallback.routedModel,
          guardrailVerdict: fallback.guardrailVerdict,
          totalDurationMs: fallback.durationMs,
          spans: fallback.spans,
        });
      } else {
        setTraceSeed(null);
      }
      setActiveTraceId(id);
    },
    []
  );

  const handleCloseTrace = React.useCallback(() => {
    setActiveTraceId(null);
    if (window.location.hash.startsWith("#traces/")) {
      window.location.hash = view === "tickets" ? "tickets" : "chat";
    }
  }, [view]);

  return (
    <AppShell activeView={view} onNavigate={(v) => navigate(v)}>
      <ServerWakeBanner />
      <ErrorBoundary>
        <React.Suspense
          fallback={
            <div className="mx-auto max-w-[780px] px-4 py-12 font-sans text-[14px] text-muted-text">
              Loading…
            </div>
          }
        >
          {view === "chat" ? (
            <ChatView
              sessionId={sessionId}
              onNewChat={() => setSessionId(resetSessionId())}
              onInspectTrace={handleInspectTrace}
              onOpenTickets={(id) => navigate("tickets", id)}
            />
          ) : (
            <TicketsView
              highlightTicketId={ticketId}
              onInspectTrace={(id) => handleInspectTrace(id)}
            />
          )}
        </React.Suspense>
      </ErrorBoundary>

      <React.Suspense fallback={null}>
        <TraceSidebar
          traceId={activeTraceId}
          seed={traceSeed}
          onClose={handleCloseTrace}
        />
      </React.Suspense>
    </AppShell>
  );
}

export default App;
