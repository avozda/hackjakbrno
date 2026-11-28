"""Measure the train/serve scale skew of DINOv2 features in stage 4 (amount) and stage 2 (food head).

    .venv/Scripts/python.exe -m training.check_scale_skew

Training sees DINO patch grids of the FULL 640x480 FLIC image (long side -> 448); inference sees a
CROP around the detected container (long side -> 448), i.e. the food at a larger scale. FLIC has no
plate masks, so the container box is emulated by the bbox of the course's BEFORE mask, padded by
25 % per side (plate rim) and then by 6 % (pipeline._crop), clipped; the same box is used for the
after image (fixed camera).

Works from copies in data/cache/skew_snapshot/ (another process rewrites the originals). Crop grids
are cached in data/cache/dino_crop/. Budget: <= 1500 DINO passes in total (held-out crops 710 +
a tray-level subsample of the training rows for the crop-trained candidate).
Writes runs/scale_skew.csv, models/amount_lgbm_crop_flic_cv.txt, models/amount_lgbm_nofeat_flic_cv.txt.
"""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

from app.vision import amount, food
from training.datasets import CACHE, FlicPair, dino_grid, flic_class_masks, flic_pairs, read_rgb
from training.train_amount import PARAMS, mean_feat, observe

REPO = Path(__file__).resolve().parents[1]
SNAP = CACHE / "skew_snapshot"
CROP_CACHE = CACHE / "dino_crop"
PASS_BUDGET = 1500
COURSES = ("First", "Second", "Side")
I_COS, I_SHIFT = amount.FEATURE_NAMES.index("cos_sim"), amount.FEATURE_NAMES.index("feat_shift")
_passes = 0


def snapshot() -> None:
    SNAP.mkdir(parents=True, exist_ok=True)
    for n in ("amount_lgbm_flic_cv.txt", "food_head_flic_cv.npz", "flic_cv_excluded.json"):
        if not (SNAP / n).exists():
            shutil.copy2(REPO / "models" / n, SNAP / n)


def crop_box(mb: NDArray[np.bool_]) -> tuple[int, int, int, int] | None:
    ys, xs = np.nonzero(mb)
    if len(xs) == 0:
        return None
    h, w = mb.shape
    x0, y0, x1, y1 = float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)
    bw, bh = x1 - x0, y1 - y0
    x0, y0, x1, y1 = x0 - 0.25 * bw, y0 - 0.25 * bh, x1 + 0.25 * bw, y1 + 0.25 * bh  # plate rim
    x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(float(w), x1), min(float(h), y1)  # container box is inside the photo
    px, py = (x1 - x0) * 0.06, (y1 - y0) * 0.06  # pipeline._crop
    return int(max(0, x0 - px)), int(max(0, y0 - py)), int(min(w, x1 + px)), int(min(h, y1 + py))


def crop_grid(p: FlicPair, which: str, img_path: Path, box: tuple[int, int, int, int]) -> NDArray[np.float16]:
    global _passes
    f = CROP_CACHE / f"{p.key}__{which}.npz"
    if f.exists():
        z = np.load(f)
        if tuple(int(v) for v in z["box"]) == box:
            return z["grid"]
    if _passes >= PASS_BUDGET:
        raise RuntimeError("DINO pass budget exhausted")
    X0, Y0, X1, Y1 = box
    g = food.patch_features(read_rgb(img_path)[Y0:Y1, X0:X1]).astype(np.float16)
    _passes += 1
    CROP_CACHE.mkdir(parents=True, exist_ok=True)
    np.savez(f, grid=g, box=np.array(box))
    return g


def observe_both(p: FlicPair) -> dict:  # type: ignore[type-arg]
    full = observe(p)
    mb = flic_class_masks(p.full_mask)[p.course]
    ma = flic_class_masks(p.left_mask)[p.course]
    box = crop_box(mb)
    crop = amount.PairObs(**{**full.__dict__, "feat_before": None, "feat_after": None})
    zoom, out_frac = np.nan, np.nan
    if box is not None:
        X0, Y0, X1, Y1 = box
        gb = crop_grid(p, "pre", p.full_img, box)
        ga = crop_grid(p, "post", p.left_img, box)
        crop.feat_before = mean_feat(gb, mb[Y0:Y1, X0:X1])
        crop.feat_after = mean_feat(ga, ma[Y0:Y1, X0:X1])
        zoom = max(mb.shape) / max(X1 - X0, Y1 - Y0)  # crop long side -> 448 vs 640 -> 448
        out_frac = 1 - ma[Y0:Y1, X0:X1].sum() / ma.sum() if ma.any() else 0.0
    return {"full": full, "crop": crop, "box": box, "zoom": zoom, "after_out": out_frac}


def feats(o: amount.PairObs, nofeat: bool = False) -> NDArray[np.float32]:
    v = amount.features(o)
    if nofeat:
        v[I_COS], v[I_SHIFT] = 0.0, 1.0
    return v


def predict(model, X: NDArray[np.float32], obs: list[amount.PairObs]) -> NDArray[np.float64]:  # type: ignore[no-untyped-def]
    r = np.clip(model.predict(X), 0, 1)
    return np.where([o.area_after <= 0 for o in obs], 0.0, r)  # as amount.remaining


def train(X: NDArray[np.float32], y: NDArray[np.float64]):  # type: ignore[no-untyped-def]
    import lightgbm as lgb

    return lgb.train(PARAMS, lgb.Dataset(X, y, feature_name=list(amount.FEATURE_NAMES)), num_boost_round=400)


def q(v: NDArray[np.float64]) -> str:
    v = v[np.isfinite(v)]
    return " ".join(f"{x:6.3f}" for x in np.quantile(v, [0, 0.05, 0.5, 0.95, 1.0])) + f"  (n={len(v)})"


def boot_diff(err_a: NDArray[np.float64], err_b: NDArray[np.float64], groups: NDArray[np.str_], n: int = 2000) -> tuple[float, float, float]:
    """95 % CI of MAE(a) - MAE(b), paired bootstrap over trays."""
    rng = np.random.default_rng(0)
    ug = np.unique(groups)
    idx = {g: np.nonzero(groups == g)[0] for g in ug}
    d = np.abs(err_a) - np.abs(err_b)
    stats = []
    for _ in range(n):
        s = np.concatenate([idx[g] for g in rng.choice(ug, len(ug))])
        stats.append(d[s].mean())
    return float(d.mean()), float(np.quantile(stats, 0.025)), float(np.quantile(stats, 0.975))


def tray(p: FlicPair) -> str:
    return p.key.rsplit("_", 1)[0]


def iou_stats(pred: NDArray[np.bool_], gt: NDArray[np.bool_]) -> tuple[float, float, float, int, int]:
    tp, ps, gs = int((pred & gt).sum()), int(pred.sum()), int(gt.sum())
    union = ps + gs - tp
    iou = tp / union if union else np.nan
    prec = tp / ps if ps else np.nan
    rec = tp / gs if gs else np.nan
    return iou, prec, rec, ps, gs


def main() -> None:
    import lightgbm as lgb
    import torch

    torch.set_num_threads(3)
    snapshot()
    excluded = set(json.loads((SNAP / "flic_cv_excluded.json").read_text()))
    snap = lgb.Booster(model_file=str(SNAP / "amount_lgbm_flic_cv.txt"))
    pairs = [p for p in flic_pairs() if not p.mixed_plate]
    # held-out = DEV days only: the FLIC test split is not looked at while tuning (status/odhad.md)
    from training.eval_flic_e2e import splits
    from training.datasets import flic_rows

    dev = splits(flic_rows())["dev"]
    ho = [p for p in pairs if p.date in dev]
    tr = [p for p in pairs if p.date not in excluded]
    print(f"clean pairs {len(pairs)}: held-out {len(ho)} ({len({tray(p) for p in ho})} trays), train {len(tr)}")

    # ---- held-out observations (FULL from the cache, CROP = 2 passes per pair)
    H = []
    for i, p in enumerate(ho):
        H.append(observe_both(p))
        if i % 50 == 0:
            print(f"  held-out {i}/{len(ho)}  passes {_passes}", flush=True)
    y_ho = np.array([min(1.0, p.grams_left / p.grams_full) for p in ho])
    g_ho = np.array([tray(p) for p in ho])
    c_ho = np.array([p.course for p in ho])
    of, oc = [h["full"] for h in H], [h["crop"] for h in H]
    Xf, Xc = np.stack([feats(o) for o in of]), np.stack([feats(o) for o in oc])
    Xn = np.stack([feats(o, True) for o in of])

    # ---- training rows: FULL for all; CROP for a tray-level subsample that fits the pass budget
    y_tr = np.array([min(1.0, p.grams_left / p.grams_full) for p in tr])
    obs_tr_full = [observe(p) for p in tr]
    Xtr_f = np.stack([feats(o) for o in obs_tr_full])
    Xtr_n = np.stack([feats(o, True) for o in obs_tr_full])
    left = PASS_BUDGET - 2 * len(ho)
    trays = sorted({tray(p) for p in tr})
    random.Random(0).shuffle(trays)
    by_tray = {t: [i for i, p in enumerate(tr) if tray(p) == t] for t in trays}
    sub: list[int] = []
    for t in trays:
        if 2 * (len(sub) + len(by_tray[t])) <= left:
            sub += by_tray[t]
    sub.sort()
    print(f"crop-trained candidate uses {len(sub)}/{len(tr)} training pairs ({len({tray(tr[i]) for i in sub})} trays)", flush=True)
    T = {}
    for k, i in enumerate(sub):
        T[i] = observe_both(tr[i])
        if k % 50 == 0:
            print(f"  train-crop {k}/{len(sub)}  passes {_passes}", flush=True)
    Xtr_c = np.stack([feats(T[i]["crop"]) for i in sub])
    print(f"DINO passes this run: {_passes}")

    # ---- verify the snapshot was trained without the held-out days
    refit = train(Xtr_f, y_tr)
    d_refit = np.abs(refit.predict(Xf) - snap.predict(Xf)).max()
    print(f"\nsnapshot check: refit on the {len(tr)} non-held-out pairs vs snapshot, max |pred diff| on held-out = {d_refit:.2e}")
    if d_refit > 1e-6:
        Xall = np.concatenate([Xtr_f, Xf]); yall = np.concatenate([y_tr, y_ho])
        d_all = np.abs(train(Xall, yall).predict(Xf) - snap.predict(Xf)).max()
        print(f"  (refit on all {len(yall)} pairs vs snapshot: {d_all:.2e})")

    # ---- models
    m_crop = train(Xtr_c, y_tr[sub]); m_crop.save_model(str(REPO / "models" / "amount_lgbm_crop_flic_cv.txt"))
    m_ctrl = train(Xtr_f[sub], y_tr[sub])  # control: FULL features on the same subsample (not saved)
    m_nof = train(Xtr_n, y_tr); m_nof.save_model(str(REPO / "models" / "amount_lgbm_nofeat_flic_cv.txt"))

    preds = {
        "snap_FULL": predict(snap, Xf, of),
        "snap_CROP": predict(snap, Xc, oc),
        "area_ratio": np.array([min(1.0, amount.area_ratio(o)) for o in of]),
        "const0": np.zeros(len(ho)),
        "cand_crop(sub)_CROP": predict(m_crop, Xc, oc),
        "ctrl_full(sub)_FULL": predict(m_ctrl, Xf, of),
        "ctrl_full(sub)_CROP": predict(m_ctrl, Xc, oc),
        "cand_nofeat_NOFEAT": predict(m_nof, Xn, of),
    }

    # ---- report A
    print("\n== feature distributions (min 5% 50% 95% max)")
    for c in ("all",) + COURSES:
        s = np.ones(len(ho), bool) if c == "all" else c_ho == c
        st = np.ones(len(tr), bool) if c == "all" else np.array([p.course == c for p in tr])
        ssub = np.array([st[i] for i in sub])
        for name, j in (("cos_sim", I_COS), ("feat_shift", I_SHIFT)):
            print(f"{c:6s} {name:10s} held-out FULL {q(Xf[s, j])}")
            print(f"{'':6s} {'':10s} held-out CROP {q(Xc[s, j])}")
            print(f"{'':6s} {'':10s} train    FULL {q(Xtr_f[st, j])}")
            print(f"{'':6s} {'':10s} train-sub CROP{q(Xtr_c[ssub, j])}")
    z = np.array([h["zoom"] for h in H]); ao = np.array([h["after_out"] for h in H])
    print(f"\nzoom vs full image (crop long side -> 448 relative to 640 -> 448): median {np.nanmedian(z):.2f}, "
          f"5-95% {np.nanquantile(z, 0.05):.2f}-{np.nanquantile(z, 0.95):.2f}; "
          f"after-mask pixels outside the box: mean {100*np.nanmean(ao):.2f} %, pairs with >5 %: {(ao > 0.05).sum()}")
    print(f"pairs with empty before mask (no crop): {sum(h['box'] is None for h in H)}; "
          f"pairs with feat None FULL/CROP: {sum(o.feat_before is None or o.feat_after is None for o in of)}/"
          f"{sum(o.feat_before is None or o.feat_after is None for o in oc)}")

    print("\n== MAE / bias in % of portion on held-out (n per course)")
    hdr = f"{'model':22s}" + "".join(f"{c + ' MAE':>11s}{'bias':>7s}" for c in ("all",) + COURSES)
    print(hdr)
    for k, pr in preds.items():
        line = f"{k:22s}"
        for c in ("all",) + COURSES:
            s = np.ones(len(ho), bool) if c == "all" else c_ho == c
            e = pr[s] - y_ho[s]
            line += f"{100*np.abs(e).mean():11.2f}{100*e.mean():7.2f}"
        print(line)
    print(f"n: all {len(ho)}, " + ", ".join(f"{c} {(c_ho == c).sum()}" for c in COURSES))
    print(f"mean |snap FULL - snap CROP| = {100*np.abs(preds['snap_FULL'] - preds['snap_CROP']).mean():.2f} pp")

    print("\n== paired tray bootstrap, MAE(a) - MAE(b) in pp [95% CI]")
    e = {k: v - y_ho for k, v in preds.items()}
    for a, b in (("snap_CROP", "snap_FULL"), ("cand_crop(sub)_CROP", "snap_CROP"), ("cand_nofeat_NOFEAT", "snap_CROP"),
                 ("cand_crop(sub)_CROP", "ctrl_full(sub)_CROP"), ("ctrl_full(sub)_FULL", "snap_FULL"),
                 ("cand_nofeat_NOFEAT", "snap_FULL"), ("area_ratio", "snap_CROP")):
        for c in ("all",) + COURSES:
            s = np.ones(len(ho), bool) if c == "all" else c_ho == c
            d, lo, hi = boot_diff(e[a][s], e[b][s], g_ho[s])
            print(f"{a:20s} - {b:20s} {c:6s} {100*d:6.2f} [{100*lo:6.2f}, {100*hi:6.2f}]")

    rows = []
    for i, p in enumerate(ho):
        r = {"key": p.key, "tray": tray(p), "date": p.date, "course": p.course, "truth": y_ho[i],
             "area_ratio_feat": Xf[i, 0], "cos_full": Xf[i, I_COS], "shift_full": Xf[i, I_SHIFT],
             "cos_crop": Xc[i, I_COS], "shift_crop": Xc[i, I_SHIFT], "zoom": H[i]["zoom"], "after_out_frac": H[i]["after_out"],
             "box": "" if H[i]["box"] is None else " ".join(map(str, H[i]["box"]))}
        r.update({f"pred_{k}": v[i] for k, v in preds.items()})
        rows.append(r)

    # ---- step B: food head
    food.HEAD_PATH = SNAP / "food_head_flic_cv.npz"
    print("\n== food head (snapshot) vs GT food mask on held-out images")
    full_s, crop_s, fic_s = [], [], []
    seen: set[Path] = set()
    for i, p in enumerate(ho):
        for which, img_p, m_p in (("pre", p.full_img, p.full_mask), ("post", p.left_img, p.left_mask)):
            gt = np.logical_or.reduce(list(flic_class_masks(m_p).values()))
            pf = food.food_prob_from_features(dino_grid(img_p), gt.shape) > 0.5
            if img_p not in seen:
                seen.add(img_p)
                full_s.append(iou_stats(pf, gt))
            box = H[i]["box"]
            if box is None:
                continue
            X0, Y0, X1, Y1 = box
            g = crop_grid(p, which, img_p, box)
            pc = food.food_prob_from_features(g, (Y1 - Y0, X1 - X0)) > 0.5
            crop_s.append(iou_stats(pc, gt[Y0:Y1, X0:X1]))
            fic_s.append(iou_stats(pf[Y0:Y1, X0:X1], gt[Y0:Y1, X0:X1]))
    print(f"{'variant':26s} {'n':>4s} {'IoU mean':>9s} {'median':>7s} {'prec':>6s} {'rec':>6s} {'pred empty/GT not':>18s} {'GT empty/pred not':>18s}")
    for name, S in (("FULL image", full_s), ("FULL pred inside crop", fic_s), ("CROP (inference)", crop_s)):
        a = np.array(S, dtype=np.float64)
        e1 = int(((a[:, 3] == 0) & (a[:, 4] > 0)).sum()); e2 = int(((a[:, 4] == 0) & (a[:, 3] > 0)).sum())
        print(f"{name:26s} {len(a):4d} {100*np.nanmean(a[:,0]):9.1f} {100*np.nanmedian(a[:,0]):7.1f} "
              f"{100*np.nanmean(a[:,1]):6.1f} {100*np.nanmean(a[:,2]):6.1f} {e1:18d} {e2:18d}")
    print(f"total DINO passes this run: {_passes}")

    import csv
    out = REPO / "runs" / "scale_skew.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
