"""Stage-0 local CPU ONNX prompt injection classifier (Llama Prompt Guard 2 22M).

Runs BEFORE any cloud decision model (Drex) or LLM call so prompt injections and
jailbreaks are blocked deterministically in ~15-30ms at zero API token cost.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

from dessq.config import Settings
from dessq.errors import Component
from dessq.observability.logging import get_logger
from dessq.observability.tracing import trace_span

logger = get_logger("dessq.guardrails.prompt_guard")

MAX_TOKENS = 512
WINDOW_STRIDE = 384
MAX_WINDOWS = 4


@dataclass(frozen=True)
class PromptGuardResult:
    malicious_probability: float
    benign_probability: float
    blocked: bool
    windows_scanned: int
    latency_ms: float
    model: str


class LocalPromptGuard:
    """Pure ONNX Runtime + Rust tokenizers inference for Llama-Prompt-Guard-2-22M."""

    def __init__(self, settings: Settings, *, intra_threads: int = 2) -> None:
        self._settings = settings
        self._intra_threads = intra_threads
        self._sess: ort.InferenceSession | None = None
        self._tok: Tokenizer | None = None
        self._input_names: set[str] = set()
        self._load_lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return self._settings.prompt_guard_enabled

    @property
    def is_loaded(self) -> bool:
        return self._sess is not None and self._tok is not None

    @property
    def model_id(self) -> str:
        return self._settings.prompt_guard_model

    def _load_sync(self) -> tuple[ort.InferenceSession, Tokenizer]:
        if self._sess is not None and self._tok is not None:
            return self._sess, self._tok

        repo_id = self._settings.prompt_guard_model
        onnx_file = self._settings.prompt_guard_onnx_file
        onnx_path = hf_hub_download(repo_id=repo_id, filename=onnx_file)
        tok_path = hf_hub_download(repo_id=repo_id, filename="tokenizer.json")

        so = ort.SessionOptions()
        so.intra_op_num_threads = self._intra_threads
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        sess = ort.InferenceSession(onnx_path, sess_options=so, providers=["CPUExecutionProvider"])
        raw_tok = Tokenizer.from_file(tok_path)
        if hasattr(raw_tok, "no_truncation"):
            raw_tok.no_truncation()
            raw_tok.no_padding()
            tok = raw_tok
        else:
            raw_tok.truncation = None
            raw_tok.padding = None
            tok = raw_tok.compile()

        self._sess = sess
        self._tok = tok
        self._input_names = {inp.name for inp in sess.get_inputs()}
        logger.info(
            "onnx_prompt_guard_loaded",
            component=Component.GUARDRAIL_INPUT_PROMPT_GUARD.value,
            model=repo_id,
            onnx_file=onnx_file,
        )
        return sess, tok

    async def warmup(self) -> None:
        if not self.enabled:
            return
        async with self._load_lock:
            await asyncio.to_thread(self._load_sync)

    def _slice_windows(self, tok: Tokenizer, text: str) -> list[list[int]]:
        enc = tok.encode(text, add_special_tokens=True)
        ids = enc.ids
        if len(ids) <= MAX_TOKENS:
            return [ids]
        cls_id, sep_id = ids[0], ids[-1]
        core = ids[1:-1]
        step_cap = MAX_TOKENS - 2
        windows: list[list[int]] = []
        for start in range(0, len(core), WINDOW_STRIDE):
            chunk = core[start : start + step_cap]
            windows.append([cls_id, *chunk, sep_id])
            if len(windows) >= MAX_WINDOWS or start + step_cap >= len(core):
                break
        return windows

    def _run_batch_ids(self, sess: ort.InferenceSession, tok: Tokenizer, id_windows: list[list[int]]) -> np.ndarray:
        max_len = max(len(w) for w in id_windows)
        pad_id = tok.token_to_id("[PAD]")
        if pad_id is None:
            pad_id = tok.token_to_id("<pad>")
        pad_id = 0 if pad_id is None else pad_id

        input_ids = np.full((len(id_windows), max_len), pad_id, dtype=np.int64)
        attention_mask = np.zeros((len(id_windows), max_len), dtype=np.int64)
        for i, seq in enumerate(id_windows):
            input_ids[i, : len(seq)] = seq
            attention_mask[i, : len(seq)] = 1

        feeds: dict[str, np.ndarray] = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
        }
        if "token_type_ids" in self._input_names:
            feeds["token_type_ids"] = np.zeros_like(input_ids)

        logits = sess.run(None, feeds)[0]
        shifted = logits - np.max(logits, axis=-1, keepdims=True)
        exp_l = np.exp(shifted)
        return exp_l / np.sum(exp_l, axis=-1, keepdims=True)

    def _score_texts_sync(self, texts: list[str]) -> PromptGuardResult:
        t0 = time.perf_counter()
        sess, tok = self._load_sync()
        all_windows: list[list[int]] = []
        for s in texts:
            if s and s.strip():
                all_windows.extend(self._slice_windows(tok, s[:4000]))
        if not all_windows:
            return PromptGuardResult(
                malicious_probability=0.0,
                benign_probability=1.0,
                blocked=False,
                windows_scanned=0,
                latency_ms=0.0,
                model=self._settings.prompt_guard_model,
            )
        probs = self._run_batch_ids(sess, tok, all_windows)
        # Verified against config.json: id2label = {"0": "BENIGN", "1": "MALICIOUS"}
        p_mal = float(np.max(probs[:, 1]))
        p_benign = max(0.0, 1.0 - p_mal)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return PromptGuardResult(
            malicious_probability=round(p_mal, 4),
            benign_probability=round(p_benign, 4),
            blocked=p_mal >= self._settings.prompt_guard_block_threshold,
            windows_scanned=len(all_windows),
            latency_ms=latency_ms,
            model=self._settings.prompt_guard_model,
        )

    async def inspect(self, text: str) -> PromptGuardResult:
        """Screen a direct user message before calling any cloud decision model or LLM."""
        if not self.enabled or not text.strip():
            return PromptGuardResult(
                malicious_probability=0.0,
                benign_probability=1.0,
                blocked=False,
                windows_scanned=0,
                latency_ms=0.0,
                model=self._settings.prompt_guard_model,
            )

        async with trace_span(
            Component.GUARDRAIL_INPUT_PROMPT_GUARD,
            "score_prompt_guard_22m_onnx",
            {"model": self._settings.prompt_guard_model, "input_chars": len(text)},
        ) as span:
            async with self._load_lock:
                result = await asyncio.to_thread(self._score_texts_sync, [text])
            span.attributes.update(
                {
                    "malicious_p": result.malicious_probability,
                    "blocked": result.blocked,
                    "windows_scanned": result.windows_scanned,
                    "inference_ms": result.latency_ms,
                }
            )
            if result.blocked:
                span.status = "blocked"
            return result

    async def inspect_batch(self, texts: list[str]) -> PromptGuardResult:
        """Screen retrieved RAG chunks or external tool snippets for indirect prompt injection."""
        if not self.enabled or not texts:
            return PromptGuardResult(
                malicious_probability=0.0,
                benign_probability=1.0,
                blocked=False,
                windows_scanned=0,
                latency_ms=0.0,
                model=self._settings.prompt_guard_model,
            )

        async with trace_span(
            Component.GUARDRAIL_INPUT_PROMPT_GUARD,
            "score_prompt_guard_22m_batch",
            {"model": self._settings.prompt_guard_model, "snippet_count": len(texts)},
        ) as span:
            async with self._load_lock:
                result = await asyncio.to_thread(self._score_texts_sync, texts)
            span.attributes.update(
                {
                    "malicious_p": result.malicious_probability,
                    "blocked": result.blocked,
                    "windows_scanned": result.windows_scanned,
                    "inference_ms": result.latency_ms,
                }
            )
            if result.blocked:
                span.status = "blocked"
            return result
