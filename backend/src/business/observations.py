"""Validate per-chain mask measurements and assemble independent lots.

The same chain may be photographed more than once, and concurrent uploads of
the same blind card can arrive with overlapping readings.  A chain is counted
once with its first *valid* reading; later copies are ignored instead of being
treated as extra samples.  This keeps a retried upload from inflating the
inspected count or shifting the sequential look.
"""
from dataclasses import dataclass, field


@dataclass
class Lot:
    lot_id: str
    stage: str
    recipe: str
    size: int
    measurements: dict[int, tuple[str, float]] = field(default_factory=dict)
    ignored: int = 0

    def ratios(self):
        return [value for _, value in self.measurements.values()]


def _counts(row):
    values = [row[key] for key in ("lot_size", "chain_no", "inspected_pixels", "lubed_pixels")]
    if any(int(value) != value for value in values):
        raise ValueError(f"图样 {row['sample_id']} 的链条编号、批量和像素计数均应为整数。")
    return tuple(map(int, values))


def read_lots(rows):
    lots, receipts = {}, {}
    for row in rows:
        size, chain_no, inspected, covered = _counts(row)
        lot_id, stage, recipe = row["lot_id"], row["stage"], row["recipe"]
        lot = lots.setdefault(lot_id, Lot(lot_id, stage, recipe, size))
        if (lot.stage, lot.recipe, lot.size) != (stage, recipe, size):
            raise ValueError(f"批次 {lot_id} 的用途、润滑工艺或链条总数不一致。")
        receipts.setdefault((lot_id, chain_no), []).append(
            (row["sample_id"], chain_no, inspected, covered))

    for (lot_id, chain_no), entries in receipts.items():
        lot = lots[lot_id]
        valid = [entry for entry in entries if 1 <= entry[1] <= lot.size and entry[3] <= entry[2]]
        if not valid:
            sample = entries[0][0]
            raise ValueError(f"图样 {sample} 的链条序号越过批量，或润滑像素超过有效像素。")
        sample, _, inspected, covered = valid[0]
        lot.measurements[chain_no] = (sample, covered / inspected)
        lot.ignored += len(entries) - 1

    reference, pilots = {}, []
    for lot in lots.values():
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
