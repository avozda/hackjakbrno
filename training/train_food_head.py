"""Train stage 2: linear food / not-food head on frozen DINOv2-small patch features.

    .venv/Scripts/python.exe -m training.train_food_head [--fnusa-weight 5]

Data:
  * FLIC full + left images with their course masks (food = any course class),
  * FNUSA full trays: masks from the manual portion boxes/polygons
    (projects/syntetika/anotace*.json) cut out by SAM 2 -> data/cache/fnusa_masks/.
Features are cached in data/cache/ so re-training takes seconds.
Split: FLIC by date (last 4 days = validation); FNUSA photos are all used for training
because there are only 14 of them (the domain matters more than a clean hold-out here).
Writes models/food_head.npz (mean, std, w, b) and prints patch-level validation IoU.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray
from sklearn.linear_model import LogisticRegression

from app.vision.food import HEAD_PATH
from training import datasets

CACHE = datasets.CACHE


def grid_target(mask: NDArray[np.bool_], gh: int, gw: int) -> NDArray[np.float32]:
    return cv2.resize(mask.astype(np.float32), (gw, gh), interpolation=cv2.INTER_AREA)


def build(name: str, items: Iterator[tuple[str, Path, NDArray[np.bool_]]]) -> dict[str, NDArray]:
    path = CACHE / f"food_{name}.npz"
    if path.exists():
        z = np.load(path)
        return {k: z[k] for k in z.files}
    X, Y, G = [], [], []
    for i, (key, img_path, mask) in enumerate(items):
        f = datasets.dino_grid(img_path)
        gh, gw = f.shape[:2]
        X.append(f.reshape(-1, f.shape[-1]))
        Y.append(grid_target(mask, gh, gw).reshape(-1))
        G += [key] * (gh * gw)
        if i % 50 == 0:
            print(f"  {name}: {i} images")
    out = {"X": np.concatenate(X).astype(np.float16), "Y": np.concatenate(Y), "G": np.array(G)}
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **out)
    return out


def iou(pred: NDArray[np.bool_], y: NDArray[np.bool_]) -> float:
    return float((pred & y).sum() / max(1, (pred | y).sum()))


def build_crops(name: str) -> dict[str, NDArray]:
    """Build patch training features at inference container-crop scale (eliminates full-vs-crop skew)."""
    path = CACHE / f"food_{name}_crops.npz"
    if path.exists():
        z = np.load(path)
        return {k: z[k] for k in z.files}
    from training.check_scale_skew import crop_box, crop_grid

    X, Y, G = [], [], []
    pairs = [p for p in datasets.flic_pairs() if not p.mixed_plate]
    for i, p in enumerate(pairs):
        mb = datasets.flic_class_masks(p.full_mask)[p.course]
        box = crop_box(mb)
        if box is None:
            continue
        x0, y0, x1, y1 = box
        for which, img_p, m_p in (("pre", p.full_img, p.full_mask), ("post", p.left_img, p.left_mask)):
            gt = np.logical_or.reduce(list(datasets.flic_class_masks(m_p).values()))
            f = crop_grid(p, which, img_p, box)
            gh, gw = f.shape[:2]
            X.append(f.reshape(-1, f.shape[-1]))
            Y.append(grid_target(gt[y0:y1, x0:x1], gh, gw).reshape(-1))
            G += [f"{p.date}_{p.key}_{which}"] * (gh * gw)
        if i % 50 == 0:
            print(f"  {name} crops: {i}/{len(pairs)}")
    out = {"X": np.concatenate(X).astype(np.float16), "Y": np.concatenate(Y), "G": np.array(G)}
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **out)
    return out


def fit(exclude_days: set[str], out: Path = HEAD_PATH, fnusa_weight: float = 5.0, crops: bool = False) -> None:
    """Train on FLIC (minus exclude_days, 'YYYY-MM-DD') + FNUSA, report IoU on the excluded days.
    crops=True trains on container-crop DINOv2 grids (matching inference scale) plus full images."""
    flic = build("flic", datasets.flic_food_masks())
    fnusa = build("fnusa", datasets.fnusa_food_masks())
    is_val = np.array([g.split("_")[0] in exclude_days for g in flic["G"]])

    xs = [flic["X"][~is_val], fnusa["X"]]
    ys = [flic["Y"][~is_val] > 0.5, fnusa["Y"] > 0.5]
    ws = [np.ones((~is_val).sum()), np.full(len(fnusa["Y"]), fnusa_weight)]
    if crops:
        fc = build_crops("flic")
        is_val_c = np.array([g.split("_")[0] in exclude_days for g in fc["G"]])
        xs.append(fc["X"][~is_val_c])
        ys.append(fc["Y"][~is_val_c] > 0.5)
        ws.append(np.ones((~is_val_c).sum()))

    X = np.concatenate(xs).astype(np.float32)
    y = np.concatenate(ys)
    w = np.concatenate(ws)
    mean, std = X.mean(0), X.std(0) + 1e-6
    clf = LogisticRegression(C=0.5, max_iter=2000, class_weight="balanced")
    clf.fit((X - mean) / std, y, sample_weight=w)

    if is_val.any():
        Xv = flic["X"][is_val].astype(np.float32)
        pv = clf.predict_proba((Xv - mean) / std)[:, 1] > 0.5
        print(f"FLIC held-out ({len(exclude_days)} days, {is_val.sum()} patches): patch IoU food = {iou(pv, flic['Y'][is_val] > 0.5):.3f}")
    pt = clf.predict_proba((fnusa["X"].astype(np.float32) - mean) / std)[:, 1] > 0.5
    print(f"FNUSA (train, sanity only): patch IoU food = {iou(pt, fnusa['Y'] > 0.5):.3f}")

    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out, mean=mean.astype(np.float32), std=std.astype(np.float32),
             w=clf.coef_[0].astype(np.float32), b=np.float32(clf.intercept_[0]))
    print(f"saved {out}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fnusa-weight", type=float, default=5.0)
    ap.add_argument("--val-days", type=int, default=4)
    ap.add_argument("--crops", action="store_true", help="include container-crop DINOv2 grids (inference scale)")
    a = ap.parse_args()
    days = sorted({r["Date"] for r in datasets.flic_rows()})
    fit(set(days[-a.val_days :]), HEAD_PATH, a.fnusa_weight, crops=a.crops)


if __name__ == "__main__":
    main()
