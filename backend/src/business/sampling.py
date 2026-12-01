"""Build reproducible blind draw cards and image review instructions."""
from .acceptance import AWAIT, CANDIDATE, HOLD, RETEST
from .sequential import draw_chains as ordered_draw, required_draw


def next_count(remaining):
    """How many untested chains the next blind card asks for."""
    return required_draw(remaining)


def draw_for(lot, tested_numbers):
    """Fixed blind draw of the next card's chains from the still untested rack."""
    remaining = lot.size - len(set(tested_numbers))
    return ordered_draw(lot.lot_id, lot.size, tested_numbers, next_count(remaining))


def build_card(lot, row, floor, chains=None):
    decision = row["decision"]
    low_images = [
        {"chain_no": number, "image": image, "coverage": round(ratio, 7)}
        for number, (image, ratio) in sorted(lot.measurements.items(), key=lambda item: (item[1][1], item[0]))
        if ratio < floor
    ]
    tested = sorted(lot.measurements)
    remaining = lot.size - len(tested)
    if chains is not None:
        fresh = sorted(chains)
    elif decision == RETEST:
        fresh = draw_for(lot, tested)
    else:
        fresh = []
    instruction = {
        CANDIDATE: "等待复核员签发后按试润批次入库。",
        HOLD: "按链条编号核对标记图，整批返润后另建试润批重新抽验。",
        RETEST: "按本卡编号在未测挂架序位盲测；本卡测次收齐后才作下一轮判定。",
        AWAIT: "本卡尚在回传；收齐卡上全部测次后才判定，中断后按本卡编号续测。",
    }[decision]
    return {
        "sample_id": lot.lot_id,
        "decision": decision,
        "reason": row["reason"],
        "tested": row["tested"],
        "low": row["low"],
        "zero": row["zero"],
        "low_share": row["low_share"],
        "low_limit": row["low_limit"],
        "information_fraction": row["information_fraction"],
        "alpha_look": row["alpha_look"],
        "alpha_available": row["alpha_available"],
        "p_candidate": row["p_candidate"],
        "p_hold": row["p_hold"],
        "previous_tested": row["previous_tested"],
        "frozen": row["frozen"],
        "review_images": low_images[:6],
        "new_chain_numbers": fresh,
        "inspection_count": len(fresh),
        "remaining_chains": remaining,
        "instruction": instruction,
    }
