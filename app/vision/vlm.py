"""Baseline B: a local vision-language model (Ollama) reads both photos and estimates the
remaining share per component. Runs fully offline on the hospital machine.

    estimate_tray(before, after, menu.meal_context(datum, jidlo, dieta))   # context + forced schema
    -> ([LeftoverEstimate, ...], schema_errors)

    from app.vision.vlm import estimate_remaining
    estimate_remaining(before_jpg_bytes, after_jpg_bytes, ["roast pork", "boiled potatoes", "soup"])
    -> {"roast pork": 0.25, ...}   # remaining fraction 0..1, None if the model gave no number
"""

from __future__ import annotations

import base64
import json
import os
import re

from typing import Any

import requests

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
VLM_MODEL = os.environ.get("VLM_MODEL", "qwen2.5vl:3b")

PROMPT = """You see two photos of the same hospital meal tray.
Image 1: BEFORE the meal (full portions). Image 2: AFTER the meal (leftovers).
For each component listed below, estimate what percentage of the original portion is LEFT
on the tray in image 2 (0 = all eaten, 100 = untouched). Judge by amount, not by colour.
Components:
{items}
Answer with JSON only, one key per component exactly as written, integer 0-100, e.g.
{{"{first}": 40}}"""


def estimate_remaining(
    before: bytes, after: bytes, components: list[str], timeout: float = 600.0
) -> dict[str, float | None]:
    items = "\n".join(f"- {c}" for c in components)
    body = {
        "model": VLM_MODEL,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0},
        "messages": [
            {
                "role": "user",
                "content": PROMPT.format(items=items, first=components[0]),
                "images": [base64.b64encode(before).decode(), base64.b64encode(after).decode()],
            }
        ],
    }
    r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=timeout)
    r.raise_for_status()
    text = r.json()["message"]["content"]
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        raw = json.loads(m.group(0)) if m else {}
    out: dict[str, float | None] = {}
    for c in components:
        v = raw.get(c)
        out[c] = min(max(float(v), 0.0), 100.0) / 100.0 if isinstance(v, (int, float)) else None
    return out


# ---------------------------------------------------------------- tray estimate with meal context + forced schema
TRAY_PROMPT = """You see two photos of the same hospital meal tray.
Image 1: BEFORE the meal (as served). Image 2: AFTER the meal.
{context}
For EVERY item above, look at the AFTER photo first and write in seen_after what is left of it,
then give fraction_left from the allowed values (1 = untouched, 0 = all eaten) and your confidence.
Judge amounts, not colours or positions; packaging, peels and cutlery are not food.
Use "unknown" only when the item cannot be judged from the photos."""


def tray_prompt(components: list[Any]) -> str:
    from app.vision import menu

    return TRAY_PROMPT.format(context=menu.context_block(components))


def estimate_tray(before: bytes, after: bytes, components: list[Any], model: str | None = None,
                  timeout: float = 600.0, retries: int = 1) -> tuple[list[Any], list[str]]:
    """Local VLM (Ollama) estimate for a tray from meal_context(): same context block and per-tray
    schema as every other estimator. Ollama decodes against the schema (`format`); the answer is
    still validated, retried `retries` times, and otherwise every item is 'unknown' ([0, 1]).
    Returns (LeftoverEstimate per component in order, schema errors seen)."""
    from app.vision import intake

    name = model or VLM_MODEL
    body = {
        "model": name,
        "stream": False,
        **intake.ollama_request(intake.estimate_schema_for(components)),
        "options": {"temperature": 0},
        "messages": [{
            "role": "user",
            "content": tray_prompt(components),
            "images": [base64.b64encode(before).decode(), base64.b64encode(after).decode()],
        }],
    }

    def ask() -> str:
        r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]

    return intake.ask_validated(components, ask, source=f"ollama:{name}", retries=retries)
