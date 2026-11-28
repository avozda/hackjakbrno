"""Calibrate the soup estimate on the real bowl: fit the bottom/level radius ratio b in
share_left = (r^3 - b^3) / (1 - b^3), r = sqrt(surface / surface_full)  (see app/vision/amount.py).

    .venv/Scripts/python.exe -W ignore -m training.fit_soup [--data data/fnusa/kalibrace_misky]

Input folder: photos of the SAME bowl from above (phone, like on the ward) at known fills, and
kalibrace.csv with columns
    foto,podil
    full.jpg,1.0
    p75.jpg,0.75
    ...
podil = share of the full served portion (by weight or ml; water or soup). At least 4 levels
including 1.0; 2 photos per level help. The bowl is found by the same detector as in the
pipeline, the liquid surface by the food mask (works for coloured soup; for clear water add a
drop of food colouring).
Writes models/soup.json {"bottom": b, "n": ..., "mae_pct": ...}; amount.soup_bottom() picks
it up (env VISION_SOUP_BOTTOM still overrides).
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from app.vision import amount, containers, food, pipeline
from training.datasets import REPO


def surface_share(img: np.ndarray, liquid_mod: tuple[np.ndarray, float] | None = None) -> tuple[float | None, tuple[np.ndarray, float] | None]:
    """Liquid surface as a share of the bowl's canonical disc (None if no bowl found).

    Matches pipeline.py: uses amount.liquid_model + amount.liquid_surface on the rectified bowl crop,
    falling back to the food head when the seed is too small.
    """
    cs = [c for c in containers.find_containers(img) if c.kind in ("bowl", "cup") and c.ellipse is not None]
    if not cs:
        return None, liquid_mod
    c = max(cs, key=lambda c: c.area)
    cr = pipeline._crop(img, c)
    seed = (food.food_prob(cr.img) > 0.5) & cr.mask
    model = liquid_mod if liquid_mod is not None else amount.liquid_model(cr.img, seed)
    if model is not None:
        surf = amount.liquid_surface(cr.img, cr.mask, model)
        if int(surf.sum()) >= int(seed.sum()) or liquid_mod is not None:
            return float(surf.sum()) / cr.norm, model
    return float(seed.sum()) / cr.norm, model


def _monotonic_curve(ratio: np.ndarray, truth: np.ndarray) -> list[list[float]]:
    """Non-decreasing empirical lookup curve (PAV isotonic regression) for real curved bowls."""
    order = np.argsort(ratio)
    blocks: list[list[float]] = []  # [sum_y, count, min_x, max_x]
    for x, y in zip(ratio[order], truth[order]):
        blocks.append([float(y), 1.0, float(x), float(x)])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            s, n, _, hi = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += n
            blocks[-1][3] = hi
    pts: list[list[float]] = [[0.0, 0.0]]
    for s, n, lo, hi in blocks:
        val = round(min(1.0, max(0.0, s / n)), 4)
        pts.append([round(lo, 4), val])
        if hi > lo + 1e-4:
            pts.append([round(hi, 4), val])
    if pts[-1][0] < 1.0:
        pts.append([1.0, 1.0])
    return pts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=REPO / "data" / "fnusa" / "kalibrace_misky")
    a = ap.parse_args()
    rows = list(csv.DictReader((a.data / "kalibrace.csv").open(encoding="utf-8")))
    # Measure full bowls first so their Lab colour model guides the lower fill levels (matching pipeline.py).
    rows.sort(key=lambda r: -float(r["podil"]))
    pts = []
    color_model = None
    for r in rows:
        podil = float(r["podil"])
        s, m = surface_share(pipeline.load_rgb((a.data / r["foto"]).read_bytes()),
                             None if podil >= 0.999 else color_model)
        if podil >= 0.999 and color_model is None and m is not None:
            color_model = m
        print(f"{r['foto']:20s} podíl {podil:.2f}  hladina {s if s is None else round(s, 3)}")
        if s is not None:
            pts.append((podil, s))
    full = [s for p, s in pts if p >= 0.999]
    if not full or len(pts) < 4:
        raise SystemExit("need >= 4 measured photos including podil = 1.0")
    s_full = float(np.mean(full))
    ratio = np.array([s / s_full for _, s in pts])
    truth = np.array([p for p, _ in pts])
    grid = np.linspace(0.0, 0.95, 96)  # bottom/level radius ratio b
    errs = [np.abs([amount.soup_share(q, b) for q in ratio] - truth).mean() for b in grid]
    b = float(grid[int(np.argmin(errs))])
    mae = float(100 * min(errs))
    curve = _monotonic_curve(ratio, truth)
    curve_mae = float(100 * np.abs(np.interp(ratio, [p[0] for p in curve], [p[1] for p in curve]) - truth).mean())
    amount.SOUP_PATH.parent.mkdir(parents=True, exist_ok=True)
    amount.SOUP_PATH.write_text(json.dumps({
        "bottom": b, "n": len(pts), "mae_pct": round(mae, 2),
        "curve": curve, "curve_mae_pct": round(curve_mae, 2),
    }, indent=2), encoding="utf-8")
    print(f"b = {b:.2f} (default {amount.SOUP_DEFAULT_BOTTOM}), cone MAE {mae:.1f} %, curve MAE {curve_mae:.1f} % -> {amount.SOUP_PATH}")


if __name__ == "__main__":
    main()
