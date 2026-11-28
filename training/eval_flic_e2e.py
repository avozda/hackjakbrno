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
KJ_ANALOG = {"First": 3492.0, "Second": 1439.0, "Side": 470.0}  # see summarize()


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
    test, dev = set(clean[1::4]), set(clean[3::4])
    # train = the remaining clean days: the pipeline's OWN observations there train / calibrate stage 4
    # (the heads saw these days, so their masks are somewhat optimistic; only dev/test are held out)
    return {"test": test, "dev": dev, "train": set(clean) - test - dev}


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
    recipe = train_amount.recipe_of(amount.MODEL_PATH)  # VISION_AMOUNT_MODEL picks the recipe
    if recipe != "v1":
        # the held-out-days twin of models/amount_lgbm_<recipe>.txt; refit when missing or stale
        reg2 = REPO / "models" / f"amount_lgbm_{recipe}_flic_cv.txt"
        side2 = reg2.with_suffix(".json")
        if not (reg2.exists() and side2.exists() and json.loads(side2.read_text()) == want and _cv_models_ok(head, reg2)):
            tmp = reg2.with_name(reg2.stem + f".tmp{os.getpid()}" + reg2.suffix)
            train_amount.fit(excluded, tmp, recipe)
            os.replace(tmp, reg2)
            side2.write_text(json.dumps(want))
        reg = reg2
    amount.MODEL_PATH = reg


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test", "train"], default="dev")
    ap.add_argument("--limit", type=int, default=0, help="max trays (0 = all of the split)")
    ap.add_argument("--rescore", action="store_true", help="only stage 4 + form layer on the saved observations")
    ap.add_argument("--tag", default="rescored", help="--rescore output suffix")
    a = ap.parse_args()
    if a.rescore:
        rescore(a.split, a.tag)
        return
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
    obs_rows: list[dict[str, object]] = []  # stage 4 inputs on the pipeline's own masks, for offline variants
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
        pipeline.OBS_SINK = []
        res = pipeline.analyze(b, af, comps)
        seen = {rec: (o, d) for rec, o, d in pipeline.OBS_SINK}
        pipeline.OBS_SINK = None
        times.append(time.perf_counter() - t)
        for c in res.components:
            if c.recipe == "Bread":
                continue
            g_full = float(r[f"{c.recipe}_full_grams"])
            truth = min(1.0, float(r[f"{c.recipe}_left_grams"] or 0) / g_full)
            out_rows.append({"tray": r["Filename_full"], "course": c.recipe, "truth": truth, "pred": c.remaining,
                             "method": c.method, "err_pct": None if c.remaining is None else 100 * abs(c.remaining - truth),
                             "confidence": c.confidence, "warnings": " | ".join(res.warnings),
                             "day": r["Date"], "forma": c.forma, "lo": c.remaining_lo, "hi": c.remaining_hi})
            if c.recipe in seen:
                o, d = seen[c.recipe]
                obs_rows.append({**out_rows[-1], "obs": o, "doubtful": d, "grams_full": g_full})
        if i % 10 == 0:
            print(f"  {i + 1}/{len(trays)} trays, {np.mean(times):.1f} s/pair")

    out = REPO / "runs" / f"flic_e2e_{a.split}.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)
    import pickle

    with (REPO / "runs" / f"flic_e2e_{a.split}_obs.pkl").open("wb") as fh:
        pickle.dump(obs_rows, fh)

    print(f"\nFLIC end-to-end on {len(trays)} held-out trays, own masks")
    summarize(out)
    print(f"time: median {np.median(times):.1f} s/pair (models loaded), rows: {out}")


def rescore(split: str, tag: str = "rescored") -> None:
    """Stage 4 + the form layer again on the stage-1..3 observations saved by the last full run
    (runs/flic_e2e_<split>_obs.pkl): changes to amount.py / the regressor are scored in seconds.
    Rows the pipeline did not measure (container gone, empty) keep their value, get a fresh interval."""
    import pickle

    rows = list(csv.DictReader((REPO / "runs" / f"flic_e2e_{split}.csv").open(encoding="utf-8")))
    obs = {(o["tray"], o["course"]): o for o in pickle.load((REPO / "runs" / f"flic_e2e_{split}_obs.pkl").open("rb"))}
    sp = splits(flic_rows())
    ensure_cv_models(sp["dev"] | sp["test"])
    for r in rows:
        comp = Component(r["course"], FORMS[r["course"]], "plate", "", 0, 0, 0, 0)
        o = obs.get((r["tray"], r["course"]))
        if o is not None:
            res = pipeline._measured(comp, "plate", o["obs"], o["doubtful"])
            r.update(pred=res.remaining, method=res.method, confidence=res.confidence,
                     lo=res.remaining_lo, hi=res.remaining_hi, forma=res.forma)
        elif r["pred"] not in ("", "None"):
            est = amount.finalize(float(r["pred"]), pipeline._forma(comp), amount.pipeline_source(), None, comp.recipe)
            r.update(lo=est.lo, hi=est.hi, forma=pipeline._forma(comp))
        r.setdefault("day", r["tray"][:10])
        if r["pred"] not in ("", "None", None):
            r["err_pct"] = 100 * abs(float(r["pred"]) - float(r["truth"]))
    out = REPO / "runs" / f"flic_e2e_{split}_{tag}.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"rescored {len(obs)} measured components of {len(rows)} -> {out}")
    summarize(out)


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
    # kJ-weighted MAE: FLIC has no kJ, so each course weighs like its analog on the FNUSA Saturday
    # lunch (status/odhad.md): First = pasta pile ~ rizoto 3492 kJ, Second = protein dish ~ frikase
    # 1439 kJ, Side = vegetables ~ salad (227 + 713) / 2 kJ. Soup (856 kJ) has no FLIC analog.
    wk = np.array([KJ_ANALOG[x["course"]] for x in ok])
    ek = np.array([100 * abs(x["pred"] - x["truth"]) for x in ok])
    print(f"MAE weighted by the analog course's kJ (FNUSA lunch): {(wk * ek).sum() / wk.sum():.1f} %")
    if "lo" in rows[0]:
        iv = [x for x in ok if x["lo"] not in ("", "None") and x["hi"] not in ("", "None")]
        if iv:
            inside = [float(x["lo"]) - 1e-9 <= x["truth"] <= float(x["hi"]) + 1e-9 for x in iv]
            width = [float(x["hi"]) - float(x["lo"]) for x in iv]
            print(f"interval (target ~80 %): coverage {100 * np.mean(inside):.0f} % on {len(iv)}/{len(ok)}, "
                  f"mean width {100 * np.mean(width):.1f} pp (models/amount_interval.json is calibrated on FLIC train days: out of sample on dev)")
    gross = [x for x in ok if abs(x["pred"] - x["truth"]) >= 0.8]
    by = {}
    for x in gross:
        by[x.get("confidence", "?")] = by.get(x.get("confidence", "?"), 0) + 1
    print(f"gross swaps (|pred - truth| >= 80 %): {len(gross)} {by}")


if __name__ == "__main__":
    main()
