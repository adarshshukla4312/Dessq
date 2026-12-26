import * as React from "react";
import { createPortal } from "react-dom";
import { ArrowUp, Mic, MicOff, X } from "lucide-react";
import {
  VOICE_ORB_PRESETS,
  VoiceOrb,
  type VoiceOrbState,
} from "@/components/ui/voice-orb";
import { sendVoiceTurn, type VoiceTurnResponse } from "@/lib/api";
import {
  startLiveTranscriber,
  type LiveTranscriberHandle,
} from "@/lib/liveTranscriber";
import type { SpeechController } from "@/lib/speech";
import { cn } from "@/lib/utils";

export interface VoiceSpotlightProps {
  open: boolean;
  sessionId: string;
  speech: SpeechController;
  onClose: () => void;
  onTurnComplete: (res: VoiceTurnResponse) => void;
}

function pickRecorderMime(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus",
    "audio/mp4",
  ];
  for (const mime of candidates) {
    if (MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return undefined;
}

function extensionForMime(mime: string): string {
  if (mime.includes("ogg")) return "ogg";
  if (mime.includes("mp4")) return "m4a";
  return "webm";
}

function firstCaptionLine(text: string): string {
  const flat = text
    .replace(/\[(?:HR|IT)-\d{3}\s§\d+\.\d+\]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  return flat.length > 140 ? `${flat.slice(0, 138).trim()}…` : flat;
}

export function VoiceSpotlight({
  open,
  sessionId,
  speech,
  onClose,
  onTurnComplete,
}: VoiceSpotlightProps) {
  const [orbState, setOrbState] = React.useState<VoiceOrbState>("listening");
  const [caption, setCaption] = React.useState<string>("");
  const [liveFinal, setLiveFinal] = React.useState<string>("");
  const [liveInterim, setLiveInterim] = React.useState<string>("");
  const [sttStatus, setSttStatus] = React.useState<"connecting" | "live" | "unavailable">("connecting");
  const [note, setNote] = React.useState<string>("");
  const [muted, setMuted] = React.useState(false);
  const [micAvailable, setMicAvailable] = React.useState(true);
  const [isRecording, setIsRecording] = React.useState(false);
  const [level, setLevel] = React.useState(0);

  const streamRef = React.useRef<MediaStream | null>(null);
  const audioCtxRef = React.useRef<AudioContext | null>(null);
  const analyserRef = React.useRef<AnalyserNode | null>(null);
  const transcriberRef = React.useRef<LiveTranscriberHandle | null>(null);
  const recorderRef = React.useRef<MediaRecorder | null>(null);
  const chunksRef = React.useRef<Blob[]>([]);
  const rafRef = React.useRef<number>(0);
  const abortRef = React.useRef<AbortController | null>(null);
  const mountedRef = React.useRef(true);
  const mutedRef = React.useRef(muted);
  const orbStateRef = React.useRef(orbState);
  const sendOnStopRef = React.useRef(false);
  const lastLiveTextRef = React.useRef("");
  const speechRef = React.useRef(speech);
  const onTurnCompleteRef = React.useRef(onTurnComplete);
  const onCloseRef = React.useRef(onClose);

  mutedRef.current = muted;
  orbStateRef.current = orbState;
  speechRef.current = speech;
  onTurnCompleteRef.current = onTurnComplete;
  onCloseRef.current = onClose;

  const stopMeter = React.useCallback(() => {
    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
    }
    setLevel(0);
  }, []);

  const stopTranscriber = React.useCallback(() => {
    if (transcriberRef.current) {
      transcriberRef.current.stop();
      transcriberRef.current = null;
    }
  }, []);

  const teardownMedia = React.useCallback(() => {
    stopMeter();
    stopTranscriber();
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    const rec = recorderRef.current;
    if (rec && rec.state !== "inactive") {
      sendOnStopRef.current = false;
      try {
        rec.stop();
      } catch {
        // Ignore already-stopped recorder
      }
    }
    recorderRef.current = null;
    chunksRef.current = [];
    setIsRecording(false);

    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        try {
          track.stop();
        } catch {
          // Ignore track stop errors
        }
      }
      streamRef.current = null;
    }

    if (audioCtxRef.current) {
      try {
        void audioCtxRef.current.close();
      } catch {
        // Ignore close errors
      }
      audioCtxRef.current = null;
    }
    analyserRef.current = null;
  }, [stopMeter, stopTranscriber]);

  const handleClose = React.useCallback(() => {
    speechRef.current.stop();
    teardownMedia();
    onCloseRef.current();
  }, [teardownMedia]);

  const uploadAndRespond = React.useCallback(
    async (blob: Blob, mimeType: string) => {
      if (!mountedRef.current) return;
      if (blob.size < 400) {
        setOrbState("idle");
        setNote("That clip was too short. Tap the microphone and try again.");
        return;
      }

      setOrbState("thinking");
      setCaption(lastLiveTextRef.current ? lastLiveTextRef.current : "Thinking…");
      setNote("");

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const res = await sendVoiceTurn(
          blob,
          sessionId,
          `voice-turn.${extensionForMime(mimeType)}`,
          controller.signal
        );
        if (!mountedRef.current || controller.signal.aborted) return;

        onTurnCompleteRef.current(res);

        const isBlocked = res.status === "blocked";
        if (isBlocked) {
          setOrbState("blocked");
          setCaption("I can't help with that request. Ask about leave, policies, or IT support.");
        } else {
          setOrbState("speaking");
          setCaption(firstCaptionLine(res.answer));
        }

        // Voice mode defaults auto-speak ON using real Aura-2 MP3 (fallback to browser speech)
        void speechRef.current.playAudioSource(res.trace_id ?? "voice-reply", {
          base64: res.audio_base64,
          mimeType: res.audio_mime_type,
          audioUrl: res.audio_url,
          fallbackText: res.answer,
          onDone: () => {
            if (!mountedRef.current) return;
            if (!isBlocked) {
              setOrbState("idle");
              setCaption("Tap Speak again to ask another question.");
            }
          },
        });
      } catch (err) {
        if (!mountedRef.current || controller.signal.aborted) return;
        const msg =
          err instanceof Error ? err.message : "Couldn't process your voice note.";
        setOrbState("idle");
        setCaption("");
        setNote(msg);
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [sessionId]
  );

  const startListening = React.useCallback(async () => {
    speechRef.current.stop();
    teardownMedia();
    setNote("");
    setCaption("");
    setLiveFinal("");
    setLiveInterim("");
    setSttStatus("connecting");
    lastLiveTextRef.current = "";
    setMuted(false);

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== "function"
    ) {
      setMicAvailable(false);
      setOrbState("idle");
      setNote("Microphone isn't available here. You can type your question in chat.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mountedRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      streamRef.current = stream;
      setMicAvailable(true);
      setOrbState("listening");

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext })
          .webkitAudioContext;
      if (AudioCtx) {
        const ctx = new AudioCtx();
        if (ctx.state === "suspended") {
          void ctx.resume();
        }
        audioCtxRef.current = ctx;
        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        analyser.smoothingTimeConstant = 0.72;
        source.connect(analyser);
        analyserRef.current = analyser;

        // Start real-time Deepgram Nova-3 live transcript streaming over WebSocket
        transcriberRef.current = startLiveTranscriber({
          stream,
          audioContext: ctx,
          onTranscript: ({ finalText, interimText, fullText }) => {
            if (!mountedRef.current) return;
            setLiveFinal(finalText);
            setLiveInterim(interimText);
            lastLiveTextRef.current = fullText;
          },
          onStatus: (nextStatus) => {
            if (!mountedRef.current) return;
            setSttStatus(nextStatus);
          },
        });

        const bins = new Uint8Array(analyser.frequencyBinCount);
        let lastEmit = 0;
        const tick = (now: number) => {
          if (!mountedRef.current || !analyserRef.current) return;
          if (now - lastEmit >= 33) {
            lastEmit = now;
            if (mutedRef.current || orbStateRef.current !== "listening") {
              setLevel(0);
            } else {
              analyserRef.current.getByteTimeDomainData(bins);
              let sum = 0;
              for (let i = 0; i < bins.length; i++) {
                const v = (bins[i] - 128) / 128;
                sum += v * v;
              }
              const rms = Math.sqrt(sum / bins.length);
              const normalized = Math.max(0, Math.min(1, (rms - 0.015) * 4.4));
              setLevel(normalized);
            }
          }
          rafRef.current = requestAnimationFrame(tick);
        };
        rafRef.current = requestAnimationFrame(tick);
      }

      if (typeof MediaRecorder !== "undefined") {
        const mimeType = pickRecorderMime();
        const rec = mimeType
          ? new MediaRecorder(stream, { mimeType })
          : new MediaRecorder(stream);
        chunksRef.current = [];
        sendOnStopRef.current = false;

        rec.ondataavailable = (ev) => {
          if (ev.data && ev.data.size > 0) {
            chunksRef.current.push(ev.data);
          }
        };
        rec.onstop = () => {
          const shouldSend = sendOnStopRef.current;
          sendOnStopRef.current = false;
          const recordedType = rec.mimeType || mimeType || "audio/webm";
          const blob = new Blob(chunksRef.current, { type: recordedType });
          chunksRef.current = [];
          setIsRecording(false);
          if (shouldSend) {
            void uploadAndRespond(blob, recordedType);
          }
        };
        rec.start();
        recorderRef.current = rec;
        setIsRecording(true);
      }
    } catch {
      if (!mountedRef.current) return;
      setMicAvailable(false);
      setOrbState("idle");
      setNote("Microphone access was blocked. Allow mic permission or type in chat.");
    }
  }, [teardownMedia, uploadAndRespond]);

  const finishAndSend = React.useCallback(() => {
    const rec = recorderRef.current;
    stopMeter();
    stopTranscriber();
    if (rec && rec.state === "recording") {
      sendOnStopRef.current = true;
      setIsRecording(false);
      try {
        rec.stop();
      } catch {
        // Ignore stop errors
      }
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
      if (audioCtxRef.current) {
        void audioCtxRef.current.close();
        audioCtxRef.current = null;
      }
      analyserRef.current = null;
    }
  }, [stopMeter, stopTranscriber]);

  React.useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  React.useEffect(() => {
    if (!open) {
      teardownMedia();
      return;
    }
    void startListening();

    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        handleClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = prevOverflow;
      teardownMedia();
    };
  }, [open, startListening, teardownMedia, handleClose]);

  const toggleMute = () => {
    const next = !muted;
    setMuted(next);
    transcriberRef.current?.setMuted(next);
    if (streamRef.current) {
      streamRef.current.getAudioTracks().forEach((t) => {
        t.enabled = !next;
      });
    }
    if (next) {
      speechRef.current.stop();
      setLevel(0);
    }
  };

  if (!open || typeof document === "undefined") return null;

  const showLiveSlot = orbState === "listening" || orbState === "thinking";
  const hasLiveWords = Boolean(liveFinal || liveInterim);

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Voice mode"
      className="fixed inset-0 z-50 flex flex-col items-center justify-center bg-[#050403]/92 px-4 py-8 text-[#fafaf9] backdrop-blur-md"
      onClick={(ev) => {
        if (ev.target === ev.currentTarget) handleClose();
      }}
    >
      <button
        type="button"
        onClick={handleClose}
        aria-label="Close voice mode"
        className="absolute top-5 right-5 grid size-10 cursor-pointer place-items-center rounded-full border border-[#292524] bg-[#161412]/80 text-[#a8a29e] transition-colors hover:border-[#383430] hover:text-[#fafaf9]"
      >
        <X aria-hidden="true" strokeWidth={1.5} className="size-4" />
      </button>

      <div className="flex w-full max-w-[420px] flex-col items-center">
        <VoiceOrb
          state={orbState}
          level={orbState === "listening" && micAvailable && !muted ? level : undefined}
          caption={showLiveSlot ? "" : caption}
          showCaption={!showLiveSlot}
          colors={[...VOICE_ORB_PRESETS.horizon.colors]}
          tone="dark"
          muted={muted}
          showControls={false}
          className="border-transparent bg-transparent hover:shadow-none"
        />

        {showLiveSlot && (
          <div
            aria-live="polite"
            className="mt-1 flex min-h-[84px] w-full max-w-[340px] flex-col items-center justify-start text-center"
          >
            {hasLiveWords ? (
              <p
                dir="auto"
                className="text-balance font-sans text-[18px] font-medium leading-[1.45] tracking-[-0.01em]"
              >
                {liveFinal && <span className="text-[#fafaf9]">{liveFinal}</span>}
                {liveFinal && liveInterim && " "}
                {liveInterim && <span className="text-[#a8a29e]">{liveInterim}</span>}
              </p>
            ) : (
              <p className="font-sans text-[15px] leading-[1.5] text-[#a8a29e]">
                {orbState === "thinking"
                  ? "Thinking…"
                  : muted
                    ? "Microphone muted"
                    : sttStatus === "unavailable"
                      ? "Recording voice — live captions unavailable."
                      : "Speak now…"}
              </p>
            )}
          </div>
        )}

        {note && (
          <p className="mt-2 max-w-[34ch] text-center font-sans text-[13.5px] leading-[1.5] text-[#a8a29e]">
            {note}
          </p>
        )}

        <div className="mt-6 flex flex-wrap items-center justify-center gap-2.5">
          {isRecording && orbState === "listening" ? (
            <>
              <button
                type="button"
                aria-label={muted ? "Unmute microphone" : "Mute microphone"}
                aria-pressed={muted}
                onClick={toggleMute}
                className={cn(
                  "grid size-11 cursor-pointer select-none place-items-center rounded-full border transition-colors",
                  muted
                    ? "border-[#fafaf9] bg-[#fafaf9] text-[#0c0a09]"
                    : "border-[#383430] bg-[#1c1917] text-[#fafaf9] hover:bg-[#26221f]"
                )}
              >
                {muted ? (
                  <MicOff aria-hidden="true" strokeWidth={1.5} className="size-4" />
                ) : (
                  <Mic aria-hidden="true" strokeWidth={1.5} className="size-4" />
                )}
              </button>
              <button
                type="button"
                onClick={finishAndSend}
                className="inline-flex h-11 cursor-pointer select-none items-center gap-2 rounded-full bg-[#ffffff] px-5 font-sans text-[14px] font-medium text-[#0c0a09] transition-colors hover:bg-[#e7e5e4]"
              >
                <ArrowUp aria-hidden="true" strokeWidth={1.75} className="size-4" />
                <span>Send voice</span>
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => void startListening()}
              disabled={orbState === "thinking"}
              className="inline-flex h-11 cursor-pointer select-none items-center gap-2 rounded-full bg-[#ffffff] px-5 font-sans text-[14px] font-medium text-[#0c0a09] transition-colors hover:bg-[#e7e5e4] disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Mic aria-hidden="true" strokeWidth={1.5} className="size-4" />
              <span>{orbState === "blocked" ? "Try again" : "Speak again"}</span>
            </button>
          )}

          <button
            type="button"
            onClick={handleClose}
            className="inline-flex h-11 cursor-pointer select-none items-center gap-1.5 rounded-full border border-[#383430] bg-transparent px-4 font-sans text-[14px] font-medium text-[#fafaf9] transition-colors hover:bg-[#1c1917]"
          >
            <X aria-hidden="true" strokeWidth={1.5} className="size-4" />
            <span>End</span>
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
