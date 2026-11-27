"""Optional estimator: a (fine-tuned) Food-R1 / any vision-language model behind an
OpenAI-compatible endpoint (llama.cpp server, vLLM, ms-swift deploy, Ollama /v1).

Switch:  VISION_ESTIMATOR=food_r1   (default: pipeline)
         FOOD_R1_URL=http://127.0.0.1:8080/v1   FOOD_R1_MODEL=food-r1

Everything else (containers, masks, menu, kJ/protein, API) stays shared; this module only
replaces the "how much is left" number per component. The prompt and the answer format are
the same ones training/make_food_r1_jsonl.py writes for fine-tuning, so a model fine-tuned on
that JSONL answers this adapter directly.
"""

from __future__ import annotations

import base64
import json
import os
import re

import requests

URL = os.environ.get("FOOD_R1_URL", "http://127.0.0.1:8080/v1")
MODEL = os.environ.get("FOOD_R1_MODEL", "food-r1")
TIMEOUT = float(os.environ.get("FOOD_R1_TIMEOUT", "600"))

SYSTEM = "You estimate hospital meal leftovers from photos. Answer with JSON only."


def user_prompt(recipes: list[str]) -> str:
    items = "\n".join(f"- {r}" for r in recipes)
    return (
        "Image 1: the tray BEFORE the meal. Image 2: the same tray AFTER the meal.\n"
        "For every component below give the percentage of the served portion that is LEFT "
        "(0 = all eaten, 100 = untouched).\n"
        f"Components:\n{items}\n"
        'Answer JSON: {"<component>": <integer 0-100>, ...} with the component names exactly as listed.'
    )


def answer_json(remaining_pct: dict[str, int]) -> str:
    """Training target (assistant message)."""
    return json.dumps(remaining_pct, ensure_ascii=False)


def parse(text: str, recipes: list[str]) -> dict[str, float | None]:
    """Model text -> {recipe: remaining 0..1 or None}. Tolerates <think> blocks and code fences."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    m = re.search(r"\{.*\}", text, re.S)
    raw: dict[str, object] = {}
    if m:
        try:
            raw = json.loads(m.group(0))
        except json.JSONDecodeError:
            raw = {}
    out: dict[str, float | None] = {}
    for r in recipes:
        v = raw.get(r)
        out[r] = min(max(float(v), 0.0), 100.0) / 100.0 if isinstance(v, (int, float)) else None
    return out


def estimate(before_jpg: bytes, after_jpg: bytes, recipes: list[str]) -> dict[str, float | None]:
    def img(b: bytes) -> dict[str, object]:
        return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}}

    body = {
        "model": MODEL,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": [img(before_jpg), img(after_jpg), {"type": "text", "text": user_prompt(recipes)}]},
        ],
    }
    r = requests.post(f"{URL.rstrip('/')}/chat/completions", json=body, timeout=TIMEOUT)
    r.raise_for_status()
    return parse(r.json()["choices"][0]["message"]["content"], recipes)
