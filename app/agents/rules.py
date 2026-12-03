"""Deterministic risk-clause detectors. Used (a) as the safety net behind the Gemini risk analyst, and
(b) as the whole analyst in mock mode. Every flag carries a verbatim quote from the clause text."""
from __future__ import annotations

import re
from typing import Dict, List, Optional

_NUM = r"(\d+(?:\.\d+)?)"
_MONEY = r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)"


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.;])\s+", text) if s.strip()]


def _quote(clause_text: str, rx: re.Pattern) -> str:
    for s in _sentences(clause_text):
        if rx.search(s):
            return s[:260]
    return clause_text[:260]


def _flag(fid, cat, sev, title, expl, c, quote):
    return {"id": f"{fid}-{c['page']}-{c['clause_id']}", "category": cat, "severity": sev, "title": title, "explanation": expl,
            "page": c["page"], "clause_id": c["clause_id"], "quote": quote, "source": "rule"}


def _fee(name, kind, c, quote, *, amount=None, percent=None, basis="principal", gst=0.0, timing="upfront"):
    return {"name": name, "kind": kind, "amount": amount, "percent": percent, "basis": basis, "gst_pct": gst, "timing": timing,
            "page": c["page"], "clause_id": c["clause_id"], "quote": quote, "source": "rule"}


def _gst(text: str) -> float:
    return 18.0 if re.search(r"\bgst\b|goods and services", text, re.I) else 0.0


def analyze_clauses(clauses: List[Dict]) -> Dict:
    flags: List[Dict] = []
    fees: List[Dict] = []
    terms: Dict = {}
    for c in clauses:
        t = c["text"]
        tl = t.lower()
        cite = {"page": c["page"], "clause_id": c["clause_id"]}

        # ---- core terms ----
        m = re.search(r"(?:loan amount|principal|sanctioned amount|credit limit)[^0-9₹]{0,40}" + _MONEY, t, re.I)
        if m and "principal" not in terms:
            terms["principal"] = float(m.group(1).replace(",", "")); terms["principal_cite"] = cite
        m = re.search(r"(?:rate of interest|interest rate|roi|interest)[^%]{0,80}?" + _NUM + r"\s*%\s*(?:p\.?a\.?|per annum|per year)?", t, re.I)
        if m and "quoted_rate_pct" not in terms and not re.search(r"per month|p\.?m\.?\b", t[m.end(): m.end() + 20], re.I):
            terms["quoted_rate_pct"] = float(m.group(1)); terms["rate_cite"] = cite
        m = re.search(r"(?:tenure|term|repayment period)[^0-9]{0,40}(\d+)\s*(months?|years?|yrs?)", t, re.I)
        if m and "tenure_months" not in terms:
            n = int(m.group(1)); terms["tenure_months"] = n * 12 if m.group(2).lower().startswith(("y",)) else n
            terms["tenure_cite"] = cite
        m = re.search(r"\bemi\b[^0-9₹]{0,30}" + _MONEY, t, re.I)
        if m and "emi" not in terms:
            terms["emi"] = float(m.group(1).replace(",", ""))
        if "reducing balance" in tl or "reducing-balance" in tl:
            terms.setdefault("interest_method", "reducing")
        elif re.search(r"\bflat (rate|interest)", tl):
            terms["interest_method"] = "flat"
        if re.search(r"floating|variable rate|benchmark|repo|mclr|ebr", tl):
            terms.setdefault("rate_type", "floating")
        elif "fixed rate" in tl or "fixed interest" in tl:
            terms.setdefault("rate_type", "fixed")
        if re.search(r"credit card|card account|card statement|minimum amount due|credit limit", tl):
            terms.setdefault("doc_hint", "credit_card")
        if re.search(r"insurance policy|sum assured|policyholder", tl):
            terms.setdefault("doc_hint", "insurance")

        # ---- prepayment / foreclosure ----
        rx = re.compile(r"(pre-?payment|foreclosure|pre-?closure|part[- ]?payment)", re.I)
        if rx.search(t):
            mp = re.search(r"(?:pre-?payment|foreclosure|pre-?closure|part[- ]?payment)[^.%]{0,200}?" + _NUM + r"\s*%", t, re.I) or \
                 re.search(_NUM + r"\s*%[^.]{0,120}(?:pre-?payment|foreclosure|pre-?closure)", t, re.I)
            if re.search(r"no (pre-?payment|foreclosure|pre-?closure)[^.]{0,40}(charges?|penalt)|without (any )?(penalty|charges?)|nil", tl) and not mp:
                pass
            elif mp:
                pct = float(mp.group(1))
                lock = re.search(r"(?:first|initial|within)[^0-9]{0,15}(\d+)\s*(months?|years?)", t, re.I)
                months = (int(lock.group(1)) * (12 if lock.group(2).lower().startswith("y") else 1)) if lock else None
                q = _quote(t, rx)
                sev = "high" if pct >= 2 else "medium"
                flags.append(_flag("prepay", "prepayment_penalty", sev, f"Prepayment penalty {pct:g}%",
                                   f"Closing the loan early costs {pct:g}% of the outstanding amount" + (f" during the first {months} months." if months else "."), c, q))
                f = _fee("Prepayment penalty", "prepayment", c, q, percent=pct, basis="outstanding", gst=_gst(t), timing="on_event")
                if months:
                    f["lockin_months"] = months
                fees.append(f)

        # ---- processing / documentation / admin fees ----
        for label, kind, rxs in (("Processing fee", "processing", r"processing (?:fee|charge)s?"),
                                 ("Documentation charges", "documentation", r"documentation (?:fee|charge)s?|admin(?:istrative)? (?:fee|charge)s?"),
                                 ("Stamp duty", "stamp", r"stamp duty")):
            rx = re.compile(rxs, re.I)
            if rx.search(t):
                mp = re.search("(?:" + rxs + ")" + r"[^.%₹]{0,100}?" + _NUM + r"\s*%", t, re.I)
                ma = re.search("(?:" + rxs + ")" + r"[^.%]{0,100}?" + _MONEY, t, re.I)
                q = _quote(t, rx)
                if mp:
                    pct = float(mp.group(1))
                    fees.append(_fee(label, kind, c, q, percent=pct, gst=_gst(t)))
                    flags.append(_flag(kind, "upfront_fee", "medium" if pct >= 2 else "low", f"{label} {pct:g}%" + (" + GST" if _gst(t) else ""),
                                       f"{label} of {pct:g}% of the loan is charged upfront" + (", plus GST." if _gst(t) else "."), c, q))
                elif ma:
                    amt = float(ma.group(1).replace(",", ""))
                    fees.append(_fee(label, kind, c, q, amount=amt, gst=_gst(t)))
                    flags.append(_flag(kind, "upfront_fee", "low", f"{label} ₹{amt:,.0f}" + (" + GST" if _gst(t) else ""),
                                       f"{label} of ₹{amt:,.0f} is charged upfront.", c, q))

        # ---- insurance add-ons ----
        rx = re.compile(r"insurance", re.I)
        if rx.search(t) and re.search(r"premium|bundled|mandatory|compulsory|add-on|credit shield|life cover", tl) and "doc_hint" not in terms:
            optional = re.search(r"\boptional\b|at your option|not mandatory|voluntary", tl)
            ma = re.search(r"premium[^.%]{0,80}?" + _MONEY, t, re.I)
            q = _quote(t, rx)
            if optional:
                flags.append(_flag("ins", "insurance_addon", "low", "Optional insurance", "Insurance is offered but optional. You can say no.", c, q))
            else:
                flags.append(_flag("ins", "insurance_addon", "high", "Bundled insurance premium",
                                   "An insurance premium is added to the loan and is not optional, which raises the true cost.", c, q))
                if ma:
                    fees.append(_fee("Insurance premium", "insurance", c, q, amount=float(ma.group(1).replace(",", "")), timing="upfront"))

        # ---- rate resets / unilateral changes ----
        rx = re.compile(r"(floating|variable)[^.]{0,200}(reset|revis|change|vary)|lender may (revise|change|vary|alter)[^.]{0,60}(rate|charges|terms)|"
                        r"(rate|margin|spread)[^.]{0,60}(reset|revised)[^.]{0,40}(any time|from time to time|sole discretion)", re.I)
        if rx.search(t):
            sole = re.search(r"sole discretion|without (prior )?notice|at any time", tl)
            flags.append(_flag("reset", "rate_reset", "high" if sole else "medium", "Interest rate can change",
                               "The lender can change the rate during the loan" + (" at its sole discretion or without notice." if sole else "."), c, _quote(t, rx)))
        elif re.search(r"sole discretion|without prior notice", tl):
            rx2 = re.compile(r"sole discretion|without (?:any )?prior notice", re.I)
            flags.append(_flag("unilateral", "unilateral_terms", "medium", "One-sided clause",
                               "The lender may act at its sole discretion or without notice.", c, _quote(t, rx2)))

        # ---- default / acceleration ----
        rx = re.compile(r"cross[- ]default|recall (?:the )?(?:entire|full|whole)|accelerat|immediately (?:due|payable)|call back the loan", re.I)
        if rx.search(t):
            flags.append(_flag("accel", "acceleration", "medium", "Lender can demand full repayment",
                               "In some situations the whole loan can be called back at once.", c, _quote(t, rx)))

        # ---- late / bounce / penal interest ----
        rx = re.compile(r"late (?:payment|fee|charge)|overdue|penal interest|default interest|delayed payment", re.I)
        if rx.search(t):
            mp = re.search(_NUM + r"\s*%\s*(per month|p\.?m\.?|per annum|p\.?a\.?|monthly)?", t, re.I)
            if mp:
                pct = float(mp.group(1))
                monthly = bool(re.search(r"per month|monthly|\bp\.?m\.?\b", t, re.I))
                q = _quote(t, rx)
                flags.append(_flag("late", "late_fee", "medium", f"Late payment charge {pct:g}%{' per month' if monthly else ''}",
                                   f"Paying late costs {pct:g}%{' per month' if monthly else ''}.", c, q))
                fees.append(_fee("Late payment charge", "late_payment", c, q, percent=pct, basis="emi" if not monthly else "outstanding", timing="on_event"))
        rx = re.compile(r"(?:cheque|ecs|nach|emi|auto[- ]?debit) (?:bounce|return|dishonou?r)", re.I)
        if rx.search(t):
            ma = re.search(_MONEY, t, re.I)
            if ma:
                q = _quote(t, rx)
                flags.append(_flag("bounce", "bounce_fee", "low", f"Bounce charge ₹{float(ma.group(1).replace(',', '')):,.0f}", "A failed payment attracts a fixed charge.", c, q))
                fees.append(_fee("Bounce charge", "bounce", c, q, amount=float(ma.group(1).replace(",", "")), timing="on_event"))

        # ---- credit-card specific ----
        m = re.search(_NUM + r"\s*%\s*(?:per month|p\.?m\.?|monthly)", t, re.I)
        if m and re.search(r"interest|finance charge", tl):
            pm = float(m.group(1))
            if pm >= 2.5:
                rxm = re.compile(_NUM + r"\s*%\s*(?:per month|p\.?m\.?|monthly)", re.I)
                flags.append(_flag("ccint", "high_interest", "high", f"Interest {pm:g}% per month (~{pm*12:g}% a year)",
                                   f"{pm:g}% a month works out to about {pm*12:g}% a year if you do not pay in full.", c, _quote(t, rxm)))
                terms.setdefault("monthly_interest_pct", pm)
        for label, kind, rxs in (("Annual fee", "annual", r"annual (?:fee|charge)|joining fee"), ("Cash advance fee", "cash_advance", r"cash advance")):
            rx = re.compile(rxs, re.I)
            if rx.search(t):
                mp = re.search(_NUM + r"\s*%", t); ma = re.search(_MONEY, t, re.I)
                if ma or mp:
                    q = _quote(t, rx)
                    flags.append(_flag(kind, "card_fee", "medium" if kind == "cash_advance" else "low", label, f"{label} applies: {q[:100]}", c, q))

    # keep the worst flag per (category, page, clause)
    seen, uniq = set(), []
    order = {"high": 0, "medium": 1, "low": 2}
    for f in sorted(flags, key=lambda f: order[f["severity"]]):
        k = (f["category"], f["page"], f["clause_id"], f["title"])
        if k not in seen:
            seen.add(k); uniq.append(f)
    return {"terms": terms, "fees": fees, "flags": uniq}
