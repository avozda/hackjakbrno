"""Write fine-tuning data for Food-R1 (or any Qwen-VL) in ms-swift JSONL format.

    .venv/Scripts/python.exe -m training.make_food_r1_jsonl [--fnusa data/fnusa] [--flic] [--test-days 2026-11-28]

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
        # ratio only: works for grams (real) and % of portion (synthetic) alike
        left = {i["receptura"]: round(100 * min(1.0, float(i["gramy_po"]) / float(i["gramy_pred"])))
                for i in items if float(i["gramy_pred"] or 0) > 0 and (i["gramy_po"] or "").strip() != ""}
        if left:
            out.append((items[0]["datum"], b, a, left))
    return out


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
                    help="synthetic pairs (e.g. data/fnusa_syntetika): train split only, never test")
    ap.add_argument("--test-days", nargs="*", default=[])
    ap.add_argument("--out", type=Path, default=REPO / "data" / "food_r1")
    ap.add_argument("--path-prefix", default=None)
    a = ap.parse_args()

    src = fnusa_samples(a.fnusa) if (a.fnusa / "vahy.csv").exists() else []
    print(f"FNUSA trays: {len(src)}")
    if a.flic:
        f = flic_samples()
        print(f"FLIC trays: {len(f)}")
        src += f
    if a.syntetika and (a.syntetika / "vahy.csv").exists():
        s = fnusa_samples(a.syntetika)  # only ratios are used, so % of portion works like grams
        print(f"synthetic trays: {len(s)} (train only)")
        src += [("synthetic", b, af, left) for _, b, af, left in s]
    a.out.mkdir(parents=True, exist_ok=True)
    n = {"train": 0, "test": 0}
    with (a.out / "train.jsonl").open("w", encoding="utf-8") as tr, (a.out / "test.jsonl").open("w", encoding="utf-8") as te:
        for date, b, af, left in src:
            split = "test" if date in a.test_days else "train"
            (te if split == "test" else tr).write(json.dumps(sample(b, af, left, a.path_prefix), ensure_ascii=False) + "\n")
            n[split] += 1
    print(f"wrote {n['train']} train / {n['test']} test samples to {a.out}")


if __name__ == "__main__":
    main()
