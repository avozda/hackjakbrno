"""How well does the pipeline split a FNUSA tray into its components (no scale needed)?

    .venv/Scripts/python.exe -W ignore -m training.check_fnusa_components

For each of the 14 annotated FNUSA photos (before only): containers, free food, assignment of
recipes to containers and the split of a shared plate, exactly as pipeline.analyze does it.
Each recipe's predicted mask (full photo) is compared with the hand-annotated portion cut out by
SAM 2 (training/annotations, data/cache/fnusa_masks). Prints IoU per component, grouped by
form, and how often a recipe landed in the wrong place (IoU < 0.1). Writes runs/fnusa_components.jpg.

Caveat: the food head saw these 14 photos in training (food vs not food only, no component
labels), so the food/not-food part is optimistic here; the split into components is not.
"""

from __future__ import annotations

from collections import defaultdict

import cv2
import numpy as np

from app.vision import components, containers, pipeline
from app.vision.menu import Component, classify
from training.datasets import REPO, fnusa_portion_masks, fnusa_portions


def predicted_masks(img: np.ndarray, comps: list[Component]) -> dict[int, np.ndarray]:
    cs = containers.find_containers(img, pipeline._item_prompts(comps))
    cs += containers.free_food(img, cs)
    by_c = pipeline._assign_to_containers(img, cs, comps)
    out: dict[int, np.ndarray] = {}
    for ic, idx in by_c.items():
        cr = pipeline._crop(img, cs[ic])
        feats, grid, pix = pipeline._food_grid(cr)
        lab, _ = components.assign_before(cr.img, feats, grid, [comps[j].prompt for j in idx])
        pl = pipeline._pixel_labels(lab, pix)
        h, w = cr.img.shape[:2]
        for k, j in enumerate(idx):
            m = np.zeros(img.shape[:2], bool)
            m[cr.y0 : cr.y0 + h, cr.x0 : cr.x0 + w] = pl == k
            out[j] = m
    return out


def main() -> None:
    by_form: dict[str, list[float]] = defaultdict(list)
    shared: list[float] = []
    tiles = []
    for photo in sorted(fnusa_portions()):
        full, pm = fnusa_portion_masks(photo)
        img = pipeline.load_rgb((REPO / "hack-jak-brno-kolik-toho-pacient-snedl" / "fotky" / photo).read_bytes())
        s = img.shape[0] / full.shape[0]
        comps = []
        for p, _ in pm:
            form, cont, prompt = classify(p.recipe or p.name)
            comps.append(Component(p.recipe or p.name, form, cont, prompt, 0, 0, 0, 0))
        pred = predicted_masks(img, comps)
        n_plate = sum(c.container == "plate" and c.form != "celek" for c in comps)
        line = []
        for j, (p, gt_full) in enumerate(pm):
            gt = cv2.resize(gt_full.astype(np.uint8), (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST).astype(bool)
            pr = pred.get(j, np.zeros_like(gt))
            iou = float((pr & gt).sum() / max(1, (pr | gt).sum()))
            by_form[comps[j].form].append(iou)
            if comps[j].container == "plate" and n_plate > 1:
                shared.append(iou)
            line.append(f"{p.name[:12]}={iou:.2f}")
        print(f"{photo[:28]:28s} " + "  ".join(line))
        over = img.copy()
        for j, m in pred.items():
            over[m] = (0.45 * over[m] + 0.55 * pipeline.COLORS[j % len(pipeline.COLORS)]).astype(np.uint8)
        tiles.append(cv2.resize(over, (round(over.shape[1] * 300 / over.shape[0]), 300)))
        del s
    allv = [v for vs in by_form.values() for v in vs]
    print(f"\nIoU predicted vs annotated portion: mean {np.mean(allv):.2f}, median {np.median(allv):.2f}, "
          f"misplaced (IoU < 0.1) {sum(v < 0.1 for v in allv)}/{len(allv)}")
    for f, vs in sorted(by_form.items()):
        print(f"  {f:7s} n={len(vs):2d} mean IoU {np.mean(vs):.2f}")
    if shared:
        print(f"  components sharing a plate with others: n={len(shared)} mean IoU {np.mean(shared):.2f}")
    W = 2400
    rows, row, wsum = [], [], 0
    for t in tiles:
        if wsum + t.shape[1] > W and row:
            rows.append(row)
            row, wsum = [], 0
        row.append(t)
        wsum += t.shape[1]
    rows.append(row)
    wmax = max(sum(t.shape[1] for t in r) for r in rows)
    padded = []
    for r in rows:
        gap = wmax - sum(t.shape[1] for t in r)
        padded.append(np.hstack(r + ([np.zeros((300, gap, 3), np.uint8)] if gap > 0 else [])))
    sheet = np.vstack(padded)
    cv2.imwrite(str(REPO / "runs" / "fnusa_components.jpg"), cv2.cvtColor(sheet, cv2.COLOR_RGB2BGR))
    print(f"overlay: {REPO / 'runs' / 'fnusa_components.jpg'}")


if __name__ == "__main__":
    main()
