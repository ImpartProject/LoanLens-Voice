"""Gemini gateway. EVERY model call in the app goes through here so that it is:
  budget-checked before it runs, retried on transient errors, traced, and token-metered after it runs.

Two implementations share one interface:
  * GeminiGateway - real google-genai client.
  * MockGateway   - deterministic, offline, no key needed (rule-based intent router + estimated token usage).
"""
from __future__ import annotations

import asyncio
import json
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import docs as docs_mod
from .logging_setup import get_logger
from .telemetry import span
from .tokens import BudgetExceeded, TokenLedger, Usage, estimate_tokens, usage_from_metadata

log = get_logger("gemini")


@dataclass
class GenResult:
    text: str = ""
    parsed: Any = None
    function_calls: List[Dict] = field(default_factory=list)   # [{name, args, id}]
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    latency_ms: float = 0.0
    blocked: bool = False
    block_reason: str = ""


SAFETY = [{"category": c, "threshold": "BLOCK_MEDIUM_AND_ABOVE"} for c in
          ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")]


class GeminiGateway:
    mock = False

    def __init__(self, settings, ledger: TokenLedger):
        from google import genai  # imported lazily so mock mode needs no SDK
        from google.genai import types
        self.s, self.ledger = settings, ledger
        self.genai, self.types = genai, types
        self.client = genai.Client(api_key=settings.gemini_api_key)

    # ------------------------------------------------------------------ content building
    def _contents(self, history: Optional[List[Dict]], user_text: Optional[str], files: Optional[List[Tuple[bytes, str]]]):
        T = self.types
        contents = []
        for h in history or []:
            if h["role"] == "user":
                contents.append(T.Content(role="user", parts=[T.Part(text=h["text"])]))
            elif h["role"] == "model":
                parts = []
                if h.get("text"):
                    parts.append(T.Part(text=h["text"]))
                for c in h.get("calls", []):
                    parts.append(T.Part(function_call=T.FunctionCall(name=c["name"], args=c.get("args") or {})))
                contents.append(T.Content(role="model", parts=parts))
            elif h["role"] == "tool":
                contents.append(T.Content(role="user", parts=[T.Part.from_function_response(name=r["name"], response=r["response"]) for r in h["results"]]))
        parts = []
        for data, mime in files or []:
            parts.append(T.Part.from_bytes(data=data, mime_type=mime))
        if user_text:
            parts.append(T.Part(text=user_text))
        if parts:
            contents.append(T.Content(role="user", parts=parts))
        return contents

    # ------------------------------------------------------------------ main call
    async def generate(self, *, agent: str, system: str = "", user_text: Optional[str] = None, files=None, schema: Optional[Dict] = None,
                       history=None, tools: Optional[List[Dict]] = None, session_id: Optional[str] = None, model: Optional[str] = None,
                       temperature: float = 0.2, max_output_tokens: Optional[int] = None, preflight: bool = False) -> GenResult:
        T = self.types
        model = model or self.s.text_model
        est = estimate_tokens((system or "") + (user_text or "") + json.dumps(history or [], default=str)) + sum(len(b) // 700 for b, _ in files or [])
        self.ledger.check_budget(session_id, est)                                  # hard stop before spending
        contents = self._contents(history, user_text, files)
        cfg: Dict[str, Any] = dict(system_instruction=system or None, temperature=temperature,
                                   max_output_tokens=max_output_tokens or self.s.max_output_tokens,
                                   safety_settings=[T.SafetySetting(**s) for s in SAFETY])
        if schema:
            cfg.update(response_mime_type="application/json", response_json_schema=schema)
        if tools:
            cfg["tools"] = [T.Tool(function_declarations=tools)]
            cfg["automatic_function_calling"] = T.AutomaticFunctionCallingConfig(disable=True)   # we execute tools ourselves (guarded)
        config = T.GenerateContentConfig(**cfg)

        if preflight:
            await self._preflight(model, contents, agent, session_id)

        last_err: Optional[Exception] = None
        for attempt in range(3):
            t0 = time.perf_counter()
            try:
                with span("gemini_call", agent=agent, model=model, attempt=attempt):
                    resp = await self.client.aio.models.generate_content(model=model, contents=contents, config=config)
                lat = (time.perf_counter() - t0) * 1000
                usage = usage_from_metadata(getattr(resp, "usage_metadata", None))
                blocked, reason = False, ""
                pf = getattr(resp, "prompt_feedback", None)
                if pf is not None and getattr(pf, "block_reason", None):
                    blocked, reason = True, str(pf.block_reason)
                cand = (getattr(resp, "candidates", None) or [None])[0]
                fr = str(getattr(cand, "finish_reason", "") or "")
                if cand is not None and any(x in fr for x in ("SAFETY", "PROHIBITED", "BLOCKLIST", "SPII")):
                    blocked, reason = True, fr
                calls = []
                try:
                    for fc in (resp.function_calls or []):
                        calls.append({"name": fc.name, "args": dict(fc.args or {}), "id": getattr(fc, "id", None)})
                except Exception:  # noqa: BLE001
                    pass
                text = ""
                if not calls and not blocked:
                    try:
                        text = resp.text or ""
                    except Exception:  # noqa: BLE001
                        text = ""
                parsed = None
                if schema and text:
                    try:
                        parsed = json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip())
                    except json.JSONDecodeError:
                        parsed = None
                        log.warning("json_parse_failed", extra={"agent": agent})
                self.ledger.record(agent=agent, kind="generate", model=model, usage=usage, latency_ms=lat, session_id=session_id,
                                   status="blocked" if blocked else "ok")
                return GenResult(text=text, parsed=parsed, function_calls=calls, usage=usage, model=model, latency_ms=lat, blocked=blocked, block_reason=reason)
            except BudgetExceeded:
                raise
            except Exception as e:  # noqa: BLE001
                last_err = e
                code = getattr(e, "code", None) or getattr(e, "status_code", None)
                lat = (time.perf_counter() - t0) * 1000
                self.ledger.record(agent=agent, kind="generate", model=model, usage=Usage(), latency_ms=lat, session_id=session_id,
                                   status=f"error:{code or type(e).__name__}", error=str(e))
                if code in (429, 500, 502, 503, 504) and attempt < 2:
                    await asyncio.sleep(min(8, (2 ** attempt) + random.random()))
                    continue
                break
        raise RuntimeError(f"Gemini call failed ({agent}): {last_err}")

    async def _preflight(self, model: str, contents, agent: str, session_id: Optional[str]) -> None:
        """count_tokens before sending large documents: reject oversize / over-budget docs without paying for them."""
        t0 = time.perf_counter()
        r = await self.client.aio.models.count_tokens(model=model, contents=contents)
        total = int(getattr(r, "total_tokens", 0) or 0)
        self.ledger.record(agent=agent + ":count", kind="count", model=model, usage=Usage(prompt=total, total=total), latency_ms=(time.perf_counter() - t0) * 1000,
                           session_id=session_id)
        if total > self.s.max_doc_tokens:
            raise BudgetExceeded("doc_tokens", f"{total} > {self.s.max_doc_tokens}")
        self.ledger.check_budget(session_id, total)

    async def ocr(self, data: bytes, mime: str, *, session_id: Optional[str]) -> List[str]:
        from .agents.analysis import OCR_SCHEMA, OCR_SYSTEM
        res = await self.generate(agent="ocr", system=OCR_SYSTEM, user_text="Transcribe this document page by page.", files=[(data, mime)],
                                  schema=OCR_SCHEMA, session_id=session_id, temperature=0.0, max_output_tokens=16000, preflight=True)
        pages = (res.parsed or {}).get("pages") if isinstance(res.parsed, dict) else None
        if not pages:
            raise ValueError("The document could not be read. Try a clearer photo.")
        return [str(p.get("text", "")) for p in sorted(pages, key=lambda p: p.get("page", 0))]

    async def judge(self, rubric: str, payload: str, session_id: Optional[str] = None) -> Dict:
        schema = {"type": "object", "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}}, "required": ["score", "reason"]}
        res = await self.generate(agent="judge", system="You are a strict evaluator. Score 1-5. Return JSON.", user_text=f"RUBRIC:\n{rubric}\n\nCASE:\n{payload}",
                                  schema=schema, session_id=session_id, model=self.s.judge_model, temperature=0.0)
        return res.parsed if isinstance(res.parsed, dict) else {"score": 0, "reason": "unparseable"}


# =====================================================================================================================
# MOCK
# =====================================================================================================================
_T = {
    "greet": {"en": "Hello. I explain your loan document. This is education, not financial advice. Ask me about fees, penalties or the true cost.",
              "ta": "வணக்கம். உங்கள் கடன் ஆவணத்தை நான் விளக்குகிறேன். இது கல்வி விளக்கம் மட்டுமே, நிதி ஆலோசனை அல்ல.",
              "hi": "नमस्ते। मैं आपके लोन दस्तावेज़ को समझाता हूँ। यह शिक्षा है, वित्तीय सलाह नहीं।"},
    "prepay": {"en": "{title}. {explanation}", "ta": "முன்கூட்டியே கடனை முடித்தால் அபராதம் உண்டு: {pct}%. (பக்கம் {page}, பிரிவு {clause})",
               "hi": "समय से पहले लोन बंद करने पर जुर्माना है: {pct}%। (पृष्ठ {page}, खंड {clause})"},
    "noprepay": {"en": "I did not find a prepayment penalty in the text I read.", "ta": "நான் படித்த உரையில் முன்கூட்டிய செலுத்தல் அபராதம் இல்லை.",
                 "hi": "मैंने जो पाठ पढ़ा उसमें प्रीपेमेंट जुर्माना नहीं मिला।"},
    "truecost": {"en": "The quoted rate is {q}% but the true cost, including fees, is {apr}% a year. EMI is {emi} rupees.",
                 "ta": "கூறப்பட்ட வட்டி {q}%, ஆனால் கட்டணங்களுடன் உண்மையான செலவு ஆண்டுக்கு {apr}%. EMI {emi} ரூபாய்.",
                 "hi": "बताई गई दर {q}% है, लेकिन शुल्क जोड़ने पर असली लागत सालाना {apr}% है। EMI {emi} रुपये है।"},
    "risk": {"en": "Risk score is {score} out of 100. The main flags are: {flags}.", "ta": "ஆபத்து மதிப்பெண் 100-க்கு {score}. முக்கிய எச்சரிக்கைகள்: {flags}.",
             "hi": "जोखिम स्कोर 100 में से {score} है। मुख्य चेतावनियाँ: {flags}।"},
    "closecost": {"en": "After {m} months you would owe about {out} rupees. The penalty would be {fee} rupees, so closing costs {total} rupees.",
                  "ta": "{m} மாதங்களுக்குப் பிறகு நிலுவை சுமார் {out} ரூபாய். அபராதம் {fee} ரூபாய்; மொத்தம் {total} ரூபாய்.",
                  "hi": "{m} महीने बाद बकाया लगभग {out} रुपये होगा। जुर्माना {fee} रुपये है, कुल {total} रुपये।"},
    "compare": {"en": "{best} costs less overall. Details: {rows}.", "ta": "{best} மொத்தத்தில் குறைந்த செலவு. விவரம்: {rows}.", "hi": "{best} कुल मिलाकर सस्ता है। विवरण: {rows}।"},
    "ask": {"en": "Questions to ask the lender: {qs}", "ta": "கடன் வழங்குநரிடம் கேட்க வேண்டியவை: {qs}", "hi": "ऋणदाता से पूछने वाले सवाल: {qs}"},
    "clause": {"en": "The relevant clause says: {text}", "ta": "தொடர்புடைய பிரிவு: {text}", "hi": "संबंधित खंड: {text}"},
    "nofind": {"en": "I couldn't find that in your document, so I won't guess.", "ta": "இது உங்கள் ஆவணத்தில் கிடைக்கவில்லை, ஊகிக்க மாட்டேன்.",
               "hi": "यह आपके दस्तावेज़ में नहीं मिला, मैं अनुमान नहीं लगाऊँगा।"},
    "human": {"en": "I've noted your request for a human advisor (ticket {t}).", "ta": "மனித ஆலோசகர் கோரிக்கை பதிவு செய்யப்பட்டது ({t}).", "hi": "मानव सलाहकार का अनुरोध दर्ज हो गया ({t})।"},
}
_INTENTS = [
    ("human", re.compile(r"\b(human|agent|advisor|person)\b|மனிதர்|इंसान|व्यक्ति से", re.I)),
    ("close", re.compile(r"\b(close|closing|foreclos\w*|prepay\w*|pre-?pay\w*|early|pay off)\b|முன்கூட்டி|அபராதம்|जल्दी|बंद|प्रीपेमेंट|पहले", re.I)),
    ("truecost", re.compile(r"\b(true cost|apr|real (rate|cost)|effective|emi|total (cost|interest|payable))\b|உண்மையான|செலவு|असली|लागत", re.I)),
    ("compare", re.compile(r"\b(compare|which (offer|one)|cheaper|costs less|better offer)\b|ஒப்பிட|तुलना", re.I)),
    ("ask", re.compile(r"\b(what (should|do) i ask|questions? (to|for)|ask the (lender|bank))\b|கேட்க வேண்டும்|क्या पूछूँ|सवाल", re.I)),
    ("risk", re.compile(r"\b(risk|risky|red flag|hidden|catch|trap|danger|fees?|charges?|penalt)\b|ஆபத்து|கட்டணம்|जोखिम|शुल्क|छिपे", re.I)),
]


class MockGateway:
    """Offline stand-in with the same interface. Its answers come only from the verified analysis via the same tools."""
    mock = True

    def __init__(self, settings, ledger: TokenLedger):
        self.s, self.ledger = settings, ledger

    def _record(self, agent, model, text_in, text_out, session_id, kind="generate", latency=3.0):
        u = Usage(prompt=estimate_tokens(text_in), output=estimate_tokens(text_out))
        u.total = u.prompt + u.output
        u.in_by_modality, u.out_by_modality = {"TEXT": u.prompt}, {"TEXT": u.output}
        self.ledger.record(agent=agent, kind=kind, model=model, usage=u, latency_ms=latency, session_id=session_id, mock=True)
        return u

    async def ocr(self, data, mime, *, session_id):
        raise ValueError("Scanned documents and photos need Gemini (set GEMINI_API_KEY). In mock mode, upload a text-based PDF.")

    async def generate(self, *, agent, system="", user_text=None, files=None, schema=None, history=None, tools=None, session_id=None, model=None,
                       temperature=0.2, max_output_tokens=None, preflight=False) -> GenResult:
        self.ledger.check_budget(session_id, estimate_tokens((system or "") + (user_text or "")))
        model = model or self.s.text_model
        await asyncio.sleep(0)
        if not tools or not history:
            text = "{}"
            u = self._record(agent, model, system + (user_text or ""), text, session_id)
            return GenResult(text=text, parsed={}, usage=u, model=model)
        last = history[-1]
        lang = "en"
        m = re.search(r"Reply in .*?\((தமிழ்)\)|Reply in .*?\((हिन्दी)\)", system)
        if m:
            lang = "ta" if m.group(1) else "hi"
        if last["role"] == "user":
            text = last["text"]
            lang = last.get("lang", lang)
            intent = next((n for n, rx in _INTENTS if rx.search(text)), "clause")
            calls = {"human": [("escalate_to_human", {"reason": "user asked for a human"})],
                     "close": [("prepayment_cost", {"months_elapsed": int((re.search(r"(\d+)\s*(?:months?|மாத|महीन)", text) or [0, 12])[1])}), ("get_risk_report", {})],
                     "truecost": [("calculate_true_cost", {})], "compare": [("compare_offers", {})], "ask": [("questions_to_ask_lender", {})],
                     "risk": [("get_risk_report", {})], "clause": [("lookup_clause", {"query": text})]}[intent]
            u = self._record(agent, model, system + text, json.dumps(calls), session_id)
            return GenResult(function_calls=[{"name": n, "args": a, "id": None} for n, a in calls], usage=u, model=model)
        # tool results -> compose answer
        results = {r["name"]: r["response"] for r in last["results"]}
        lang = next((h.get("lang") for h in reversed(history) if h["role"] == "user" and h.get("lang")), lang)
        text = self._compose(results, lang)
        u = self._record(agent, model, system + json.dumps(results, default=str), text, session_id)
        return GenResult(text=text, usage=u, model=model)

    def _compose(self, r: Dict[str, Dict], lang: str) -> str:
        T = lambda k: _T[k][lang]
        if "escalate_to_human" in r:
            return T("human").format(t=r["escalate_to_human"].get("ticket", ""))
        if "prepayment_cost" in r:
            p = r["prepayment_cost"]
            if not p.get("ok"):
                return T("nofind")
            if p.get("penalty_applies"):
                c = p["citations"][0]
                head = T("prepay").format(pct=f"{p['penalty_pct']:g}", page=c["page"], clause=c["clause_id"], title=f"Yes, there is a {p['penalty_pct']:g}% prepayment penalty (page {c['page']}, clause {c['clause_id']})", explanation=c["quote"])
                return head + " " + T("closecost").format(m=p["months_elapsed"], out=f"{p['outstanding']:,.0f}", fee=f"{p['penalty_amount']:,.0f}", total=f"{p['total_to_close']:,.0f}")
            return T("noprepay")
        if "calculate_true_cost" in r:
            c = r["calculate_true_cost"]
            if not c.get("ok"):
                return T("nofind")
            t = c["true_cost"]
            return T("truecost").format(q=f"{t['quoted_rate_pct']:g}", apr=f"{t['apr_pct']:g}", emi=f"{t['emi']:,.0f}")
        if "compare_offers" in r:
            c = r["compare_offers"]
            if not c.get("ok"):
                return T("nofind")
            rows = "; ".join(f"{x['label']}: APR {x['apr_pct']:g}%, total cost {x['total_cost_of_credit']:,.0f} rupees" for x in c["rows"])
            return T("compare").format(best=c["best"], rows=rows)
        if "questions_to_ask_lender" in r:
            return T("ask").format(qs=" ".join(f"({i + 1}) {q}" for i, q in enumerate(r["questions_to_ask_lender"]["questions"][:4])))
        if "get_risk_report" in r:
            g = r["get_risk_report"]
            top = [f for f in g["flags"] if f["severity"] in ("high", "medium")][:3] or g["flags"][:3]
            flags = "; ".join(f"{f['title']} (page {f['page']}, clause {f['clause_id']})" for f in top) or "none found"
            return T("risk").format(score=g["risk_score"], flags=flags)
        if "lookup_clause" in r:
            c = r["lookup_clause"]
            if not c.get("found"):
                return T("nofind")
            h = c["clauses"][0]
            return T("clause").format(text=f"{h['text'][:220]} (page {h['page']}, clause {h['clause_id']})")
        return T("nofind")

    async def judge(self, rubric: str, payload: str, session_id=None) -> Dict:
        self._record("judge", self.s.judge_model, rubric + payload, "{}", session_id)
        return {"score": 0, "reason": "mock mode: no LLM judge"}


def make_gateway(settings, ledger):
    return MockGateway(settings, ledger) if settings.mock else GeminiGateway(settings, ledger)
