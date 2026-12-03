"""Token accounting: usage extraction, effective-dated pricing, per-session / daily budgets, and the ledger.

Design notes
- `Usage` is a normalised record built from `usage_metadata` of generate_content *or* Live API messages.
- Cost is computed per modality (text/image/audio/video in, text/audio out). Thinking tokens bill as output text.
- Live API: the server reports a snapshot per turn and re-bills accumulated context every turn, so each turn's
  snapshot is added (not de-duplicated).
- Budget guard is checked *before* every call (hard stop) and *after* every Live turn (graceful end).
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Optional

from . import telemetry as tm
from .logging_setup import get_logger, session_id_var, trace_id_var

log = get_logger("tokens")

IN_KEYS = {"TEXT": "input_text", "IMAGE": "input_image", "AUDIO": "input_audio", "VIDEO": "input_video", "DOCUMENT": "input_image"}
OUT_KEYS = {"TEXT": "output_text", "AUDIO": "output_audio", "IMAGE": "output_text", "VIDEO": "output_text"}


class BudgetExceeded(Exception):
    def __init__(self, scope: str, detail: str):
        super().__init__(f"{scope} budget exceeded: {detail}")
        self.scope, self.detail = scope, detail


@dataclass
class Usage:
    prompt: int = 0
    output: int = 0
    thinking: int = 0
    cached: int = 0
    tool_prompt: int = 0
    total: int = 0
    in_by_modality: Dict[str, int] = field(default_factory=dict)
    out_by_modality: Dict[str, int] = field(default_factory=dict)

    def add(self, o: "Usage") -> None:
        for f in ("prompt", "output", "thinking", "cached", "tool_prompt", "total"):
            setattr(self, f, getattr(self, f) + getattr(o, f))
        for src, dst in ((o.in_by_modality, self.in_by_modality), (o.out_by_modality, self.out_by_modality)):
            for k, v in src.items():
                dst[k] = dst.get(k, 0) + v

    def to_dict(self) -> dict:
        return asdict(self)


def _g(obj: Any, *names, default=None):
    for n in names:
        if obj is None:
            return default
        if isinstance(obj, dict):
            if n in obj and obj[n] is not None:
                return obj[n]
        else:
            v = getattr(obj, n, None)
            if v is not None:
                return v
    return default


def _modality_map(details) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for d in details or []:
        m = str(_g(d, "modality", default="TEXT"))
        m = m.split(".")[-1].upper()
        out[m] = out.get(m, 0) + int(_g(d, "token_count", "tokenCount", default=0) or 0)
    return out


def usage_from_metadata(meta: Any, live: bool = False) -> Usage:
    """Normalise google-genai UsageMetadata / UsageMetadata-like dicts (generate_content and Live)."""
    if meta is None:
        return Usage()
    prompt = int(_g(meta, "prompt_token_count", "promptTokenCount", default=0) or 0)
    out_tokens = int(_g(meta, "response_token_count", "responseTokenCount", "candidates_token_count", "candidatesTokenCount", default=0) or 0)
    thinking = int(_g(meta, "thoughts_token_count", "thoughtsTokenCount", default=0) or 0)
    cached = int(_g(meta, "cached_content_token_count", "cachedContentTokenCount", default=0) or 0)
    tool_prompt = int(_g(meta, "tool_use_prompt_token_count", "toolUsePromptTokenCount", default=0) or 0)
    total = int(_g(meta, "total_token_count", "totalTokenCount", default=0) or 0)
    in_mod = _modality_map(_g(meta, "prompt_tokens_details", "promptTokensDetails"))
    out_mod = _modality_map(_g(meta, "response_tokens_details", "responseTokensDetails", "candidates_tokens_details", "candidatesTokensDetails"))
    # Tokens not covered by modality details are billed as text (documented gap in Live metadata).
    gap_in = prompt - sum(in_mod.values())
    if gap_in > 0:
        in_mod["TEXT"] = in_mod.get("TEXT", 0) + gap_in
    for m, n in _modality_map(_g(meta, "tool_use_prompt_tokens_details", "toolUsePromptTokensDetails")).items():
        in_mod[m] = in_mod.get(m, 0) + n
    if not in_mod.get("TEXT") and tool_prompt and not _g(meta, "tool_use_prompt_tokens_details", "toolUsePromptTokensDetails"):
        in_mod["TEXT"] = in_mod.get("TEXT", 0) + tool_prompt
    gap_out = out_tokens - sum(out_mod.values())
    if gap_out > 0:
        out_mod["TEXT"] = out_mod.get("TEXT", 0) + gap_out
    if not total:
        total = prompt + tool_prompt + out_tokens + thinking
    return Usage(prompt, out_tokens, thinking, cached, tool_prompt, total, in_mod, out_mod)


class Pricing:
    def __init__(self, path: str):
        with open(path, encoding="utf-8") as f:
            self.cfg = json.load(f)
        self.usd_inr = float(self.cfg.get("usd_inr", 88.0))

    def rates(self, model: str, on: Optional[dt.date] = None) -> Dict[str, float]:
        on = on or dt.datetime.now(dt.timezone.utc).date()
        entries = self.cfg["models"].get(model)
        if not entries:
            return self.cfg["default_model_rates"]
        chosen = None
        for e in sorted(entries, key=lambda e: e["effective_from"]):
            if dt.date.fromisoformat(e["effective_from"]) <= on:
                chosen = e
        return (chosen or sorted(entries, key=lambda e: e["effective_from"])[0])["rates"]

    def cost(self, model: str, u: Usage, on: Optional[dt.date] = None) -> float:
        r = self.rates(model, on)
        per_m = 1_000_000.0
        cost = 0.0
        cached = min(u.cached, u.prompt)
        in_total = sum(u.in_by_modality.values()) or u.prompt
        for m, n in u.in_by_modality.items():
            share_cached = cached * (n / in_total) if in_total else 0
            cost += (n - share_cached) * r.get(IN_KEYS.get(m, "input_text"), r["input_text"]) / per_m
            cost += share_cached * r.get("cached_input", r["input_text"]) / per_m
        if not u.in_by_modality and u.prompt:
            cost += u.prompt * r["input_text"] / per_m
        for m, n in u.out_by_modality.items():
            cost += n * r.get(OUT_KEYS.get(m, "output_text"), r["output_text"]) / per_m
        if not u.out_by_modality and u.output:
            cost += u.output * r["output_text"] / per_m
        cost += u.thinking * r["output_text"] / per_m
        return round(cost, 8)


class TokenLedger:
    """Single place where every Gemini token is recorded, priced, metered and budget-checked."""

    def __init__(self, settings, store, pricing: Pricing):
        self.s, self.store, self.pricing = settings, store, pricing

    # ---- budget guard -------------------------------------------------------
    def check_budget(self, session_id: Optional[str], extra_tokens: int = 0) -> None:
        if session_id:
            tot = self.store.session_usage(session_id)
            if tot["total_tokens"] + extra_tokens > self.s.session_token_budget:
                tm.BUDGET_BLOCKS.inc(scope="session_tokens")
                raise BudgetExceeded("session_tokens", f'{tot["total_tokens"]}+{extra_tokens} > {self.s.session_token_budget}')
            if tot["cost_usd"] >= self.s.session_cost_budget_usd:
                tm.BUDGET_BLOCKS.inc(scope="session_cost")
                raise BudgetExceeded("session_cost", f'${tot["cost_usd"]:.4f} >= ${self.s.session_cost_budget_usd}')
        day = self.store.cost_since(dt.datetime.now(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        if day >= self.s.daily_cost_budget_usd:
            tm.BUDGET_BLOCKS.inc(scope="daily_cost")
            raise BudgetExceeded("daily_cost", f"${day:.2f} >= ${self.s.daily_cost_budget_usd}")

    def would_fit(self, session_id: str, estimated_input_tokens: int) -> bool:
        try:
            self.check_budget(session_id, estimated_input_tokens)
            return True
        except BudgetExceeded:
            return False

    # ---- recording ----------------------------------------------------------
    def record(self, *, agent: str, kind: str, model: str, usage: Usage, latency_ms: float,
               session_id: Optional[str] = None, status: str = "ok", error: str = "", mock: bool = False) -> float:
        sid = session_id or session_id_var.get()
        cost = self.pricing.cost("mock" if mock else model, usage)
        self.store.add_llm_call(
            session_id=None if sid in (None, "-") else sid, trace_id=trace_id_var.get(), agent=agent, kind=kind, model=model,
            usage=usage, cost_usd=cost, latency_ms=latency_ms, status=status, error=error, mock=mock)
        lbl = {"agent": agent, "model": model, "kind": kind}
        tm.LLM_CALLS.inc(status=status, **lbl)
        tm.LLM_LAT.observe(latency_ms / 1000.0, agent=agent, kind=kind)
        tm.TOK_IN.inc(usage.prompt + usage.tool_prompt, **lbl)
        tm.TOK_OUT.inc(usage.output, **lbl)
        tm.TOK_THINK.inc(usage.thinking, **lbl)
        tm.TOK_CACHED.inc(usage.cached, **lbl)
        tm.COST.inc(cost, **lbl)
        # One durable line per call: Cloud Logging -> log-based metric / BigQuery sink = permanent token ledger.
        log.info("llm_usage", extra={
            "event": "llm_usage", "agent": agent, "kind": kind, "model": model, "status": status, "mock": mock,
            "prompt_tokens": usage.prompt, "output_tokens": usage.output, "thinking_tokens": usage.thinking,
            "cached_tokens": usage.cached, "total_tokens": usage.total, "cost_usd": cost,
            "latency_ms": round(latency_ms, 1), "in_by_modality": usage.in_by_modality, "out_by_modality": usage.out_by_modality})
        return cost

    def session_snapshot(self, session_id: str) -> dict:
        u = self.store.session_usage(session_id)
        u["budget_tokens"] = self.s.session_token_budget
        u["budget_usd"] = self.s.session_cost_budget_usd
        u["cost_inr"] = round(u["cost_usd"] * self.pricing.usd_inr, 4)
        return u


def estimate_tokens(text: str) -> int:
    """Cheap pre-flight estimate (~4 chars/token; ~2 chars/token for Indic scripts)."""
    if not text:
        return 0
    indic = sum(1 for c in text if "\u0900" <= c <= "\u0dff")
    return int((len(text) - indic) / 4 + indic / 1.5) + 1
