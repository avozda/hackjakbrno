"""The one command to run after switching to Food-R1 (or before, to see that the endpoint is ready).

    $env:FOOD_R1_URL = "http://<host>:8080/v1"; $env:FOOD_R1_MODEL = "food-r1"; $env:VISION_ESTIMATOR = "food_r1"
    .venv/Scripts/python.exe -m training.check_food_r1 [--jsonl data/food_r1/e2e/val.jsonl] [--before a.jpg --after b.jpg --recipe "*x" ...]

Steps: environment, endpoint + model name (GET /models), one real before/after pair through the same
code path the pipeline uses (images, prompt, parsing), validation of the answer. Prints OK or what
is wrong; exit code 0 only when every component of the pair got a clean number.
Without --before/--after the first pair of a JSONL from make_food_r1_jsonl is used (its truth is
shown for information only, one pair says nothing about accuracy).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import requests

from app.vision import food_r1
from training.check_food_r1_jsonl import components_of, local_path
from training.datasets import REPO


def default_jsonl() -> Path | None:
    for p in ("data/food_r1/e2e/val.jsonl", "data/food_r1/e2e/test.jsonl", "data/food_r1/test.jsonl", "data/food_r1/train.jsonl"):
        if (REPO / p).exists():
            return REPO / p
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="override FOOD_R1_URL")
    ap.add_argument("--model", default=None, help="override FOOD_R1_MODEL")
    ap.add_argument("--jsonl", type=Path, default=None)
    ap.add_argument("--path-prefix", default=None)
    ap.add_argument("--index", type=int, default=0, help="which sample of the JSONL")
    ap.add_argument("--before"), ap.add_argument("--after")
    ap.add_argument("--recipe", action="append", help="component name, repeat per component (with --before/--after)")
    a = ap.parse_args()
    if a.url:
        food_r1.URL = a.url
    if a.model:
        food_r1.MODEL = a.model

    problems: list[str] = []
    print(f"endpoint {food_r1.URL}  model '{food_r1.MODEL}'  timeout {food_r1.TIMEOUT:g}s  max_tokens {food_r1.MAX_TOKENS}")
    est = os.environ.get("VISION_ESTIMATOR", "pipeline")
    if est != "food_r1":
        problems.append(f"VISION_ESTIMATOR is '{est}' in this shell: the API started from it would NOT use Food-R1 "
                        "(set VISION_ESTIMATOR=food_r1 before starting uvicorn)")
    else:
        print("VISION_ESTIMATOR=food_r1 (set it in the environment of the API process too, then restart uvicorn)")

    # 1) endpoint and model name
    try:
        hdr = {"Authorization": f"Bearer {food_r1.API_KEY}"} if food_r1.API_KEY else {}
        r = requests.get(f"{food_r1.URL.rstrip('/')}/models", headers=hdr, timeout=15)
        r.raise_for_status()
        ids = [m.get("id") for m in r.json().get("data", [])]
        print(f"models on the endpoint: {', '.join(map(str, ids[:8]))}{' ...' if len(ids) > 8 else ''}")
        if food_r1.MODEL not in ids:
            problems.append(f"model '{food_r1.MODEL}' is not served (FOOD_R1_MODEL / --served_model_name): {ids[:8]}")
    except Exception as e:  # some servers have no /models: the real request below decides
        print(f"WARNING: GET /models failed ({type(e).__name__}: {str(e)[:120]})")
        if isinstance(e, requests.ConnectionError):
            print("ERROR endpoint unreachable")
            return 1

    # 2) a pair
    truth: dict[str, int] | None = None
    if a.before and a.after:
        before, after, recipes = a.before, a.after, a.recipe or []
        if not recipes:
            print("ERROR --recipe is needed with --before/--after")
            return 1
    else:
        f = a.jsonl or default_jsonl()
        if f is None:
            print("ERROR no JSONL found (run training.make_food_r1_jsonl) and no --before/--after given")
            return 1
        lines = f.read_text(encoding="utf-8").splitlines()
        s = json.loads(lines[min(a.index, len(lines) - 1)])
        before, after = (str(local_path(p, a.path_prefix)) for p in s["images"])
        recipes = components_of(s["messages"][1]["content"])
        truth = json.loads(s["messages"][2]["content"])
        print(f"pair from {f.name}: {Path(before).name} -> {Path(after).name}")
    print("components:", recipes)

    # 3) ask exactly as the pipeline does
    jb, ja = food_r1.load_jpeg(before), food_r1.load_jpeg(after)
    print(f"images: {len(jb) // 1024} + {len(ja) // 1024} KiB JPEG")
    t = time.perf_counter()
    try:
        text, finish = food_r1.ask(jb, ja, recipes)
    except Exception as e:
        print(f"ERROR request failed after {time.perf_counter() - t:.0f}s: {type(e).__name__}: {str(e)[:300]}")
        return 1
    dt = time.perf_counter() - t
    print(f"answer in {dt:.0f}s, finish_reason={finish}, {len(text)} chars")
    shown = text.strip().replace("\n", " ")
    print("raw:", shown[:400] + (" ..." if len(shown) > 400 else ""))

    # 4) validate
    if finish == "length":
        problems.append(f"answer cut off at max_tokens={food_r1.MAX_TOKENS} (raise FOOD_R1_MAX_TOKENS or switch the model's reasoning off)")
    vals, issues = food_r1.parse_ex(text, recipes)
    if "<think>" in text or "</think>" in text:
        print("note: the model writes a reasoning block (it is stripped; costs time and tokens)")
    problems += issues
    for r in recipes:
        v = vals[r]
        extra = f"   (truth {truth[r]} %)" if truth and r in truth else ""
        print(f"  {r[:44]:44s} -> {'-' if v is None else f'{100 * v:.0f} % left'}{extra}")
    if len({v for v in vals.values() if v is not None}) == 1 and len(recipes) > 1:
        print("note: all components got the same value (a model that ignores the photos does this)")

    if problems:
        print("\nPROBLEMS:")
        for p in dict.fromkeys(problems):
            print(" -", p)
        return 1
    print("\nOK: endpoint answers in the adapter's format for every component")
    return 0


if __name__ == "__main__":
    sys.exit(main())
