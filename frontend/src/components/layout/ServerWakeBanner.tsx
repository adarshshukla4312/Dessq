import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Loader2 } from "lucide-react";
import { fetchHealth } from "@/lib/api";

const SHOW_DELAY_MS = 600;
const RETRY_DELAY_MS = 2500;
const LONG_WAIT_MS = 12000;

type WakeState = "checking" | "waking" | "slow" | "ready";

export function ServerWakeBanner() {
  const reduce = useReducedMotion();
  const [state, setState] = React.useState<WakeState>("checking");

  React.useEffect(() => {
    let cancelled = false;
    let showTimer: number | null = null;
    let retryTimer: number | null = null;
    let activeController: AbortController | null = null;
    const startedAt = Date.now();

    const clearTimers = () => {
      if (showTimer !== null) {
        window.clearTimeout(showTimer);
        showTimer = null;
      }
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer);
        retryTimer = null;
      }
    };

    const markWaking = () => {
      if (cancelled) return;
      if (showTimer !== null) {
        window.clearTimeout(showTimer);
        showTimer = null;
      }
      const elapsed = Date.now() - startedAt;
      setState(elapsed >= LONG_WAIT_MS ? "slow" : "waking");
    };

    const probe = async () => {
      if (cancelled) return;
      activeController = new AbortController();
      const timeout = window.setTimeout(() => activeController?.abort(), 15000);

      try {
        const res = await fetchHealth(activeController.signal);
        window.clearTimeout(timeout);
        if (cancelled) return;
        if (res.status === "healthy") {
          clearTimers();
          setState("ready");
          return;
        }
        markWaking();
      } catch {
        window.clearTimeout(timeout);
        if (cancelled) return;
        markWaking();
      }

      if (!cancelled) {
        retryTimer = window.setTimeout(() => {
          void probe();
        }, RETRY_DELAY_MS);
      }
    };

    showTimer = window.setTimeout(markWaking, SHOW_DELAY_MS);
    void probe();

    return () => {
      cancelled = true;
      clearTimers();
      activeController?.abort();
    };
  }, []);

  const visible = state === "waking" || state === "slow";

  return (
    <AnimatePresence>
      {visible && (
        <motion.div
          role="status"
          aria-live="polite"
          initial={{ opacity: 0, y: reduce ? 0 : -6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: reduce ? 0 : -6 }}
          transition={{ duration: 0.2 }}
          className="border-b border-hairline bg-canvas-soft"
        >
          <div className="mx-auto flex max-w-[1200px] items-center justify-center gap-2.5 px-4 py-2 font-sans text-[13px] text-body sm:px-6">
            <Loader2
              aria-hidden="true"
              strokeWidth={1.5}
              className={reduce ? "size-3.5 shrink-0 text-body" : "size-3.5 shrink-0 animate-spin text-body"}
            />
            <span>
              {state === "slow"
                ? "Still warming up — this can take up to a minute on a cold start."
                : "Waking up Dessq — give it a moment while the server starts."}
            </span>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
