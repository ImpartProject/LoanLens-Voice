"""Single sink for every guardrail decision: DB row + Prometheus counter + structured log line."""
from __future__ import annotations

from typing import Optional

from .. import telemetry as tm
from ..logging_setup import get_logger, session_id_var, trace_id_var

log = get_logger("guardrail")


class GuardEvents:
    def __init__(self, store):
        self.store = store

    def __call__(self, stage: str, rule: str, action: str, severity: str = "low", detail: str = "", session_id: Optional[str] = None):
        sid = session_id or session_id_var.get()
        base = rule.split(":")[0]
        tm.GUARD.inc(stage=stage, rule=base, action=action)
        try:
            self.store.add_guardrail(None if sid == "-" else sid, trace_id_var.get(), stage, rule, action, severity, detail)
        except Exception:  # noqa: BLE001 - logging must not break the request path
            pass
        lvl = log.warning if action in ("block", "drop", "neutralize") or severity in ("high", "critical") else log.info
        lvl("guardrail", extra={"event": "guardrail", "stage": stage, "rule": rule, "action": action, "severity": severity, "detail": detail[:200]})
