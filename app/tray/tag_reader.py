from __future__ import annotations

import base64
import io
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date as Date

from PIL import Image, ImageOps
from pydantic import BaseModel

from app.tray.tag_crop import find_tag

VALID_DIETS = {2, 3, 4, 9}
VALID_MEALS = {"Sn", "Ob", "Ve", "Př", "Sv", "V2"}
_MEAL_WORDS = {
    "sn": "Sn", "snidane": "Sn", "snídaně": "Sn",
    "pr": "Př", "př": "Př", "presnidavka": "Př", "přesnídávka": "Př",
    "ob": "Ob", "obed": "Ob", "oběd": "Ob",
    "sv": "Sv", "svacina": "Sv", "svačina": "Sv",
    "ve": "Ve", "vecere": "Ve", "večeře": "Ve",
    "v2": "V2", "druha vecere": "V2", "druhá večeře": "V2",
}

UPRIGHT_TAG_PROMPT = """This is an upright, enlarged photo of a paper tag from a hospital meal tray. Its layout:
- top line, left: "Jídlo: XX" - the meal code (Sn, Ob, Ve, Sv, Př or V2); right: "Datum: DD.MM.YYYY" (year may be cut off)
- second line: "Odd.: ..." - the ward
- below, on the left: one large number - the diet number

Answer with JSON only: {"diet": <int>, "meal": "<code>", "date": "<date exactly as printed>", "ward": "<text>"}"""

PHOTO_PROMPT = """This photo shows a hospital meal tray. Somewhere on the tray lies a small white paper tag \
(it may be rotated sideways or upside down). Read ONLY that paper tag. It contains:
- a large printed number: the diet number (1-2 digits)
- "Jídlo: XX": the meal code, one of Sn (breakfast), Ob (lunch), Ve (dinner), Sv, Př, V2
- "Datum: DD.MM.YYYY": the date; the end of the year is often cut off (e.g. "24.11.202")
- "Odd.: ...": the ward name

Answer with JSON only: {"diet": <int>, "meal": "<code>", "date": "<date exactly as printed>", "ward": "<text>"}"""

PLATE_PROMPT = """This photo shows a hospital meal tray. Which of these planned meals is served on it? \
Look at the food and drinks, not at the paper tag.
{options}
Answer with JSON only: {{"choice": "<letter>"}}"""

READ_SCHEMA = {
    "type": "object",
    "properties": {
        "diet": {"type": "integer"},
        "meal": {"type": "string"},
        "date": {"type": "string"},
        "ward": {"type": "string"},
    },
    "required": ["diet", "meal", "date"],
}
CHOICE_SCHEMA = {"type": "object", "properties": {"choice": {"type": "string"}}, "required": ["choice"]}

MealCandidates = Callable[[str, int], dict[str, list[str]]]


@dataclass
class TagReading:
    diet: int | None = None
    meal: str | None = None
    date: str | None = None
    source: str = "crop"
    crop_long_px: float | None = None
    crop_rotated_retry: bool = False
    plate_meal: str | None = None
    needs_confirmation: bool = False
    raw: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def valid(self) -> bool:
        return not self.errors

    def dict(self) -> dict:
        return asdict(self) | {"valid": self.valid}


def load_image(image: bytes | str | Image.Image) -> Image.Image:
    if isinstance(image, Image.Image):
        im = image
    elif isinstance(image, (bytes, bytearray)):
        im = Image.open(io.BytesIO(image))
    else:
        im = Image.open(image)
    return ImageOps.exif_transpose(im).convert("RGB")


def resize_long(im: Image.Image, long_side: int) -> Image.Image:
    scale = long_side / max(im.size)
    if scale >= 1:
        return im
    return im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)


def jpeg_bytes(im: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"no JSON in model answer: {text[:200]!r}")
    return json.loads(m.group(0))


class ChatBackend:
    """Any OpenAI-compatible vision chat endpoint: vLLM on Modal, or Ollama's /v1 locally."""

    def __init__(self, model: str | None = None, base_url: str | None = None, api_key: str | None = None,
                 timeout: float | None = None):
        import httpx

        from app import config

        self.model = model or config.TAG_MODEL
        self.base_url = (base_url or config.TAG_MODEL_URL).rstrip("/")
        key = config.TAG_MODEL_API_KEY if api_key is None else api_key
        self.client = httpx.Client(
            base_url=self.base_url + "/",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            timeout=timeout or config.TAG_MODEL_TIMEOUT,
            # Modal answers a request that waits >150 s (cold start) with a 303 to poll for it.
            follow_redirects=True,
        )

    @property
    def name(self) -> str:
        return self.model

    def request_body(self, prompt: str, im: Image.Image, schema: dict) -> dict:
        image_url = "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes(im)).decode()
        return {
            "model": self.model,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": image_url}},
                {"type": "text", "text": prompt},
            ]}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "answer", "schema": schema, "strict": True}},
            "temperature": 0,
            "max_tokens": 300,
        }

    def ask(self, prompt: str, im: Image.Image, schema: dict) -> dict:
        r = self.client.post("chat/completions", json=self.request_body(prompt, im, schema))
        if r.status_code >= 400:
            raise RuntimeError(f"tag model HTTP {r.status_code}: {r.text[:300]}")
        return _parse_json(r.json()["choices"][0]["message"]["content"] or "")


class _TagAnswer(BaseModel):
    diet: int
    meal: str
    date: str
    ward: str = ""


class _ChoiceAnswer(BaseModel):
    choice: str


class GeminiTagBackend:
    """Same hosted Gemini vision endpoint as leftover estimation (app.llm.vision_model).

    Default when TAG_MODEL_URL is unset: avoids Modal cold starts and GPU idle costs while keeping
    ChatBackend available for local Ollama or vLLM on Modal.
    """

    def __init__(self, model: str | None = None, timeout: float | None = None):
        from app import config
        from app.llm import vision_model

        self.model = model or config.TAG_MODEL
        self._base = vision_model(self.model, timeout=timeout or config.LEFTOVER_TIMEOUT, max_retries=1, temperature=0.0)
        self._read_llm = self._base.with_structured_output(_TagAnswer)
        self._choice_llm = self._base.with_structured_output(_ChoiceAnswer)

    @property
    def name(self) -> str:
        return self.model

    def ask(self, prompt: str, im: Image.Image, schema: dict) -> dict:
        from app.llm import invoke_with_retry

        b64 = base64.b64encode(jpeg_bytes(im)).decode()
        message = {"role": "user", "content": [
            {"type": "image", "base64": b64, "mime_type": "image/jpeg"},
            {"type": "text", "text": prompt},
        ]}
        if schema is READ_SCHEMA:
            runnable = self._read_llm
        elif schema is CHOICE_SCHEMA:
            runnable = self._choice_llm
        else:
            runnable = self._base.with_structured_output(schema, method="json_schema")
        reply = invoke_with_retry(runnable, [message])
        if reply is None:
            raise RuntimeError("tag model returned no parseable answer")
        return reply.model_dump() if isinstance(reply, BaseModel) else dict(reply)


def default_backend(model: str | None = None, base_url: str | None = None):
    """GeminiTagBackend by default; ChatBackend when TAG_MODEL_URL (or explicit base_url) is set."""
    from app import config

    url = (config.TAG_MODEL_URL if base_url is None else base_url).strip()
    if url:
        return ChatBackend(model=model, base_url=url)
    return GeminiTagBackend(model=model)


def normalise_meal(value) -> str | None:
    if not value:
        return None
    s = str(value).strip().strip(".:").lower()
    s = s.split(":")[-1].strip()
    return _MEAL_WORDS.get(s) or (s[:1].upper() + s[1:2].lower() if len(s) == 2 else None)


def normalise_date(value, known_dates: list[str] | None = None, today: Date | None = None) -> str | None:
    if not value:
        return None
    m = re.search(r"(\d{1,2})\s*[./-]\s*(\d{1,2})(?:\s*[./-]\s*(\d{0,4}))?", str(value))
    if not m:
        return None
    day, month = int(m.group(1)), int(m.group(2))
    year_txt = m.group(3) or ""
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    candidates = [d for d in (known_dates or []) if d[5:] == f"{month:02d}-{day:02d}"]
    if len(year_txt) == 4:
        year = int(year_txt)
    elif candidates:
        year = int(next((c for c in candidates if c.startswith(year_txt)), candidates[0])[:4])
    else:
        year = (today or Date.today()).year
    try:
        return Date(year, month, day).isoformat()
    except ValueError:
        return None


def validate(r: TagReading, known_dates: list[str] | None) -> list[str]:
    errs = []
    if r.diet not in VALID_DIETS:
        errs.append(f"diet {r.diet!r} not in {sorted(VALID_DIETS)}")
    if r.meal not in VALID_MEALS:
        errs.append(f"meal {r.meal!r} not in {sorted(VALID_MEALS)}")
    if r.date is None:
        errs.append("date unreadable")
    elif known_dates and r.date not in known_dates:
        errs.append(f"date {r.date} not on the menu")
    return errs


def _diet_and_date_ok(r: TagReading, known_dates: list[str] | None) -> bool:
    return r.diet in VALID_DIETS and r.date is not None and (not known_dates or r.date in known_dates)


def _read(backend, prompt: str, im: Image.Image, known_dates: list[str] | None) -> TagReading:
    try:
        raw = backend.ask(prompt, im, READ_SCHEMA)
    except Exception as e:
        return TagReading(errors=[f"model error: {e}"])
    try:
        diet = int(str(raw.get("diet")).strip())
    except (TypeError, ValueError):
        diet = None
    r = TagReading(diet=diet, meal=normalise_meal(raw.get("meal")),
                   date=normalise_date(raw.get("date"), known_dates), raw=[raw])
    r.errors = validate(r, known_dates)
    return r


def dish_label(name: str) -> str:
    s = name.strip().rsplit("_", 1)[-1]
    s = re.sub(r"\b(N|D|DIA|kg|ks)\b|[*+\-]", " ", s)
    return re.sub(r"\s+", " ", s).strip(" ,+")


def plate_meal(backend, view: Image.Image, reading: TagReading, meal_candidates: MealCandidates) -> str | None:
    cands = {m: d for m, d in meal_candidates(reading.date, reading.diet).items() if d}
    if len(cands) < 2:
        return None
    letters = "ABCDEFG"
    meals = list(cands)
    options = "\n".join(f"{letters[i]}: " + ", ".join(dish_label(d) for d in cands[m]) for i, m in enumerate(meals))
    try:
        ans = backend.ask(PLATE_PROMPT.format(options=options), view, CHOICE_SCHEMA)
    except Exception as e:
        reading.notes.append(f"plate check failed: {e}")
        return None
    reading.raw.append({"plate_options": options, **ans})
    letter = str(ans.get("choice", "")).strip().upper()[:1]
    return meals[letters.index(letter)] if letter and letter in letters[: len(meals)] else None


# Notes saying the whole photo was read because the tag crop failed. That fallback is routine
# (e.g. a tag only partly in frame), so these stay in TagReading.notes but are not warnings.
CROP_NOT_FOUND = "tag crop not found"
CROP_UNREADABLE = "tag crop unreadable"
FALLBACK_NOTES = frozenset({CROP_NOT_FOUND, CROP_UNREADABLE})


def plate_check_threshold_px() -> float:
    return float(os.getenv("PLATE_CHECK_BELOW_PX", "180"))


def needs_plate_check(r: TagReading) -> bool:
    small = r.crop_long_px is not None and r.crop_long_px < plate_check_threshold_px()
    return small or r.crop_rotated_retry


def _read_crop(backend, full_res: Image.Image, known_dates: list[str] | None) -> TagReading | None:
    crop = find_tag(full_res)
    if crop is None:
        return None
    result = None
    for i, img in enumerate((crop.image, crop.image.rotate(180))):
        r = _read(backend, UPRIGHT_TAG_PROMPT, img, known_dates)
        r.raw = (result.raw if result else []) + r.raw
        r.crop_long_px = round(crop.long_side_px, 1)
        r.crop_rotated_retry = i == 1
        result = r
        if r.valid:
            break
    return result


def _apply_plate(r: TagReading, plate: str | None) -> None:
    r.plate_meal = plate
    if not plate:
        return
    if r.meal not in VALID_MEALS:
        r.meal = plate
        r.notes.append(f"meal taken from plate ({plate})")
    elif plate != r.meal:
        r.needs_confirmation = True
        r.notes.append(f"tag says {r.meal}, plate looks like {plate}")


def read_tag(image, backend=None, known_dates: list[str] | None = None,
             meal_candidates: MealCandidates | None = None, long_side: int = 1600) -> TagReading:
    t0 = time.perf_counter()
    backend = backend or default_backend()
    full_res = load_image(image)
    view = resize_long(full_res, long_side)

    crop_reading = _read_crop(backend, full_res, known_dates)
    if crop_reading is not None and crop_reading.valid:
        result = crop_reading
        if meal_candidates and needs_plate_check(result):
            _apply_plate(result, plate_meal(backend, view, result, meal_candidates))
    else:
        result = _read(backend, PHOTO_PROMPT, view, known_dates)
        result.source = "photo"
        if crop_reading is not None:
            result.raw = crop_reading.raw + result.raw
            result.crop_long_px = crop_reading.crop_long_px
        result.notes.append(CROP_NOT_FOUND if crop_reading is None else CROP_UNREADABLE)
        if meal_candidates and _diet_and_date_ok(result, known_dates):
            _apply_plate(result, plate_meal(backend, view, result, meal_candidates))
            result.errors = validate(result, known_dates)
    result.seconds = round(time.perf_counter() - t0, 2)
    return result
