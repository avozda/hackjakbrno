"""End-to-end error on FLIC: the whole pipeline with its OWN masks (no ground-truth masks),
on days held out from both trained heads. Internal validation, not the FNUSA test.

    .venv/Scripts/python.exe -W ignore -m training.eval_flic_e2e [--every 4] [--limit 0]

Held-out days: every N-th day among the days without mixed plates. The food head and the amount
regressor are re-fitted without those days (models/*_flic_cv.*), then the pipeline runs on every
held-out tray with the day's menu as the closed set of components (first course, second course,
side dish, bread). Bread is a component (so it does not pollute the others) but is not scored:
FLIC does not weigh it before the meal.
Prints MAE in % of the served portion per course, how many components were not found, and the
seconds per pair. Writes runs/flic_e2e.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import time

import numpy as np

from app.vision import amount, food, pipeline
from app.vision.menu import Component
from training import train_amount, train_food_head
from training.datasets import FLIC, MIXED_FROM, REPO, flic_rows, read_rgb

PROMPTS = {"Side": "cooked vegetables side dish", "Bread": "bread"}
FORMS = {"First": "sypke", "Second": "platek", "Side": "kase", "Bread": "kusy"}


def menu_names() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    with (FLIC / "FLIC_menu.csv").open(encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    for r in rows[1:]:  # header names are wrong (First_ita twice): col 2 = first (eng), col 3 = second (eng)
        d, m, y = r[0].split("-")
        out[f"{y}-{m}-{d}"] = (r[2], r[3])
    return out


def splits(rows: list[dict[str, str]]) -> dict[str, set[str]]:
    """test = every 4th clean day from the 2nd (final test, run only after a finished fix);
    dev = every 4th clean day from the 4th (iterations). Both are excluded from the trained heads."""
    clean = sorted({r["Date"] for r in rows if r["Date"] < MIXED_FROM})
    return {"test": set(clean[1::4]), "dev": set(clean[3::4])}


def _cv_models_ok(head, reg) -> bool:  # type: ignore[no-untyped-def]
    """Both files load. Several sessions run evaluations at once; an interleaved write left a
    regressor LightGBM could not parse (28. 11.)."""
    import lightgbm as lgb

    try:
        np.load(head)["w"]
        lgb.Booster(model_file=str(reg))
        return True
    except Exception:
        return False


def ensure_cv_models(excluded: set[str]) -> None:
    """Food head + regressor without the dev and test days; refit when the split changes or a file
    does not load. Written to a temporary file first and moved into place (atomic on one disk), so
    a concurrent reader never sees half a model."""
    head = REPO / "models" / "food_head_flic_cv.npz"
    reg = REPO / "models" / "amount_lgbm_flic_cv.txt"
    side = REPO / "models" / "flic_cv_excluded.json"
    want = sorted(excluded)
    fresh = head.exists() and reg.exists() and side.exists() and json.loads(side.read_text()) == want
    if not (fresh and _cv_models_ok(head, reg)):
        tag = f".tmp{os.getpid()}"
        tmp_head, tmp_reg = head.with_name(head.stem + tag + head.suffix), reg.with_name(reg.stem + tag + reg.suffix)
        train_food_head.fit(excluded, tmp_head)
        train_amount.fit(excluded, tmp_reg)
        os.replace(tmp_head, head)
        os.replace(tmp_reg, reg)
        side.write_text(json.dumps(want))
    food.HEAD_PATH = head
    amount.MODEL_PATH = reg


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], default="dev")
    ap.add_argument("--limit", type=int, default=0, help="max trays (0 = all of the split)")
    a = ap.parse_args()
    os.environ.setdefault("VISION_CACHE_DIR", str(REPO / "data" / "cache" / "containers"))

    rows = flic_rows()
    sp = splits(rows)
    held = sp[a.split]
    print(f"{a.split} days:", sorted(held))
    ensure_cv_models(sp["dev"] | sp["test"])

    names = menu_names()
    trays = [r for r in rows if r["Date"] in held]
    if a.limit:
        trays = trays[: a.limit]
    out_rows: list[dict[str, object]] = []
    times: list[float] = []
    for i, r in enumerate(trays):
        first, second = names.get(r["Date"], ("pasta", "main dish"))
        comps = []
        for course, prompt in (("First", first), ("Second", second), ("Side", PROMPTS["Side"]), ("Bread", "bread")):
            if float(r[f"{course}_full_grams"] or 0) > 0 or course == "Bread":
                comps.append(Component(course, FORMS[course], "plate" if course != "Bread" else "box", prompt, 0, 0, 0, 0))
        b = read_rgb(FLIC / "full_images" / r["Filename_full"])
        af = read_rgb(FLIC / "left_images" / r["Filename_left"])
        t = time.perf_counter()
        res = pipeline.analyze(b, af, comps)
        times.append(time.perf_counter() - t)
        for c in res.components:
            if c.recipe == "Bread":
                continue
            g_full = float(r[f"{c.recipe}_full_grams"])
            truth = min(1.0, float(r[f"{c.recipe}_left_grams"] or 0) / g_full)
            out_rows.append({"tray": r["Filename_full"], "course": c.recipe, "truth": truth, "pred": c.remaining,
                             "method": c.method, "err_pct": None if c.remaining is None else 100 * abs(c.remaining - truth),
                             "confidence": c.confidence, "warnings": " | ".join(res.warnings)})
        if i % 10 == 0:
            print(f"  {i + 1}/{len(trays)} trays, {np.mean(times):.1f} s/pair")

    out = REPO / "runs" / f"flic_e2e_{a.split}.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)

    print(f"\nFLIC end-to-end on {len(trays)} held-out trays, own masks")
    summarize(out)
    print(f"time: median {np.median(times):.1f} s/pair (models loaded), rows: {out}")


def summarize(path) -> None:  # type: ignore[no-untyped-def]
    """Report from a flic_e2e.csv: MAE on found components vs the constant 'all eaten', share not
    found, and the alert metric: catching components with <= 50 % eaten (>= 50 % left)."""
    with open(path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for x in rows:
        x["truth"] = float(x["truth"])
        x["pred"] = None if x["pred"] in ("", "None") else float(x["pred"])
    print("MAE in % of the served portion over FOUND components; 'all eaten' = constant 0 % left (FLIC ~84 % eaten)")
    print(f"{'course':8s} {'n':>4s} {'found':>6s} {'MAE':>6s} {'median':>7s} {'all eaten':>10s}")
    for course in ["First", "Second", "Side", "all"]:
        sel = [x for x in rows if course == "all" or x["course"] == course]
        ok = [x for x in sel if x["pred"] is not None]
        e = [100 * abs(x["pred"] - x["truth"]) for x in ok]
        c0 = [100 * x["truth"] for x in ok]
        print(f"{course:8s} {len(sel):4d} {100 * len(ok) / len(sel):5.0f}% {np.mean(e):5.1f}% {np.median(e):6.1f}% {np.mean(c0):9.1f}%")
    # alert metric: positive = patient ate <= 50 % of the component (>= 50 % left)
    ok = [x for x in rows if x["pred"] is not None]
    pos = [x for x in ok if x["truth"] >= 0.5]
    neg = [x for x in ok if x["truth"] < 0.5]
    tp = sum(x["pred"] >= 0.5 for x in pos)
    fp = sum(x["pred"] >= 0.5 for x in neg)
    nf_pos = sum(1 for x in rows if x["pred"] is None and x["truth"] >= 0.5)
    print(f"alert '<= 50 % eaten' on found components: {len(pos)} positives, {len(neg)} negatives")
    print(f"  pipeline: sensitivity {tp}/{len(pos)} = {100 * tp / max(1, len(pos)):.0f} %, false alarms {fp}/{len(neg)} = {100 * fp / max(1, len(neg)):.0f} %")
    print(f"  'all eaten' constant: sensitivity 0/{len(pos)} = 0 %, false alarms 0 %")
    print(f"  positives among NOT FOUND components (returned as unknown, nurse decides): {nf_pos}")
    print(f"trays with a warning: {len({x['tray'] for x in rows if x['warnings']})} of {len({x['tray'] for x in rows})}")
    if "confidence" in rows[0]:
        print("by confidence (MAE pipeline vs 'all eaten' on the same components; alert sensitivity / false alarms):")
        for lab in ["ok", "nizka", "neurceno"]:
            sel = [x for x in rows if x["confidence"] == lab]
            okk = [x for x in sel if x["pred"] is not None]
            if not okk:
                print(f"  {lab:9s} n={len(sel):3d}")
                continue
            e = np.mean([100 * abs(x["pred"] - x["truth"]) for x in okk])
            c0 = np.mean([100 * x["truth"] for x in okk])
            p = [x for x in okk if x["truth"] >= 0.5]
            ng = [x for x in okk if x["truth"] < 0.5]
            tp, fp = sum(x["pred"] >= 0.5 for x in p), sum(x["pred"] >= 0.5 for x in ng)
            print(f"  {lab:9s} n={len(sel):3d} MAE {e:5.1f}% vs {c0:5.1f}%  alert {tp}/{len(p)}, false {fp}/{len(ng)}")
    gross = [x for x in ok if abs(x["pred"] - x["truth"]) >= 0.8]
    by = {}
    for x in gross:
        by[x.get("confidence", "?")] = by.get(x.get("confidence", "?"), 0) + 1
    print(f"gross swaps (|pred - truth| >= 80 %): {len(gross)} {by}")


if __name__ == "__main__":
    main()
