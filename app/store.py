"""SQLite persistence: sessions, documents, token ledger, guardrail events, spans, eval runs.

SQLite keeps the prototype self-contained. For production, ship the same records via the structured
`llm_usage` / `guardrail` log lines to Cloud Logging -> BigQuery (see deploy/cloudrun.sh).
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, created_at REAL, ended_at REAL, lang TEXT, client_hash TEXT, status TEXT, end_reason TEXT);
CREATE TABLE IF NOT EXISTS documents(
  id TEXT PRIMARY KEY, session_id TEXT, created_at REAL, expires_at REAL, filename TEXT, mime TEXT, size INTEGER,
  pages INTEGER, sha256 TEXT, status TEXT, analysis_json TEXT, clauses_json TEXT);
CREATE TABLE IF NOT EXISTS llm_calls(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, session_id TEXT, trace_id TEXT, agent TEXT, kind TEXT, model TEXT,
  prompt_tokens INTEGER, output_tokens INTEGER, thinking_tokens INTEGER, cached_tokens INTEGER, tool_prompt_tokens INTEGER,
  total_tokens INTEGER, in_by_modality TEXT, out_by_modality TEXT, cost_usd REAL, latency_ms REAL, status TEXT, error TEXT, mock INTEGER);
CREATE TABLE IF NOT EXISTS guardrail_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, session_id TEXT, trace_id TEXT, stage TEXT, rule TEXT, action TEXT, severity TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS spans(
  id INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT, span_id TEXT, parent_id TEXT, name TEXT, start REAL, duration_ms REAL, status TEXT, attrs TEXT);
CREATE TABLE IF NOT EXISTS evals(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, run_id TEXT, mode TEXT, passed INTEGER, metrics_json TEXT, details_json TEXT);
CREATE TABLE IF NOT EXISTS ephemeral_tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, session_id TEXT, token_hash TEXT, model TEXT, expires_at REAL, uses INTEGER);
CREATE INDEX IF NOT EXISTS i_llm_sess ON llm_calls(session_id);
CREATE INDEX IF NOT EXISTS i_llm_ts ON llm_calls(ts);
CREATE INDEX IF NOT EXISTS i_g_ts ON guardrail_events(ts);
CREATE INDEX IF NOT EXISTS i_doc_sess ON documents(session_id);
"""


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            if path != ":memory:":
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)

    # ---------- helpers ----------
    def _x(self, sql: str, args: tuple = ()):
        with self.lock:
            return self.db.execute(sql, args)

    def _all(self, sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple = ()) -> Optional[Dict[str, Any]]:
        r = self._all(sql, args)
        return r[0] if r else None

    # ---------- sessions ----------
    def create_session(self, sid: str, lang: str, client_hash: str) -> None:
        self._x("INSERT INTO sessions VALUES(?,?,?,?,?,?,?)", (sid, time.time(), None, lang, client_hash, "active", ""))

    def get_session(self, sid: str) -> Optional[dict]:
        return self._one("SELECT * FROM sessions WHERE id=?", (sid,))

    def end_session(self, sid: str, reason: str) -> None:
        self._x("UPDATE sessions SET ended_at=?, status='ended', end_reason=? WHERE id=? AND status='active'", (time.time(), reason, sid))

    def set_lang(self, sid: str, lang: str) -> None:
        self._x("UPDATE sessions SET lang=? WHERE id=?", (lang, sid))

    # ---------- documents ----------
    def add_document(self, doc: dict) -> None:
        self._x("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
            doc["id"], doc["session_id"], time.time(), doc["expires_at"], doc["filename"], doc["mime"], doc["size"],
            doc["pages"], doc["sha256"], doc.get("status", "ready"), json.dumps(doc.get("analysis") or {}), json.dumps(doc.get("clauses") or [])))

    def docs_for_session(self, sid: str) -> List[dict]:
        rows = self._all("SELECT * FROM documents WHERE session_id=? AND status!='deleted' ORDER BY created_at", (sid,))
        for r in rows:
            r["analysis"] = json.loads(r.pop("analysis_json") or "{}")
            r["clauses"] = json.loads(r.pop("clauses_json") or "[]")
        return rows

    def purge_expired(self, now: Optional[float] = None) -> List[dict]:
        now = now or time.time()
        rows = self._all("SELECT id, session_id FROM documents WHERE expires_at<? AND status!='deleted'", (now,))
        self._x("UPDATE documents SET status='deleted', analysis_json='{}', clauses_json='[]', filename='' WHERE expires_at<? AND status!='deleted'", (now,))
        return rows

    def purge_session(self, sid: str) -> int:
        n = self._x("UPDATE documents SET status='deleted', analysis_json='{}', clauses_json='[]', filename='' WHERE session_id=?", (sid,)).rowcount
        self.end_session(sid, "user_deleted")
        return n

    # ---------- token ledger ----------
    def add_llm_call(self, *, session_id, trace_id, agent, kind, model, usage, cost_usd, latency_ms, status, error, mock):
        self._x("INSERT INTO llm_calls(ts,session_id,trace_id,agent,kind,model,prompt_tokens,output_tokens,thinking_tokens,cached_tokens,"
                "tool_prompt_tokens,total_tokens,in_by_modality,out_by_modality,cost_usd,latency_ms,status,error,mock) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), session_id, trace_id, agent, kind, model, usage.prompt, usage.output, usage.thinking, usage.cached,
                 usage.tool_prompt, usage.total, json.dumps(usage.in_by_modality), json.dumps(usage.out_by_modality),
                 cost_usd, latency_ms, status, (error or "")[:300], int(mock)))

    def session_usage(self, sid: str) -> dict:
        r = self._one("SELECT COALESCE(SUM(total_tokens),0) t, COALESCE(SUM(prompt_tokens+tool_prompt_tokens),0) i, COALESCE(SUM(output_tokens),0) o,"
                      " COALESCE(SUM(thinking_tokens),0) th, COALESCE(SUM(cost_usd),0) c, COUNT(*) n FROM llm_calls WHERE session_id=?", (sid,))
        return {"total_tokens": int(r["t"]), "input_tokens": int(r["i"]), "output_tokens": int(r["o"]),
                "thinking_tokens": int(r["th"]), "cost_usd": float(r["c"]), "calls": int(r["n"])}

    def cost_since(self, ts: float) -> float:
        return float(self._one("SELECT COALESCE(SUM(cost_usd),0) c FROM llm_calls WHERE ts>=?", (ts,))["c"])

    def usage_summary(self, since: float) -> dict:
        by_agent = self._all("SELECT agent, kind, model, COUNT(*) calls, SUM(prompt_tokens+tool_prompt_tokens) input_tokens, SUM(output_tokens) output_tokens,"
                             " SUM(thinking_tokens) thinking_tokens, SUM(cached_tokens) cached_tokens, SUM(total_tokens) total_tokens, SUM(cost_usd) cost_usd,"
                             " AVG(latency_ms) avg_latency_ms, SUM(status!='ok') errors FROM llm_calls WHERE ts>=? GROUP BY agent, kind, model ORDER BY cost_usd DESC", (since,))
        tot = self._one("SELECT COUNT(*) calls, COALESCE(SUM(total_tokens),0) tokens, COALESCE(SUM(cost_usd),0) cost, COUNT(DISTINCT session_id) sessions,"
                        " COALESCE(SUM(mock),0) mock_calls FROM llm_calls WHERE ts>=?", (since,))
        top = self._all("SELECT session_id, SUM(total_tokens) tokens, SUM(cost_usd) cost_usd, COUNT(*) calls FROM llm_calls WHERE ts>=? AND session_id IS NOT NULL"
                        " GROUP BY session_id ORDER BY cost_usd DESC LIMIT 10", (since,))
        series = self._all("SELECT CAST(ts/300 AS INT)*300 bucket, SUM(total_tokens) tokens, SUM(cost_usd) cost_usd, COUNT(*) calls FROM llm_calls WHERE ts>=?"
                           " GROUP BY bucket ORDER BY bucket", (since,))
        lat = [r["latency_ms"] for r in self._all("SELECT latency_ms FROM llm_calls WHERE ts>=? AND status='ok' ORDER BY latency_ms", (since,))]
        pct = lambda q: (lat[min(len(lat) - 1, int(q * len(lat)))] if lat else None)
        return {"totals": tot, "by_agent": by_agent, "top_sessions": top, "series": series,
                "latency_ms": {"p50": pct(0.5), "p95": pct(0.95), "p99": pct(0.99)}}

    def recent_calls(self, limit: int = 100) -> List[dict]:
        return self._all("SELECT * FROM llm_calls ORDER BY id DESC LIMIT ?", (limit,))

    def session_calls(self, sid: str) -> List[dict]:
        return self._all("SELECT ts,agent,kind,model,prompt_tokens,output_tokens,thinking_tokens,total_tokens,cost_usd,latency_ms,status FROM llm_calls WHERE session_id=? ORDER BY id", (sid,))

    # ---------- guardrails ----------
    def add_guardrail(self, session_id, trace_id, stage, rule, action, severity, detail):
        self._x("INSERT INTO guardrail_events(ts,session_id,trace_id,stage,rule,action,severity,detail) VALUES(?,?,?,?,?,?,?,?)",
                (time.time(), session_id, trace_id, stage, rule, action, severity, (detail or "")[:500]))

    def guardrail_summary(self, since: float) -> dict:
        by = self._all("SELECT stage, rule, action, COUNT(*) n FROM guardrail_events WHERE ts>=? GROUP BY stage, rule, action ORDER BY n DESC", (since,))
        recent = self._all("SELECT ts, session_id, stage, rule, action, severity, detail FROM guardrail_events WHERE ts>=? ORDER BY id DESC LIMIT 100", (since,))
        return {"by_rule": by, "recent": recent}

    # ---------- spans ----------
    def add_span(self, trace_id, span_id, parent_id, name, start, duration_ms, status, attrs):
        self._x("INSERT INTO spans(trace_id,span_id,parent_id,name,start,duration_ms,status,attrs) VALUES(?,?,?,?,?,?,?,?)",
                (trace_id, span_id, parent_id, name, start, duration_ms, status, json.dumps(attrs, default=str)[:1000]))

    def recent_traces(self, limit: int = 30) -> List[dict]:
        ids = [r["trace_id"] for r in self._all("SELECT trace_id, MAX(id) m FROM spans GROUP BY trace_id ORDER BY m DESC LIMIT ?", (limit,))]
        out = []
        for t in ids:
            out.append({"trace_id": t, "spans": self._all("SELECT span_id,parent_id,name,start,duration_ms,status,attrs FROM spans WHERE trace_id=? ORDER BY start", (t,))})
        return out

    # ---------- evals ----------
    def add_eval(self, run_id: str, mode: str, passed: bool, metrics: dict, details: dict) -> None:
        self._x("INSERT INTO evals(ts,run_id,mode,passed,metrics_json,details_json) VALUES(?,?,?,?,?,?)",
                (time.time(), run_id, mode, int(passed), json.dumps(metrics), json.dumps(details, default=str)))

    def recent_evals(self, limit: int = 10) -> List[dict]:
        rows = self._all("SELECT ts, run_id, mode, passed, metrics_json FROM evals ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["metrics"] = json.loads(r.pop("metrics_json"))
        return rows

    # ---------- ephemeral tokens ----------
    def add_ephemeral(self, session_id, token_hash, model, expires_at, uses):
        self._x("INSERT INTO ephemeral_tokens(ts,session_id,token_hash,model,expires_at,uses) VALUES(?,?,?,?,?,?)",
                (time.time(), session_id, token_hash, model, expires_at, uses))

    def ephemeral_count(self, session_id: str) -> int:
        return int(self._one("SELECT COUNT(*) n FROM ephemeral_tokens WHERE session_id=?", (session_id,))["n"])
