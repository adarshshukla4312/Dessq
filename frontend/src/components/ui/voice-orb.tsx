"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Mic, MicOff, X } from "lucide-react";
import { cn } from "@/lib/utils";

/* -------------------------------------------------------------------------- */
/*  Types                                                                     */
/* -------------------------------------------------------------------------- */

export type VoiceOrbState =
  | "idle"
  | "listening"
  | "thinking"
  | "speaking"
  | "blocked";

export type VoiceOrbTone = "light" | "dark" | "auto";

export interface VoiceOrbTurn {
  user: string;
  assistant: string;
}

export interface VoiceOrbPreset {
  id: string;
  label: string;
  /** Four hex stops: core, body, accent, rim — drawn from DESIGN.md tokens */
  colors: [string, string, string, string];
}

export interface VoiceOrbProps {
  /** Drive the orb externally. Leave undefined to run the built-in scripted Dessq conversation. */
  state?: VoiceOrbState;
  /** 0–1 loudness when driving the orb externally, e.g. from an AnalyserNode */
  level?: number;
  /** Caption text displayed under the orb when driving it externally */
  caption?: string;
  /** Scripted turns for the built-in conversation */
  turns?: VoiceOrbTurn[];
  /** Four colors: core, body, accent, rim (defaults to ElevenLabs DESIGN.md atmospheric stops) */
  colors?: [string, string, string, string];
  /** Surface tone aligned to DESIGN.md: "dark" (#161412/#0c0a09), "light" (#fafafa), or "auto" (follows document theme; dark default) */
  tone?: VoiceOrbTone;
  /** Optional muted override when driving the orb externally */
  muted?: boolean;
  /** Copy shown below the orb in idle scripted state */
  idlePrompt?: string;
  /** Show the live state label above the orb (default: true) */
  showStatusLabel?: boolean;
  /** Show the built-in caption slot below the orb (default: true) */
  showCaption?: boolean;
  /** Show start/mute/end controls (defaults to true in scripted mode, false in controlled mode) */
  showControls?: boolean;
  /** Stage scale: "md" for standalone showcase, "sm" for drawers or side panels */
  size?: "sm" | "md";
  onStateChange?: (state: VoiceOrbState) => void;
  className?: string;
}

/* -------------------------------------------------------------------------- */
/*  ElevenLabs DESIGN.md Atmospheric Presets                                  */
/* -------------------------------------------------------------------------- */

export const VOICE_ORB_PRESETS = {
  horizon: {
    id: "horizon",
    label: "Pastel Mix",
    colors: ["#f7f5f2", "#a8c8e8", "#c8b8e0", "#a7e5d3"],
  },
  warm: {
    id: "warm",
    label: "Peach & Rose",
    colors: ["#fdf6f0", "#f4c5a8", "#e8b8c4", "#a7e5d3"],
  },
  mist: {
    id: "mist",
    label: "Calm Slate",
    colors: ["#f5f5f5", "#a8c8e8", "#a7e5d3", "#c8b8e0"],
  },
  stone: {
    id: "stone",
    label: "Warm Ink",
    colors: ["#f0efed", "#777169", "#c8b8e0", "#a8a29e"],
  },
} as const satisfies Record<string, VoiceOrbPreset>;

const DEFAULT_COLORS: [string, string, string, string] = [
  ...VOICE_ORB_PRESETS.horizon.colors,
];

const DEFAULT_IDLE_PROMPT =
  "Ask about leave balances, VPN fallback, or IT tickets.";

const DEFAULT_BLOCKED_CAPTION =
  "I can't help with that request. Ask about leave, policies, or IT support.";

const DEFAULT_TURNS: VoiceOrbTurn[] = [
  {
    user: "How many leave days does employee E102 have left this year?",
    assistant:
      "Priya Nair (E102) has 24 days remaining: 12 annual, 8 sick, 3 casual, and 1 comp-off.",
  },
  {
    user: "My WireGuard VPN keeps dropping on macOS. Can you log an IT ticket?",
    assistant:
      "Switch to TCP 443 fallback with MTU 1280 per IT-001 §2.2. I've opened ticket DSQ-2026-1007.",
  },
];

/* -------------------------------------------------------------------------- */
/*  WebGL Shader (refracted opalescent glass orb)                             */
/* -------------------------------------------------------------------------- */

const VERT = `attribute vec2 p; void main(){ gl_Position = vec4(p, 0., 1.); }`;

const FRAG = `
precision highp float;
uniform vec2 uRes;
uniform float uT, uLevel, uThink, uAwake, uDark, uBlocked;
uniform vec3 c0, c1, c2, c3;

vec3 h3(vec3 p){
  p = vec3(
    dot(p, vec3(127.1, 311.7, 74.7)),
    dot(p, vec3(269.5, 183.3, 246.1)),
    dot(p, vec3(113.5, 271.9, 124.6))
  );
  return -1. + 2. * fract(sin(p) * 43758.5453);
}

float noise(vec3 p){
  vec3 i = floor(p), f = fract(p), u = f * f * (3. - 2. * f);
  return mix(
    mix(
      mix(dot(h3(i), f), dot(h3(i + vec3(1,0,0)), f - vec3(1,0,0)), u.x),
      mix(dot(h3(i + vec3(0,1,0)), f - vec3(0,1,0)), dot(h3(i + vec3(1,1,0)), f - vec3(1,1,0)), u.x),
      u.y
    ),
    mix(
      mix(dot(h3(i + vec3(0,0,1)), f - vec3(0,0,1)), dot(h3(i + vec3(1,0,1)), f - vec3(1,0,1)), u.x),
      mix(dot(h3(i + vec3(0,1,1)), f - vec3(0,1,1)), dot(h3(i + vec3(1,1,1)), f - vec3(1,1,1)), u.x),
      u.y
    ),
    u.z
  );
}

float fbm(vec3 p){
  return noise(p) * 0.62 + noise(p * 2.03) * 0.28 + noise(p * 4.1) * 0.10;
}

mat2 rot(float a){
  float c = cos(a), s = sin(a);
  return mat2(c, -s, s, c);
}

void main(){
  vec2 uv = (gl_FragCoord.xy * 2. - uRes) / uRes.y;
  float d = length(uv);
  float ang = atan(uv.y, uv.x);

  // Silhouette breathes calmly with voice energy; dampens flat when blocked
  float wob = noise(vec3(cos(ang) * 1.4, sin(ang) * 1.4, uT * 0.85))
    * (0.024 + uLevel * 0.145)
    * (1. - uBlocked * 0.78);
  float R = 0.66 + uLevel * 0.065 * (1. - uBlocked * 0.7) + wob - uThink * 0.045;
  float r = d / R;
  float z = sqrt(max(0., 1. - r * r));
  vec3 n = vec3(uv / R, z);

  // Refracted interior swirls faster while thinking and stills while blocked
  float swirl = (1. - uBlocked * 0.88);
  vec3 q = n;
  q.xz *= rot(uT * (0.20 + uThink * 1.05) * swirl);
  q.xy *= rot(uT * 0.12 * swirl + z * 1.15 + uThink * 1.3 * (1. - r));

  // Broad silk folds
  float a = fbm(q * 0.64 + vec3(0., uT * 0.18 * swirl, uT * 0.10 * swirl));
  float b = fbm(q * 0.80 + a * 1.12 + vec3(uT * 0.14 * swirl, 0., -uT * 0.15 * swirl));
  float e = fbm(q * 0.72 - b * 0.88 + vec3(4.7, uT * 0.11 * swirl, uT * 0.09 * swirl));

  vec3 col = mix(c1, c2, smoothstep(-0.22, 0.28, a + uv.y * 0.16));
  col = mix(col, c3, smoothstep(0.04, 0.34, e) * 0.66);
  col = mix(col, c0, smoothstep(0.08, 0.42, b + uLevel * 0.10) * 0.78);

  // Soft fold ridge highlight
  float fold = exp(-pow((b - 0.05 + a * 0.28) / (0.12 + uLevel * 0.06), 2.));
  col += mix(c3, c0, 0.45) * fold * (0.09 + uLevel * 0.18);

  // Light modeling: richer shadows on light paper surfaces, luminous glass on dark bands
  vec3 l = normalize(vec3(-0.45, 0.76, 0.60));
  float lamb = dot(n, l);
  float shadeLow = mix(0.54, 0.66, uDark);
  float shadeSpan = mix(0.48, 0.40, uDark);
  col *= shadeLow + shadeSpan * smoothstep(-0.72, 0.90, lamb) + uLevel * 0.12;

  // Sub-surface lower bounce
  float under = pow(max(dot(n, normalize(vec3(0.42, -0.78, 0.30))), 0.), 3.1);
  col += mix(c2, c0, 0.4) * under * mix(0.24, 0.38, uDark);

  // Fresnel rim: subtle warm-stone optical edge on light paper, pastel glow on dark band
  float fres = pow(1. - z, 2.8);
  vec3 darkRim = mix(c3, vec3(1.), 0.35);
  vec3 lightRim = mix(c1 * 0.68, vec3(0.20, 0.18, 0.17), 0.22);
  col = mix(col, mix(lightRim, darkRim, uDark), fres * mix(0.58, 0.62, uDark));

  // Window reflection & tight glint
  vec2 w = uv / R - vec2(-0.34, 0.47);
  w = mat2(0.82, 0.57, -0.57, 0.82) * w;
  col += smoothstep(0.30, 0., length(w * vec2(1., 2.1))) * mix(0.34, 0.48, uDark);
  col += pow(max(lamb, 0.), 84.) * mix(0.28, 0.46, uDark);

  // Restrained desaturation when idle
  float lum = dot(col, vec3(0.3, 0.59, 0.11));
  col = mix(vec3(lum) * 0.94, col, 0.42 + 0.58 * uAwake);

  // Calm Prompt Guard blocked shift toward warm stone + semantic error (#dc2626)
  vec3 err = vec3(0.8627, 0.1490, 0.1490);
  vec3 stone = mix(vec3(lum) * 0.84, vec3(0.22, 0.19, 0.18), 0.12);
  vec3 blockedCol = mix(stone, err, 0.18 + fres * 0.54 + fold * 0.08);
  col = mix(col, blockedCol, uBlocked * 0.88);

  // Subtle ambient halo (soft optical bleed, never neon)
  float edge = smoothstep(1., 1. - 4.5 / max(uRes.y * R, 1.) * 2., r);
  float haloStrength = mix(0.14, 0.26, uDark) + uLevel * mix(0.20, 0.34, uDark);
  float halo = exp(-max(d - R, 0.) * (8.5 - uLevel * 2.5))
    * haloStrength
    * (0.35 + 0.65 * uAwake)
    * smoothstep(1., 0.80, d);
  float alpha = edge + (1. - edge) * halo;

  vec3 haloTint = mix(mix(c1, c2, 0.5) * mix(0.86, 1.0, uDark), err, uBlocked * 0.52);
  vec3 outc = mix(haloTint, col, edge);
  gl_FragColor = vec4(outc * alpha, alpha);
}`;

const parseHexRgb = (hex: string): [number, number, number] => {
  const clean = hex.trim().replace(/^#/, "");
  const full =
    clean.length === 3
      ? clean
          .split("")
          .map((ch) => ch + ch)
          .join("")
      : clean;
  const n = Number.parseInt(full, 16);
  if (Number.isNaN(n)) return [0.66, 0.78, 0.91];
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
};

/** Syllable-shaped synthetic loudness envelope for scripted voice motion */
const fakeVoice = (t: number) => {
  const syllable = Math.pow(
    Math.abs(Math.sin(t * 7.3 + Math.sin(t * 2.1) * 1.8)),
    1.6,
  );
  const phrase = Math.max(0, Math.min(1, 0.72 + Math.sin(t * 1.35) * 0.7));
  return syllable * phrase * (0.75 + 0.25 * Math.sin(t * 13.7));
};

/* -------------------------------------------------------------------------- */
/*  WebGL Canvas Wrapper                                                      */
/* -------------------------------------------------------------------------- */

function readDocumentTone(): "light" | "dark" {
  if (typeof document === "undefined") return "dark";
  const root = document.documentElement;
  if (root.classList.contains("light") || root.dataset.theme === "light") {
    return "light";
  }
  return "dark";
}

function useResolvedTone(tone: VoiceOrbTone): "light" | "dark" {
  const [docTone, setDocTone] = useState<"light" | "dark">(readDocumentTone);

  useEffect(() => {
    if (tone !== "auto" || typeof document === "undefined") return;
    setDocTone(readDocumentTone());
    const observer = new MutationObserver(() => {
      setDocTone(readDocumentTone());
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "data-theme"],
    });
    return () => observer.disconnect();
  }, [tone]);

  return tone === "auto" ? docTone : tone;
}

interface OrbCanvasProps {
  state: VoiceOrbState;
  level?: number;
  colors: [string, string, string, string];
  tone: "light" | "dark";
  fallback: string;
}

function OrbCanvas({ state, level, colors, tone, fallback }: OrbCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const reduce = Boolean(useReducedMotion());
  const [failed, setFailed] = useState(false);
  const [contextEpoch, setContextEpoch] = useState(0);

  const liveRef = useRef({
    state,
    level,
    reduce,
    tone,
    targetColors: colors.map(parseHexRgb) as [
      [number, number, number],
      [number, number, number],
      [number, number, number],
      [number, number, number],
    ],
  });

  liveRef.current.state = state;
  liveRef.current.level = level;
  liveRef.current.reduce = reduce;
  liveRef.current.tone = tone;
  liveRef.current.targetColors = colors.map(parseHexRgb) as [
    [number, number, number],
    [number, number, number],
    [number, number, number],
    [number, number, number],
  ];

  useEffect(() => {
    const el = canvasRef.current;
    if (!el) return;

    let gl: WebGLRenderingContext | null = null;
    try {
      gl = el.getContext("webgl", {
        alpha: true,
        premultipliedAlpha: true,
        antialias: false,
      });
    } catch {
      setFailed(true);
      return;
    }

    if (!gl) {
      setFailed(true);
      return;
    }

    const compileShader = (type: number, src: string) => {
      const shader = gl!.createShader(type);
      if (!shader) return null;
      gl!.shaderSource(shader, src);
      gl!.compileShader(shader);
      if (!gl!.getShaderParameter(shader, gl!.COMPILE_STATUS)) {
        gl!.deleteShader(shader);
        return null;
      }
      return shader;
    };

    const vs = compileShader(gl.VERTEX_SHADER, VERT);
    const fs = compileShader(gl.FRAGMENT_SHADER, FRAG);
    const prog = gl.createProgram();
    if (!vs || !fs || !prog) {
      if (vs) gl.deleteShader(vs);
      if (fs) gl.deleteShader(fs);
      if (prog) gl.deleteProgram(prog);
      setFailed(true);
      return;
    }

    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);

    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      gl.deleteProgram(prog);
      setFailed(true);
      return;
    }

    setFailed(false);
    gl.useProgram(prog);

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(
      gl.ARRAY_BUFFER,
      new Float32Array([-1, -1, 3, -1, -1, 3]),
      gl.STATIC_DRAW,
    );
    const loc = gl.getAttribLocation(prog, "p");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    const u = (name: string) => gl!.getUniformLocation(prog, name);
    const uni = {
      res: u("uRes"),
      t: u("uT"),
      level: u("uLevel"),
      think: u("uThink"),
      awake: u("uAwake"),
      dark: u("uDark"),
      blocked: u("uBlocked"),
      colors: [u("c0"), u("c1"), u("c2"), u("c3")],
    };

    const resize = () => {
      const width = el.clientWidth;
      const height = el.clientHeight;
      if (width <= 0 || height <= 0) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const px = Math.max(1, Math.round(Math.min(width, height) * dpr));
      if (el.width !== px || el.height !== px) {
        el.width = px;
        el.height = px;
        gl!.viewport(0, 0, px, px);
        gl!.uniform2f(uni.res, px, px);
      }
    };

    resize();

    const ro = new ResizeObserver(resize);
    ro.observe(el);

    let contextLost = false;
    const onLost = (e: Event) => {
      e.preventDefault();
      contextLost = true;
      cancelAnimationFrame(raf);
      setFailed(true);
    };
    const onRestored = () => {
      contextLost = false;
      setFailed(false);
      setContextEpoch((n) => n + 1);
    };
    el.addEventListener("webglcontextlost", onLost);
    el.addEventListener("webglcontextrestored", onRestored);

    // Current interpolated uniforms (smooth color, tone, and state morphing)
    const curColors = liveRef.current.targetColors.map((c) => [...c] as [number, number, number]);
    let raf = 0;
    let visible = true;
    let prev = performance.now();
    let clock = 12;
    let lv = 0;
    let think = 0;
    let awake = liveRef.current.state === "idle" ? 0.8 : 1;
    let dark = liveRef.current.tone === "dark" ? 1 : 0;
    let blocked = liveRef.current.state === "blocked" ? 1 : 0;

    const frame = (now: number) => {
      if (contextLost || !gl) return;
      const s = liveRef.current;
      const dt = Math.min((now - prev) / 1000, 0.05);
      prev = now;

      // Freeze autonomous swirl when prefers-reduced-motion is enabled
      if (!s.reduce) {
        clock += dt;
      }

      const talking = s.state === "listening" || s.state === "speaking";
      const idleBreath = s.reduce ? 0.02 : 0.045 + 0.035 * Math.sin(now / 950);
      const syntheticLevel =
        s.state === "blocked"
          ? 0.015
          : talking
            ? s.reduce
              ? s.state === "speaking"
                ? 0.24
                : 0.14
              : fakeVoice(now / 1000) * (s.state === "speaking" ? 0.96 : 0.6)
            : idleBreath;
      const wantLevel = Math.max(0, Math.min(1, s.level ?? syntheticLevel));

      // Fast attack, slow release like a VU meter
      const levelTau = wantLevel > lv ? 0.045 : 0.16;
      const scaledLevel = s.reduce ? wantLevel * 0.28 : wantLevel;
      lv += (scaledLevel - lv) * (1 - Math.exp(-dt / levelTau));

      const stateEase = 1 - Math.exp(-dt / 0.22);
      const colorEase = 1 - Math.exp(-dt / 0.18);
      think +=
        ((s.state === "thinking" && !s.reduce ? 1 : 0) - think) *
        (1 - Math.exp(-dt / 0.32));
      awake += ((s.state === "idle" ? 0.8 : 1) - awake) * (1 - Math.exp(-dt / 0.36));
      dark += ((s.tone === "dark" ? 1 : 0) - dark) * stateEase;
      blocked += ((s.state === "blocked" ? 1 : 0) - blocked) * stateEase;

      for (let i = 0; i < 4; i++) {
        for (let ch = 0; ch < 3; ch++) {
          curColors[i][ch] += (s.targetColors[i][ch] - curColors[i][ch]) * colorEase;
        }
        gl.uniform3fv(uni.colors[i], curColors[i]);
      }

      gl.uniform1f(uni.t, clock);
      gl.uniform1f(uni.level, lv);
      gl.uniform1f(uni.think, think);
      gl.uniform1f(uni.awake, awake);
      gl.uniform1f(uni.dark, dark);
      gl.uniform1f(uni.blocked, blocked);
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      if (visible) {
        raf = requestAnimationFrame(frame);
      }
    };

    const io = new IntersectionObserver(([entry]) => {
      visible = Boolean(entry?.isIntersecting);
      cancelAnimationFrame(raf);
      prev = performance.now();
      if (visible && !contextLost) {
        raf = requestAnimationFrame(frame);
      }
    });
    io.observe(el);

    return () => {
      visible = false;
      cancelAnimationFrame(raf);
      io.disconnect();
      ro.disconnect();
      el.removeEventListener("webglcontextlost", onLost);
      el.removeEventListener("webglcontextrestored", onRestored);
      gl?.deleteBuffer(buf);
      gl?.deleteProgram(prog);
    };
  }, [contextEpoch]);

  return (
    <>
      {failed && (
        <span
          aria-hidden="true"
          className={cn(
            "absolute inset-[17%] rounded-full border transition-[background,border-color] duration-300",
            tone === "dark" ? "border-white/15" : "border-[#0c0a09]/10",
          )}
          style={{ background: fallback }}
        />
      )}
      <canvas
        ref={canvasRef}
        aria-hidden="true"
        className={cn(
          "absolute inset-0 size-full",
          failed && "pointer-events-none opacity-0",
        )}
      />
    </>
  );
}

/* -------------------------------------------------------------------------- */
/*  Component                                                                 */
/* -------------------------------------------------------------------------- */

const STATE_LABEL: Record<VoiceOrbState, string> = {
  idle: "Tap to talk",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  blocked: "Blocked",
};

const EASE_OUT: [number, number, number, number] = [0.23, 1, 0.32, 1];

export function VoiceOrb({
  state: controlled,
  level,
  caption,
  turns = DEFAULT_TURNS,
  colors = DEFAULT_COLORS,
  tone = "dark",
  muted: controlledMuted,
  idlePrompt = DEFAULT_IDLE_PROMPT,
  showStatusLabel = true,
  showCaption = true,
  showControls,
  size = "md",
  onStateChange,
  className,
}: VoiceOrbProps) {
  const reduce = Boolean(useReducedMotion());
  const resolvedTone = useResolvedTone(tone);
  const [innerState, setInnerState] = useState<VoiceOrbState>("idle");
  const [turn, setTurn] = useState(0);
  const [words, setWords] = useState(0);
  const [innerMuted, setInnerMuted] = useState(false);

  const scripted = controlled === undefined;
  const state = controlled ?? innerState;
  const muted = controlledMuted ?? innerMuted;
  const displayControls = showControls ?? scripted;
  const isDark = resolvedTone === "dark";
  const isBlocked = state === "blocked";

  const go = useCallback(
    (next: VoiceOrbState) => {
      setInnerState(next);
      onStateChange?.(next);
    },
    [onStateChange],
  );

  const safeTurns = turns.length > 0 ? turns : DEFAULT_TURNS;
  const line = scripted
    ? (state === "speaking"
        ? safeTurns[turn]?.assistant
        : state === "idle"
          ? ""
          : state === "blocked"
            ? DEFAULT_BLOCKED_CAPTION
            : safeTurns[turn]?.user) ?? ""
    : caption ?? (isBlocked ? DEFAULT_BLOCKED_CAPTION : "");

  const tokens = line ? line.split(/\s+/).filter(Boolean) : [];

  /* ---- Scripted conversation cadence: hear -> think -> answer -> repeat ---- */
  useEffect(() => {
    if (
      !scripted ||
      state === "idle" ||
      state === "blocked" ||
      (state === "listening" && muted)
    ) {
      return;
    }

    if (state === "thinking") {
      const id = window.setTimeout(() => {
        setWords(0);
        go("speaking");
      }, 1450);
      return () => window.clearTimeout(id);
    }

    if (words < tokens.length) {
      const prev = tokens[words - 1] ?? "";
      const pause = /[.,?!:;]$/.test(prev) ? 320 : 0;
      const delay = (state === "speaking" ? 135 : 175) + pause + (words === 0 ? 450 : 0);
      const id = window.setTimeout(() => setWords((w) => w + 1), delay);
      return () => window.clearTimeout(id);
    }

    const id = window.setTimeout(
      () => {
        if (state === "listening") {
          go("thinking");
          return;
        }
        setWords(0);
        if (turn + 1 < safeTurns.length) {
          setTurn(turn + 1);
          go("listening");
        } else {
          go("idle");
        }
      },
      state === "listening" ? 650 : 1850,
    );
    return () => window.clearTimeout(id);
  }, [scripted, state, words, tokens.length, turn, safeTurns.length, muted, go]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = () => {
    setTurn(0);
    setWords(0);
    setInnerMuted(false);
    go("listening");
  };

  const stop = () => {
    setWords(0);
    setInnerMuted(false);
    go("idle");
  };

  /** Tapping the orb mid-answer interrupts it, like speaking over someone */
  const onOrbClick = () => {
    if (!scripted) return;
    if (state === "idle" || state === "blocked") {
      start();
    } else if (state === "speaking") {
      setWords(0);
      setTurn((t) => (t + 1) % safeTurns.length);
      go("listening");
    } else {
      stop();
    }
  };

  const visibleCount = scripted ? words : tokens.length;
  const label = muted && state === "listening" ? "Muted" : STATE_LABEL[state];
  const orbAriaLabel =
    state === "idle"
      ? "Start voice conversation"
      : state === "speaking"
        ? "Interrupt assistant"
        : state === "blocked"
          ? "Request blocked; tap to try again"
          : "Stop voice conversation";

  const fallbackGradient = isBlocked
    ? "radial-gradient(circle at 35% 28%, #f0efed 0%, #a8a29e 48%, #b86b6b 100%)"
    : `radial-gradient(circle at 35% 28%, ${colors[0]} 0%, ${colors[2]} 42%, ${colors[1]} 78%, ${colors[3]} 100%)`;

  return (
    <div
      className={cn(
        "relative flex w-full flex-col items-center overflow-hidden rounded-[24px] border transition-[background-color,border-color,box-shadow,color] duration-200 ease-out",
        size === "sm"
          ? "max-w-[300px] px-5 pb-5 pt-4"
          : "max-w-[368px] px-6 pb-6 pt-5",
        isDark
          ? "border-[#292524] bg-[#161412] text-[#fafaf9] hover:shadow-[0_4px_16px_rgba(0,0,0,0.36)]"
          : "border-[#e7e5e4] bg-[#fafafa] text-[#0c0a09] hover:shadow-[0_4px_16px_rgba(0,0,0,0.04)]",
        className,
      )}
    >
      {showStatusLabel && (
        <div
          className={cn(
            "flex h-6 items-center justify-center gap-1.5 text-[13px] font-medium leading-[1.4]",
            isBlocked
              ? isDark
                ? "text-[#e7e5e4]"
                : "text-[#292524]"
              : isDark
                ? "text-[#a8a29e]"
                : "text-[#777169]",
          )}
          aria-live="polite"
        >
          <AnimatePresence mode="popLayout" initial={false}>
            <motion.span
              key={label}
              initial={{ opacity: 0, filter: reduce ? "none" : "blur(3px)", y: reduce ? 0 : 4 }}
              animate={{ opacity: 1, filter: "blur(0px)", y: 0 }}
              exit={{ opacity: 0, filter: reduce ? "none" : "blur(3px)", y: reduce ? 0 : -4 }}
              transition={{ duration: 0.18, ease: EASE_OUT }}
              className="inline-flex items-center gap-2 whitespace-nowrap"
            >
              {isBlocked && (
                <span
                  aria-hidden="true"
                  className="size-1.5 shrink-0 rounded-full bg-[#c96b6b]"
                />
              )}
              {label}
            </motion.span>
          </AnimatePresence>
        </div>
      )}

      <button
        type="button"
        onClick={onOrbClick}
        aria-label={scripted ? orbAriaLabel : `Voice orb state: ${label}`}
        aria-disabled={!scripted || undefined}
        className={cn(
          "group relative mt-1 aspect-square w-full select-none rounded-full outline-none touch-manipulation",
          size === "sm" ? "max-w-[196px]" : "max-w-[264px]",
          scripted
            ? "cursor-pointer transition-transform duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] active:scale-[0.97]"
            : "cursor-default",
          isDark
            ? "focus-visible:ring-2 focus-visible:ring-[#fafaf9] focus-visible:ring-offset-2 focus-visible:ring-offset-[#161412]"
            : "focus-visible:ring-2 focus-visible:ring-[#0c0a09] focus-visible:ring-offset-2 focus-visible:ring-offset-[#fafafa]",
        )}
      >
        {/* Subtle grounded contact shadow (neutral on light paper, restrained bloom on dark) */}
        <span
          aria-hidden="true"
          className={cn(
            "pointer-events-none absolute bottom-[3%] left-1/2 h-[10%] w-[48%] -translate-x-1/2 rounded-[50%] blur-lg transition-[opacity,background] duration-300",
            isDark ? "opacity-30" : "opacity-25",
          )}
          style={{
            background: isBlocked
              ? "radial-gradient(closest-side, #b86b6b, transparent)"
              : isDark
                ? `radial-gradient(closest-side, ${colors[1]}, transparent)`
                : "radial-gradient(closest-side, rgba(12, 10, 9, 0.28), transparent)",
          }}
        />
        <OrbCanvas
          state={muted && state === "listening" ? "idle" : state}
          level={level}
          colors={colors}
          tone={resolvedTone}
          fallback={fallbackGradient}
        />
      </button>

      {/* Captions arrive word by word with reserved height to prevent layout shift */}
      {showCaption && (
      <p
        className={cn(
          "mt-1 flex max-w-[300px] select-text flex-wrap content-start justify-center gap-x-[0.28em] text-balance text-center font-medium",
          size === "sm"
            ? "min-h-[60px] text-[15px] leading-[1.45] tracking-[0.01em]"
            : "min-h-[84px] text-[18px] leading-[1.44] tracking-[0.01em]",
        )}
      >
        {state === "idle" && scripted ? (
          <motion.span
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.24, ease: EASE_OUT }}
            className={isDark ? "text-[#a8a29e]" : "text-[#777169]"}
          >
            {idlePrompt}
          </motion.span>
        ) : (
          tokens.slice(0, visibleCount).map((word, i) => (
            <motion.span
              key={`${scripted ? turn : "ext"}-${state}-${i}-${word}`}
              initial={{
                opacity: 0,
                filter: reduce ? "none" : "blur(4px)",
                y: reduce ? 0 : 4,
              }}
              animate={{ opacity: 1, filter: "blur(0px)", y: 0 }}
              transition={{ duration: 0.24, ease: EASE_OUT }}
              className={cn(
                isBlocked
                  ? isDark
                    ? "text-[#e7e5e4]"
                    : "text-[#292524]"
                  : state !== "speaking" && scripted
                    ? isDark
                      ? "text-[#a8a29e]"
                      : "text-[#777169]"
                    : isDark
                      ? "text-[#fafaf9]"
                      : "text-[#0c0a09]",
              )}
            >
              {word}
            </motion.span>
          ))
        )}
      </p>
      )}

      {displayControls && (
        <div className="mt-4 flex h-10 items-center justify-center gap-2.5">
          <AnimatePresence mode="popLayout" initial={false}>
            {state === "idle" || state === "blocked" ? (
              <motion.button
                key="start"
                type="button"
                onClick={start}
                initial={{ opacity: 0, scale: 0.96 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.96 }}
                transition={{ duration: 0.16, ease: EASE_OUT }}
                whileTap={reduce ? undefined : { scale: 0.97 }}
                className={cn(
                  "inline-flex h-10 select-none items-center gap-2 rounded-full px-5 text-[15px] font-medium leading-none outline-none touch-manipulation transition-colors duration-150",
                  isDark
                    ? "bg-[#ffffff] text-[#0c0a09] hover:bg-[#e7e5e4] focus-visible:ring-2 focus-visible:ring-[#fafaf9] focus-visible:ring-offset-2 focus-visible:ring-offset-[#161412]"
                    : "bg-[#292524] text-[#ffffff] hover:bg-[#0c0a09] focus-visible:ring-2 focus-visible:ring-[#0c0a09] focus-visible:ring-offset-2 focus-visible:ring-offset-[#fafafa]",
                )}
              >
                <Mic className="h-4 w-4" aria-hidden="true" />
                {state === "blocked" ? "Reset session" : "Start talking"}
              </motion.button>
            ) : (
              <motion.div
                key="active-controls"
                initial={{ opacity: 0, scale: 0.95 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.95, transition: { duration: 0.12 } }}
                transition={{ duration: 0.18, ease: EASE_OUT }}
                className="flex items-center gap-2.5"
              >
                <button
                  type="button"
                  aria-label={muted ? "Unmute microphone" : "Mute microphone"}
                  aria-pressed={muted}
                  onClick={() => setInnerMuted((m) => !m)}
                  className={cn(
                    "grid size-10 select-none place-items-center rounded-full border outline-none touch-manipulation transition-[background-color,border-color,color,transform] duration-150 ease-out active:scale-[0.95]",
                    muted
                      ? isDark
                        ? "border-[#ffffff] bg-[#ffffff] text-[#0c0a09] focus-visible:ring-2 focus-visible:ring-[#fafaf9] focus-visible:ring-offset-2 focus-visible:ring-offset-[#161412]"
                        : "border-[#292524] bg-[#292524] text-[#ffffff] focus-visible:ring-2 focus-visible:ring-[#0c0a09] focus-visible:ring-offset-2 focus-visible:ring-offset-[#fafafa]"
                      : isDark
                        ? "border-[#383430] bg-transparent text-[#fafaf9] hover:bg-[#26221f] focus-visible:ring-2 focus-visible:ring-[#fafaf9] focus-visible:ring-offset-2 focus-visible:ring-offset-[#161412]"
                        : "border-[#d6d3d1] bg-transparent text-[#0c0a09] hover:bg-[#f0efed] focus-visible:ring-2 focus-visible:ring-[#0c0a09] focus-visible:ring-offset-2 focus-visible:ring-offset-[#fafafa]",
                  )}
                >
                  {muted ? (
                    <MicOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Mic className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
                <button
                  type="button"
                  aria-label="End conversation"
                  onClick={stop}
                  className={cn(
                    "inline-flex h-10 select-none items-center gap-1.5 rounded-full border px-4 text-[14px] font-medium leading-none outline-none touch-manipulation transition-[background-color,border-color,color,transform] duration-150 ease-out active:scale-[0.97]",
                    isDark
                      ? "border-[#383430] bg-transparent text-[#fafaf9] hover:bg-[#26221f] focus-visible:ring-2 focus-visible:ring-[#fafaf9] focus-visible:ring-offset-2 focus-visible:ring-offset-[#161412]"
                      : "border-[#d6d3d1] bg-transparent text-[#0c0a09] hover:bg-[#f0efed] focus-visible:ring-2 focus-visible:ring-[#0c0a09] focus-visible:ring-offset-2 focus-visible:ring-offset-[#fafafa]",
                  )}
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                  End
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      )}
    </div>
  );
}

export default VoiceOrb;
