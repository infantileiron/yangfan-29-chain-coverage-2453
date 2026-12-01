"""Fixed simulated camera masks from two mechanical lubrication recipes."""
from random import Random


def image(lot_id, stage, recipe, total, index, covered):
    return {
        "sample_id": f"{lot_id}-{index:03}", "lot_id": lot_id,
        "stage": stage, "recipe": recipe, "lot_size": total, "chain_no": index,
        "inspected_pixels": 1000, "lubed_pixels": covered,
    }


def demo_rows():
    rng = Random(291129)
    rows = []
    for prefix, recipe in (("W", "蜡基点涂"), ("O", "油基滴注")):
        for batch in range(1, 5):
            for chain in range(1, 25):
                if chain == 1:
                    covered = 0 if batch == 1 else 1000
                elif chain == 2:
                    covered = 1000
                elif chain in (3, 4):
                    covered = rng.randint(740, 880)
                else:
                    covered = rng.randint(923 if prefix == "W" else 890, 997)
                rows.append(image(f"TL-H{prefix}{batch}", "历史", recipe, 110, chain, covered))
    cases = (
        ("TL-PW01", "蜡基点涂", (1000,) * 4 + tuple(rng.randint(934, 998) for _ in range(28))),
        ("TL-PO02", "油基滴注", (0, 772, 843) + tuple(rng.randint(918, 998) for _ in range(25))),
        ("TL-PO03", "油基滴注", (874, 888, 891) + tuple(rng.randint(913, 998) for _ in range(21))),
        ("TL-PW04", "蜡基点涂", tuple(rng.randint(746, 890) for _ in range(14)) + (965,) * 14),
    )
    for lot_id, recipe, covered_values in cases:
        for index, covered in enumerate(covered_values, start=1):
            rows.append(image(lot_id, "试润", recipe, 80, 2 * index - 1, covered))
    return rows
