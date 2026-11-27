"""Train stage 4: remaining fraction r = grams_left / grams_full from before/after mask pairs.

    .venv/Scripts/python.exe -m training.train_amount [--include-mixed]

Data: FLIC trays per course (ground-truth masks, so this isolates the area -> mass step from
segmentation errors). Target from the scale. Mixed plates of the last week (second course +
side dish on one plate) are excluded by default, as in the FLIC paper.

Model selection: grouped 5-fold cross-validation by date on FLIC (internal validation only;
the real test on FNUSA trays waits for the approved dataset). Prints MAE in % of the portion
for the area-ratio baseline and for LightGBM, per course, then fits on all data and writes
models/amount_lgbm.txt.
"""

from __future__ import annotations

import argparse

import cv2
import numpy as np
from sklearn.model_selection import GroupKFold

from app.vision import amount
from training.datasets import FlicPair, dino_grid, flic_class_masks, flic_pairs, read_rgb


def mean_feat(grid: np.ndarray, mask: np.ndarray) -> np.ndarray | None:
    gh, gw = grid.shape[:2]
    m = cv2.resize(mask.astype(np.float32), (gw, gh), interpolation=cv2.INTER_AREA) > 0.3
    return grid[m].astype(np.float32).mean(0) if m.any() else None


def observe(p: FlicPair) -> amount.PairObs:
    mb = flic_class_masks(p.full_mask)[p.course]
    ma = flic_class_masks(p.left_mask)[p.course]
    gb = cv2.cvtColor(read_rgb(p.full_img), cv2.COLOR_RGB2GRAY)
    ga = cv2.cvtColor(read_rgb(p.left_img), cv2.COLOR_RGB2GRAY)
    n = float(mb.size)
    return amount.PairObs(
        form=p.form, container="plate", area_before=mb.sum() / n, area_after=ma.sum() / n,
        feat_before=mean_feat(dino_grid(p.full_img), mb), feat_after=mean_feat(dino_grid(p.left_img), ma),
        pieces_before=amount.n_pieces(mb), pieces_after=amount.n_pieces(ma),
        tex_before=amount.texture(gb, mb), tex_after=amount.texture(ga, ma),
    )


PARAMS = dict(objective="regression", learning_rate=0.03, num_leaves=8, min_data_in_leaf=15,
              feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1,
              monotone_constraints=[1 if n in ("ratio", "log_ratio") else 0 for n in amount.FEATURE_NAMES])


def fit(exclude_days: set[str], out) -> None:  # type: ignore[no-untyped-def]
    """Fit on all clean FLIC pairs except exclude_days and save to out (no CV)."""
    import lightgbm as lgb

    pairs = [p for p in flic_pairs() if not p.mixed_plate and p.date not in exclude_days]
    X = np.stack([amount.features(observe(p)) for p in pairs])
    y = np.array([min(1.0, p.grams_left / p.grams_full) for p in pairs])
    m = lgb.train(PARAMS, lgb.Dataset(X, y, feature_name=list(amount.FEATURE_NAMES)), num_boost_round=400)
    m.save_model(str(out))
    print(f"amount model on {len(pairs)} pairs -> {out}")


def main() -> None:
    import lightgbm as lgb

    ap = argparse.ArgumentParser()
    ap.add_argument("--include-mixed", action="store_true")
    a = ap.parse_args()

    pairs = [p for p in flic_pairs() if a.include_mixed or not p.mixed_plate]
    print(f"{len(pairs)} course pairs")
    obs = []
    for i, p in enumerate(pairs):
        obs.append(observe(p))
        if i % 100 == 0:
            print(f"  features {i}/{len(pairs)}")
    X = np.stack([amount.features(o) for o in obs])
    y = np.array([min(1.0, p.grams_left / p.grams_full) for p in pairs])
    groups = np.array([p.date for p in pairs])
    course = np.array([p.course for p in pairs])
    base = np.array([min(1.0, amount.area_ratio(o)) for o in obs])

    params = PARAMS  # L2 objective: L1 does not support monotone constraints
    oof = np.zeros_like(y)
    for tr, va in GroupKFold(n_splits=5).split(X, y, groups):
        m = lgb.train(params, lgb.Dataset(X[tr], y[tr], feature_name=list(amount.FEATURE_NAMES)), num_boost_round=400)
        oof[va] = np.clip(m.predict(X[va]), 0, 1)

    print("\nFLIC internal 5-fold CV by date, MAE in % of the served portion (lower is better)")
    print(f"{'course':8s} {'n':>4s} {'area ratio':>11s} {'LightGBM':>9s}")
    for c in ["First", "Second", "Side", "all"]:
        sel = np.ones_like(y, bool) if c == "all" else course == c
        print(f"{c:8s} {sel.sum():4d} {100*np.abs(base[sel]-y[sel]).mean():10.1f}% {100*np.abs(oof[sel]-y[sel]).mean():8.1f}%")

    final = lgb.train(params, lgb.Dataset(X, y, feature_name=list(amount.FEATURE_NAMES)), num_boost_round=400)
    amount.MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    final.save_model(str(amount.MODEL_PATH))
    imp = sorted(zip(final.feature_importance("gain"), amount.FEATURE_NAMES), reverse=True)[:6]
    print("top features:", ", ".join(f"{n} {g:.0f}" for g, n in imp))
    print(f"saved {amount.MODEL_PATH}")


if __name__ == "__main__":
    main()
