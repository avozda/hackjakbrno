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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--every", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="max trays (0 = all held-out)")
    a = ap.parse_args()

    rows = flic_rows()
    clean_days = sorted({r["Date"] for r in rows if r["Date"] < MIXED_FROM})
    held = set(clean_days[1 :: a.every])
    print("held-out days:", sorted(held))

    head = REPO / "models" / "food_head_flic_cv.npz"
    reg = REPO / "models" / "amount_lgbm_flic_cv.txt"
    train_food_head.fit(held, head)
    train_amount.fit(held, reg)
    food.HEAD_PATH = head
    amount.MODEL_PATH = reg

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
                             "warnings": " | ".join(res.warnings)})
        if i % 10 == 0:
            print(f"  {i + 1}/{len(trays)} trays, {np.mean(times):.1f} s/pair")

    out = REPO / "runs" / "flic_e2e.csv"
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


if __name__ == "__main__":
    main()
