/**
 * Typed REST API client matching Dessq FastAPI contracts:
 * - src/dessq/api/schemas.py (ChatRequest, ChatResponse, VoiceTurnResponse, TTSRequest)
 * - src/dessq/api/routes/*.py (health, chat, voice, tickets, traces)
 * - src/dessq/errors.py (DessqError payload)
 *
 * Uses VITE_API_BASE_URL in cross-origin deployments (e.g. Render static site -> backend web service).
 * When unset (local Vite dev/preview), relative `/api/...` routes proxy to http://127.0.0.1:8010.
 */

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");

export function apiUrl(path: string): string {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return RAW_BASE ? `${RAW_BASE}${normalized}` : normalized;
}

export function wsApiUrl(path: string): string {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  if (RAW_BASE) {
    const wsBase = RAW_BASE.replace(/^https:\/\//i, "wss://").replace(/^http:\/\//i, "ws://");
    return `${wsBase}${normalized}`;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${normalized}`;
}

export interface ApiSpan {
  span_id: string;
  trace_id?: string | null;
  parent_span_id: string | null;
  component: string;
  operation: string;
  status: string;
  duration_ms: number;
  error_code: string | null;
  root_cause: string | null;
  upstream_status: number | null;
  upstream_request_id: string | null;
  attributes: Record<string, unknown>;
  started_at: string;
  ended_at: string;
}

export interface ApiCitation {
  citation: string;
  doc_id: string;
  section_code: string;
  title?: string;
  section_heading?: string;
  rerank_score?: number | null;
  cosine_similarity?: number;
}

export interface ApiToolCall {
  tool: string;
  args?: Record<string, unknown>;
  status?: string;
}

export interface ApiTicket {
  ticket_id: string;
  employee_id: string;
  category: string;
  priority: string;
  subject: string;
  description: string;
  status: string;
  external_provider?: string | null;
  external_item_id?: string | null;
  trace_id?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ApiRedaction {
  token?: string;
  entity_type?: string;
  label?: string;
  source?: string;
  count?: number;
  [key: string]: unknown;
}

export interface ChatResponse {
  trace_id: string | null;
  session_id: string | null;
  status: string;
  answer: string;
  routed_model: string | null;
  complexity_tier: string | null;
  complexity_score: number;
  domain_scope: string | null;
  guardrail_verdict: string | null;
  guardrails: Record<string, unknown>;
  citations: ApiCitation[];
  tool_calls: ApiToolCall[];
  tickets_created: ApiTicket[];
  pii_redactions: ApiRedaction[];
  spans: ApiSpan[];
}

export interface VoiceTurnResponse extends ChatResponse {
  transcript: string;
  stt_confidence: number;
  stt_duration_seconds: number | null;
  stt_provider: string;
  stt_model: string;
  tts_provider: string;
  tts_model: string;
  tts_chunks: number;
  inbound_recording_id: string;
  outbound_recording_id: string;
  audio_mime_type: string;
  audio_url: string;
  audio_base64: string | null;
}

export interface TraceDetail {
  trace_id: string;
  session_id: string | null;
  channel: string;
  status: string;
  query_preview: string | null;
  routed_model: string | null;
  complexity_tier: string | null;
  guardrail_verdict: string | null;
  total_duration_ms: number | null;
  failed_component: string | null;
  error_code: string | null;
  error_message: string | null;
  metadata?: Record<string, unknown>;
  created_at: string;
  completed_at: string | null;
  spans: ApiSpan[];
}

export interface HealthResponse {
  status: "healthy" | "degraded" | string;
  service: string;
  checks: {
    postgres_pgvector?: {
      status: string;
      policy_documents?: number;
      policy_chunks?: number;
      error?: string;
    };
    mcp_postgres?: {
      status: string;
      tools?: string[];
      error?: string;
    };
    prompt_guard_onnx?: {
      status: string;
      model?: string;
      block_threshold?: number;
    };
    pii_ner_gliner?: {
      status: string;
      model?: string;
    };
    providers?: {
      decision_provider?: string;
      decision_model?: string;
      simple_model?: string;
      complex_model?: string;
      deepgram_stt_model?: string;
      deepgram_tts_model?: string;
      deepgram_key_configured?: boolean;
      sarvam_key_configured?: boolean;
      nace_key_configured?: boolean;
      gemini_key_configured?: boolean;
      monday_sync_enabled?: boolean;
      langsmith_tracing_enabled?: boolean;
    };
  };
}

export interface DessqApiErrorPayload {
  trace_id?: string;
  component?: string;
  error_code?: string;
  message?: string;
  retryable?: boolean;
  upstream_status?: number;
  upstream_request_id?: string;
  detail?: unknown;
}

export class DessqApiError extends Error {
  readonly status: number;
  readonly traceId: string | null;
  readonly component: string | null;
  readonly errorCode: string | null;
  readonly retryable: boolean;

  constructor(
    message: string,
    opts: {
      status: number;
      traceId?: string | null;
      component?: string | null;
      errorCode?: string | null;
      retryable?: boolean;
    }
  ) {
    super(message);
    this.name = "DessqApiError";
    this.status = opts.status;
    this.traceId = opts.traceId ?? null;
    this.component = opts.component ?? null;
    this.errorCode = opts.errorCode ?? null;
    this.retryable = Boolean(opts.retryable);
  }
}

async function parseError(res: Response): Promise<DessqApiError> {
  const headerTraceId = res.headers.get("X-Trace-Id");
  try {
    const body = (await res.json()) as DessqApiErrorPayload & { detail?: string };
    const message =
      (typeof body.message === "string" && body.message) ||
      (typeof body.detail === "string" && body.detail) ||
      `Request failed with status ${res.status}.`;
    return new DessqApiError(message, {
      status: res.status,
      traceId: body.trace_id ?? headerTraceId,
      component: body.component ?? null,
      errorCode: body.error_code ?? null,
      retryable: body.retryable ?? res.status >= 500,
    });
  } catch {
    return new DessqApiError(
      res.status >= 500
        ? "Dessq hit a temporary server issue. Please try again."
        : `Request failed with status ${res.status}.`,
      {
        status: res.status,
        traceId: headerTraceId,
        retryable: res.status >= 500,
      }
    );
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl(path), { ...init, cache: "no-store" });
  } catch {
    throw new DessqApiError(
      "Couldn't reach the Dessq server. Make sure the backend is running and try again.",
      { status: 0, errorCode: "NETWORK_UNREACHABLE", retryable: true }
    );
  }
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as T;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/v1/health", { signal });
}

export async function sendChatMessage(
  message: string,
  sessionId: string,
  signal?: AbortSignal
): Promise<ChatResponse> {
  return requestJson<ChatResponse>("/api/v1/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, session_id: sessionId }),
    signal,
  });
}

export async function sendVoiceTurn(
  audioBlob: Blob,
  sessionId: string,
  filename = "voice-turn.webm",
  signal?: AbortSignal
): Promise<VoiceTurnResponse> {
  const form = new FormData();
  form.append("audio", audioBlob, filename);
  form.append("session_id", sessionId);
  form.append("include_audio_base64", "true");

  let res: Response;
  try {
    res = await fetch(apiUrl("/api/v1/voice/turn"), {
      method: "POST",
      body: form,
      cache: "no-store",
      signal,
    });
  } catch {
    throw new DessqApiError(
      "Couldn't send your voice recording. Check your connection and try again.",
      { status: 0, errorCode: "NETWORK_UNREACHABLE", retryable: true }
    );
  }
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as VoiceTurnResponse;
}

export async function synthesizeSpeechBlob(
  text: string,
  signal?: AbortSignal
): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(apiUrl("/api/v1/voice/tts"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
      cache: "no-store",
      signal,
    });
  } catch {
    throw new DessqApiError("Speech playback is unavailable right now.", {
      status: 0,
      retryable: true,
    });
  }
  if (!res.ok) {
    throw await parseError(res);
  }
  return res.blob();
}

export async function fetchTickets(params?: {
  employeeId?: string;
  limit?: number;
  signal?: AbortSignal;
}): Promise<{ count: number; tickets: ApiTicket[] }> {
  const qs = new URLSearchParams();
  if (params?.employeeId) qs.set("employee_id", params.employeeId);
  qs.set("limit", String(params?.limit ?? 100));
  return requestJson(`/api/v1/tickets?${qs.toString()}`, { signal: params?.signal });
}

export async function fetchTraceDetail(
  traceId: string,
  signal?: AbortSignal
): Promise<TraceDetail> {
  return requestJson<TraceDetail>(`/api/v1/traces/${encodeURIComponent(traceId)}`, {
    signal,
  });
}

export function getOrCreateSessionId(): string {
  const KEY = "dessq-session-id";
  try {
    const existing = localStorage.getItem(KEY);
    if (existing && existing.length > 0 && existing.length <= 128) return existing;
    const next = `web-${crypto.randomUUID()}`;
    localStorage.setItem(KEY, next);
    return next;
  } catch {
    return `web-${Math.random().toString(36).slice(2, 10)}`;
  }
}

export function resetSessionId(): string {
  const KEY = "dessq-session-id";
  const next = `web-${crypto.randomUUID()}`;
  try {
    localStorage.setItem(KEY, next);
  } catch {
    // Ignore storage errors
  }
  return next;
}
