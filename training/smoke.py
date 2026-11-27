"""Run the pipeline on one before/after pair and write an overlay sheet to runs/smoke.jpg.

    .venv/Scripts/python.exe -W ignore -m training.smoke <before.jpg> <after.jpg> <date> <meal> <diet>

With the same photo as before and after every component must come out ~100 % remaining:
that is the functional check of the whole chain (no ground truth needed).
"""

from __future__ import annotations

import sys
import time

import cv2
import numpy as np

from app.vision import menu, pipeline
from training.datasets import REPO


def main() -> None:
    before, after, date, meal, diet = sys.argv[1:6]
    comps = menu.components(date, meal, diet)
    b = pipeline.load_rgb(open(before, "rb").read())
    a = pipeline.load_rgb(open(after, "rb").read())
    dbg: list[np.ndarray] = []
    t = time.perf_counter()
    r = pipeline.analyze(b, a, comps, debug=dbg)
    print(f"analyze {time.perf_counter() - t:.1f} s")
    for c in r.components:
        rem = "  —  " if c.remaining is None else f"{100 * c.remaining:5.1f}%"
        print(f"  {c.recipe[:40]:40s} {c.container or '-':6s} zbylo {rem} {c.method:12s} A {c.area_before:.3f} -> {c.area_after:.3f}")
    print(f"snědeno {r.energy_kj_eaten:.0f} / {r.energy_kj_served:.0f} kJ, bílkoviny {r.protein_g_eaten:.1f} / {r.protein_g_served:.1f} g")
    for w in r.warnings:
        print("  !", w)
    if dbg:
        W = max(d.shape[1] for d in dbg)
        sheet = np.vstack([np.hstack([d, np.zeros((d.shape[0], W - d.shape[1], 3), np.uint8)]) for d in dbg])
        out = REPO / "runs" / "smoke.jpg"
        out.parent.mkdir(exist_ok=True)
        cv2.imwrite(str(out), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
        print(f"overlay: {out}")


if __name__ == "__main__":
    main()
