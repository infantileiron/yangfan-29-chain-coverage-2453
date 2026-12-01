"""Checks for the layered blind-draw and sequential judgment rules."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.business.acceptance import AWAIT, base_row, frozen_row, await_row, score_interval  # noqa: E402
from src.business.algorithm import plan_lot  # noqa: E402
from src.business.demo import demo_rows  # noqa: E402
from src.business.density import fit_density  # noqa: E402
from src.business.observations import read_lots  # noqa: E402
from src.business.sequential import (  # noqa: E402
    CANDIDATE, HOLD, LOW_LIMIT, RETEST, SIDE_RISK, TOTAL_RISK,
    alpha_increment, check_strength, draw_chains, evaluate_look,
    required_draw, spending,
)
from src.business.sampling import draw_for  # noqa: E402


@pytest.fixture(scope="module")
def demo():
    rows = demo_rows()
    reference, pilots = read_lots(rows)
    models = {recipe: fit_density(reference[recipe], recipe) for recipe in reference}
    return {lot.lot_id: lot for lot in pilots}, models


def test_risk_budget_telescopes():
    increments = [alpha_increment(a, b, 80) for a, b in
                  [(0, 13), (13, 25), (25, 37), (37, 80)]]
    assert sum(increments) <= SIDE_RISK + 1e-12
    assert abs(spending(1.0) - SIDE_RISK) < 1e-12
    assert TOTAL_RISK == pytest.approx(2 * SIDE_RISK)
    assert LOW_LIMIT == pytest.approx(0.15)


def test_repeated_same_look_spends_nothing():
    assert alpha_increment(28, 28, 80) == 0.0
    # A re-run at an already judged inspected count cannot pass any boundary.
    for low in (0, 3, 14):
        look = evaluate_look(28, low, 80, previous=28)
        assert look["alpha_look"] == 0.0
        assert look["decision"] == RETEST


def test_fixed_interval_would_overspend():
    """0/16 is inside a 90% Wilson interval but must not stop at this look."""
    lower, upper = score_interval(0, 16)
    assert upper < LOW_LIMIT
    look = evaluate_look(16, 0, 80)
    assert look["p_candidate"] <= look["alpha_look"] or look["decision"] == RETEST
    # spending is thin early: the fixed interval would have accepted wrongly often
    assert spending(16 / 80) < 0.02


def test_census_decides_directly():
    good = evaluate_look(80, 10, 80)
    bad = evaluate_look(80, 14, 80)
    assert good["census"] and good["decision"] == CANDIDATE
    assert bad["census"] and bad["decision"] == HOLD


def test_demo_round_one(demo):
    lots, models = demo
    expected = {
        "TL-PW01": CANDIDATE,
        "TL-PO02": HOLD,
        "TL-PO03": RETEST,
        "TL-PW04": HOLD,
    }
    for lot_id, want in expected.items():
        lot = lots[lot_id]
        plan = plan_lot(lot, 0.9, models[lot.recipe], None, [])
        assert plan["row"]["decision"] == want, (lot_id, plan["row"])
        assert plan["record"] is True


def test_zero_coverage_holds_immediately(demo):
    lots, models = demo
    lot = lots["TL-PO02"]
    row = base_row(lot, 0.9, models[lot.recipe])
    assert row["zero"] == 1


def test_card_is_blind_and_stable(demo):
    lots, _ = demo
    lot = lots["TL-PO03"]
    tested = sorted(lot.measurements)
    first = draw_for(lot, tested)
    again = draw_for(lot, tested)
    assert first == again
    assert not (set(first) & set(tested))
    assert len(first) == required_draw(lot.size - len(tested))
    assert draw_chains(lot.lot_id, lot.size, tested, len(first)) == sorted(first)


def test_incomplete_card_waits(demo):
    lots, models = demo
    lot = lots["TL-PO03"]
    tested = sorted(lot.measurements)
    card = {"round": 1, "chains": tested[:12] + [lot.size + 2], "status": "open",
            "tested_at_issue": 0}
    plan = plan_lot(lot, 0.9, models[lot.recipe], None, [card])
    assert plan["row"]["decision"] == AWAIT
    assert plan["record"] is False
    assert plan["close_round"] is None


def test_open_card_complete_is_judged_once(demo):
    lots, models = demo
    lot = lots["TL-PO03"]
    tested = sorted(lot.measurements)
    card = {"round": 1, "chains": tested, "status": "open", "tested_at_issue": 0}
    plan = plan_lot(lot, 0.9, models[lot.recipe], None, [card])
    assert plan["record"] is True
    assert plan["close_round"] == 1
    assert plan["row"]["decision"] == RETEST
    assert plan["issue"] is True


def test_frozen_entry_is_reused(demo):
    lots, models = demo
    lot = lots["TL-PW04"]
    entry = {"tested": 28, "decision": HOLD, "alpha": 0.02}
    plan = plan_lot(lot, 0.9, models[lot.recipe], entry, [])
    assert plan["row"]["decision"] == HOLD
    assert plan["row"]["frozen"] is True
    assert plan["record"] is False


def test_frozen_retry_does_not_spend(demo):
    lots, models = demo
    lot = lots["TL-PW04"]
    entry = {"tested": 28, "decision": HOLD, "alpha": 0.02}
    row = frozen_row(lot, 0.9, models[lot.recipe], entry)
    assert row["alpha_look"] == 0.0
    assert row["decision"] == HOLD
    assert row["tested"] == 28


def test_await_row_reports_missing(demo):
    lots, models = demo
    lot = lots["TL-PO03"]
    tested = sorted(lot.measurements)
    row = await_row(lot, 0.9, models[lot.recipe], 12, tested[:12])
    assert row["decision"] == AWAIT
    assert "12" in row["reason"]


def test_candidate_is_not_reopened_by_later_upload(demo):
    lots, models = demo
    lot = lots["TL-PW01"]
    entry = {"tested": 32, "decision": CANDIDATE, "alpha": 0.03}
    plan = plan_lot(lot, 0.9, models[lot.recipe], entry, [])
    assert plan["row"]["decision"] == CANDIDATE
    assert plan["issue"] is False
    assert plan["record"] is False


def test_check_strength_monotone():
    p_low = check_strength(28, 3, 80)[0]
    p_lower = check_strength(28, 1, 80)[0]
    assert p_lower < p_low
    assert check_strength(28, 0, 80)[1] == 1.0


def test_hypergeometric_p_values_use_finite_rack():
    # A 28-chain card with no low chain out of an 80-chain rack is weaker
    # evidence than the same share drawn with replacement from an infinite lot.
    p_card, _ = check_strength(28, 0, 80)
    assert 0 < p_card < 0.02
    # More tested chains at the same share shrinks the release-side p-value.
    assert check_strength(48, 0, 80)[0] < check_strength(28, 0, 80)[0]


def test_information_fraction_must_not_rewind():
    with pytest.raises(ValueError):
        evaluate_look(24, 3, 80, previous=28)
