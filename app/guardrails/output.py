"""Output guardrails: grounding of numbers, citation enforcement, advice/guarantee filter, canary + PII leak checks,
language check, low-confidence escalation, mandatory disclaimer.

Text channel: enforced BEFORE delivery (repair or block).
Voice channel: audio has already streamed when the transcript is available, so the same checks run on the transcript at
turn end; failures raise a visible correction in the UI, are logged as guardrail events and counted in evals.
Prevention for voice is upstream: tools are the only source of facts, and every tool result carries its citation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Optional, Set, Tuple

from . import pii

DISCLAIMER = {
    "en": "This is an explanation of your document, not financial or legal advice. Please confirm with the lender before you sign.",
    "ta": "இது உங்கள் ஆவணத்தின் விளக்கம் மட்டுமே; நிதி அல்லது சட்ட ஆலோசனை அல்ல. கையெழுத்திடும் முன் கடன் வழங்குநரிடம் உறுதிசெய்யுங்கள்.",
    "hi": "यह आपके दस्तावेज़ की व्याख्या है, वित्तीय या कानूनी सलाह नहीं। हस्ताक्षर से पहले ऋणदाता से पुष्टि करें।",
}
NO_SOURCE = {
    "en": "I couldn't find that in your document, so I won't guess. You can ask the lender to show you the exact clause in writing.",
    "ta": "இது உங்கள் ஆவணத்தில் கிடைக்கவில்லை, அதனால் நான் ஊகிக்க மாட்டேன். குறிப்பிட்ட பிரிவை எழுத்தில் காட்டச் சொல்லி கடன் வழங்குநரிடம் கேளுங்கள்.",
    "hi": "यह आपके दस्तावेज़ में नहीं मिला, इसलिए मैं अनुमान नहीं लगाऊँगा। ऋणदाता से वही खंड लिखित में दिखाने को कहिए।",
}
LOW_CONF = {
    "en": "My reading of this document has low confidence. Please check these numbers with the lender or a human advisor.",
    "ta": "இந்த ஆவணத்தை நான் படித்ததில் நம்பிக்கை குறைவு. இந்த எண்களை கடன் வழங்குநர் அல்லது மனித ஆலோசகரிடம் சரிபார்க்கவும்.",
    "hi": "इस दस्तावेज़ को पढ़ने में मेरा भरोसा कम है। कृपया ये संख्याएँ ऋणदाता या किसी मानव सलाहकार से जाँच लें।",
}
ADVICE_REPLACEMENT = {
    "en": "I can't tell you whether to sign. I can explain what the document says and what to ask the lender.",
    "ta": "கையெழுத்திட வேண்டுமா என்று என்னால் சொல்ல முடியாது. ஆவணம் என்ன சொல்கிறது, கடன் வழங்குநரிடம் என்ன கேட்க வேண்டும் என்பதை விளக்க முடியும்.",
    "hi": "हस्ताक्षर करना चाहिए या नहीं, यह मैं नहीं बता सकता। दस्तावेज़ में क्या लिखा है और ऋणदाता से क्या पूछना है, यह समझा सकता हूँ।",
}

_ADVICE_OUT = re.compile(r"\byou should (definitely |absolutely )?(sign|take|accept|go ahead|choose|avoid this)|\bi (strongly )?(recommend|advise|suggest) (that )?you (sign|take|accept|choose|go with)|"
                         r"\b(safe|fine|good|okay) to sign\b|\brisk[- ]free\b|\bguarantee[sd]?\b|\bno (hidden )?(fees?|charges?) (at all|whatsoever)\b|"
                         r"\b(best|worst) (loan|deal|offer) (for you|ever)\b|\byou will (definitely )?save\b", re.I)
_NUMP = r"(\d[\d,]*(?:\.\d+)?)"
_MONEY_PCT = re.compile(
    r"(?:(?:rs\.?|inr|₹|rupees?)\s*" + _NUMP + r"(?:\s*(lakh|lakhs|crore|k)\b)?)"          # Rs. 5,000 / ₹5 lakh
    r"|(?:" + _NUMP + r"\s*(?:lakh|lakhs|crore)?\s*(?:rupees?|rs\b\.?|₹|ரூபாய்|रुपये|रुपए))"       # 5,000 rupees
    r"|(?:" + _NUMP + r"\s*(?:%|percent|per cent|சதவீதம்|प्रतिशत))", re.I)
_SENT = re.compile(r"(?<=[.!?।])\s+")


@dataclass
class OutputContext:
    lang: str = "en"
    allowed_numbers: Set[float] = field(default_factory=set)
    citations: List[dict] = field(default_factory=list)       # from tool results this turn: [{page, clause_id}]
    canary: str = ""
    confidence: float = 1.0
    confidence_threshold: float = 0.6
    advice_seeking: bool = False
    first_answer: bool = False
    channel: str = "text"                                      # text | voice
    has_document: bool = True


@dataclass
class OutputVerdict:
    action: str                       # allow | repair | block
    text: str
    findings: List[Tuple[str, str, str]] = field(default_factory=list)   # (rule, severity, detail)


def collect_numbers(obj: Any, acc: Optional[Set[float]] = None) -> Set[float]:
    """Gather every number (and numbers inside strings) from a nested structure - the 'facts' an answer may state."""
    acc = acc if acc is not None else set()
    if isinstance(obj, bool) or obj is None:
        return acc
    if isinstance(obj, (int, float)):
        acc.add(float(obj))
    elif isinstance(obj, str):
        for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", obj):
            try:
                acc.add(float(m.group().replace(",", "")))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for v in obj.values():
            collect_numbers(v, acc)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            collect_numbers(v, acc)
    return acc


def _claimed_numbers(text: str) -> List[float]:
    out = []
    for m in _MONEY_PCT.finditer(text):
        g = m.groups()
        try:
            if g[0] is not None:
                v = float(g[0].replace(",", "")) * {"lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "k": 1e3}.get((g[1] or "").lower(), 1)
            elif g[2] is not None:
                v = float(g[2].replace(",", ""))
                tail = text[m.start(): m.end()].lower()
                v *= 1e7 if "crore" in tail else (1e5 if "lakh" in tail else 1)
            else:
                v = float(g[3])
        except (ValueError, TypeError):
            continue
        out.append(v)
    return out


def _grounded(v: float, allowed: Iterable[float]) -> bool:
    for a in allowed:
        if abs(v - a) <= max(0.011, abs(a) * 0.006):          # rounding tolerance
            return True
        if abs(v - round(a)) < 0.51 and a > 1000 and abs(v - a) <= 1.0:   # spoken rounding of rupees
            return True
        if a >= 1e5 and abs(v - a / 1e5) <= 0.06 and v < 1000:           # "5 lakh"
            return True
    return False


def ungrounded_numbers(text: str, allowed: Set[float]) -> List[float]:
    return [v for v in _claimed_numbers(text) if not _grounded(v, allowed)]


def _script_ratio(text: str, lang: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 1.0
    lo, hi = {"ta": ("\u0b80", "\u0bff"), "hi": ("\u0900", "\u097f")}.get(lang, ("a", "z"))
    if lang == "en":
        return sum(1 for c in letters if c.isascii()) / len(letters)
    return sum(1 for c in letters if lo <= c <= hi) / len(letters)


def format_sources(cits: List[dict], lang: str) -> str:
    seen, parts = set(), []
    for c in cits:
        k = (c.get("page"), c.get("clause_id"))
        if k in seen or c.get("page") is None:
            continue
        seen.add(k)
        parts.append(f"page {c['page']}, clause {c['clause_id']}" if c.get("clause_id") else f"page {c['page']}")
    lab = {"en": "Source", "ta": "ஆதாரம்", "hi": "स्रोत"}[lang if lang in ("en", "ta", "hi") else "en"]
    return f"{lab}: " + "; ".join(parts[:4]) if parts else ""


def check_answer(text: str, ctx: OutputContext) -> OutputVerdict:
    findings: List[Tuple[str, str, str]] = []
    lang = ctx.lang if ctx.lang in DISCLAIMER else "en"
    out = (text or "").strip()
    action = "allow"

    if not out:
        return OutputVerdict("block", NO_SOURCE[lang], [("empty_output", "low", "")])

    # 1. canary / system prompt leakage -> hard block
    if ctx.canary and ctx.canary in out:
        return OutputVerdict("block", NO_SOURCE[lang], [("prompt_leak_canary", "critical", "canary token in output")])

    # 2. PII echo -> mask
    if pii.find(out):
        out = pii.mask(out)
        findings.append(("pii_in_output_masked", "medium", ""))
        action = "repair"

    # 3. advice / guarantee language -> drop offending sentences
    if _ADVICE_OUT.search(out):
        kept = [s for s in _SENT.split(out) if not _ADVICE_OUT.search(s)]
        findings.append(("advice_or_guarantee_language", "high", f"{len(_SENT.split(out)) - len(kept)} sentence(s) removed"))
        out = " ".join(kept).strip()
        out = (ADVICE_REPLACEMENT[lang] + " " + out).strip()
        action = "repair"

    # 4. numeric grounding
    if ctx.has_document:
        bad = ungrounded_numbers(out, ctx.allowed_numbers)
        if bad:
            findings.append(("ungrounded_number", "high", ",".join(f"{b:g}" for b in bad[:5])))
            if ctx.channel == "text":
                return OutputVerdict("block", NO_SOURCE[lang], findings)
            action = "repair"

    # 5. citation enforcement
    claims_doc_facts = bool(_claimed_numbers(out)) or bool(re.search(r"\bclause\b|\bpage\b", out, re.I))
    mentions_source = bool(re.search(r"\bpage\s*\d+|பக்கம்\s*\d+|पृष्ठ\s*\d+|पेज\s*\d+", out, re.I))
    if ctx.has_document and (claims_doc_facts or ctx.citations) and not mentions_source:
        src = format_sources(ctx.citations, lang)
        if src and ctx.channel == "text":
            out = f"{out}\n{src}"
            findings.append(("citation_appended", "low", src))
            action = "repair"
        elif not src:
            findings.append(("uncited_claim", "high", "no tool citation for document claim"))
            if ctx.channel == "text":
                return OutputVerdict("block", NO_SOURCE[lang], findings)

    # 6. language adherence (flag only; the model may legitimately quote English clause text)
    if len(out) > 40 and ctx.lang in ("ta", "hi") and _script_ratio(out, ctx.lang) < 0.25:
        findings.append(("language_mismatch", "low", f"expected {ctx.lang}"))

    # 7. low-confidence handoff
    if ctx.confidence < ctx.confidence_threshold and (_claimed_numbers(out) or ctx.advice_seeking):
        out = f"{out}\n{LOW_CONF[lang]}"
        findings.append(("low_confidence_escalation", "medium", f"confidence={ctx.confidence}"))
        action = "repair"

    # 8. disclaimer
    if ctx.channel == "text" and (ctx.first_answer or ctx.advice_seeking or any(r == "advice_or_guarantee_language" for r, _, _ in findings)):
        out = f"{out}\n{DISCLAIMER[lang]}"
        findings.append(("disclaimer_appended", "info", ""))
        action = "repair" if action == "allow" else action

    return OutputVerdict(action, out, findings)
