"""Write fine-tuning data for Food-R1 (or any Qwen-VL) in ms-swift JSONL format.

    .venv/Scripts/python.exe -m training.make_food_r1_jsonl --e2e-split [--syntetika data/fnusa_syntetika] --out data/food_r1/e2e
    .venv/Scripts/python.exe -m training.make_food_r1_jsonl [--fnusa data/fnusa] [--flic] [--test-days 2026-11-28]
    .venv/Scripts/python.exe -m training.check_food_r1_jsonl --dir data/food_r1/e2e   # always, before copying to the GPU box

--e2e-split is the one to use for a comparison with the pipeline: the same FLIC days are held out
(val = dev days, test = test days of training.eval_flic_e2e). Without it test = --test-days only.

One sample per tray: images [before, after], user prompt listing the tray's components, assistant
answer {component: % left}. Prompt and answer come from app/vision/food_r1.py, so the fine-tuned
model answers the VISION_ESTIMATOR=food_r1 adapter without any change.
Sources:
  --fnusa <dir>  <id>_pred.jpg, <id>_po.jpg, vahy.csv (id, datum, jidlo, dieta, receptura, gramy_pred, gramy_po)
  --flic         FLIC trays without mixed plates (courses: first course, second course, side dish)
Output: data/food_r1/train.jsonl, data/food_r1/test.jsonl (trays whose date is in --test-days).
Image paths are absolute; copy data/ along with the JSONL to the GPU machine and fix the prefix
with --path-prefix if the folder moves.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from app.vision.food_r1 import SYSTEM, answer_json, user_prompt
from training.datasets import FLIC, MIXED_FROM, REPO, flic_rows

COURSE_NAMES = {"First": "first course", "Second": "second course", "Side": "side dish"}


def sample(before: Path, after: Path, left_pct: dict[str, int], prefix: str | None) -> dict[str, object]:
    def p(x: Path) -> str:
        if not prefix:
            return str(x.resolve())
        rel = x.resolve().relative_to(REPO.resolve()).as_posix()  # Linux GPU box: forward slashes
        return f"{prefix.rstrip('/')}/{rel}"

    recipes = list(left_pct)
    return {
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "<image><image>" + user_prompt(recipes)},
            {"role": "assistant", "content": answer_json(left_pct)},
        ],
        "images": [p(before), p(after)],
    }


def fnusa_samples(d: Path) -> list[tuple[str, Path, Path, dict[str, int]]]:
    by_id: dict[str, list[dict[str, str]]] = defaultdict(list)
    with (d / "vahy.csv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            by_id[r["id"]].append(r)
    out = []
    for tid, items in sorted(by_id.items()):
        b, a = d / f"{tid}_pred.jpg", d / f"{tid}_po.jpg"
        if not (b.exists() and a.exists()):
            continue
        # synthetic sets: simulovano == 0 is wrapping / a pre-packed item that is never "eaten"
        # (always 100 % left): a constant, not a signal, so it is left out of the prompt
        items = [i for i in items if (i.get("simulovano") or "1").strip() != "0"]
        # ratio only: works for grams (real) and % of portion (synthetic) alike
        left = {i["receptura"]: round(100 * min(1.0, float(i["gramy_po"]) / float(i["gramy_pred"])))
                for i in items if float(i["gramy_pred"] or 0) > 0 and (i["gramy_po"] or "").strip() != ""}
        if left:
            out.append((items[0]["datum"], b, a, left))
    return out


def syn_source(before: Path) -> str:
    """syn_<photo>_vNN_pred.jpg -> <photo>: all variants of one photo share one source."""
    m = re.match(r"syn_(.+?)_v\d+_", before.name)
    return m.group(1) if m else before.stem


def pick_val_sources(sources: list[str], n: int) -> set[str]:
    """n evenly spread source photos (deterministic) that stay out of training."""
    s = sorted(set(sources))
    if n <= 0 or len(s) <= n:
        return set()
    return {s[round((k + 0.5) * len(s) / n - 0.5)] for k in range(n)}


def e2e_days() -> tuple[set[str], set[str]]:
    """(dev days, test days) of training.eval_flic_e2e: the days both trained heads of the pipeline
    (models/*_flic_cv.*) never saw. Food-R1 must be fine-tuned without them to be comparable."""
    from training.eval_flic_e2e import splits  # single source of truth for the split rule

    sp = splits(flic_rows())
    return sp["dev"], sp["test"]


def flic_samples() -> list[tuple[str, Path, Path, dict[str, int]]]:
    out = []
    for r in flic_rows():
        if r["Date"] >= MIXED_FROM:
            continue
        left = {}
        for c, name in COURSE_NAMES.items():
            g = float(r[f"{c}_full_grams"] or 0)
            if g > 0:
                left[name] = round(100 * min(1.0, float(r[f"{c}_left_grams"] or 0) / g))
        if left:
            out.append((r["Date"], FLIC / "full_images" / r["Filename_full"], FLIC / "left_images" / r["Filename_left"], left))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fnusa", type=Path, default=REPO / "data" / "fnusa")
    ap.add_argument("--flic", action="store_true")
    ap.add_argument("--syntetika", type=Path, default=None,
                    help="synthetic pairs (e.g. data/fnusa_syntetika): train (+ val_syn) only, never test; "
                         "rows with simulovano=0 are dropped")
    ap.add_argument("--syn-val-photos", type=int, default=2,
                    help="source photos of the synthetic set held out as val_syn.jsonl (sanity check, split by "
                         "source photo, never by pair); 0 = all synthetic pairs go to train")
    ap.add_argument("--test-days", nargs="*", default=[])
    ap.add_argument("--e2e-split", action="store_true",
                    help="FLIC split identical to training.eval_flic_e2e: train = days the pipeline heads trained on, "
                         "val.jsonl = its dev days, test.jsonl = its test days (final, run once). Needed for a fair "
                         "comparison with the pipeline; implies --flic")
    ap.add_argument("--out", type=Path, default=REPO / "data" / "food_r1")
    ap.add_argument("--path-prefix", default=None)
    a = ap.parse_args()

    dev: set[str] = set()
    test: set[str] = set(a.test_days)
    if a.e2e_split:
        a.flic = True
        dev, t = e2e_days()
        test |= t
        print(f"e2e split: val days {sorted(dev)}, test days {sorted(t)}")

    src = fnusa_samples(a.fnusa) if (a.fnusa / "vahy.csv").exists() else []
    print(f"FNUSA trays: {len(src)}")
    if a.flic:
        f = flic_samples()
        print(f"FLIC trays: {len(f)}")
        src += f
    syn: list[tuple[str, Path, Path, dict[str, int]]] = []
    if a.syntetika and (a.syntetika / "vahy.csv").exists():
        syn = fnusa_samples(a.syntetika)  # only ratios are used, so % of portion works like grams
        print(f"synthetic trays: {len(syn)} (train / val_syn only)")
    val_src = pick_val_sources([syn_source(b) for _, b, _, _ in syn], a.syn_val_photos)
    a.out.mkdir(parents=True, exist_ok=True)
    names = ("train", "val", "test", "val_syn")
    n = dict.fromkeys(names, 0)
    fh = {k: (a.out / f"{k}.jsonl").open("w", encoding="utf-8") for k in names}
    try:
        def put(split: str, b: Path, af: Path, left: dict[str, int]) -> None:
            fh[split].write(json.dumps(sample(b, af, left, a.path_prefix), ensure_ascii=False) + "\n")
            n[split] += 1

        for date, b, af, left in src:
            put("test" if date in test else "val" if date in dev else "train", b, af, left)
        for _, b, af, left in syn:
            put("val_syn" if syn_source(b) in val_src else "train", b, af, left)
    finally:
        for h in fh.values():
            h.close()
    for k in ("val", "val_syn"):  # no empty files lying around
        if n[k] == 0:
            (a.out / f"{k}.jsonl").unlink()
    print("wrote " + ", ".join(f"{v} {k}" for k, v in n.items() if v) + f" samples to {a.out}")


if __name__ == "__main__":
    main()
