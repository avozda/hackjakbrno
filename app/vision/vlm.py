"""Baseline B: a local vision-language model (Ollama) reads both photos and estimates the
remaining share per component. Runs fully offline on the hospital machine.

    from app.vision.vlm import estimate_remaining
    estimate_remaining(before_jpg_bytes, after_jpg_bytes, ["roast pork", "boiled potatoes", "soup"])
    -> {"roast pork": 0.25, ...}   # remaining fraction 0..1, None if the model gave no number
"""

from __future__ import annotations

import base64
import json
import os
import re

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
