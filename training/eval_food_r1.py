"""Food-R1 (or any model behind the OpenAI-compatible endpoint) on a held-out JSONL, scored like the pipeline.

    .venv/Scripts/python.exe -m training.eval_food_r1 --jsonl data/food_r1/e2e/test.jsonl [--every 1] [--limit 0]
                                                      [--pipeline-csv runs/flic_e2e_v2.csv]

Per sample: both photos + the tray's components -> endpoint -> % left per component, compared with the
JSONL's truth (grams ratio). Output goes through the SAME report as the pipeline's
(training.eval_flic_e2e.summarize: MAE on found components vs the constant 'all eaten', alert
'<= 50 % eaten', share not found) and is written to runs/food_r1_<model>_<jsonl>.csv in the schema of
runs/flic_e2e*.csv. With --pipeline-csv (a run of training.eval_flic_e2e) the same trays are also
compared head to head.

Raw answers are cached in runs/food_r1_answers.jsonl (key model + before photo), so an interrupted
run continues and the report can be repeated without asking the model again. A 3B model on this CPU
takes ~1.5 min per pair: use --every to subsample.

Honesty note printed with the report: with a stand-in model (not 'food-r1' in the name) the numbers
are a baseline for the stand-in, NOT for Food-R1.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from pathlib import Path

import numpy as np

from app.vision import food_r1
from training.check_food_r1_jsonl import components_of, local_path
from training.datasets import REPO

COURSE = {"first course": "First", "second course": "Second", "side dish": "Side"}
CACHE = REPO / "runs" / "food_r1_answers.jsonl"


def load_cache() -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    if CACHE.exists():
        for line in CACHE.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
                out[d["key"]] = d
            except (json.JSONDecodeError, KeyError):
                continue
    return out


def latest_pipeline_csv() -> Path | None:
    cands = sorted((REPO / "runs").glob("flic_e2e_v*.csv"), key=lambda p: int(re.search(r"v(\d+)", p.name).group(1)))  # type: ignore[union-attr]
    return cands[-1] if cands else None


def head_to_head(rows: list[dict[str, object]], pipe_csv: Path) -> None:
    """Same tray + course in both: MAE of R1, of the pipeline and of the constant 'all eaten'."""
    with pipe_csv.open(encoding="utf-8") as fh:
        pipe = {(r["tray"], r["course"]): r for r in csv.DictReader(fh)}
    both = []
    for r in rows:
        p = pipe.get((r["tray"], r["course"]))
        if p is None or r["pred"] is None or p["pred"] in ("", "None"):
            continue
        both.append((float(r["truth"]), float(r["pred"]), float(p["pred"])))  # type: ignore[arg-type]
    print(f"\nhead to head with {pipe_csv.name}: {len(both)} components found by BOTH")
    if not both:
        return
    t, f, p = (np.array(x) for x in zip(*both))
    for name, pred in (("Food-R1 / model", f), ("pipeline", p), ("'all eaten' (0)", np.zeros_like(t))):
        print(f"  {name:16s} MAE {100 * np.mean(np.abs(pred - t)):5.1f} %   median {100 * np.median(np.abs(pred - t)):5.1f} %")
    print(f"  (pipeline csv covers {len(pipe)} rows; trays missing in it are not in this table)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jsonl", type=Path, default=REPO / "data" / "food_r1" / "e2e" / "test.jsonl")
    ap.add_argument("--path-prefix", default=None)
    ap.add_argument("--every", type=int, default=1, help="every n-th sample (CPU time)")
    ap.add_argument("--limit", type=int, default=0, help="max samples after --every (0 = all)")
    ap.add_argument("--pipeline-csv", type=Path, default=None, help="runs/flic_e2e_v*.csv of the pipeline (default: newest)")
    ap.add_argument("--url"), ap.add_argument("--model")
    a = ap.parse_args()
    if a.url:
        food_r1.URL = a.url
    if a.model:
        food_r1.MODEL = a.model

    samples = [json.loads(x) for x in a.jsonl.read_text(encoding="utf-8").splitlines()][:: max(1, a.every)]
    if a.limit:
        samples = samples[: a.limit]
    cache, out_rows = load_cache(), []
    n_ask = n_fail = 0
    t0 = time.perf_counter()
    for i, s in enumerate(samples):
        b, af = (str(local_path(p, a.path_prefix)) for p in s["images"])
        recipes = components_of(s["messages"][1]["content"])
        truth = json.loads(s["messages"][2]["content"])
        tray = Path(b).name
        key = f"{food_r1.MODEL}|{tray}|{'|'.join(recipes)}"
        rec = cache.get(key)
        if rec is None:
            try:
                text, finish = food_r1.ask(food_r1.load_jpeg(b), food_r1.load_jpeg(af), recipes)
                rec = {"key": key, "text": text, "finish": finish}
                n_ask += 1
                with CACHE.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except Exception as e:  # endpoint trouble: the sample counts as not answered, the run goes on
                print(f"  {tray}: {type(e).__name__}: {str(e)[:120]}")
                rec = None
                n_fail += 1
        vals: dict[str, float | None] = dict.fromkeys(recipes)
        issues: list[str] = []
        if rec is not None:
            vals, issues = food_r1.parse_ex(str(rec["text"]), recipes) if rec["finish"] != "length" else (vals, ["cut off"])
        for r in recipes:
            v = vals[r]
            tr = truth[r] / 100.0
            out_rows.append({
                "tray": tray, "course": COURSE.get(r, r), "truth": tr, "pred": v, "method": "food_r1",
                "err_pct": None if v is None else 100 * abs(v - tr), "confidence": "ok" if v is not None else "neurceno",
                "warnings": " | ".join(issues) if v is None else "",
            })
        if (i + 1) % 5 == 0 or i + 1 == len(samples):
            print(f"  {i + 1}/{len(samples)} samples, {(time.perf_counter() - t0) / max(1, n_ask):.0f} s per new answer")

    tag = re.sub(r"[^0-9A-Za-z]+", "_", food_r1.MODEL).strip("_")
    out = REPO / "runs" / f"food_r1_{tag}_{a.jsonl.stem}.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)

    stand_in = "food-r1" not in food_r1.MODEL.lower() and "food_r1" not in food_r1.MODEL.lower()
    print(f"\nmodel '{food_r1.MODEL}' on {a.jsonl.name}: {len(samples)} trays, {n_ask} asked now, {n_fail} request failures")
    if stand_in:
        print(f"!! '{food_r1.MODEL}' is a STAND-IN, not Food-R1: this is a baseline of that model, not of Food-R1 !!")
    from training.eval_flic_e2e import summarize  # the pipeline's own report: same metric by construction

    summarize(out)
    pc = a.pipeline_csv or latest_pipeline_csv()
    if pc and pc.exists():
        head_to_head(out_rows, pc)
    print(f"rows: {out}")


if __name__ == "__main__":
    main()
