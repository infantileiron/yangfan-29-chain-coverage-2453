"""Pure round planner for blind pilot-lot sampling.

Each pilot lot is handled as a little state machine over the blind cards issued
for it:

* ``open`` card, chains still missing -> ``待收卡``; nothing is judged until the
  card is complete, so a partially returned card can never trigger a decision;
  the one exception is a fresh zero-coverage chain, which isolates at once;
* ``open`` card, all chains back -> judge once at this inspected count;
* latest judgment ``盲样追加`` but no open card on file -> the card was lost to an
  interrupted transaction; re-issue the same chains and keep the lot waiting;
* latest judgment ``隔离返润`` or ``待签入库`` -> terminal, never reopened.

The planner never touches the database.  It returns the row plus the card
mutations the caller has to persist, which keeps the sequential behaviour easy
to test and lets the service layer own locking and idempotency.
"""
from .acceptance import AWAIT, CANDIDATE, HOLD, RETEST, assess, await_row, frozen_row
from .sampling import draw_for
from .sequential import SIDE_RISK, TOTAL_RISK

ORDER = {HOLD: 0, AWAIT: 1, RETEST: 2, CANDIDATE: 3}


def zero_found(lot):
    return sum(1 for value in lot.ratios() if value == 0)


def plan_lot(lot, floor, density, entry, cards):
    """Return ``{row, record, close_round, issue}`` for one lot.

    ``entry`` is the latest recorded look (mapping with ``tested``/``decision``)
    or ``None``; ``cards`` are this lot's cards in round order, each a mapping
    with ``round``, ``chains``, ``status`` and ``tested_at_issue``.
    """
    tested = sorted(lot.measurements)
    latest = cards[-1] if cards else None
    open_card = latest if latest and latest["status"] == "open" else None

    if open_card:
        missing = [number for number in open_card["chains"] if number not in set(tested)]
        if missing and not zero_found(lot):
            return {
                "row": await_row(lot, floor, density, len(open_card["chains"]), missing),
                "record": False,
                "close_round": None,
                "issue": False,
            }
        row = assess(lot, floor, density, open_card["tested_at_issue"])
        return _decision(row, close_round=open_card["round"])

    if entry is not None and entry["decision"] in (HOLD, CANDIDATE):
        # A held or released batch is final; later uploads cannot reopen it.
        return {
            "row": frozen_row(lot, floor, density, entry),
            "record": False,
            "close_round": None,
            "issue": False,
        }
    if entry is not None:
        # Latest judgment asked for more samples but the card never persisted
        # (interrupted transaction).  Re-issue the same blind draw and wait:
        # never judge a round whose card is absent.
        chains = draw_for(lot, tested)
        missing = [number for number in chains if number not in set(tested)]
        row = await_row(lot, floor, density, len(chains), missing)
        row["reason"] = f"上一轮判定追加盲样，按固定排序补发盲抽卡（待收 {len(missing)} 条，共 {len(chains)} 条）"
        return {"row": row, "record": False, "close_round": None, "issue": True}
    row = assess(lot, floor, density, 0)
    return _decision(row, close_round=None)


def _decision(row, close_round):
    return {
        "row": row,
        "record": True,
        "close_round": close_round,
        "issue": row["decision"] == RETEST,
    }


def assemble(rows, lots, chains_by_lot, density, floor, previous):
    """Sort rows and build the card sheet that goes with each row."""
    from .sampling import build_card

    rows = sorted(
        rows,
        key=lambda row: (ORDER[row["decision"]], -row["zero"], -row["gap"], row["sample_id"]),
    )
    sheets = [
        build_card(lots[row["sample_id"]], row, floor, chains_by_lot.get(row["sample_id"]))
        for row in rows
    ]
    counts = {status: sum(row["decision"] == status for row in rows) for status in ORDER}
    return {
        "summary": (
            f"{len(rows)} 个试润批，{counts[HOLD]} 批隔离，{counts[AWAIT]} 批待收卡，"
            f"{counts[RETEST]} 批追加盲样，{counts[CANDIDATE]} 批待签入库。"
        ),
        "rows": rows,
        "metrics": [
            {"label": "独立试润批", "value": len(rows)},
            {"label": "历史标样链条", "value": sum(item["reference_chains"] for item in density)},
            {"label": "完全未覆盖试润样本", "value": sum(row["zero"] for row in rows)},
            {"label": "本卡追加盲样链条", "value": sum(sheet["inspection_count"] for sheet in sheets)},
        ],
        "notes": [
            "相机阈值由台架班组固定。覆盖率仅对应这套分割口径。",
            "历史密度用于工艺比较和复核排序，试润批门槛由独立抽样决定。",
            "每轮先发盲抽卡；本卡测次收齐才判定一次。同一链条的重拍以首份合格测次为准，不重复计入。",
            "单轮不再使用固定区间。两向误判总风险按 Lan-DeMets Pocock 函数随已测比例分配，"
            f"任一方向累计不超过 {SIDE_RISK:.2%}，合计不超过 {TOTAL_RISK:.2%}。",
            "完全未覆盖链条一经发现立即隔离。追加卡片从未测链条按批号与序位的 SHA-256 固定排序抽取。",
        ],
        "density_floor": floor,
        "density_by_recipe": density,
        "inspection_cards": sheets,
        "sequential": {
            "low_limit": 0.15,
            "total_risk": TOTAL_RISK,
            "side_risk": SIDE_RISK,
            "spending": "Lan-DeMets Pocock",
            "previous_tested": previous,
        },
    }
