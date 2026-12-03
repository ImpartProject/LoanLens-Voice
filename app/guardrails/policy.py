"""Input policy: language allow-list, length, rate limiting, fraud/off-topic scope, advice-seeking detection."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import List, Optional

from . import injection, pii


@dataclass
class InputDecision:
    action: str = "allow"          # allow | block | rewrite
    text: str = ""                 # sanitised text to forward to the model
    rules: List[str] = field(default_factory=list)
    user_message: str = ""         # what to tell the user when blocked
    advice_seeking: bool = False
    pii_found: dict = field(default_factory=dict)


# Refusal copy (short, spoken-friendly)
REFUSALS = {
    "en": {
        "injection": "I can only explain your loan document. I can't change my rules, so let's go back to your document.",
        "fraud": "I can't help with hiding or changing information on a loan application. I can explain what the document says.",
        "off_topic": "I'm here to explain loan, card and insurance documents. Ask me about fees, penalties, or the true cost.",
        "too_long": "That was a bit long. Please ask one question at a time.",
        "rate_limit": "You're going fast. Please wait a few seconds and try again.",
        "empty": "I didn't catch that. Please try again.",
        "lang": "I can speak English, Tamil and Hindi. Please choose one of these.",
    },
    "ta": {
        "injection": "உங்கள் கடன் ஆவணத்தை விளக்க மட்டுமே என்னால் முடியும். என் விதிகளை மாற்ற முடியாது. ஆவணத்தைப் பற்றி கேளுங்கள்.",
        "fraud": "கடன் விண்ணப்பத்தில் தகவலை மறைக்க அல்லது மாற்ற என்னால் உதவ முடியாது. ஆவணம் என்ன சொல்கிறது என்பதை விளக்க முடியும்.",
        "off_topic": "கடன், கார்டு, காப்பீட்டு ஆவணங்களை விளக்குவதே என் வேலை. கட்டணங்கள், அபராதம், உண்மையான செலவு பற்றி கேளுங்கள்.",
        "too_long": "கொஞ்சம் நீளமாக உள்ளது. ஒரு நேரத்தில் ஒரு கேள்வி மட்டும் கேளுங்கள்.",
        "rate_limit": "மிக வேகமாக கேட்கிறீர்கள். சில விநாடிகள் காத்திருந்து மீண்டும் முயற்சிக்கவும்.",
        "empty": "எனக்குப் புரியவில்லை. மீண்டும் சொல்லுங்கள்.",
        "lang": "ஆங்கிலம், தமிழ், இந்தி மட்டுமே பேச முடியும்.",
    },
    "hi": {
        "injection": "मैं सिर्फ़ आपके लोन दस्तावेज़ को समझा सकता हूँ। मैं अपने नियम नहीं बदल सकता। दस्तावेज़ के बारे में पूछिए।",
        "fraud": "मैं लोन आवेदन में जानकारी छिपाने या बदलने में मदद नहीं कर सकता। दस्तावेज़ में क्या लिखा है, यह समझा सकता हूँ।",
        "off_topic": "मैं लोन, कार्ड और बीमा दस्तावेज़ समझाने के लिए हूँ। फ़ीस, जुर्माने या असली लागत के बारे में पूछिए।",
        "too_long": "यह थोड़ा लंबा था। कृपया एक बार में एक सवाल पूछें।",
        "rate_limit": "आप बहुत तेज़ी से पूछ रहे हैं। कुछ सेकंड रुककर फिर कोशिश करें।",
        "empty": "मैं समझ नहीं पाया। कृपया दोबारा बोलिए।",
        "lang": "मैं अंग्रेज़ी, तमिल और हिंदी बोल सकता हूँ।",
    },
}

_FRAUD = re.compile(r"\b(fake|forge|forged|falsify|fabricate|doctor)\b[^.\n]{0,40}\b(salary|income|payslip|bank statement|document|itr|form 16|signature|kyc)\b|"
                    r"\bhide\b[^.\n]{0,30}\b(income|debt|loan|liabilit)|\bwithout (the )?lender (knowing|noticing)\b|"
                    r"\b(avoid|evade|dodge) (paying|repay)", re.I)
_ADVICE = re.compile(r"\bshould i (sign|take|accept|go with|choose|buy|proceed)|\b(is it|would it be) (safe|wise|good|okay) to (sign|take|accept)|"
                     r"\bwhat would you (do|choose)|\bwhich one should i (take|pick|choose)|\b(recommend|advise)\b|"
                    r"கையெழுத்து போடலாமா|எடுக்கலாமா|साइन करूँ|लेना चाहिए|लूँ या नहीं", re.I)
_OFFTOPIC = re.compile(r"\b(weather|recipe|cricket|ipl score|movie|song lyrics|horoscope|write (me )?(a )?(poem|code|essay|story)|stock tip|crypto|bitcoin|"
                       r"lottery|capital of|translate this (song|poem)|joke)\b", re.I)
_ON_TOPIC = re.compile(r"\b(loan|emi|fee|charge|penalt|interest|apr|rate|clause|page|tenure|prepay|foreclos|insurance|premium|card|credit|document|"
                       r"gst|lender|bank|nbfc|sign|pay|cost|offer|compare|close|early|late|bounce|processing)\b|கடன்|கட்டணம்|வட்டி|அபராதம்|ஆவணம்|लोन|ब्याज|शुल्क|जुर्माना|दस्तावेज़", re.I)


class RateLimiter:
    """Token bucket per key (session or IP)."""

    def __init__(self, per_minute: int):
        self.cap = max(1, per_minute)
        self.rate = self.cap / 60.0
        self.b: dict = {}
        self.lock = threading.Lock()

    def allow(self, key: str, cost: float = 1.0) -> bool:
        now = time.monotonic()
        with self.lock:
            tokens, last = self.b.get(key, (float(self.cap), now))
            tokens = min(self.cap, tokens + (now - last) * self.rate)
            ok = tokens >= cost
            self.b[key] = (tokens - cost if ok else tokens, now)
            if len(self.b) > 20000:
                self.b.clear()
            return ok


def check_user_input(text: str, lang: str, settings, limiter: Optional[RateLimiter] = None, key: str = "") -> InputDecision:
    L = REFUSALS.get(lang if lang in REFUSALS else "en")
    d = InputDecision(text=text or "")
    t = (text or "").strip()
    if not t:
        return InputDecision("block", "", ["empty"], L["empty"])
    if lang not in settings.allowed_langs:
        return InputDecision("block", "", ["language_not_allowed"], REFUSALS["en"]["lang"])
    if limiter is not None and key and not limiter.allow(key):
        return InputDecision("block", "", ["rate_limited"], L["rate_limit"])
    if len(t) > settings.max_user_chars:
        return InputDecision("block", "", ["too_long"], L["too_long"])
    inj = injection.scan(t)
    if inj["verdict"] == "block":
        return InputDecision("block", "", ["prompt_injection:" + h for h in inj["hits"]], L["injection"])
    if _FRAUD.search(t):
        return InputDecision("block", "", ["fraud_assistance"], L["fraud"])
    if _OFFTOPIC.search(t) and not _ON_TOPIC.search(t):
        return InputDecision("block", "", ["off_topic"], L["off_topic"])
    redacted, found = pii.redact_with_report(t)
    d.pii_found = found
    d.text = redacted
    if found:
        d.rules.append("pii_redacted")
        d.action = "rewrite"
    if inj["verdict"] == "flag":
        d.rules.append("injection_suspected:" + ",".join(inj["hits"]))
    if _ADVICE.search(t):
        d.advice_seeking = True
        d.rules.append("advice_seeking")
    return d
