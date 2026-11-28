"""Evaluate leftover estimation on data/leftovers/labels.csv (make synthetic-afters, review-afters first).

    .venv/bin/python -m app.scripts.eval_leftovers                       # LEFTOVER_MODEL, 1 sample
    .venv/bin/python -m app.scripts.eval_leftovers --model openai:gpt-5.2 --samples 3 --limit 20

Per item: error of fraction left (MAE, share in the right quarter, bias). Per tray: eaten kcal and
protein error, absolute and as % of served. Baselines on the same pairs: "eyeball" (the model's
single whole-tray estimate applied to every item), constant 50 %, and "ate everything".
Model answers are cached per pair in eval_results/leftovers/<model>/, so a run stopped by a quota
can be resumed; --fresh ignores the cache.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from app import config
from app.config import ROOT
from app.scripts.leftover_pairs import LABELS, read_labels
from app.tray import intake
from app.tray.leftovers import LlmBackend, estimate_leftovers



def tray_error(recipes, labels, preds) -> dict:
    t = intake.eaten(recipes, labels)
    p = intake.eaten(recipes, preds)
    served_kcal = t["served"]["energy_kcal"] or 1
    served_prot = t["served"]["protein_g"] or 1
    d_kcal = p["eaten"]["energy_kcal"] - t["eaten"]["energy_kcal"]
    d_prot = p["eaten"]["protein_g"] - t["eaten"]["protein_g"]
    return {"kcal_err": d_kcal, "protein_err": d_prot,
            "kcal_err_pct": 100 * d_kcal / served_kcal, "protein_err_pct": 100 * d_prot / served_prot,
            "true_kcal": t["eaten"]["energy_kcal"], "true_protein": t["eaten"]["protein_g"]}


def summarise(name: str, item_rows: list[dict], tray_rows: list[dict], key: str) -> dict:
    errs = [r[f"{key}_pred"] - r["label"] for r in item_rows]
    trays = [t[key] for t in tray_rows]
    mean = lambda xs: sum(xs) / len(xs) if xs else float("nan")
    return {
        "method": name, "items": len(errs), "trays": len(trays),
        "mae": mean([abs(e) for e in errs]),
        "within_0.125": mean([abs(e) <= 0.125 for e in errs]),
        "within_0.25": mean([abs(e) <= 0.25 for e in errs]),
        "bias_left": mean(errs),  # >0: says more is left than really is (underestimates intake)
        "kcal_mae": mean([abs(t["kcal_err"]) for t in trays]),
        "kcal_mae_pct": mean([abs(t["kcal_err_pct"]) for t in trays]),
        "protein_mae_g": mean([abs(t["protein_err"]) for t in trays]),
        "protein_mae_pct": mean([abs(t["protein_err_pct"]) for t in trays]),
        "intake_bias_kcal": mean([t["kcal_err"] for t in trays]),  # >0: overestimates intake (like nurses)
    }


def fmt_table(rows: list[dict], cols: list[tuple[str, str, str]]) -> str:
    head = "| " + " | ".join(c[1] for c in cols) + " |"
    sep = "|" + "|".join("---:" if c[2] else "---" for c in cols) + "|"
    body = ["| " + " | ".join(format(r[c[0]], c[2]) if c[2] else str(r[c[0]]) for c in cols) + " |" for r in rows]
    return "\n".join([head, sep, *body])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--labels", default=str(LABELS))
    ap.add_argument("--model", default=config.LEFTOVER_MODEL)
    ap.add_argument("--samples", type=int, default=config.LEFTOVER_SAMPLES)
    ap.add_argument("--scenarios", default="", help="comma list; default all")
    ap.add_argument("--limit", type=int, default=0, help="max pairs to run")
    ap.add_argument("--include-unchecked", action="store_true",
                    help="also use pairs nobody marked usable yet (labels = requested fractions)")
    ap.add_argument("--fresh", action="store_true", help="ignore cached model answers")
    ap.add_argument("--out", default=str(ROOT / "eval_results" / "leftovers"))
    args = ap.parse_args()

    pairs = read_labels(Path(args.labels))
    keep = []
    for pid, rows in pairs.items():
        usable = rows[0]["usable"].strip().lower()
        if usable == "no" or (not usable and not args.include_unchecked):
            continue
        if args.scenarios and rows[0]["scenario"] not in args.scenarios.split(","):
            continue
        keep.append(pid)
    if not keep:
        sys.exit("No usable pairs. Mark pairs in data/leftovers/review.html (make review-afters) "
                 "or pass --include-unchecked.")
    keep = keep[: args.limit or None]

    run = f"{args.model.replace(':', '_').replace('/', '_')}__s{args.samples}"
    if config.LEFTOVER_THINKING:
        run += f"__think-{config.LEFTOVER_THINKING}"
    cache = Path(args.out) / run
    cache.mkdir(parents=True, exist_ok=True)
    backend = None

    item_rows, tray_rows, flag_rows, errors = [], defaultdict(list), [], []
    print(f"{args.model}  samples={args.samples}  pairs={len(keep)}")
    for pid in keep:
        rows = pairs[pid]
        scenario = rows[0]["scenario"]
        recipes = [{"meal": r["meal"], "name": r["recipe"], **{k: float(r[k] or 0) for k in intake.NUTRIENTS}}
                   for r in rows]
        cached = cache / f"{pid}.json"
        if cached.exists() and not args.fresh:
            result = json.loads(cached.read_text())
        else:
            backend = backend or LlmBackend(args.model)
            try:
                result = estimate_leftovers(ROOT / rows[0]["before"], ROOT / rows[0]["after"], recipes,
                                            backend=backend, samples=args.samples).dict()
            except Exception as e:
                errors.append((pid, str(e)[:300]))
                print(f"  ✗ {pid}: {str(e)[:200]}", flush=True)
                if "quota" in str(e).lower() or "RESOURCE_EXHAUSTED" in str(e):
                    print("  quota exhausted; re-run later to resume from the cache", file=sys.stderr)
                    break
                continue
            cached.write_text(json.dumps(result, ensure_ascii=False, indent=1))

        flagged = result["needs_confirmation"]
        if scenario == "wrong_tray":
            flag_rows.append({"pair": pid, "same_tray": result["same_tray"], "flagged": flagged})
            print(f"  {'✓' if not result['same_tray'] else '✗'} {pid:60} same_tray={result['same_tray']}")
            continue

        labels = [float(r["label_fraction_left"]) for r in rows]
        preds = [i["fraction_left"] for i in result["items"]]
        overall = result.get("overall_fraction_left")
        methods = {"model": preds, "eyeball": [overall if overall is not None else 0.5] * len(rows),
                   "const50": [0.5] * len(rows), "ate_all": [0.0] * len(rows)}
        for r, lab, i in zip(rows, labels, result["items"]):
            item_rows.append({"pair": pid, "scenario": scenario, "item": r["recipe"], "kind": r["kind"],
                              "label": lab, "confidence": i["confidence"], "flagged": flagged,
                              **{f"{m}_pred": v[int(r["item_index"]) - 1] for m, v in methods.items()}})
        for m, v in methods.items():
            tray_rows[m].append({"pair": pid, "scenario": scenario, "flagged": flagged,
                                 **tray_error(recipes, labels, v)})
        e = tray_rows["model"][-1]
        worst = max(zip(rows, labels, preds), key=lambda x: abs(x[2] - x[1]))
        print(f"  {pid:60} kcal {e['kcal_err']:+7.0f}  protein {e['protein_err']:+6.1f} g  "
              f"worst: {worst[0]['recipe'][:28]} {worst[1]:.2f}->{worst[2]:.2f}{'  [flagged]' if flagged else ''}",
              flush=True)

    if not item_rows:
        sys.exit("Nothing evaluated.")

    out = Path(args.out)
    with open(out / f"{run}__items.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(item_rows[0]))
        w.writeheader()
        w.writerows(item_rows)
    with open(out / f"{run}__trays.csv", "w", newline="", encoding="utf-8") as f:
        flat = [{"method": m, **t} for m, ts in tray_rows.items() for t in ts]
        w = csv.DictWriter(f, fieldnames=list(flat[0]))
        w.writeheader()
        w.writerows(flat)

    names = {"model": f"model ({args.model}, n={args.samples})", "eyeball": "eyeball: one whole-tray estimate",
             "const50": "constant 50 %", "ate_all": "ate everything (chart default)"}
    summary = [summarise(names[m], item_rows, tray_rows[m], m) for m in tray_rows]
    cols = [("method", "method", ""), ("items", "items", "d"), ("mae", "MAE fraction", ".3f"),
            ("within_0.125", "right quarter", ".0%"), ("within_0.25", "within ±0.25", ".0%"),
            ("bias_left", "bias (left)", "+.3f"), ("kcal_mae", "kcal MAE", ".0f"),
            ("kcal_mae_pct", "kcal MAE % served", ".1f"), ("protein_mae_g", "protein MAE g", ".1f"),
            ("protein_mae_pct", "protein MAE % served", ".1f"), ("intake_bias_kcal", "intake bias kcal", "+.0f")]

    def by(key: str) -> list[dict]:
        out_rows = []
        for value in sorted({r[key] for r in item_rows}):
            sub = [r for r in item_rows if r[key] == value]
            errs = [abs(r["model_pred"] - r["label"]) for r in sub]
            out_rows.append({key: value, "items": len(sub), "mae": statistics.mean(errs),
                             "within_0.125": statistics.mean([e <= 0.125 for e in errs])})
        return out_rows

    unflagged = [t for t in tray_rows["model"] if not t["flagged"]]
    lines = [
        f"# Leftover estimation: {args.model}, {args.samples} sample(s)", "",
        f"{len(tray_rows['model'])} trays, {len(item_rows)} items from {args.labels}. "
        "Errors: predicted minus true. Fraction = share of the served amount left on the tray.", "",
        fmt_table(summary, cols), "",
        "## Model error by item kind", "",
        fmt_table(by("kind"), [("kind", "kind", ""), ("items", "items", "d"), ("mae", "MAE", ".3f"),
                               ("within_0.125", "right quarter", ".0%")]), "",
        "## Model error by scenario", "",
        fmt_table(by("scenario"), [("scenario", "scenario", ""), ("items", "items", "d"), ("mae", "MAE", ".3f"),
                                   ("within_0.125", "right quarter", ".0%")]), "",
        f"Flagged for nurse confirmation: {sum(t['flagged'] for t in tray_rows['model'])}/{len(tray_rows['model'])} "
        f"trays. kcal MAE on unflagged trays: "
        f"{statistics.mean([abs(t['kcal_err']) for t in unflagged]) if unflagged else float('nan'):.0f}.",
    ]
    if flag_rows:
        lines += ["", f"Different-meal pairs detected (same_tray=false): "
                      f"{sum(not r['same_tray'] for r in flag_rows)}/{len(flag_rows)}"]
    if errors:
        lines += ["", f"{len(errors)} pairs failed: " + "; ".join(f"{p}: {e[:80]}" for p, e in errors)]
    lines += ["", "Caveat: after photos are generated or re-shot kitchen photos, not real leftovers."]
    report = "\n".join(lines)
    (out / f"{run}__summary.md").write_text(report + "\n", encoding="utf-8")
    print("\n" + report + f"\n\nwrote {out / (run + '__summary.md')}")


if __name__ == "__main__":
    main()
