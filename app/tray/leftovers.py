"""Before + after tray photo + the tray's menu items -> fraction of each item left -> eaten nutrients.

    result = estimate_leftovers(before_jpeg, after_jpeg, recipes)
    result.items[i]["fraction_left"], result.intake["eaten"]["protein_g"]

A hosted vision LLM (LEFTOVER_MODEL, Gemini by default) compares the two photos item by item.
It never sees nutrient values and does no arithmetic; app/tray/intake.py does that.
"""

from __future__ import annotations

import base64
import importlib
import os
import statistics
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, Field

from app.tray import intake
from app.tray.items import BREAD, COUNTABLE, LOOSE, SOUP, display_name, item_kind, planned_portion, planned_portion_amount
from app.tray.tag_reader import jpeg_bytes, load_image, resize_long

# Samples disagreeing by more than this on an item -> ask the nurse.
MAX_SPREAD = 0.25


class ItemEstimate(BaseModel):
    index: int = Field(description="Item number from the list")
    fraction_left: float = Field(description="Share of the served amount still on the tray in the AFTER photo, "
                                             "0.0 (all eaten) to 1.0 (untouched)")
    confidence: Literal["high", "medium", "low"]
    note: str = Field(description="One short reason, e.g. 'bowl about a third full'")


class LeftoverReply(BaseModel):
    same_tray: bool = Field(description="False if BEFORE and AFTER clearly show different trays or menus")
    overall_fraction_left: float = Field(description="Quick single estimate for the whole tray, as a nurse would "
                                                     "eyeball it: 0.0 (all eaten) to 1.0 (untouched)")
    items: list[ItemEstimate]
    extra_food_seen: str = Field(description="Food in the photos that is not in the list, or empty string")


KIND_RULES = {
    SOUP: "soup: judge the liquid level in the bowl. Bowls are wider at the top, so a bowl filled to half its "
          "depth holds less than half the volume. An empty bowl with a film or a few drops is 0.0.",
    COUNTABLE: "countable or packaged item: count pieces. An unopened package is 1.0, an opened empty wrapper or "
               "a core/peel only is 0.0; estimate the share of a partly eaten piece.",
    BREAD: "bread or pastry: count slices/pieces and partial pieces against BEFORE.",
    LOOSE: "loose food (meat, side dish, vegetables, sauce, spread): compare area AND height. Food pushed aside, "
           "mashed or spread out looks bigger than it is. Smears of sauce count as ~0.",
}


def build_prompt(recipes: list) -> str:
    lines = []
    kinds = []
    for i, r in enumerate(recipes, 1):
        name = r["name"] if isinstance(r, dict) else r.name
        kind = item_kind(name)
        kinds.append(kind)
        portion = planned_portion(name)
        lines.append(f"{i}. {display_name(name)}  [kind: {kind}" + (f"; normal portion {portion}" if portion else "")
                     + "]")
    rules = "\n".join(f"- {KIND_RULES[k]}" for k in dict.fromkeys(kinds))
    return f"""You help a hospital nutrition team measure how much a patient ate.

Image 1 is the patient's tray as served (BEFORE). Image 2 is the same tray after the meal (AFTER).
The kitchen menu says the tray holds these items (Czech names):
{chr(10).join(lines)}

For EVERY item in the list return fraction_left: the share of the served amount that is still on the tray in AFTER
(1.0 = untouched, 0.5 = half left, 0.0 = completely eaten). Compare each item with how it looked in BEFORE.

How to judge each kind:
{rules}

General rules:
- The AFTER photo may be taken from a slightly different angle or distance; compare amounts, not pixels.
- Items may have been moved between compartments or plates; follow the food, not the position.
- Packaging, peels, cores, bones, napkins and cutlery are not food.
- If the menu item is not visible in BEFORE (the kitchen sometimes swaps an item), judge the food that takes its
  place, set confidence "low" and say so in the note.
- same_tray is false only if the photos clearly show different meals.
- overall_fraction_left: your single quick estimate for the whole tray, independent of the item list.
- Use steps of 0.05; do not round everything to quarters.
"""


@dataclass
class LeftoverResult:
    items: list[dict]
    overall_fraction_left: float | None
    same_tray: bool
    extra_food_seen: str
    intake: dict
    needs_confirmation: bool
    warnings: list[str] = field(default_factory=list)
    model: str = ""
    samples: int = 1
    seconds: float = 0.0
    raw: list[dict] = field(default_factory=list)
    preprocess: list[dict] | None = None  # LEFTOVER_PREPROCESS=vision only

    def dict(self) -> dict:
        d = asdict(self)
        d.pop("raw")
        if d["preprocess"] is None:
            d.pop("preprocess")
        return d


class LlmBackend:
    """LangChain vision chat model with structured output (see app.llm.vision_model)."""

    def __init__(self, model: str | None = None):
        from app import config
        from app.llm import vision_model

        self.name = model or config.LEFTOVER_MODEL
        self._llm = vision_model(self.name, timeout=config.LEFTOVER_TIMEOUT, max_retries=1).with_structured_output(
            LeftoverReply)

    def ask(self, prompt: str, before: bytes, after: bytes) -> dict:
        from app.llm import invoke_with_retry

        def image(data: bytes) -> dict:
            return {"type": "image", "base64": base64.b64encode(data).decode(), "mime_type": "image/jpeg"}

        message = {"role": "user", "content": [
            {"type": "text", "text": "BEFORE (as served):"}, image(before),
            {"type": "text", "text": "AFTER (after the meal):"}, image(after),
            {"type": "text", "text": prompt},
        ]}
        reply = invoke_with_retry(self._llm, [message])
        if reply is None:
            raise RuntimeError("leftover model returned no parseable answer")
        return reply.model_dump() if isinstance(reply, BaseModel) else dict(reply)


def _prepare(image: bytes | str | Image.Image, max_edge: int) -> bytes:
    return jpeg_bytes(resize_long(load_image(image), max_edge), quality=88)


def combine(recipes: list, replies: list[dict]) -> tuple[list[dict], list[str]]:
    """Per-item median over model replies. Returns item rows and warnings."""
    warnings: list[str] = []
    rows = []
    for i, r in enumerate(recipes, 1):
        name = r["name"] if isinstance(r, dict) else r.name
        meal = r.get("meal") if isinstance(r, dict) else getattr(r, "meal", None)
        found = [e for rep in replies for e in rep.get("items", []) if int(e.get("index", -1)) == i]
        values = [intake.clamp_fraction(e.get("fraction_left")) for e in found]
        confs = [e.get("confidence", "low") for e in found]
        if values:
            frac = statistics.median(values)
            spread = max(values) - min(values)
        else:
            frac, spread = 1.0, 0.0
            warnings.append(f"model gave no estimate for '{display_name(name)}'; assumed untouched")
        conf = "low" if not values or "low" in confs else ("medium" if "medium" in confs else "high")
        note = next((e.get("note", "") for e in found if intake.clamp_fraction(e.get("fraction_left")) == frac),
                    found[0].get("note", "") if found else "")
        rows.append({"index": i, "name": name, "meal": meal, "kind": item_kind(name),
                     "portion": planned_portion_amount(name),
                     "fraction_left": round(frac, 3), "confidence": conf, "spread": round(spread, 3),
                     "note": note, "estimated": bool(values)})
    return rows, warnings


def _preprocess(before: bytes, after: bytes, recipes: list) -> tuple[list[dict] | None, str]:
    """LEFTOVER_PREPROCESS=vision: the local vision pipeline's measurement as a prior for the model.
    app.vision (torch, weights) is not in the api image, hence importlib; any failure -> (None, "")."""
    try:
        hints_mod = importlib.import_module("app.vision.hints")
        hints = hints_mod.leftover_hints(before, after, recipes)
        return (hints, hints_mod.prompt_block(hints)) if hints else (None, "")
    except Exception:
        return None, ""


def estimate_leftovers(before, after, recipes: list, *, backend=None, samples: int | None = None,
                       max_edge: int | None = None) -> LeftoverResult:
    from app import config

    if not recipes:
        raise ValueError("no menu items for this tray")
    backend = backend or LlmBackend()
    samples = max(1, samples or config.LEFTOVER_SAMPLES)
    edge = max_edge or config.LEFTOVER_MAX_EDGE
    b, a = _prepare(before, edge), _prepare(after, edge)
    prompt = build_prompt(recipes)
    hints = None
    preprocess = os.getenv("LEFTOVER_PREPROCESS", "").strip().lower() == "vision"
    if preprocess:
        hints, block = _preprocess(b, a, recipes)
        prompt += block

    t0 = time.time()
    replies = [backend.ask(prompt, b, a) for _ in range(samples)]
    rows, warnings = combine(recipes, replies)
    if preprocess and hints is None:
        warnings.append("local vision preprocessing unavailable")

    same_tray = sum(bool(r.get("same_tray", True)) for r in replies) * 2 > len(replies) - 1  # majority (ties: same)
    overall = [intake.clamp_fraction(r["overall_fraction_left"]) for r in replies
               if r.get("overall_fraction_left") is not None]
    extra = "; ".join(dict.fromkeys(r.get("extra_food_seen", "").strip() for r in replies if r.get("extra_food_seen")))

    if not same_tray:
        warnings.append("BEFORE and AFTER look like different trays")
    low = [display_name(r["name"]) for r in rows if r["confidence"] == "low"]
    if low:
        warnings.append("low confidence: " + ", ".join(low))
    unsteady = [display_name(r["name"]) for r in rows if r["spread"] > MAX_SPREAD]
    if unsteady:
        warnings.append("estimates disagree between samples: " + ", ".join(unsteady))

    totals = intake.eaten(recipes, [r["fraction_left"] for r in rows])
    for row, eaten_row in zip(rows, totals["items"]):
        row.update({k: eaten_row[k] for k in intake.NUTRIENTS})  # eaten amounts per item
    return LeftoverResult(
        items=rows,
        overall_fraction_left=round(statistics.median(overall), 3) if overall else None,
        same_tray=same_tray,
        extra_food_seen=extra,
        intake={k: v for k, v in totals.items() if k != "items"},
        needs_confirmation=bool(not same_tray or low or unsteady or any(not r["estimated"] for r in rows)),
        warnings=warnings,
        model=getattr(backend, "name", type(backend).__name__),
        samples=samples,
        seconds=round(time.time() - t0, 1),
        raw=replies,
        preprocess=hints,
    )


def recompute(recipes: list, items: list[dict], fractions_left: list[float]) -> dict[str, Any]:
    """Nurse correction: new fractions for the same items -> updated item rows + intake."""
    totals = intake.eaten(recipes, fractions_left)
    rows = []
    for row, eaten_row in zip(items, totals["items"]):
        rows.append({**row, "fraction_left": eaten_row["fraction_left"], "confidence": "confirmed",
                     **{k: eaten_row[k] for k in intake.NUTRIENTS}})
    return {"items": rows, "intake": {k: v for k, v in totals.items() if k != "items"}}
