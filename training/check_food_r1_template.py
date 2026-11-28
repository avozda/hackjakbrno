"""Does the text the endpoint sees equal the text the model was fine-tuned on? No weights needed.

    .venv/Scripts/python.exe -m training.check_food_r1_template [--model-dir models/Food-R1] [--jsonl data/food_r1/e2e/val.jsonl]

Renders with the model's own `chat_template.jinja`:
  serve  the messages `food_r1.ask` sends (system + user[image_url, image_url, text])
  train  a JSONL row the way ms-swift's qwen3_vl template expands it (each "<image>" -> vision tokens)
and compares them, prints the generation tail, and computes how many visual tokens a photo costs
(Qwen3-VL: 32 px per token side, so 1280x960 = 1200 tokens) at the pipeline's size and at the
1 Mpx cap the training run uses (IMAGE_MAX_TOKEN_NUM=1024), because train and serve must see the
same image size. Exit code 0 = identical.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import jinja2

from app.vision import food_r1
from training.check_food_r1_jsonl import components_of, local_path
from training.datasets import REPO

VISION = "<|vision_start|><|image_pad|><|vision_end|>"


def render(template: str, messages: list[dict[str, object]]) -> str:
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, trim_blocks=False, lstrip_blocks=False)
    env.policies["json.dumps_kwargs"] = {"ensure_ascii": False}
    env.filters["tojson"] = lambda v, **_: json.dumps(v, ensure_ascii=False)
    return env.from_string(template).render(messages=messages, add_generation_prompt=True, tools=None, add_vision_id=False)


def serve_messages(recipes: list[str]) -> list[dict[str, object]]:
    """What food_r1.ask() sends, with the image bytes replaced by placeholders."""
    ask = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}
    return [{"role": "system", "content": food_r1.SYSTEM},
            {"role": "user", "content": [ask, dict(ask), {"type": "text", "text": food_r1.user_prompt(recipes)}]}]


def train_text(row: dict[str, object], template: str) -> str:
    """ms-swift qwen3_vl: <image> tags in a string user turn become vision tokens; the assistant
    answer follows the generation prompt (loss is only on it)."""
    msgs = [dict(m) for m in row["messages"]]  # type: ignore[union-attr]
    msgs = [m for m in msgs if m["role"] != "assistant"]
    for m in msgs:
        if m["role"] == "user":
            m["content"] = str(m["content"]).replace("<image>", VISION)
    return render(template, msgs)


def visual_tokens(w: int, h: int, max_pixels: int | None = None, factor: int = 32, min_pixels: int = 65536) -> int:
    """Qwen smart_resize + tokens: round to multiples of 32, shrink under max_pixels."""
    hh, ww = round(h / factor) * factor, round(w / factor) * factor
    if max_pixels and hh * ww > max_pixels:
        b = math.sqrt(h * w / max_pixels)
        hh, ww = math.floor(h / b / factor) * factor, math.floor(w / b / factor) * factor
    elif hh * ww < min_pixels:
        b = math.sqrt(min_pixels / (h * w))
        hh, ww = math.ceil(h * b / factor) * factor, math.ceil(w * b / factor) * factor
    return (hh // factor) * (ww // factor)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", type=Path, default=REPO / "models" / "Food-R1")
    ap.add_argument("--jsonl", type=Path, default=None)
    ap.add_argument("--path-prefix", default=None)
    a = ap.parse_args()
    tpl_path = a.model_dir / "chat_template.jinja"
    if not tpl_path.exists():
        print(f"ERROR {tpl_path} missing")
        return 1
    template = tpl_path.read_text(encoding="utf-8")
    jsonl = a.jsonl or next((REPO / p for p in ("data/food_r1/e2e/val.jsonl", "data/food_r1/e2e/train.jsonl") if (REPO / p).exists()), None)
    if jsonl is None:
        print("ERROR no JSONL (run training.make_food_r1_jsonl)")
        return 1
    row = json.loads(jsonl.read_text(encoding="utf-8").splitlines()[0])
    recipes = components_of(row["messages"][1]["content"])
    serve, train = render(template, serve_messages(recipes)), train_text(row, template)
    print("generation tail:", repr(serve[-60:]))
    ok = serve == train
    print(f"image placeholders: serve {serve.count('<|image_pad|>')}, train {train.count('<|image_pad|>')}")
    print("serve == train:", "YES" if ok else "NO")
    if not ok:
        for i, (x, y) in enumerate(zip(serve, train)):
            if x != y:
                print(f"first difference at char {i}: serve {serve[i - 20:i + 40]!r} / train {train[i - 20:i + 40]!r}")
                break
    if "<think>" in serve:
        print("WARNING: the prompt opens a reasoning block")
    else:
        print("the prompt does not open <think>: a fine-tuned model that answers JSON directly matches the adapter")

    # tokens per photo: what the pipeline sends vs the 1 Mpx cap of training
    im = cv2.imread(str(local_path(row["images"][0], a.path_prefix)))
    if im is not None:
        h, w = im.shape[:2]
        s = min(1.0, food_r1.MAX_SIDE / max(h, w))
        sw, sh = round(w * s), round(h * s)
        print(f"photo {w}x{h} -> sent {sw}x{sh} = {visual_tokens(sw, sh)} visual tokens; "
              f"with the 1 Mpx cap (IMAGE_MAX_TOKEN_NUM=1024): {visual_tokens(sw, sh, 1024 * 1024)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
