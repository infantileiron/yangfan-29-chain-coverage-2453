"""Pilot lot action from repeated blind looks at the same lot.

The decision comes from the sequential test in :mod:`sequential`; the Wilson
interval is kept only as a fixed-sample descriptive column and no longer drives
any decision.
"""
from math import sqrt

from .sequential import CANDIDATE, HOLD, RETEST, LOW_LIMIT, evaluate_look

WILSON_Z = 1.6448536269514722
AWAIT = "待收卡"


def score_interval(count, total):
    """Fixed-sample 90% Wilson interval, descriptive only."""
    p = count / total
    z2 = WILSON_Z**2
    scale = 1 + z2 / total
    center = (p + z2 / (2 * total)) / scale
    radius = WILSON_Z * sqrt((p * (1 - p) + z2 / (4 * total)) / total) / scale
    return max(0.0, center - radius), min(1.0, center + radius)


def base_row(lot, floor, density):
    ratios = lot.ratios()
    tested = len(ratios)
    low = sum(value < floor for value in ratios)
    zero = ratios.count(0)
    share = low / tested
    lower, upper = score_interval(low, tested)
    historical_tail = density.below(floor)
    return {
        "sample_id": lot.lot_id,
        "recipe": lot.recipe,
        "chain_count": lot.size,
        "tested": tested,
        "low": low,
        "zero": zero,
        "one": ratios.count(1),
        "low_share": round(share, 7),
        "low_limit": LOW_LIMIT,
        "reference_tail": round(historical_tail, 7),
        "gap": round(share - historical_tail, 7),
        "wilson_lower": round(lower, 7),
        "wilson_upper": round(upper, 7),
    }


def _finalize(row, look, previous, decision, reason, frozen=False):
    row.update({
        "information_fraction": round(look["information_fraction"], 7),
        "alpha_look": round(look["alpha_look"], 7),
        "alpha_available": round(look["alpha_available"], 7),
        "p_candidate": None if look["p_candidate"] is None else round(look["p_candidate"], 7),
        "p_hold": None if look["p_hold"] is None else round(look["p_hold"], 7),
        "previous_tested": previous,
        "frozen": frozen,
        "decision": decision,
        "reason": reason,
    })
    return row


def assess(lot, floor, density, previous=0):
    """Judge a completed round at a new inspected count."""
    row = base_row(lot, floor, density)
    look = evaluate_look(row["tested"], row["low"], lot.size, previous)
    if row["zero"]:
        # Immediate safety stop, not a boundary rejection: spend no risk.
        decision, reason = HOLD, "出现完全未覆盖链条，立即隔离"
    elif look["decision"] == HOLD:
        decision = HOLD
        reason = ("全检实测低覆盖比例超过 15%" if look["census"]
                  else "序贯检验到限，确认低覆盖比例超过 15%")
    elif look["decision"] == CANDIDATE:
        decision = CANDIDATE
        reason = ("全检实测低覆盖比例未超过 15%" if look["census"]
                  else "序贯检验到限，确认低覆盖比例未超过 15%")
    else:
        decision, reason = RETEST, "本轮证据不足以判定，按盲抽卡追加未测链条后再测"
    alpha_look = look["alpha_look"] if decision == look["decision"] else 0.0
    look = {**look, "alpha_look": alpha_look}
    return _finalize(row, look, previous, decision, reason)


def frozen_row(lot, floor, density, entry):
    """Repeat the first valid judgment for an already judged inspected count."""
    row = base_row(lot, floor, density)
    tested, low = row["tested"], row["low"]
    look = {"information_fraction": tested / lot.size, "alpha_look": 0.0,
            "alpha_available": float(entry["alpha"]), "p_candidate": None, "p_hold": None}
    return _finalize(
        row, look, int(entry["tested"]), entry["decision"],
        "沿用该测次的首份合格判定；重试不重复计入测次", frozen=True,
    )


def await_row(lot, floor, density, chain_count, missing):
    """A card is still out; judge nothing until every listed chain is back."""
    row = base_row(lot, floor, density)
    row.update({
        "information_fraction": round(row["tested"] / row["chain_count"], 7),
        "alpha_look": 0.0,
        "alpha_available": 0.0,
        "p_candidate": None,
        "p_hold": None,
        "previous_tested": row["tested"],
        "frozen": False,
        "decision": AWAIT,
        "reason": f"盲抽卡尚有 {len(missing)} 条未回传（共 {chain_count} 条），收齐后才判定",
    })
    return row
