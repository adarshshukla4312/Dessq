import { apiUrl, synthesizeSpeechBlob } from "@/lib/api";

const REDACTED_SPOKEN: Record<string, string> = {
  "[REDACTED_EMAIL]": "redacted email",
  "[REDACTED_PHONE]": "redacted phone",
  "[REDACTED_ADDRESS]": "redacted address",
  "[REDACTED_GOV_ID]": "redacted government ID",
  "[REDACTED_FINANCIAL]": "redacted financial details",
};

/**
 * Cleans markdown, policy tags, and redaction markers for smooth speech playback.
 */
export function sanitizeForSpeech(text: string): string {
  let out = text.replace(/[*`#]/g, "");
  out = out.replace(/\[(?:HR|IT)-\d{3}\s§\d+\.\d+\]/g, "");
  for (const [token, spoken] of Object.entries(REDACTED_SPOKEN)) {
    out = out.split(token).join(spoken);
  }
  const lines = out
    .split(/\r?\n/)
    .map((line) => line.replace(/^[-•]\s+/, "").trim())
    .filter(Boolean)
    .map((line) => (/[.!?:;]$/.test(line) ? line : `${line}.`));
  return lines.join(" ").replace(/\s+/g, " ").trim();
}

export interface SpeechController {
  speakingId: string | null;
  loadingId: string | null;
  speakText: (id: string, text: string, opts?: { onDone?: () => void }) => Promise<void>;
  playAudioSource: (
    id: string,
    opts: {
      base64?: string | null;
      mimeType?: string;
      audioUrl?: string | null;
      fallbackText?: string;
      onDone?: () => void;
    }
  ) => Promise<void>;
  stop: () => void;
}

import * as React from "react";

/**
 * Unified speech playback controller:
 * - Plays real Deepgram Aura-2 MP3 bytes from `POST /api/v1/voice/tts` (or voice turn base64/URL).
 * - Seamlessly falls back to browser `window.speechSynthesis` if TTS audio fails or is blocked.
 */
export function useDessqSpeech(): SpeechController {
  const [speakingId, setSpeakingId] = React.useState<string | null>(null);
  const [loadingId, setLoadingId] = React.useState<string | null>(null);
  const activeIdRef = React.useRef<string | null>(null);
  const audioRef = React.useRef<HTMLAudioElement | null>(null);
  const objectUrlRef = React.useRef<string | null>(null);
  const abortRef = React.useRef<AbortController | null>(null);
  const fallbackTimerRef = React.useRef<number | null>(null);

  const cleanupMedia = React.useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    if (fallbackTimerRef.current !== null) {
      window.clearTimeout(fallbackTimerRef.current);
      fallbackTimerRef.current = null;
    }
    if (audioRef.current) {
      audioRef.current.onended = null;
      audioRef.current.onerror = null;
      audioRef.current.pause();
      audioRef.current.src = "";
      audioRef.current = null;
    }
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    try {
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    } catch {
      // Ignore restricted browser environments
    }
  }, []);

  const stop = React.useCallback(() => {
    activeIdRef.current = null;
    cleanupMedia();
    setLoadingId(null);
    setSpeakingId(null);
  }, [cleanupMedia]);

  const speakBrowserFallback = React.useCallback(
    (id: string, rawText: string, onDone?: () => void) => {
      const cleaned = sanitizeForSpeech(rawText);
      if (!cleaned) {
        if (activeIdRef.current === id) {
          activeIdRef.current = null;
          setSpeakingId(null);
        }
        onDone?.();
        return;
      }

      const finish = () => {
        if (activeIdRef.current !== id) return;
        activeIdRef.current = null;
        if (fallbackTimerRef.current !== null) {
          window.clearTimeout(fallbackTimerRef.current);
          fallbackTimerRef.current = null;
        }
        setSpeakingId(null);
        onDone?.();
      };

      setLoadingId(null);
      setSpeakingId(id);

      try {
        if (
          typeof window !== "undefined" &&
          "speechSynthesis" in window &&
          typeof SpeechSynthesisUtterance !== "undefined"
        ) {
          const utterance = new SpeechSynthesisUtterance(cleaned);
          utterance.rate = 1.02;
          utterance.onend = finish;
          utterance.onerror = finish;
          window.speechSynthesis.speak(utterance);
          fallbackTimerRef.current = window.setTimeout(() => {
            if (activeIdRef.current === id && !window.speechSynthesis.speaking) {
              finish();
            }
          }, 900);
          return;
        }
      } catch {
        // Fall through to silent timeout
      }

      const ms = Math.max(1800, Math.min(cleaned.length * 45, 7000));
      fallbackTimerRef.current = window.setTimeout(finish, ms);
    },
    []
  );

  const playElement = React.useCallback(
    async (
      id: string,
      src: string,
      isObjectUrl: boolean,
      fallbackText: string | undefined,
      onDone?: () => void
    ) => {
      if (isObjectUrl) objectUrlRef.current = src;
      const audio = new Audio(src);
      audioRef.current = audio;

      const finish = () => {
        if (activeIdRef.current !== id) return;
        activeIdRef.current = null;
        cleanupMedia();
        setLoadingId(null);
        setSpeakingId(null);
        onDone?.();
      };

      audio.onended = finish;
      audio.onerror = () => {
        if (activeIdRef.current !== id) return;
        cleanupMedia();
        if (fallbackText) {
          speakBrowserFallback(id, fallbackText, onDone);
        } else {
          activeIdRef.current = null;
          setLoadingId(null);
          setSpeakingId(null);
          onDone?.();
        }
      };

      try {
        setLoadingId(null);
        setSpeakingId(id);
        await audio.play();
      } catch {
        if (activeIdRef.current !== id) return;
        cleanupMedia();
        if (fallbackText) {
          speakBrowserFallback(id, fallbackText, onDone);
        } else {
          activeIdRef.current = null;
          setLoadingId(null);
          setSpeakingId(null);
          onDone?.();
        }
      }
    },
    [cleanupMedia, speakBrowserFallback]
  );

  const playAudioSource = React.useCallback(
    async (
      id: string,
      opts: {
        base64?: string | null;
        mimeType?: string;
        audioUrl?: string | null;
        fallbackText?: string;
        onDone?: () => void;
      }
    ) => {
      stop();
      activeIdRef.current = id;

      if (opts.base64) {
        const mime = opts.mimeType || "audio/mpeg";
        await playElement(
          id,
          `data:${mime};base64,${opts.base64}`,
          false,
          opts.fallbackText,
          opts.onDone
        );
        return;
      }

      if (opts.audioUrl) {
        const resolved = opts.audioUrl.startsWith("http")
          ? opts.audioUrl
          : apiUrl(opts.audioUrl);
        await playElement(id, resolved, false, opts.fallbackText, opts.onDone);
        return;
      }

      if (opts.fallbackText) {
        speakBrowserFallback(id, opts.fallbackText, opts.onDone);
      } else {
        stop();
        opts.onDone?.();
      }
    },
    [playElement, speakBrowserFallback, stop]
  );

  const speakText = React.useCallback(
    async (id: string, text: string, opts?: { onDone?: () => void }) => {
      stop();
      const cleaned = sanitizeForSpeech(text);
      if (!cleaned) {
        opts?.onDone?.();
        return;
      }

      activeIdRef.current = id;
      setLoadingId(id);

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const blob = await synthesizeSpeechBlob(cleaned, controller.signal);
        if (activeIdRef.current !== id) return;
        const url = URL.createObjectURL(blob);
        await playElement(id, url, true, cleaned, opts?.onDone);
      } catch (err) {
        if (controller.signal.aborted || activeIdRef.current !== id) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        speakBrowserFallback(id, cleaned, opts?.onDone);
      }
    },
    [playElement, speakBrowserFallback, stop]
  );

  React.useEffect(() => stop, [stop]);

  return { speakingId, loadingId, speakText, playAudioSource, stop };
}
