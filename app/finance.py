"""Deterministic loan maths. The LLM never computes money: it only reads numbers from here.

APR here = annualised IRR of the borrower's real cash-flows (nominal monthly IRR x 12, as in RBI's KFS convention),
with the effective annual rate also reported.
"""
from __future__ import annotations

from typing import Dict, List, Optional


def emi(principal: float, annual_rate_pct: float, months: int) -> float:
    if months <= 0:
        raise ValueError("months must be > 0")
    r = annual_rate_pct / 1200.0
    if r == 0:
        return principal / months
    f = (1 + r) ** months
    return principal * r * f / (f - 1)


def flat_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    return (principal + principal * annual_rate_pct / 100.0 * months / 12.0) / months


def irr_monthly(flows: List[float], lo: float = -0.99, hi: float = 5.0) -> Optional[float]:
    """Monthly IRR by bisection on NPV(flows)=0. flows[0] is the net disbursal (positive)."""
    def npv(r: float) -> float:
        return sum(cf / (1 + r) ** t for t, cf in enumerate(flows))
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-9:
            return mid
        if f_lo * f_mid < 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def fee_amount(fee: Dict, principal: float, emi_amount: float = 0.0) -> float:
    """Resolve a fee dict into a currency amount incl. GST."""
    amt = fee.get("amount")
    if amt is None and fee.get("percent") is not None:
        base = emi_amount if fee.get("basis") == "emi" else principal
        amt = base * float(fee["percent"]) / 100.0
    if amt is None:
        return 0.0
    gst = float(fee.get("gst_pct") or 0.0)
    return float(amt) * (1 + gst / 100.0)


def true_cost(principal: float, quoted_rate_pct: float, tenure_months: int, fees: List[Dict],
              interest_method: str = "reducing") -> Dict:
    """Real cost of borrowing. Upfront fees reduce the net amount received; monthly fees add to each instalment.
    Contingent fees (prepayment, late, bounce) are NOT in APR - they are scenarios, reported separately."""
    if not (principal and tenure_months and quoted_rate_pct is not None):
        raise ValueError("principal, rate and tenure are required")
    flat = interest_method == "flat"
    pay = flat_emi(principal, quoted_rate_pct, tenure_months) if flat else emi(principal, quoted_rate_pct, tenure_months)
    upfront = sum(fee_amount(f, principal, pay) for f in fees if f.get("timing", "upfront") == "upfront")
    monthly = sum(fee_amount(f, principal, pay) for f in fees if f.get("timing") == "recurring_monthly")
    flows = [principal - upfront] + [-(pay + monthly)] * tenure_months
    m = irr_monthly(flows)
    if m is None:
        raise ValueError("IRR did not converge")
    apr = m * 12 * 100
    eff = ((1 + m) ** 12 - 1) * 100
    # Quoted-rate APR for like-for-like (flat quotes have a much higher real rate than they sound).
    base_m = irr_monthly([principal] + [-pay] * tenure_months)
    base_apr = base_m * 12 * 100 if base_m is not None else quoted_rate_pct
    total_payable = pay * tenure_months + monthly * tenure_months + upfront
    return {
        "principal": round(principal, 2), "quoted_rate_pct": quoted_rate_pct, "tenure_months": tenure_months,
        "interest_method": interest_method, "emi": round(pay, 2), "monthly_fees": round(monthly, 2),
        "upfront_fees": round(upfront, 2), "net_disbursed": round(principal - upfront, 2),
        "total_interest": round(pay * tenure_months - principal, 2), "total_payable": round(total_payable, 2),
        "total_cost_of_credit": round(total_payable - principal, 2),
        "apr_pct": round(apr, 2), "effective_annual_pct": round(eff, 2), "rate_only_apr_pct": round(base_apr, 2),
        "apr_gap_pct": round(apr - quoted_rate_pct, 2),
    }


def outstanding_after(principal: float, annual_rate_pct: float, tenure: int, paid: int, flat: bool = False) -> float:
    if flat:
        return max(0.0, principal * (1 - paid / tenure))
    r = annual_rate_pct / 1200.0
    p = emi(principal, annual_rate_pct, tenure)
    if r == 0:
        return max(0.0, principal - p * paid)
    return max(0.0, principal * (1 + r) ** paid - p * (((1 + r) ** paid - 1) / r))


def prepayment_cost(principal: float, rate_pct: float, tenure: int, months_elapsed: int, penalty_pct: float,
                    lockin_months: Optional[int] = None, flat: bool = False) -> Dict:
    out = outstanding_after(principal, rate_pct, tenure, months_elapsed, flat)
    applies = penalty_pct > 0 and (lockin_months is None or months_elapsed < lockin_months)
    fee = out * penalty_pct / 100.0 if applies else 0.0
    return {"months_elapsed": months_elapsed, "outstanding": round(out, 2), "penalty_applies": applies,
            "penalty_pct": penalty_pct, "penalty_amount": round(fee, 2), "total_to_close": round(out + fee, 2)}


def compare_offers(offers: List[Dict]) -> Dict:
    """offers: [{label, true_cost:{...}}]. Rank by total cost of credit, tie-break on APR."""
    ranked = sorted(offers, key=lambda o: (o["true_cost"]["total_cost_of_credit"], o["true_cost"]["apr_pct"]))
    best = ranked[0]
    rows = []
    for o in ranked:
        t = o["true_cost"]
        rows.append({"label": o["label"], "apr_pct": t["apr_pct"], "quoted_rate_pct": t["quoted_rate_pct"],
                     "emi": t["emi"], "total_cost_of_credit": t["total_cost_of_credit"],
                     "extra_vs_best": round(t["total_cost_of_credit"] - best["true_cost"]["total_cost_of_credit"], 2)})
    comparable = len({(o["true_cost"]["principal"], o["true_cost"]["tenure_months"]) for o in offers}) == 1
    return {"best": best["label"], "rows": rows, "like_for_like": comparable,
            "note": "" if comparable else "Offers differ in amount or tenure; compare APR and total cost with care."}
