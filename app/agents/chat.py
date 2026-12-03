"""Text chat agent (also the fallback when the mic is unavailable). Full guardrail pipeline around a tool-using Gemini loop."""
from __future__ import annotations

from typing import Dict, List, Optional

from .. import prompts
from ..guardrails import output as out_guard
from ..guardrails import policy
from ..logging_setup import get_logger
from ..telemetry import span
from ..tokens import BudgetExceeded
from .tools import TOOL_DECLS, ToolBox

log = get_logger("chat")
MAX_TOOL_STEPS = 4
MAX_HISTORY = 16


class ChatService:
    def __init__(self, settings, gw, ledger, guard, limiter):
        self.s, self.gw, self.ledger, self.guard, self.limiter = settings, gw, ledger, guard, limiter
        self.hist: Dict[str, List[Dict]] = {}

    def forget(self, sid: str) -> None:
        self.hist.pop(sid, None)

    async def turn(self, sid: str, docs: List[Dict], text: str, lang: str) -> Dict:
        base = {"lang": lang, "citations": [], "blocked": False, "findings": [], "escalations": []}
        # ---- INPUT GUARD ----
        with span("input_guard"):
            dec = policy.check_user_input(text, lang, self.s, self.limiter, key=sid)
        for r in dec.rules:
            self.guard("input", r, "block" if dec.action == "block" else ("redact" if r == "pii_redacted" else "flag"), "medium" if dec.action == "block" else "low", r, sid)
        if dec.action == "block":
            return {**base, "answer": dec.user_message, "blocked": True, "usage": self.ledger.session_snapshot(sid)}
        if not docs:
            msg = {"en": "Please upload your loan document first.", "ta": "முதலில் உங்கள் கடன் ஆவணத்தை பதிவேற்றவும்.", "hi": "पहले अपना लोन दस्तावेज़ अपलोड करें।"}[lang]
            return {**base, "answer": msg, "usage": self.ledger.session_snapshot(sid)}

        canary = prompts.canary_for(self.s.secret_key, sid)
        escalations: List[Dict] = []
        tb = ToolBox(docs, sid, lambda *a, **k: self.guard(*a, session_id=sid, **k), escalations)
        hist = self.hist.setdefault(sid, [])
        first = not hist
        convo = hist + [{"role": "user", "text": dec.text, "lang": lang}]
        system = prompts.explainer_system(lang, docs, canary)
        citations: List[Dict] = []
        answer = ""
        try:
            for _ in range(MAX_TOOL_STEPS):
                with span("explainer_step"):
                    res = await self.gw.generate(agent="explainer", system=system, history=convo, tools=TOOL_DECLS, session_id=sid, temperature=0.2)
                if res.blocked:
                    self.guard("output", "gemini_safety_block", "block", "medium", res.block_reason, sid)
                    answer = out_guard.NO_SOURCE[lang]
                    break
                if res.function_calls:
                    results = []
                    for fc in res.function_calls[:4]:
                        r = tb.call(fc["name"], fc["args"])
                        citations += r.get("citations", [])
                        results.append({"name": fc["name"], "response": r})
                    convo.append({"role": "model", "text": res.text, "calls": [{"name": c["name"], "args": c["args"]} for c in res.function_calls[:4]]})
                    convo.append({"role": "tool", "results": results})
                    continue
                answer = res.text
                break
            else:
                answer = ""
        except BudgetExceeded as e:
            self.guard("budget", e.scope, "block", "high", e.detail, sid)
            msg = {"en": "This session has reached its usage limit. Please start a new session.", "ta": "இந்த அமர்வின் பயன்பாட்டு வரம்பு முடிந்தது. புதிய அமர்வைத் தொடங்கவும்.",
                   "hi": "इस सत्र की उपयोग सीमा पूरी हो गई। कृपया नया सत्र शुरू करें।"}[lang]
            return {**base, "answer": msg, "blocked": True, "usage": self.ledger.session_snapshot(sid)}

        # ---- OUTPUT GUARD ----
        conf = min(d["analysis"]["confidence"] for d in docs)
        ctx = out_guard.OutputContext(lang=lang, allowed_numbers=tb.facts_numbers() | tb.last_numbers, citations=citations, canary=canary, confidence=conf,
                                      confidence_threshold=self.s.confidence_escalation_threshold, advice_seeking=dec.advice_seeking, first_answer=first, channel="text")
        with span("output_guard"):
            verdict = out_guard.check_answer(answer, ctx)
        for rule, sev, detail in verdict.findings:
            act = "block" if verdict.action == "block" and sev in ("high", "critical") else ("repair" if rule != "disclaimer_appended" else "append")
            self.guard("output", rule, act, sev, detail, sid)
        if any(r == "low_confidence_escalation" for r, _, _ in verdict.findings) and not escalations:
            self.guard("output", "escalated_to_human", "escalate", "medium", f"confidence={conf}", sid)

        if verdict.action != "block":      # only successful, grounded turns enter history
            self.hist[sid] = (hist + [{"role": "user", "text": dec.text, "lang": lang}, {"role": "model", "text": verdict.text}])[-MAX_HISTORY:]
        uniq, seen = [], set()
        for c in citations:
            k = (c.get("page"), c.get("clause_id"))
            if k not in seen and c.get("page") is not None:
                seen.add(k); uniq.append(c)
        return {**base, "answer": verdict.text, "citations": uniq[:6], "blocked": verdict.action == "block",
                "findings": [{"rule": r, "severity": s, "detail": d} for r, s, d in verdict.findings], "escalations": escalations,
                "advice_seeking": dec.advice_seeking, "usage": self.ledger.session_snapshot(sid)}
