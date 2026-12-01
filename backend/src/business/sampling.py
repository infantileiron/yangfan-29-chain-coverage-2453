"""Build reproducible physical blind draws and image review instructions."""
from hashlib import sha256
from math import ceil

from .acceptance import CANDIDATE, HOLD, RETEST


def required_draw(remaining, confidence=0.95, low_fraction=0.20):
    if not remaining:
        return 0
    marked = ceil(remaining * low_fraction)
    miss = 1.0
    for draw in range(1, remaining - marked + 2):
        miss *= (remaining - marked - draw + 1) / (remaining - draw + 1)
        if miss <= 1 - confidence:
            return draw
    raise AssertionError("Sampling computation could not reach the requested confidence.")


def build_card(lot, assessment, floor):
    decision = assessment["decision"]
    low_images = [
        {"chain_no": number, "image": image, "coverage": round(ratio, 7)}
        for number, (image, ratio) in sorted(lot.measurements.items(), key=lambda item: (item[1][1], item[0]))
        if ratio < floor
    ]
    fresh = []
    if decision == RETEST:
        remaining = sorted(
            set(range(1, lot.size + 1)) - lot.measurements.keys(),
            key=lambda number: sha256(f"{lot.lot_id}\0{number}".encode()).digest(),
        )
        fresh = sorted(remaining[:required_draw(len(remaining))])
    instruction = {
        CANDIDATE: "等待复核员签发后按试润批次入库。",
        HOLD: "按链条编号核对标记图，整批返润后另建试润批重新抽验。",
        RETEST: "在未测链条中按复抽编号盲测，上传合并测次后重新计算。",
    }[decision]
    return {
        "sample_id": lot.lot_id,
        "decision": decision,
        "review_images": low_images[:6],
        "new_chain_numbers": fresh,
        "inspection_count": len(fresh),
        "remaining_chains": lot.size - len(lot.measurements),
        "instruction": instruction,
    }
