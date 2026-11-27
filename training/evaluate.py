"""Evaluate the full pipeline and the baselines on weighed before/after tray pairs.

    .venv/Scripts/python.exe -m training.evaluate [--data data/fnusa] [--no-vlm]

Expects in --data:
    <id>_pred.jpg, <id>_po.jpg
    vahy.csv: id, datum, jidlo, dieta, receptura, gramy_pred, gramy_po
Ground truth per component: r = gramy_po / gramy_pred.
Methods compared on the same pairs (MAE in % of the served portion, plus kJ and protein error):
    pipeline  (stages 1-5, LightGBM if trained, else area ratio)
    vlm       (Qwen2.5-VL 3B via Ollama, both photos, served grams in the prompt)
    eyeball   (quarter scale: ground truth rounded to 0/25/50/75/100 %; the clinical status quo
               at its best, i.e. a perfect nurse who only rounds)
Writes runs/eval_<timestamp>.csv with one row per component and method.
"""

from __future__ import annotations

import argparse
import csv
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

from app.vision import menu, pipeline, vlm
from training.datasets import REPO


def load_gt(data: Path, allow_synthetic: bool = False) -> dict[str, list[dict[str, str]]]:
    """Rows per tray. Synthetic rows (synteticke=1, gramy_* are % of the portion, the label comes
    from area) are refused unless allow_synthetic: they are not a measurement against a scale."""
    by_id: dict[str, list[dict[str, str]]] = defaultdict(list)
    with (data / "vahy.csv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r.get("synteticke", "0") == "1" and not allow_synthetic:
                raise SystemExit(f"{data}: synthetic rows; evaluation runs on weighed pairs only (--allow-synthetic = sanity check)")
            by_id[r["id"]].append(r)
    return by_id


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=REPO / "data" / "fnusa")
    ap.add_argument("--no-vlm", action="store_true")
    ap.add_argument("--allow-synthetic", action="store_true", help="sanity check on data/fnusa_syntetika, not a result")
    a = ap.parse_args()

    gt = load_gt(a.data, a.allow_synthetic)
    rows: list[dict[str, object]] = []
    for tray_id, items in sorted(gt.items()):
        pb, pa = a.data / f"{tray_id}_pred.jpg", a.data / f"{tray_id}_po.jpg"
        if not pb.exists() or not pa.exists():
            print(f"{tray_id}: missing photo, skipped")
            continue
        r0 = items[0]
        comps = [c for c in menu.components(r0["datum"], r0["jidlo"], r0["dieta"]) if c.recipe in {i["receptura"] for i in items}]
        truth = {i["receptura"]: min(1.0, float(i["gramy_po"]) / float(i["gramy_pred"])) for i in items if float(i["gramy_pred"]) > 0}
        # only real weighings are grams; synthetic rows hold % of the portion
        grams = {i["receptura"]: float(i["gramy_pred"]) for i in items if i.get("synteticke", "0") != "1"}

        t = time.perf_counter()
        res = pipeline.analyze(pipeline.load_rgb(pb.read_bytes()), pipeline.load_rgb(pa.read_bytes()), comps)
        dt = time.perf_counter() - t
        pred = {c.recipe: c.remaining for c in res.components}
        methods = {"pipeline": pred}
        if not a.no_vlm:
            names = [f"{c.prompt} ({c.recipe.lstrip('*')}" + (f", {grams[c.recipe]:.0f} g served)" if c.recipe in grams else ")")
                     for c in comps]
            v = vlm.estimate_remaining(pb.read_bytes(), pa.read_bytes(), names)
            methods["vlm"] = {c.recipe: v[n] for c, n in zip(comps, names)}
        methods["eyeball"] = {k: round(v * 4) / 4 for k, v in truth.items()}

        for c in comps:
            if c.recipe not in truth:
                continue
            for m, p in methods.items():
                rp = p.get(c.recipe)
                rows.append({
                    "id": tray_id, "recipe": c.recipe, "form": c.form, "method": m,
                    "remaining_true": truth[c.recipe], "remaining_pred": rp,
                    "abs_err_pct": None if rp is None else 100 * abs(rp - truth[c.recipe]),
                    "kj_err": None if rp is None else (truth[c.recipe] - rp) * c.energy_kj,
                    "protein_err_g": None if rp is None else (truth[c.recipe] - rp) * c.protein_g,
                    "seconds": round(dt, 1) if m == "pipeline" else None,
                })
        print(f"{tray_id}: {len(comps)} components, pipeline {dt:.1f} s")

    out = REPO / "runs" / f"eval_{time.strftime('%Y%m%d_%H%M')}.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'method':9s} {'n':>4s} {'MAE %':>7s} {'missing':>8s} {'MAE kJ':>8s} {'MAE prot g':>11s}")
    for m in dict.fromkeys(r["method"] for r in rows):
        sel = [r for r in rows if r["method"] == m]
        ok = [r for r in sel if r["abs_err_pct"] is not None]
        mae = np.mean([r["abs_err_pct"] for r in ok]) if ok else float("nan")
        kj = np.mean([abs(r["kj_err"]) for r in ok]) if ok else float("nan")  # type: ignore[arg-type]
        pr = np.mean([abs(r["protein_err_g"]) for r in ok]) if ok else float("nan")  # type: ignore[arg-type]
        print(f"{m:9s} {len(sel):4d} {mae:6.1f}% {len(sel) - len(ok):8d} {kj:8.0f} {pr:11.1f}")
    print(f"rows: {out}")


if __name__ == "__main__":
    main()
