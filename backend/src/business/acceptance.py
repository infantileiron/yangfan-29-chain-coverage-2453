"""Pilot lot action based on independent chain observations."""
from math import sqrt

MAX_LOW_SHARE = 0.15
WILSON_Z = 1.6448536269514722

CANDIDATE = "待签入库"
RETEST = "盲样追加"
HOLD = "隔离返润"


def score_interval(count, total):
    p = count / total
    z2 = WILSON_Z**2
    scale = 1 + z2 / total
    center = (p + z2 / (2 * total)) / scale
    radius = WILSON_Z * sqrt((p * (1 - p) + z2 / (4 * total)) / total) / scale
    return max(0.0, center - radius), min(1.0, center + radius)


def assess(lot, floor, density):
    ratios = lot.ratios()
    low = sum(value < floor for value in ratios)
    zero = ratios.count(0)
    share = low / len(ratios)
    census = len(ratios) == lot.size
    lower, upper = (share, share) if census else score_interval(low, len(ratios))
    if zero:
        action = HOLD
        reason = "出现完全未覆盖链条"
    elif census:
        action = HOLD if share > MAX_LOW_SHARE else CANDIDATE
        reason = "全检实测低覆盖比例超过 15%" if action == HOLD else "全检实测低覆盖比例未超过 15%"
    elif lower > MAX_LOW_SHARE:
        action = HOLD
        reason = "低覆盖比例的置信下界超过 15%"
    elif upper <= MAX_LOW_SHARE:
        action = CANDIDATE
        reason = "低覆盖比例的置信上界未超过 15%"
    else:
        action = RETEST
        reason = "置信区间跨过 15% 的低覆盖比例限值"
    historical_tail = density.below(floor)
    return {
        "sample_id": lot.lot_id,
        "recipe": lot.recipe,
        "chain_count": lot.size,
        "tested": len(ratios),
        "low": low,
        "zero": zero,
        "one": ratios.count(1),
        "low_share": round(share, 7),
        "reference_tail": round(historical_tail, 7),
        "gap": round(share - historical_tail, 7),
        "wilson_lower": round(lower, 7),
        "wilson_upper": round(upper, 7),
        "decision": action,
        "reason": reason,
    }
