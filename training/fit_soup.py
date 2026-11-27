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


def surface_share(img: np.ndarray) -> float | None:
    """Liquid surface as a share of the bowl's rim disc (None if no bowl found)."""
    cs = [c for c in containers.find_containers(img) if c.kind in ("bowl", "cup") and c.ellipse is not None]
    if not cs:
        return None
    c = max(cs, key=lambda c: c.area)
    cr = pipeline._crop(img, c)
    prob = food.food_prob(cr.img)
    return float(((prob > 0.5) & cr.mask).sum()) / cr.norm


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=REPO / "data" / "fnusa" / "kalibrace_misky")
    a = ap.parse_args()
    rows = list(csv.DictReader((a.data / "kalibrace.csv").open(encoding="utf-8")))
    pts = []
    for r in rows:
        s = surface_share(pipeline.load_rgb((a.data / r["foto"]).read_bytes()))
        print(f"{r['foto']:20s} podíl {float(r['podil']):.2f}  hladina {s if s is None else round(s, 3)}")
        if s is not None:
            pts.append((float(r["podil"]), s))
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
    amount.SOUP_PATH.parent.mkdir(parents=True, exist_ok=True)
    amount.SOUP_PATH.write_text(json.dumps({"bottom": b, "n": len(pts), "mae_pct": mae}, indent=2), encoding="utf-8")
    print(f"b = {b:.2f} (default {amount.SOUP_DEFAULT_BOTTOM}), in-sample MAE {mae:.1f} % of portion -> {amount.SOUP_PATH}")


if __name__ == "__main__":
    main()
