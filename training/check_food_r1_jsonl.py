"""Validate the Food-R1 fine-tuning files before they go to a GPU machine.

    .venv/Scripts/python.exe -m training.check_food_r1_jsonl [--dir data/food_r1] [--path-prefix /data/hackjakbrno]

Checks (every problem is listed with file:line, exit code 1 if any ERROR):
  format   messages = system + user + assistant; system/user text equal what the adapter sends
           (app/vision/food_r1.py), "<image>" tags == number of images, answer is a JSON object
           with exactly the prompt's components, integers 0..100
  images   every path exists (or, with --path-prefix, exists after mapping back to this checkout)
  leakage  no tray in train and test, no FLIC day of models/flic_cv_excluded.json (the held-out
           days of the end-to-end evaluation) in train, no synthetic source photo in two files
  balance  distribution of the targets (FLIC is shifted to ~84 % eaten, see the printed numbers)
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from app.vision.food_r1 import SYSTEM, user_prompt
from training.datasets import REPO

SPLITS = ("train", "val", "test", "val_syn")
_DAY = re.compile(r"(\d{4}-\d{2}-\d{2})_")
_SYN = re.compile(r"syn_(.+?)_v\d+_")


def components_of(prompt: str) -> list[str]:
    after = prompt.split("Components:\n", 1)[1].split("\nAnswer JSON", 1)[0]
    return [ln[2:] for ln in after.split("\n") if ln.startswith("- ")]


def tray_key(images: list[str]) -> str:
    """Identity of a sample for leakage checks: the before photo's file name."""
    return Path(images[0].replace("\\", "/")).name


def day_or_source(images: list[str]) -> str | None:
    name = Path(images[0].replace("\\", "/")).name
    m = _SYN.match(name)
    if m:
        return f"syn:{m.group(1)}"
    m = _DAY.match(name)
    return f"day:{m.group(1)}" if m else None


def local_path(p: str, prefix: str | None) -> Path:
    if prefix and p.startswith(prefix.rstrip("/") + "/"):
        return REPO / p[len(prefix.rstrip("/")) + 1:]
    return Path(p)


def check_file(path: Path, prefix: str | None, errors: list[str]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        where = f"{path.name}:{n}"
        try:
            s = json.loads(line)
            msgs, images = s["messages"], s["images"]
            assert [m["role"] for m in msgs] == ["system", "user", "assistant"], "roles must be system, user, assistant"
            assert msgs[0]["content"] == SYSTEM, "system prompt differs from the adapter's"
            user, answer = msgs[1]["content"], msgs[2]["content"]
            assert isinstance(user, str) and user.startswith("<image>" * len(images)), "image tags do not match images"
            assert len(images) == 2, f"{len(images)} images, adapter sends 2 (before, after)"
            comps = components_of(user)
            assert comps, "no components in the prompt"
            assert user == "<image><image>" + user_prompt(comps), "prompt text differs from the adapter's"
            ans = json.loads(answer)
            assert isinstance(ans, dict) and list(ans) == comps, f"answer keys {list(ans)} != components {comps}"
            assert all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100 for v in ans.values()), "values must be ints 0..100"
            missing = [p for p in images if not local_path(p, prefix).exists()]
            assert not missing, f"image missing: {missing[0]}"
        except (AssertionError, KeyError, IndexError, TypeError, json.JSONDecodeError) as e:
            errors.append(f"{where}: {type(e).__name__} {e}" if not isinstance(e, AssertionError) else f"{where}: {e}")
            continue
        rows.append({"images": images, "answer": ans, "line": n})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=REPO / "data" / "food_r1")
    ap.add_argument("--path-prefix", default=None, help="prefix the paths were rewritten with (make_food_r1_jsonl --path-prefix)")
    ap.add_argument("--excluded", type=Path, default=REPO / "models" / "flic_cv_excluded.json")
    a = ap.parse_args()

    errors: list[str] = []
    data: dict[str, list[dict[str, object]]] = {}
    for sp in SPLITS:
        f = a.dir / f"{sp}.jsonl"
        if f.exists():
            data[sp] = check_file(f, a.path_prefix, errors)
            print(f"{sp:8s} {len(data[sp]):4d} samples")
        elif sp == "train":
            errors.append(f"{f} is missing")

    # leakage
    keys: dict[str, dict[str, str]] = defaultdict(dict)  # tray key -> {split: where}
    groups: dict[str, set[str]] = defaultdict(set)  # day / source photo -> splits
    for sp, rows in data.items():
        for r in rows:
            imgs = r["images"]  # type: ignore[assignment]
            keys[tray_key(imgs)][sp] = f"{sp}.jsonl:{r['line']}"
            g = day_or_source(imgs)
            if g:
                groups[g].add(sp)
    for k, where in keys.items():
        if len(where) > 1:
            errors.append(f"tray {k} in several files: {sorted(where.values())}")
    for g, sps in sorted(groups.items()):
        if len(sps) > 1:
            errors.append(f"{g} in several files: {sorted(sps)} (split by day / source photo, not by tray)")
    excl = set(json.loads(a.excluded.read_text())) if a.excluded.exists() else set()
    if not excl:
        print(f"WARNING: {a.excluded} not found, held-out FLIC days not checked")
    for g, sps in groups.items():
        if g.startswith("day:") and g[4:] in excl and "train" in sps:
            errors.append(f"{g} is a held-out day of the e2e evaluation but it is in train.jsonl")

    # balance
    for sp, rows in data.items():
        vals = [v for r in rows for v in r["answer"].values()]  # type: ignore[union-attr]
        if not vals:
            continue
        left = sorted(vals)
        n = len(left)
        by_comp: dict[str, list[int]] = defaultdict(list)
        for r in rows:
            for k, v in r["answer"].items():  # type: ignore[union-attr]
                by_comp[k].append(v)
        bins = Counter(min(v // 25, 3) for v in vals)
        print(f"{sp}: {n} targets (% LEFT): mean {statistics.mean(vals):.0f}, median {statistics.median(vals):.0f}, "
              f"0-24: {100 * bins[0] / n:.0f} %, 25-49: {100 * bins[1] / n:.0f} %, 50-74: {100 * bins[2] / n:.0f} %, 75-100: {100 * bins[3] / n:.0f} %; "
              f"alert positives (>= 50 % left): {100 * (bins[2] + bins[3]) / n:.0f} %")
        if len(by_comp) <= 8:
            for k, v in by_comp.items():
                print(f"    {k[:40]:40s} n={len(v):4d} mean left {statistics.mean(v):3.0f} %")
        # constant baselines the fine-tuned model has to beat
        print(f"    constant 'all eaten' (0) MAE {statistics.mean(vals):.1f} %, constant median MAE "
              f"{statistics.mean(abs(v - statistics.median(vals)) for v in vals):.1f} %")

    for e in errors[:60]:
        print("ERROR", e)
    if len(errors) > 60:
        print(f"... and {len(errors) - 60} more errors")
    print("OK" if not errors else f"{len(errors)} ERROR(S)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
