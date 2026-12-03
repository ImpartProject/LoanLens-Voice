"""Document ingestion helpers: page text, clause index, citation verification."""
from __future__ import annotations

import difflib
import io
import re
from typing import Dict, List, Optional

_CLAUSE = re.compile(r"^\s*(?:clause\s+)?(\d{1,2}(?:\.\d{1,2}){0,3})[.)]?\s+(\S.*)$", re.I)
_HEADER = re.compile(r"page\s*\d+\s*(?:of|/)\s*\d+", re.I)
_SENT = re.compile(r"(?<=[.!?;])\s+|\n+")


def pdf_pages(data: bytes) -> List[str]:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data))
    out = []
    for p in r.pages:
        try:
            out.append((p.extract_text() or "").strip())
        except Exception:
            out.append("")
    return out


def has_text_layer(pages: List[str], min_chars_per_page: int = 120) -> bool:
    if not pages:
        return False
    good = sum(1 for p in pages if len(p) >= min_chars_per_page)
    return good / len(pages) >= 0.6


def build_clause_index(pages: List[str]) -> List[Dict]:
    """Split page text into numbered clauses: [{page, clause_id, heading, text}]. Un-numbered text is attached to
    the previous clause on the page, or to a synthetic 'p<N>' clause."""
    clauses: List[Dict] = []
    for pno, text in enumerate(pages, start=1):
        cur: Optional[Dict] = None
        for line in text.splitlines():
            line = line.rstrip()
            if not line.strip() or _HEADER.search(line):
                continue  # blank lines and running page headers/footers
            m = _CLAUSE.match(line)
            if m and not re.match(r"^\d{1,2}\s+(?:months?|years?|%)", m.group(2), re.I):
                if cur:
                    clauses.append(cur)
                head = m.group(2)
                cur = {"page": pno, "clause_id": m.group(1), "heading": head.split(":")[0][:80], "text": head}
            elif cur:
                cur["text"] += " " + line.strip()
            else:
                cur = {"page": pno, "clause_id": f"p{pno}", "heading": line.strip()[:80], "text": line.strip()}
        if cur:
            clauses.append(cur)
    return clauses


def paged_text(pages: List[str]) -> str:
    return "\n".join(f"[[PAGE {i}]]\n{t}" for i, t in enumerate(pages, 1))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower().replace("\u2019", "'").replace("\u20b9", "rs").strip())


def quote_status(quote: str, page_text: str) -> str:
    """verified: exact (normalised) substring; fuzzy: >=0.88 similar to a sentence window; unverified otherwise."""
    q, p = _norm(quote), _norm(page_text)
    if len(q) < 8:
        return "unverified"
    if q in p:
        return "verified"
    sents = [s for s in _SENT.split(page_text) if s.strip()]
    best = 0.0
    for i in range(len(sents)):
        for span in (1, 2):
            cand = _norm(" ".join(sents[i:i + span]))
            if not cand:
                continue
            r = difflib.SequenceMatcher(None, q, cand).ratio()
            best = max(best, r)
    return "fuzzy" if best >= 0.88 else "unverified"


def locate_clause(quote: str, clauses: List[Dict], page_hint: Optional[int] = None) -> Optional[Dict]:
    """Find which indexed clause contains the quote (fixes model-supplied page/clause errors)."""
    q = _norm(quote)
    pool = [c for c in clauses if page_hint is None or c["page"] == page_hint] or clauses
    for c in pool:
        if q and q in _norm(c["text"]):
            return c
    best, bc = 0.0, None
    for c in clauses:
        r = difflib.SequenceMatcher(None, q, _norm(c["text"])[: len(q) + 80]).ratio()
        if r > best:
            best, bc = r, c
    return bc if best >= 0.75 else None


_STOP = set("the a an of to in is it for and or if i my me do does what how can will on at by with this that are be as you your about there any".split())


def tokenize(s: str) -> List[str]:
    return [w for w in re.findall(r"[\w\u0900-\u097f\u0b80-\u0bff%]+", (s or "").lower()) if w not in _STOP]


# Light multilingual keyword bridge so Tamil/Hindi questions can hit English clause text.
BRIDGE = {
    "penalty": ["penalty", "charge", "prepayment", "foreclosure", "அபராதம்", "जुर्माना", "पेनल्टी"],
    "close": ["prepayment", "foreclosure", "preclosure", "close", "closure", "முன்கூட்டியே", "बंद", "प्रीपेमेंट"],
    "fee": ["fee", "processing", "charges", "கட்டணம்", "शुल्क", "फीस"],
    "interest": ["interest", "rate", "floating", "வட்டி", "ब्याज"],
    "insurance": ["insurance", "premium", "காப்பீடு", "बीमा"],
    "late": ["late", "overdue", "default", "bounce", "தாமதம்", "देरी"],
}


def search_clauses(query: str, clauses: List[Dict], k: int = 3) -> List[Dict]:
    q = set(tokenize(query))
    for key, words in BRIDGE.items():
        if q & set(words) or any(w in query.lower() for w in words if not w.isascii()):
            q |= set(words) | {key}
    scored = []
    for c in clauses:
        toks = tokenize(c["heading"] + " " + c["text"])
        if not toks:
            continue
        ts = set(toks)
        overlap = len(q & ts)
        head_bonus = 2 * len(q & set(tokenize(c["heading"])))
        score = overlap + head_bonus
        if score:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:k]]
