"""Eaten nutrients = sum over menu items of (1 - fraction left) x the item's recipe values.

Pure arithmetic, no model: the model only estimates how much of each item is left.
"""

from __future__ import annotations

from typing import Any

NUTRIENTS = ("energy_kj", "protein_g", "carbs_g", "fat_g")
KJ_PER_KCAL = 4.184


def _get(recipe: Any, key: str) -> float:
    value = recipe.get(key) if isinstance(recipe, dict) else getattr(recipe, key)
    return float(value or 0.0)


def clamp_fraction(value) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 1.0  # unknown: assume nothing eaten (never overstate intake)
    return min(1.0, max(0.0, f))


def eaten(recipes: list, fractions_left: list[float]) -> dict:
    """Per-item and total eaten nutrients for recipes (Recipe objects or dicts) and fractions left."""
    if len(recipes) != len(fractions_left):
        raise ValueError(f"{len(recipes)} recipes but {len(fractions_left)} fractions")
    items, served, got = [], dict.fromkeys(NUTRIENTS, 0.0), dict.fromkeys(NUTRIENTS, 0.0)
    for recipe, left in zip(recipes, fractions_left):
        left = clamp_fraction(left)
        row = {"fraction_left": round(left, 3), "fraction_eaten": round(1 - left, 3)}
        for k in NUTRIENTS:
            v = _get(recipe, k)
            served[k] += v
            got[k] += v * (1 - left)
            row[k] = round(v * (1 - left), 2)
        items.append(row)

    def pct(k: str) -> float | None:
        return round(100 * got[k] / served[k], 1) if served[k] else None

    return {
        "items": items,
        "eaten": {k: round(v, 2) for k, v in got.items()} | {"energy_kcal": round(got["energy_kj"] / KJ_PER_KCAL, 1)},
        "served": {k: round(v, 2) for k, v in served.items()}
                  | {"energy_kcal": round(served["energy_kj"] / KJ_PER_KCAL, 1)},
        "percent_eaten": {"energy": pct("energy_kj"), "protein": pct("protein_g")},
    }
