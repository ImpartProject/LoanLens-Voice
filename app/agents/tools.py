"""Tool belt shared by the text chat and the Live voice agent. Read-only by construction (least privilege):
no tool can write, send, pay or fetch anything, so a successful prompt injection has nothing to abuse.
Every result carries `citations` so the UI and the output guard can verify what the model says."""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from .. import docs as docs_mod
from .. import finance
from ..guardrails.output import collect_numbers
from ..logging_setup import new_id
from ..telemetry import TOOL_CALLS

TOOL_DECLS: List[Dict] = [
    {"name": "lookup_clause", "description": "Find the document clauses most relevant to the user's question. Returns verbatim clause text with page and clause id.",
     "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING", "description": "What to look for, in English keywords (e.g. 'prepayment penalty')"},
                                                       "doc_index": {"type": "INTEGER", "description": "Which uploaded document (0-based). Default 0."}}, "required": ["query"]}},
    {"name": "get_risk_report", "description": "Risk score, red flags (each with page and clause) and positives for a document.",
     "parameters": {"type": "OBJECT", "properties": {"doc_index": {"type": "INTEGER"}}}},
    {"name": "calculate_true_cost", "description": "True cost of the loan: APR including all upfront and monthly fees versus the quoted rate, EMI, total interest and total payable.",
     "parameters": {"type": "OBJECT", "properties": {"doc_index": {"type": "INTEGER"}}}},
    {"name": "prepayment_cost", "description": "What it costs to close the loan early after a number of months, including any penalty.",
     "parameters": {"type": "OBJECT", "properties": {"months_elapsed": {"type": "INTEGER", "description": "Months of EMIs already paid"}, "doc_index": {"type": "INTEGER"}}, "required": ["months_elapsed"]}},
    {"name": "compare_offers", "description": "Compare all uploaded offers by true cost and APR.", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "questions_to_ask_lender", "description": "Specific questions the borrower should ask the lender, based on the flagged clauses.",
     "parameters": {"type": "OBJECT", "properties": {"doc_index": {"type": "INTEGER"}}}},
    {"name": "escalate_to_human", "description": "Hand over to a human advisor when confidence is low, the user asks, or the question is outside the document.",
     "parameters": {"type": "OBJECT", "properties": {"reason": {"type": "STRING"}}, "required": ["reason"]}},
]

_ASK = {
    "prepayment_penalty": "Can the prepayment penalty be waived or reduced, and does it apply to part-payments too?",
    "upfront_fee": "Can the processing and documentation fees be reduced or waived, and are they deducted from the amount I receive?",
    "rate_reset": "How often can the interest rate change, who decides, how much notice will I get, and can I switch to a fixed rate?",
    "late_fee": "What exactly is charged if I pay late, and is there a grace period?",
    "bounce_fee": "Is there any charge if an EMI fails, and can I change the payment date?",
    "insurance_addon": "Is this insurance mandatory? Can I opt out or buy my own cover, and how is the premium financed?",
    "acceleration": "Under what conditions can you demand the full loan back, and what notice do I get?",
    "high_interest": "What is the full annual interest rate if I do not pay in full, and how can I avoid it?",
    "card_fee": "Can the annual and cash-advance fees be waived?",
    "unilateral_terms": "Which terms can you change without my consent, and how will you tell me?",
    "document_injection": "Why does this document contain text addressed to an AI assistant? Please give me a clean copy.",
}


class ToolBox:
    def __init__(self, docs: List[Dict], session_id: str, on_event: Callable, escalated: Optional[List[Dict]] = None):
        self.docs, self.session_id, self.on_event = docs, session_id, on_event
        self.escalations = escalated if escalated is not None else []
        self.last_numbers: set = set()

    # --------------------------------------------------------------------------------------------
    def _doc(self, args: Dict) -> Optional[Dict]:
        try:
            i = int(args.get("doc_index", 0) or 0)
        except (TypeError, ValueError):
            i = 0
        return self.docs[i] if 0 <= i < len(self.docs) else (self.docs[0] if self.docs else None)

    def facts_numbers(self) -> set:
        acc: set = set()
        for d in self.docs:
            collect_numbers(d["analysis"], acc)
            for c in d["clauses"]:
                collect_numbers(c["text"], acc)
        return acc

    def call(self, name: str, args: Optional[Dict] = None) -> Dict:
        args = args if isinstance(args, dict) else {}
        TOOL_CALLS.inc(tool=name)
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            self.on_event("tool", "unknown_tool", "block", "medium", name)
            return {"ok": False, "error": "unknown_tool", "citations": []}
        if not self.docs and name != "escalate_to_human":
            return {"ok": False, "error": "no_document_uploaded", "citations": []}
        try:
            res = fn(args)
        except Exception as e:  # noqa: BLE001 - tools never crash the session
            self.on_event("tool", "tool_error", "flag", "medium", f"{name}: {e}")
            return {"ok": False, "error": "tool_failed", "citations": []}
        res.setdefault("citations", [])
        collect_numbers(res, self.last_numbers)
        return res

    # --------------------------------------------------------------------------------------------
    def t_lookup_clause(self, a: Dict) -> Dict:
        d = self._doc(a)
        q = str(a.get("query", ""))[:200]
        hits = docs_mod.search_clauses(q, d["clauses"], 3)
        if not hits:
            return {"ok": True, "found": False, "message": "No matching clause found in the document.", "citations": []}
        return {"ok": True, "found": True, "clauses": [{"page": c["page"], "clause_id": c["clause_id"], "heading": c["heading"], "text": c["text"][:600]} for c in hits],
                "citations": [{"page": c["page"], "clause_id": c["clause_id"], "quote": c["text"][:240]} for c in hits]}

    def t_get_risk_report(self, a: Dict) -> Dict:
        an = self._doc(a)["analysis"]
        return {"ok": True, "risk_score": an["risk_score"], "risk_band": an["risk_band"], "confidence": an["confidence"],
                "flags": [{"severity": f["severity"], "title": f["title"], "explanation": f["explanation"], "page": f["page"], "clause_id": f["clause_id"], "quote": f["quote"]} for f in an["flags"]],
                "positives": [p["title"] for p in an["positives"]], "note": "Absence of a flag means it was not found in the text that was read.",
                "citations": [{"page": f["page"], "clause_id": f["clause_id"], "quote": f["quote"], "severity": f["severity"]} for f in an["flags"][:6]]}

    def t_calculate_true_cost(self, a: Dict) -> Dict:
        an = self._doc(a)["analysis"]
        tc = an.get("true_cost")
        if not tc:
            return {"ok": False, "error": "insufficient_terms", "missing": an.get("missing") or ["terms"], "citations": []}
        cites = [{"page": f["page"], "clause_id": f["clause_id"], "quote": f.get("quote", "")} for f in tc.get("fees_included", []) if f.get("page")]
        return {"ok": True, "true_cost": tc, "explanation": "APR is the yearly cost of the loan after counting fees that reduce the money you receive.", "citations": cites[:5]}

    def t_prepayment_cost(self, a: Dict) -> Dict:
        an = self._doc(a)["analysis"]
        t = an["terms"]
        fee = next((f for f in an["fees"] if f["kind"] == "prepayment" and f.get("percent") is not None), None)
        if not (t.get("principal") and t.get("quoted_rate_pct") and t.get("tenure_months")):
            return {"ok": False, "error": "insufficient_terms", "citations": []}
        try:
            m = max(0, min(int(a.get("months_elapsed", 0)), int(t["tenure_months"])))
        except (TypeError, ValueError):
            return {"ok": False, "error": "bad_months", "citations": []}
        if not fee:
            r = finance.prepayment_cost(t["principal"], t["quoted_rate_pct"], int(t["tenure_months"]), m, 0.0, flat=t.get("interest_method") == "flat")
            return {"ok": True, **r, "note": "No prepayment penalty was found in the document text.", "citations": []}
        r = finance.prepayment_cost(t["principal"], t["quoted_rate_pct"], int(t["tenure_months"]), m, float(fee["percent"]), fee.get("lockin_months"), t.get("interest_method") == "flat")
        return {"ok": True, **r, "lockin_months": fee.get("lockin_months"), "citations": [{"page": fee["page"], "clause_id": fee["clause_id"], "quote": fee["quote"]}]}

    def t_compare_offers(self, a: Dict) -> Dict:
        offers = [{"label": d["analysis"]["filename"], "true_cost": d["analysis"]["true_cost"]} for d in self.docs if d["analysis"].get("true_cost")]
        if len(offers) < 2:
            return {"ok": False, "error": "need_two_offers_with_complete_terms", "citations": []}
        r = finance.compare_offers(offers)
        cites = []
        for d in self.docs:
            for f in d["analysis"]["true_cost"].get("fees_included", [])[:2] if d["analysis"].get("true_cost") else []:
                if f.get("page"):
                    cites.append({"page": f["page"], "clause_id": f["clause_id"], "doc": d["analysis"]["filename"]})
        return {"ok": True, **r, "citations": cites[:4]}

    def t_questions_to_ask_lender(self, a: Dict) -> Dict:
        an = self._doc(a)["analysis"]
        qs, cites = [], []
        for f in an["flags"]:
            q = _ASK.get(f["category"])
            if q and q not in qs:
                qs.append(q)
                cites.append({"page": f["page"], "clause_id": f["clause_id"], "quote": f["quote"]})
        qs.append("Please give me the Key Fact Statement with the APR and all charges in writing before I sign.")
        return {"ok": True, "questions": qs[:6], "citations": cites[:4]}

    def t_escalate_to_human(self, a: Dict) -> Dict:
        tid = "ESC-" + new_id(6).upper()
        reason = str(a.get("reason", ""))[:200]
        self.escalations.append({"ticket": tid, "reason": reason})
        self.on_event("tool", "escalate_to_human", "escalate", "medium", f"{tid}: {reason}")
        return {"ok": True, "ticket": tid, "message": "A human advisor can follow up. For now, please confirm key terms with the lender in writing.", "citations": []}
