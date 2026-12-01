from .acceptance import CANDIDATE, HOLD, RETEST, assess
from .density import fit_density
from .observations import read_lots
from .sampling import build_card


def analyze(rows, parameter):
    reference, pilots = read_lots(rows)
    recipes = sorted({lot.recipe for lot in pilots})
    models = {recipe: fit_density(reference[recipe], recipe) for recipe in recipes}
    priority = {HOLD: 0, RETEST: 1, CANDIDATE: 2}
    scored = [(lot, assess(lot, parameter, models[lot.recipe])) for lot in pilots]
    scored.sort(key=lambda pair: (
        priority[pair[1]["decision"]], -pair[1]["zero"], -pair[1]["gap"], pair[0].lot_id,
    ))
    decisions = [row for _, row in scored]
    cards = [build_card(lot, row, parameter) for lot, row in scored]
    density = [models[recipe].report(recipe, parameter, len(reference[recipe])) for recipe in recipes]
    counts = {status: sum(row["decision"] == status for row in decisions) for status in priority}
    return {
        "summary": f"{len(pilots)} 个试润批，{counts[HOLD]} 批隔离，{counts[RETEST]} 批追加盲样。",
        "rows": decisions,
        "metrics": [
            {"label": "独立试润批", "value": len(pilots)},
            {"label": "历史标样链条", "value": sum(item["reference_chains"] for item in density)},
            {"label": "完全未覆盖试润样本", "value": sum(row["zero"] for row in decisions)},
            {"label": "追加盲样链条", "value": sum(card["inspection_count"] for card in cards)},
        ],
        "notes": [
            "相机阈值由台架班组固定。覆盖率仅对应这套分割口径。",
            "历史密度用于工艺比较和复核排序，试润批门槛由独立抽样决定。",
            "复抽发现低覆盖链条的概率按未测链条等概率无放回、剩余低覆盖比例至少为 20% 的假设计算。",
            "Wilson 区间是单次抽验的近似区间。追加盲样后用新测次重算，跨多轮的总体置信度未建模。",
        ],
        "density_floor": parameter,
        "density_by_recipe": density,
        "inspection_cards": cards,
    }
