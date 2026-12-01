"""Probability model for mixed exact endpoints and interior coverage ratios."""
from dataclasses import dataclass

import numpy as np
from scipy.special import betainc
from scipy.stats import beta

BANDWIDTH = 0.012
DENSITY_GRID = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 0.8, 0.85, 0.9, 0.925, 0.95, 0.975, 0.99, 0.995)


@dataclass(frozen=True)
class Density:
    size: int
    p_zero: float
    p_one: float
    a: np.ndarray
    b: np.ndarray

    def below(self, floor):
        """Strict lower tail, keeping exact atom semantics at 0 and 1."""
        if floor <= 0:
            return 0.0
        if floor > 1:
            return 1.0
        return self.p_zero + float(betainc(self.a, self.b, floor).sum()) / self.size

    def report(self, recipe, floor, lot_count):
        points = np.asarray(sorted({*DENSITY_GRID, floor}))
        mixture = beta.pdf(points[:, None], self.a, self.b).sum(axis=1) / self.size
        return {
            "recipe": recipe,
            "reference_lots": lot_count,
            "reference_chains": self.size,
            "interior_chains": int(self.a.size),
            "bandwidth": BANDWIDTH,
            "p_zero": round(self.p_zero, 7),
            "p_one": round(self.p_one, 7),
            "p_below_floor": round(self.below(floor), 7),
            "grid": [
                {"coverage": float(x), "continuous_density": round(float(d), 7)}
                for x, d in zip(points, mixture)
            ],
        }


def fit_density(lots, recipe):
    ratios = np.asarray([ratio for lot in lots for ratio in lot.ratios()])
    interior = ratios[(ratios > 0) & (ratios < 1)]
    if interior.size < 24:
        raise ValueError(f"工艺「{recipe}」至少需要 24 个处于 0 与 1 之间的历史样本用于估计连续密度。")
    return Density(
        ratios.size, float((ratios == 0).mean()), float((ratios == 1).mean()),
        1 + interior / BANDWIDTH, 1 + (1 - interior) / BANDWIDTH,
    )
