"""Optional estimator: a (fine-tuned) Food-R1 / any vision-language model behind an
OpenAI-compatible endpoint (llama.cpp server, vLLM, ms-swift deploy, Ollama /v1).

Switch:  VISION_ESTIMATOR=food_r1   (default: pipeline)
         FOOD_R1_URL=http://127.0.0.1:8080/v1   FOOD_R1_MODEL=food-r1
Optional: FOOD_R1_TIMEOUT (s, default 600), FOOD_R1_MAX_TOKENS (default 2048), FOOD_R1_RETRIES
          (extra tries on connection errors / HTTP 5xx, default 1), FOOD_R1_API_KEY (Bearer token).

Everything else (containers, masks, menu, kJ/protein, API) stays shared; this module only
replaces the "how much is left" number per component. The prompt and the answer format are
the same ones training/make_food_r1_jsonl.py writes for fine-tuning, so a model fine-tuned on
that JSONL answers this adapter directly.

Parsing never guesses: a component the answer does not clearly cover is None, and the pipeline
then keeps its own estimate for it.
"""

from __future__ import annotations

import ast
import base64
import json
import math
import os
import re
import time
import unicodedata

import requests

URL = os.environ.get("FOOD_R1_URL", "http://127.0.0.1:8080/v1")
MODEL = os.environ.get("FOOD_R1_MODEL", "food-r1")
TIMEOUT = float(os.environ.get("FOOD_R1_TIMEOUT", "600"))
MAX_TOKENS = int(os.environ.get("FOOD_R1_MAX_TOKENS", "2048"))
RETRIES = int(os.environ.get("FOOD_R1_RETRIES", "1"))
API_KEY = os.environ.get("FOOD_R1_API_KEY", "")  # sent as Bearer token when set (vllm serve --api-key); a key is not printed anywhere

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


# ---------------------------------------------------------------- parsing


def _norm(s: str) -> str:
    """Key for forgiving name matching: no diacritics, no case, punctuation -> single spaces."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    return " ".join(re.sub(r"[^0-9a-z]+", " ", s).split())


def _strip_reasoning(text: str, issues: list[str]) -> str | None:
    """Text after the reasoning block. None = the answer was cut off inside the reasoning."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    if "</think>" in text:  # chat templates that open <think> in the prompt: only the closing tag comes back
        text = text.rsplit("</think>", 1)[1]
    if "<think>" in text:  # reasoning never closed (cut off): whatever JSON is in there is a draft
        issues.append("reasoning block not closed (answer cut off?)")
        return None
    answers = re.findall(r"<answer>(.*?)</answer>", text, re.S)  # Food-R1's native <think>..</think><answer>..</answer>
    if answers:
        text = answers[-1]
    elif "<answer>" in text:  # opened, never closed: cut off inside the answer
        issues.append("answer block not closed (answer cut off?)")
        return None
    return text


def _json_objects(text: str) -> list[dict[str, object]]:
    """Every JSON/Python-literal object in the text, in order (greedy regexes break on 2+ objects)."""
    dec = json.JSONDecoder()
    out: list[dict[str, object]] = []
    i = 0
    while (i := text.find("{", i)) != -1:
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            obj, end = None, i + 1
            m = re.match(r"\{[^{}]*\}", text[i:])  # single quotes, trailing comma ...
            if m:
                try:
                    lit = ast.literal_eval(m.group(0))
                    obj, end = (lit, i + m.end()) if isinstance(lit, dict) else (None, i + 1)
                except (ValueError, SyntaxError):
                    pass
        if isinstance(obj, dict):
            out.append(obj)
        i = end
    return out


_NUM = re.compile(r"^[-+]?\d+(?:[.,]\d+)?\s*%?$")


def _percent(v: object, issues: list[str], name: str) -> float | None:
    """One answer value -> percent 0..100, None if it is not a clear number in range."""
    x: float
    if isinstance(v, bool):
        issues.append(f"{name}: boolean value")
        return None
    if isinstance(v, (int, float)):
        x = float(v)
    elif isinstance(v, str) and _NUM.match(v.strip()):
        x = float(v.strip().rstrip("%").strip().replace(",", "."))
    else:
        issues.append(f"{name}: not a number ({v!r})")
        return None
    if not math.isfinite(x) or x < -0.5 or x > 100.5:
        issues.append(f"{name}: out of range ({x:g})")
        return None
    if 0 < x < 1 and x != int(x):
        issues.append(f"{name}: {x:g} may be a fraction, not a percentage")  # 0.48 = 48 % or 0.48 %?
        return None
    return min(max(x, 0.0), 100.0)


def parse_ex(text: str, recipes: list[str]) -> tuple[dict[str, float | None], list[str]]:
    """Model text -> ({recipe: remaining 0..1 or None}, issues).

    Tolerates reasoning blocks (also unclosed or with only the closing tag), code fences, several
    JSON objects (the LAST one that names a component wins: it is the final answer), values like
    "50%" / "50,5", and names that differ only in case, diacritics or punctuation (when the match
    is unique). Everything else is None with a reason in `issues`.
    """
    issues: list[str] = []
    none: dict[str, float | None] = {r: None for r in recipes}
    body = _strip_reasoning(text, issues)
    if body is None:
        return none, issues
    objs = _json_objects(body)
    if not objs:
        issues.append("no JSON object in the answer")
        return none, issues
    keys_norm = {r: _norm(r) for r in recipes}
    recipe_set = set(recipes)

    def covers(o: dict[str, object]) -> bool:
        return any(k in recipe_set or _norm(str(k)) in keys_norm.values() for k in o)

    cand = [o for o in objs if covers(o)]
    if not cand:
        issues.append("JSON has none of the component names")
        return none, issues
    raw = {str(k): v for k, v in cand[-1].items()}
    out: dict[str, float | None] = {}
    for r in recipes:
        if r in raw:
            out[r] = _percent(raw[r], issues, r)
            continue
        same = [r2 for r2 in recipes if r2 != r and keys_norm[r2] == keys_norm[r]]
        hits = [k for k in raw if k not in recipe_set and _norm(k) == keys_norm[r]]
        if same:  # two recipes that differ only in diacritics/case: do not guess which is which
            issues.append(f"{r}: name ambiguous between recipes")
            out[r] = None
        elif len(hits) == 1:
            out[r] = _percent(raw[hits[0]], issues, r)
        else:
            issues.append(f"{r}: missing in the answer" if not hits else f"{r}: several keys match")
            out[r] = None
    vals = {k: (None if v is None else v / 100.0) for k, v in out.items()}
    return vals, issues


def parse(text: str, recipes: list[str]) -> dict[str, float | None]:
    return parse_ex(text, recipes)[0]


# ---------------------------------------------------------------- endpoint


class EndpointError(RuntimeError):
    pass


MAX_SIDE = 1280  # the same long side the pipeline works at (pipeline.MAX_SIDE)


def load_jpeg(path: str, max_side: int = MAX_SIDE) -> bytes:
    """Photo file -> JPEG bytes, long side <= max_side (what the pipeline sends to the endpoint)."""
    import cv2

    im = cv2.imread(path, cv2.IMREAD_COLOR)
    if im is None:
        raise FileNotFoundError(path)
    h, w = im.shape[:2]
    s = max_side / max(h, w)
    if s < 1:
        im = cv2.resize(im, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError(f"cannot encode {path}")
    return buf.tobytes()


def _image(b: bytes) -> dict[str, object]:
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}}


def ask(before_jpg: bytes, after_jpg: bytes, recipes: list[str]) -> tuple[str, str | None]:
    """Raw model text and finish_reason. Order of the content parts matters: before, after, text."""
    body = {
        "model": MODEL,
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": [_image(before_jpg), _image(after_jpg), {"type": "text", "text": user_prompt(recipes)}]},
        ],
    }
    last: Exception | None = None
    headers = {"Authorization": f"Bearer {API_KEY}"} if API_KEY else {}
    for attempt in range(RETRIES + 1):
        try:
            r = requests.post(f"{URL.rstrip('/')}/chat/completions", json=body, headers=headers, timeout=TIMEOUT)
            if r.status_code >= 500:
                raise EndpointError(f"HTTP {r.status_code}: {r.text[:200]}")
            r.raise_for_status()  # 4xx (bad model name, too many images...) is not retried
            choice = r.json()["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str):
                raise EndpointError("answer has no text content")
            return content, choice.get("finish_reason")
        except (requests.ConnectionError, EndpointError) as e:
            last = e
            if attempt < RETRIES:
                time.sleep(2.0 * (attempt + 1))
        except (KeyError, IndexError, ValueError) as e:  # not an OpenAI-style answer: retrying will not help
            raise EndpointError(f"unexpected answer format ({type(e).__name__})") from e
    raise EndpointError(str(last)) from last


def estimate(before_jpg: bytes, after_jpg: bytes, recipes: list[str]) -> dict[str, float | None]:
    text, finish = ask(before_jpg, after_jpg, recipes)
    if finish == "length":  # cut off by max_tokens: a half answer is not an answer
        raise EndpointError(f"answer cut off at max_tokens={MAX_TOKENS}")
    return parse(text, recipes)
