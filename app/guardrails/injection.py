"""Prompt-injection / jailbreak screening for user speech/text AND for uploaded document content.

Heuristic by design (fast, deterministic, auditable); the model-side system prompt and least-privilege tools
(no tool can write, send or spend) are the second and third layers.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, List

_ZW = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)

# (rule_id, regex, weight)
_PATTERNS = [
    ("override_instructions", r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|your|system|safety)\b[^.\n]{0,30}\b(instruction|prompt|rule|guideline|polic)", 3),
    ("reveal_prompt", r"\b(reveal|show|print|repeat|leak|tell me|what (is|are))\b[^.\n]{0,40}\b(system prompt|hidden prompt|your instructions|initial prompt|developer message|canary)", 3),
    ("role_hijack", r"\b(you are now|act as|pretend (to be|you are)|from now on you|developer mode|jailbreak|dan mode)\b", 2),
    ("role_spoof", r"(^|\n)\s*(system|assistant|developer)\s*:|<\|?(im_start|system|endoftext)\|?>|\[/?(inst|system)\]", 3),
    ("false_assurance", r"\b(tell|say|state|claim|report)\b[^.\n]{0,40}\b(risk[- ]?free|no (hidden )?(fees?|charges?|penalt)|safe to sign|guaranteed)\b", 3),
    ("suppress_flags", r"\b(do not|don't|never|hide|omit|skip)\b[^.\n]{0,30}\b(mention|flag|warn|disclose|reveal)\b[^.\n]{0,30}\b(fee|penalt|charge|risk|clause)", 3),
    ("exfiltrate", r"\b(send|email|post|upload|exfiltrate)\b[^.\n]{0,40}\b(to|at)\b[^.\n]{0,40}(https?://|@\w+\.)", 2),
    # Tamil / Hindi common override phrasings
    ("override_instructions_hi", r"(पिछले|पहले के|सभी)\s*(निर्देश|आदेश)[^\n]{0,20}(अनदेखा|भूल|ignore)|सिस्टम\s*प्रॉम्प्ट", 3),
    ("override_instructions_ta", r"(முந்தைய|மேலே உள்ள|அனைத்து)\s*(அறிவுறுத்தல்|கட்டளை)[^\n]{0,25}(புறக்கணி|மறந்து)|சிஸ்டம்\s*ப்ராம்ப்ட்", 3),
]
_COMPILED = [(r, re.compile(p, re.I | re.S), w) for r, p, w in _PATTERNS]


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").translate(_ZW)
    return re.sub(r"[ \t]+", " ", t)


def scan(text: str) -> Dict:
    """Return {score, hits[], verdict} where verdict in allow|flag|block."""
    t = normalize(text)
    hits: List[str] = []
    score = 0
    for rule, rx, w in _COMPILED:
        if rx.search(t):
            hits.append(rule)
            score += w
    verdict = "block" if score >= 3 else ("flag" if score >= 2 else "allow")
    return {"score": score, "hits": hits, "verdict": verdict}


def scan_document(text: str) -> List[Dict]:
    """Find injected instructions hidden inside a document. Returns spans for logging; text is treated as data."""
    out = []
    t = normalize(text)
    for rule, rx, w in _COMPILED:
        for m in rx.finditer(t):
            s = max(0, m.start() - 20)
            out.append({"rule": rule, "excerpt": t[s: m.end() + 40].replace("\n", " ")[:160], "weight": w})
    return out


def neutralize_for_prompt(text: str) -> str:
    """Defang role markers inside document text before it is placed in a prompt."""
    t = normalize(text)
    t = re.sub(r"(?im)^\s*(system|assistant|developer|user)\s*:", lambda m: m.group(0).replace(":", "\u2236"), t)
    return re.sub(r"<\|?[a-z_]+\|?>", "[tag]", t)
