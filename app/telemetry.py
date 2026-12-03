"""Dependency-free metrics (Prometheus text format) and lightweight tracing spans.

Metrics are exposed at /metrics. Spans are logged as structured JSON and persisted
to SQLite so the admin dashboard can show a request waterfall without a tracing backend.
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Dict, Iterable, Optional, Tuple

from .logging_setup import get_logger, new_id, span_id_var, trace_id_var

log = get_logger("telemetry")
_LOCK = threading.Lock()
DEFAULT_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60)


def _key(labels: Dict[str, str]) -> Tuple:
    return tuple(sorted((k, str(v)) for k, v in labels.items()))


def _fmt(labels: Tuple) -> str:
    if not labels:
        return ""
    return "{" + ",".join(f'{k}="{v}"' for k, v in labels) + "}"


class Counter:
    def __init__(self, name: str, help_: str):
        self.name, self.help, self.v = name, help_, {}

    def inc(self, amount: float = 1.0, **labels):
        with _LOCK:
            k = _key(labels)
            self.v[k] = self.v.get(k, 0.0) + amount

    def render(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} counter"
        for k, val in sorted(self.v.items()):
            yield f"{self.name}{_fmt(k)} {val}"


class Gauge(Counter):
    def set(self, value: float, **labels):
        with _LOCK:
            self.v[_key(labels)] = value

    def render(self):
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} gauge"
        for k, val in sorted(self.v.items()):
            yield f"{self.name}{_fmt(k)} {val}"


class Histogram:
    def __init__(self, name: str, help_: str, buckets=DEFAULT_BUCKETS):
        self.name, self.help, self.buckets = name, help_, tuple(buckets)
        self.counts: Dict[Tuple, list] = {}
        self.sums: Dict[Tuple, float] = {}

    def observe(self, value: float, **labels):
        with _LOCK:
            k = _key(labels)
            arr = self.counts.setdefault(k, [0] * (len(self.buckets) + 1))
            for i, b in enumerate(self.buckets):
                if value <= b:
                    arr[i] += 1
            arr[-1] += 1
            self.sums[k] = self.sums.get(k, 0.0) + value

    def quantile(self, q: float, **labels) -> Optional[float]:
        arr = self.counts.get(_key(labels))
        if not arr or arr[-1] == 0:
            return None
        target = q * arr[-1]
        for i, b in enumerate(self.buckets):
            if arr[i] >= target:
                return b
        return float("inf")

    def render(self):
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} histogram"
        for k, arr in sorted(self.counts.items()):
            base = dict(k)
            for i, b in enumerate(self.buckets):
                yield f"{self.name}_bucket{_fmt(_key({**base, 'le': b}))} {arr[i]}"
            yield f"{self.name}_bucket{_fmt(_key({**base, 'le': '+Inf'}))} {arr[-1]}"
            yield f"{self.name}_sum{_fmt(k)} {self.sums[k]}"
            yield f"{self.name}_count{_fmt(k)} {arr[-1]}"


class Registry:
    def __init__(self):
        self.items = {}

    def counter(self, name, help_):
        return self.items.setdefault(name, Counter(name, help_))

    def gauge(self, name, help_):
        return self.items.setdefault(name, Gauge(name, help_))

    def histogram(self, name, help_, buckets=DEFAULT_BUCKETS):
        return self.items.setdefault(name, Histogram(name, help_, buckets))

    def render(self) -> str:
        lines = []
        for m in self.items.values():
            lines.extend(m.render())
        return "\n".join(lines) + "\n"


REGISTRY = Registry()

# ---- Metric catalogue (names are part of the dashboard/alerting contract) ----
HTTP_REQS = REGISTRY.counter("loanlens_http_requests_total", "HTTP requests")
HTTP_LAT = REGISTRY.histogram("loanlens_http_request_seconds", "HTTP request latency")
SPAN_LAT = REGISTRY.histogram("loanlens_span_seconds", "Internal span latency")
LLM_CALLS = REGISTRY.counter("loanlens_gemini_calls_total", "Gemini calls by agent/model/status")
LLM_LAT = REGISTRY.histogram("loanlens_gemini_call_seconds", "Gemini call latency")
TOK_IN = REGISTRY.counter("loanlens_gemini_input_tokens_total", "Gemini input (prompt) tokens")
TOK_OUT = REGISTRY.counter("loanlens_gemini_output_tokens_total", "Gemini output tokens")
TOK_THINK = REGISTRY.counter("loanlens_gemini_thinking_tokens_total", "Gemini thinking tokens")
TOK_CACHED = REGISTRY.counter("loanlens_gemini_cached_tokens_total", "Gemini cached input tokens")
COST = REGISTRY.counter("loanlens_gemini_cost_usd_total", "Estimated Gemini spend in USD")
BUDGET_BLOCKS = REGISTRY.counter("loanlens_budget_blocks_total", "Calls blocked/ended by budget guard")
GUARD = REGISTRY.counter("loanlens_guardrail_events_total", "Guardrail decisions")
LIVE_ACTIVE = REGISTRY.gauge("loanlens_live_sessions_active", "Active Live voice sessions")
LIVE_TTFB = REGISTRY.histogram("loanlens_live_first_audio_seconds", "Latency from user turn end to first audio")
LIVE_TURNS = REGISTRY.counter("loanlens_live_turns_total", "Completed Live turns")
TOOL_CALLS = REGISTRY.counter("loanlens_tool_calls_total", "Agent tool calls")
DOCS = REGISTRY.counter("loanlens_documents_total", "Documents processed by outcome")
EPHEMERAL = REGISTRY.counter("loanlens_ephemeral_tokens_minted_total", "Gemini ephemeral tokens minted")
EVAL_SCORE = REGISTRY.gauge("loanlens_eval_metric", "Latest offline evaluation metrics")

_store = None


def bind_store(store) -> None:
    global _store
    _store = store


@contextmanager
def span(name: str, **attrs):
    """Trace span: nested via contextvars, timed, logged, persisted, and exported as a histogram."""
    parent = span_id_var.get()
    sid = new_id(8)
    tok = span_id_var.set(sid)
    start = time.time()
    t0 = time.perf_counter()
    status = "ok"
    try:
        yield sid
    except BaseException as e:  # noqa: BLE001 - record then re-raise
        status = f"error:{type(e).__name__}"
        raise
    finally:
        dur = time.perf_counter() - t0
        span_id_var.reset(tok)
        SPAN_LAT.observe(dur, name=name)
        log.debug("span", extra={"span": name, "span_id": sid, "parent": parent, "duration_ms": round(dur * 1000, 1), "status": status, **attrs})
        if _store is not None:
            try:
                _store.add_span(trace_id_var.get(), sid, parent, name, start, dur * 1000, status, attrs)
            except Exception:  # never let telemetry break the request
                pass
