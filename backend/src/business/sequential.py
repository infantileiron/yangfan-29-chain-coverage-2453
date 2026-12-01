"""Sequential risk control for repeated blind looks at one pilot lot.

Every completed blind card is a new look at the same lot.  Re-using a
fixed-sample interval at every look would silently multiply the error rate, so
the risk is spent over the looks instead.  ``TOTAL_RISK`` is split evenly
between the two wrong directions: releasing a bad lot and holding a good lot.
So each direction may spend at most ``SIDE_RISK`` in total, however often the
lot is looked at.

The information fraction of a look is ``t = tested / lot_size``.  A Lan-DeMets
Pocock spending function

    a(t) = SIDE_RISK * ln(1 + (e - 1) * t)

gives the cumulative risk available by fraction ``t``.  A look taken after
``previous`` chains may only spend the increment

    alpha = a(tested / lot_size) - a(previous / lot_size).

The tested counts of successive looks strictly increase, so these increments
sum to at most ``a(1) = SIDE_RISK`` per direction.  A look rejects only when its
own exact p-value is at most its own increment, so by the union bound the chance
of ever stopping wrongly in one direction is at most ``SIDE_RISK``, and the
total over both directions at most ``TOTAL_RISK``, whatever the number or timing
of the looks.  A re-run that repeats an already judged inspected count spends
nothing: the caller freezes the first valid judgment instead.

The p-values are exact hypergeometric tails.  The rack is a finite population of
``lot_size`` chains holding ``floor(0.15 * lot_size)`` low chains when the lot is
acceptable and one more when it is not; blind draws are without replacement.
The acceptable population is used for the "hold" tail and the unacceptable one
for the "release" tail, the conservative choice on each side.
"""
from hashlib import sha256
from math import ceil, exp, floor, log

from scipy.stats import hypergeom

LOW_LIMIT = 0.15
TOTAL_RISK = 0.10
SIDE_RISK = TOTAL_RISK / 2.0
CONFIDENCE = 0.95
LOW_FRACTION = 0.20

CANDIDATE = "待签入库"
RETEST = "盲样追加"
HOLD = "隔离返润"


def required_draw(remaining, confidence=CONFIDENCE, low_fraction=LOW_FRACTION):
    """Chains on one card: find a low chain with the stated probability.

    The remaining low share is assumed to be at least ``low_fraction`` and the
    draw is without replacement.
    """
    if not remaining:
        return 0
    marked = ceil(remaining * low_fraction)
    miss = 1.0
    for draw in range(1, remaining - marked + 2):
        miss *= (remaining - marked - draw + 1) / (remaining - draw + 1)
        if miss <= 1 - confidence:
            return draw
    raise AssertionError("Sampling computation could not reach the requested confidence.")


def spending(fraction):
    """Cumulative one-sided risk available by information fraction ``fraction``."""
    if fraction <= 0:
        return 0.0
    fraction = min(1.0, fraction)
    return SIDE_RISK * log(1.0 + (exp(1.0) - 1.0) * fraction)


def alpha_increment(previous, tested, lot_size):
    """Risk this look may spend, given the earlier looks."""
    return max(0.0, spending(tested / lot_size) - spending(previous / lot_size))


def check_strength(tested, low, lot_size):
    """Exact one-sided hypergeometric p-values at the 15% low-coverage limit."""
    acceptable = floor(LOW_LIMIT * lot_size)
    unacceptable = acceptable + 1
    p_candidate = float(hypergeom.cdf(low, lot_size, unacceptable, tested))
    p_hold = float(hypergeom.sf(low - 1, lot_size, acceptable, tested)) if low else 1.0
    return p_candidate, p_hold


def evaluate_look(tested, low, lot_size, previous=0):
    """Judge one collected round of blind cards.

    When every chain has been inspected there is no sampling error left and
    the measured share decides directly, without spending any risk.
    """
    if tested <= 0:
        raise ValueError("试润批至少需要一条已收测次才能判定。")
    if tested > lot_size:
        raise ValueError("已测链条数不能超过挂架链条总数。")
    if previous < 0 or previous > tested:
        raise ValueError("本轮已测链条数少于上一轮，测次顺序不成立。")
    tested, low = int(tested), int(low)
    share = low / tested
    fraction = tested / lot_size
    if tested == lot_size:
        decision = HOLD if share > LOW_LIMIT else CANDIDATE
        return {
            "decision": decision,
            "census": True,
            "tested": tested,
            "low": low,
            "low_share": share,
            "previous": previous,
            "information_fraction": 1.0,
            "alpha_look": 0.0,
            "alpha_available": spending(fraction),
            "p_candidate": None,
            "p_hold": None,
        }
    alpha = alpha_increment(previous, tested, lot_size)
    p_candidate, p_hold = check_strength(tested, low, lot_size)
    if alpha > 0 and p_candidate <= alpha:
        decision = CANDIDATE
    elif alpha > 0 and p_hold <= alpha:
        decision = HOLD
    else:
        decision = RETEST
    return {
        "decision": decision,
        "census": False,
        "tested": tested,
        "low": low,
        "low_share": share,
        "previous": previous,
        "information_fraction": fraction,
        "alpha_look": alpha,
        "alpha_available": spending(fraction),
        "p_candidate": p_candidate,
        "p_hold": p_hold,
    }


def draw_chains(lot_id, lot_size, tested, count):
    """Blind, reproducible draw from the chains that have not been tested.

    Chains are ordered by SHA-256 of lot id and rack position, fixed before any
    coverage result is seen.  Successive cards consume the next part of the
    same permutation, so a retry re-issues exactly the same card and can never
    swap in a different set of chains.
    """
    remaining = set(range(1, lot_size + 1)) - set(tested)
    ordered = sorted(
        remaining,
        key=lambda number: sha256(f"{lot_id}\0{number}".encode()).digest(),
    )
    return sorted(ordered[:max(0, min(count, len(ordered)))])
