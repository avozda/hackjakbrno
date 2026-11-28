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


def fit(exclude_days: set[str], out, recipe: str = "v1") -> None:  # type: ignore[no-untyped-def]
    """Fit on all clean FLIC pairs except exclude_days and save to out (no CV). recipe: see RECIPES."""
    import lightgbm as lgb

    X, y = training_rows(exclude_days, recipe)
    m = lgb.train(recipe_params(recipe), lgb.Dataset(X, y, feature_name=list(amount.FEATURE_NAMES)), num_boost_round=400)
    m.save_model(str(out))
    print(f"amount model ({recipe}) on {len(y)} rows -> {out}")


# v1 = ground-truth masks, DINO features of the FULL image, L2 (models/amount_lgbm.txt).
# v2 = what inference serves: GT masks with DINO features of the container CROP (check_scale_skew
#      emulation, data/cache/dino_crop) + the pipeline's OWN observations on FLIC days
#      (runs/flic_e2e_{train,dev}_obs.pkl from `eval_flic_e2e --split train|dev`), Huber loss.
#      Dev end to end 7.8 -> 7.4 %, first course (pasta pile, risotto analog) 8.2 -> 6.0 %, alerts
#      27/33 kept, false alarms 9 -> 5/140 (28. 11.). Weights: models/amount_lgbm_v2.txt, switch
#      VISION_AMOUNT_MODEL=amount_lgbm_v2.txt.
RECIPES = ("v1", "v2")


def recipe_params(recipe: str) -> dict:  # type: ignore[type-arg]
    if recipe == "v1":
        return PARAMS
    return {**PARAMS, "objective": "huber", "alpha": 0.15}


def recipe_of(model_path) -> str:  # type: ignore[no-untyped-def]
    return "v2" if "v2" in str(getattr(model_path, "name", model_path)) else "v1"


def own_rows(exclude_days: set[str]) -> tuple[list[amount.PairObs], list[float]]:
    """The pipeline's own stage-4 inputs on FLIC days, outside exclude_days."""
    import pickle

    from training.datasets import REPO

    obs: list[amount.PairObs] = []
    y: list[float] = []
    for split in ("train", "dev"):
        f = REPO / "runs" / f"flic_e2e_{split}_obs.pkl"
        if not f.exists():
            continue
        with f.open("rb") as fh:
            for r in pickle.load(fh):
                if r["tray"][:10] not in exclude_days:
                    obs.append(r["obs"])
                    y.append(float(r["truth"]))
    return obs, y


def training_rows(exclude_days: set[str], recipe: str = "v1") -> tuple[np.ndarray, np.ndarray]:
    pairs = [p for p in flic_pairs() if not p.mixed_plate and p.date not in exclude_days]
    y = [min(1.0, p.grams_left / p.grams_full) for p in pairs]
    if recipe == "v1":
        return np.stack([amount.features(observe(p)) for p in pairs]), np.array(y)
    from training.check_scale_skew import observe_both

    obs = [observe_both(p)["crop"] for p in pairs]
    own, y_own = own_rows(exclude_days)
    if not own:
        raise SystemExit("v2 needs runs/flic_e2e_train_obs.pkl: run `python -m training.eval_flic_e2e --split train` first")
    return np.stack([amount.features(o) for o in obs + own]), np.array(y + y_own)


FLIC_COURSE_FORMA = {"First": "hromada", "Second": "kusy", "Side": "hromada"}  # pasta pile, protein dish, veg
MIN_CELL = 12  # fewer rows in a forma|band cell -> fall back to the forma, then to the band, then to all


COVER = 0.85


def _q(res: np.ndarray) -> list[float]:
    """Shortest residual interval holding COVER of the rows (residuals are skewed: most components
    are eaten up, so a symmetric 10/90 % pair wastes width on the empty side)."""
    s = np.sort(res)
    k = max(1, int(np.ceil(COVER * len(s))))
    if k >= len(s):
        return [float(s[0]), float(s[-1]), int(len(s))]
    w = s[k - 1:] - s[: len(s) - k + 1]
    i = int(np.argmin(w))
    return [float(s[i]), float(s[i + k - 1]), int(len(s))]


def interval_table(pred: np.ndarray, truth: np.ndarray, forma: np.ndarray) -> dict[str, list[float]]:
    """Residual (truth - pred) 10/90 % quantiles per forma|band, forma, *|band and *."""
    res = truth - pred
    bands = np.array([amount.band(float(p)) for p in pred])
    tab: dict[str, list[float]] = {"*": _q(res)}
    for b in set(bands):
        s = bands == b
        if s.sum() >= MIN_CELL:
            tab[f"*|{b}"] = _q(res[s])
    for f in set(forma):
        s = forma == f
        if s.sum() >= MIN_CELL:
            tab[f] = _q(res[s])
        for b in set(bands[s]):
            s2 = s & (bands == b)
            if s2.sum() >= MIN_CELL:
                tab[f"{f}|{b}"] = _q(res[s2])
    return tab


def calibrate(path: str, source: str | None, write: bool = True) -> None:
    """Interval calibration from ANY estimator's table. CSV columns: odhad (or pred), pravda (or
    truth), forma (or FLIC course), optional zdroj (source) and skupina (group for the honest
    leave-one-group-out coverage, e.g. day). Writes/merges models/amount_interval.json[source]."""
    import csv
    import json

    with open(path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    def g(r: dict[str, str], *keys: str) -> str:
        for k in keys:
            if r.get(k) not in (None, "", "None"):
                return r[k]
        return ""

    rows = [r for r in rows if g(r, "odhad", "pred") and g(r, "pravda", "truth")]
    pred = np.array([float(g(r, "odhad", "pred")) for r in rows])
    truth = np.array([float(g(r, "pravda", "truth")) for r in rows])
    forma = np.array([g(r, "forma") or FLIC_COURSE_FORMA.get(g(r, "course"), "hromada") for r in rows])
    grp = np.array([g(r, "skupina", "day") or g(r, "tray")[:10] for r in rows])
    src = source or (g(rows[0], "zdroj") if rows else "") or "pipeline"
    print(f"calibration '{src}' from {path}: {len(rows)} rows, groups {sorted(set(grp))}")
    # honest coverage: leave one group out
    cov, wid = [], []
    for gv in sorted(set(grp)):
        tr, te = grp != gv, grp == gv
        tab = interval_table(pred[tr], truth[tr], forma[tr])
        for p, t, f in zip(pred[te], truth[te], forma[te]):
            q = next(tab[k] for k in (f"{f}|{amount.band(float(p))}", f, f"*|{amount.band(float(p))}", "*") if k in tab)
            lo, hi = min(np.clip(p + q[0], 0, 1), p), max(np.clip(p + q[1], 0, 1), p)
            cov.append(lo - 1e-9 <= t <= hi + 1e-9)
            wid.append(hi - lo)
    cov_a, wid_a = np.array(cov), np.array(wid)
    print(f"leave-one-group-out interval (shortest {100 * COVER:.0f} % of residuals, target ~80 % coverage): coverage {100 * cov_a.mean():.0f} %, mean width {100 * wid_a.mean():.1f} pp")
    for f in sorted(set(forma)):
        s = forma == f
        print(f"  {f:8s} n={s.sum():3d} coverage {100 * cov_a[s].mean():.0f} %, width {100 * wid_a[s].mean():.1f} pp")
    if not write:
        return
    t = json.loads(amount.INTERVAL_PATH.read_text(encoding="utf-8")) if amount.INTERVAL_PATH.exists() else {}
    t[src] = interval_table(pred, truth, forma)
    amount.INTERVAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    amount.INTERVAL_PATH.write_text(json.dumps(t, indent=1), encoding="utf-8")
    print(f"wrote {amount.INTERVAL_PATH} [{src}]")


def oof_csv(recipe: str, out) -> None:  # type: ignore[no-untyped-def]
    """Leave-one-day-out predictions of the pipeline on the FLIC train days (own masks), as the
    (odhad, pravda, forma, zdroj, skupina) table that --calibrate takes. Rows the regressor did not
    produce (container gone, empty) keep the pipeline's value. dev/test days are never used."""
    import csv
    import pickle

    import lightgbm as lgb

    from training.datasets import REPO, flic_rows
    from training.eval_flic_e2e import splits

    sp = splits(flic_rows())
    held = sp["dev"] | sp["test"]
    pairs = [p for p in flic_pairs() if not p.mixed_plate and p.date not in held]
    if recipe == "v1":
        gt = [observe(p) for p in pairs]
    else:
        from training.check_scale_skew import observe_both

        gt = [observe_both(p)["crop"] for p in pairs]
    Xg = np.stack([amount.features(o) for o in gt])
    yg = np.array([min(1.0, p.grams_left / p.grams_full) for p in pairs])
    dg = np.array([p.date for p in pairs])
    with (REPO / "runs" / "flic_e2e_train_obs.pkl").open("rb") as fh:
        own = pickle.load(fh)
    Xo = np.stack([amount.features(r["obs"]) for r in own])
    yo = np.array([float(r["truth"]) for r in own])
    do = np.array([r["tray"][:10] for r in own])
    pred_own: dict[tuple[str, str], float] = {}
    for d in sorted(set(do)):
        X = np.vstack([Xg[dg != d]] + ([Xo[do != d]] if recipe != "v1" else []))
        y = np.r_[yg[dg != d], yo[do != d]] if recipe != "v1" else yg[dg != d]
        m = lgb.train(recipe_params(recipe), lgb.Dataset(X, y), num_boost_round=400)
        for r, p in zip([r for r in own if r["tray"][:10] == d], m.predict(Xo[do == d])):
            if r["method"] == "lgbm":
                pred_own[(r["tray"], r["course"])] = float(np.clip(p, 0, 1))
    with (REPO / "runs" / "flic_e2e_train.csv").open(encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["pred"] not in ("", "None")]
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["odhad", "pravda", "forma", "zdroj", "skupina", "course", "method"])
        for r in rows:
            p = pred_own.get((r["tray"], r["course"]), float(r["pred"]))
            w.writerow([f"{p:.4f}", r["truth"], FLIC_COURSE_FORMA[r["course"]], f"pipeline_{recipe}" if recipe != "v1" else "pipeline",
                        r["tray"][:10], r["course"], r["method"]])
    e = np.array([abs(pred_own.get((r["tray"], r["course"]), float(r["pred"])) - float(r["truth"])) for r in rows])
    print(f"OOF table {out}: {len(rows)} rows, leave-one-day-out MAE {100 * e.mean():.1f} % (own masks, train days)")


def main() -> None:
    import lightgbm as lgb

    ap = argparse.ArgumentParser()
    ap.add_argument("--include-mixed", action="store_true")
    ap.add_argument("--calibrate", help="CSV (odhad, pravda, forma[, zdroj, skupina]) -> interval table, no training")
    ap.add_argument("--source", help="source name for --calibrate (default: zdroj column or 'pipeline')")
    ap.add_argument("--dry", action="store_true", help="--calibrate: report coverage only, do not write")
    ap.add_argument("--recipe", choices=RECIPES, default="v1",
                    help="v2: crop features + the pipeline's own observations, Huber -> models/amount_lgbm_v2.txt (v1 file untouched)")
    ap.add_argument("--oof-csv", help="write the leave-one-day-out table of --recipe on FLIC train days to this CSV")
    a = ap.parse_args()
    if a.oof_csv:
        oof_csv(a.recipe, a.oof_csv)
        return
    if a.calibrate:
        calibrate(a.calibrate, a.source, not a.dry)
        return
    if a.recipe != "v1":
        fit(set(), amount.MODEL_PATH.parent / f"amount_lgbm_{a.recipe}.txt", a.recipe)
        return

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
