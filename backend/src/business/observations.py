"""Validate per-chain mask measurements and assemble independent lots."""
from dataclasses import dataclass, field


@dataclass
class Lot:
    lot_id: str
    stage: str
    recipe: str
    size: int
    measurements: dict[int, tuple[str, float]] = field(default_factory=dict)

    def ratios(self):
        return [value for _, value in self.measurements.values()]


def read_lots(rows):
    lots = {}
    for row in sorted(rows, key=lambda sample: sample["sample_id"]):
        counts = [row[key] for key in ("lot_size", "chain_no", "inspected_pixels", "lubed_pixels")]
        if any(int(value) != value for value in counts):
            raise ValueError(f"图样 {row['sample_id']} 的链条编号、批量和像素计数均应为整数。")
        size, chain_no, inspected, covered = map(int, counts)
        if chain_no > size or covered > inspected:
            raise ValueError(f"图样 {row['sample_id']} 的链条序号越过批量，或润滑像素超过有效像素。")
        lot_id, stage, recipe = row["lot_id"], row["stage"], row["recipe"]
        lot = lots.setdefault(lot_id, Lot(lot_id, stage, recipe, size))
        if (lot.stage, lot.recipe, lot.size) != (stage, recipe, size):
            raise ValueError(f"批次 {lot_id} 的用途、润滑工艺或链条总数不一致。")
        if chain_no in lot.measurements:
            raise ValueError(f"批次 {lot_id} 的链条 {chain_no} 重复计入抽样。")
        lot.measurements[chain_no] = (row["sample_id"], covered / inspected)

    reference = {}
    pilots = []
    for lot in sorted(lots.values(), key=lambda entry: entry.lot_id):
        if lot.stage == "历史":
            reference.setdefault(lot.recipe, []).append(lot)
        else:
            if len(lot.measurements) < 12:
                raise ValueError(f"试润批 {lot.lot_id} 至少需要 12 条独立链条样本。")
            pilots.append(lot)
    if not pilots:
        raise ValueError("缺少独立试润批。请按批次区分历史样本与试润样本。")
    for recipe in sorted({lot.recipe for lot in pilots}):
        if len(reference.get(recipe, [])) < 3:
            raise ValueError(f"工艺「{recipe}」至少需要 3 个历史批建立基准。")
    return reference, pilots
