import { wsApiUrl } from "@/lib/api";

export interface LiveTranscriptUpdate {
  finalText: string;
  interimText: string;
  fullText: string;
}

export interface LiveTranscriberOptions {
  stream: MediaStream;
  audioContext: AudioContext;
  onTranscript: (update: LiveTranscriptUpdate) => void;
  onStatus?: (status: "connecting" | "live" | "unavailable") => void;
}

export interface LiveTranscriberHandle {
  setMuted: (muted: boolean) => void;
  stop: () => void;
}

const TARGET_SAMPLE_RATE = 16000;

const WORKLET_CODE = `
class DessqPcmProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel && channel.length > 0) {
      this.port.postMessage(channel.slice());
    }
    return true;
  }
}
registerProcessor("dessq-pcm-processor", DessqPcmProcessor);
`;

function downsampleToInt16(
  input: Float32Array,
  inputRate: number,
  outputRate: number
): ArrayBuffer {
  if (inputRate <= outputRate || inputRate <= 0) {
    const buf = new ArrayBuffer(input.length * 2);
    const out = new Int16Array(buf);
    for (let i = 0; i < input.length; i++) {
      const s = Math.max(-1, Math.min(1, input[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return buf;
  }

  const ratio = inputRate / outputRate;
  const outLength = Math.max(1, Math.floor(input.length / ratio));
  const buf = new ArrayBuffer(outLength * 2);
  const result = new Int16Array(buf);
  let offsetResult = 0;
  let offsetBuffer = 0;

  while (offsetResult < outLength) {
    const nextOffsetBuffer = Math.min(input.length, Math.round((offsetResult + 1) * ratio));
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer; i++) {
      accum += input[i];
      count++;
    }
    const sample = count > 0 ? Math.max(-1, Math.min(1, accum / count)) : 0;
    result[offsetResult] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }

  return buf;
}

function joinTranscriptParts(parts: string[], interim: string): LiveTranscriptUpdate {
  const finalText = parts.join(" ").replace(/\s+/g, " ").trim();
  const interimText = interim.replace(/\s+/g, " ").trim();
  const fullText = [finalText, interimText].filter(Boolean).join(" ").trim();
  return { finalText, interimText, fullText };
}

/**
 * Streams mono 16kHz linear16 PCM frames from the active MediaStream to the backend
 * Deepgram Nova-3 WebSocket proxy for low-latency interim and final live captions.
 */
export function startLiveTranscriber({
  stream,
  audioContext,
  onTranscript,
  onStatus,
}: LiveTranscriberOptions): LiveTranscriberHandle {
  let stopped = false;
  let muted = false;
  let hasOpened = false;
  let finalizedParts: string[] = [];
  let interimText = "";
  let workletUrl: string | null = null;
  let sourceNode: MediaStreamAudioSourceNode | null = null;
  let captureNode: AudioNode | null = null;
  let muteSink: GainNode | null = null;
  let ws: WebSocket | null = null;

  onStatus?.("connecting");

  const forwardFloatSamples = (samples: Float32Array) => {
    if (stopped || muted || !ws || ws.readyState !== WebSocket.OPEN) return;
    const pcmBuffer = downsampleToInt16(samples, audioContext.sampleRate, TARGET_SAMPLE_RATE);
    if (pcmBuffer.byteLength > 0) {
      ws.send(pcmBuffer);
    }
  };

  const attachCapture = async () => {
    if (stopped) return;
    try {
      sourceNode = audioContext.createMediaStreamSource(stream);
      muteSink = audioContext.createGain();
      muteSink.gain.value = 0;

      if (audioContext.audioWorklet && typeof URL.createObjectURL === "function") {
        try {
          workletUrl = URL.createObjectURL(
            new Blob([WORKLET_CODE], { type: "application/javascript" })
          );
          await audioContext.audioWorklet.addModule(workletUrl);
          if (stopped) return;
          const node = new AudioWorkletNode(audioContext, "dessq-pcm-processor");
          node.port.onmessage = (event: MessageEvent<Float32Array>) => {
            if (event.data instanceof Float32Array) {
              forwardFloatSamples(event.data);
            }
          };
          sourceNode.connect(node);
          node.connect(muteSink);
          muteSink.connect(audioContext.destination);
          captureNode = node;
          return;
        } catch {
          // Fall through to ScriptProcessorNode fallback if worklet blob is blocked
        }
      }

      const legacyProcessor = audioContext.createScriptProcessor(4096, 1, 1);
      legacyProcessor.onaudioprocess = (event: AudioProcessingEvent) => {
        forwardFloatSamples(event.inputBuffer.getChannelData(0));
      };
      sourceNode.connect(legacyProcessor);
      legacyProcessor.connect(muteSink);
      muteSink.connect(audioContext.destination);
      captureNode = legacyProcessor;
    } catch {
      if (!stopped) onStatus?.("unavailable");
    }
  };

  try {
    const url = wsApiUrl(`/api/v1/voice/stt/stream?sample_rate=${TARGET_SAMPLE_RATE}`);
    ws = new WebSocket(url);
    ws.binaryType = "arraybuffer";

    ws.onopen = () => {
      if (stopped) {
        ws?.close();
        return;
      }
      hasOpened = true;
      void attachCapture();
    };

    ws.onmessage = (event: MessageEvent) => {
      if (stopped || typeof event.data !== "string") return;
      try {
        const msg = JSON.parse(event.data) as {
          type?: string;
          text?: string;
          is_final?: boolean;
          message?: string;
        };
        if (msg.type === "ready") {
          onStatus?.("live");
        } else if (msg.type === "transcript") {
          const text = (msg.text ?? "").trim();
          if (msg.is_final) {
            if (text) finalizedParts = [...finalizedParts, text];
            interimText = "";
          } else {
            interimText = text;
          }
          onTranscript(joinTranscriptParts(finalizedParts, interimText));
        } else if (msg.type === "error") {
          onStatus?.("unavailable");
        }
      } catch {
        // Ignore malformed frame
      }
    };

    ws.onerror = () => {
      if (!stopped) onStatus?.("unavailable");
    };

    ws.onclose = () => {
      if (!stopped && !hasOpened) {
        onStatus?.("unavailable");
      }
    };
  } catch {
    onStatus?.("unavailable");
  }

  return {
    setMuted(nextMuted: boolean) {
      muted = nextMuted;
    },
    stop() {
      if (stopped) return;
      stopped = true;
      try {
        if (captureNode) {
          if ("port" in captureNode && captureNode.port) {
            (captureNode as AudioWorkletNode).port.onmessage = null;
          }
          if ("onaudioprocess" in captureNode) {
            (captureNode as ScriptProcessorNode).onaudioprocess = null;
          }
          captureNode.disconnect();
        }
        sourceNode?.disconnect();
        muteSink?.disconnect();
      } catch {
        // Ignore disconnect errors during teardown
      }
      captureNode = null;
      sourceNode = null;
      muteSink = null;

      if (workletUrl) {
        URL.revokeObjectURL(workletUrl);
        workletUrl = null;
      }

      if (ws) {
        try {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "CloseStream" }));
          }
          ws.close();
        } catch {
          // Ignore close errors
        }
        ws = null;
      }
    },
  };
}
