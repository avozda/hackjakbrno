"""Before + after tray photo + the tray's menu items -> fraction of each item left -> eaten nutrients.

    result = estimate_leftovers(before_jpeg, after_jpeg, recipes)
    result.items[i]["fraction_left"], result.intake["eaten"]["protein_g"]

A hosted vision LLM (LEFTOVER_MODEL, Gemini by default) compares the two photos item by item.
It never sees nutrient values and does no arithmetic; app/tray/intake.py does that.

Default (LEFTOVER_PROMPT=v2): before the model, the kitchen meal context goes into the prompt per item
(form, container, planned grams, what counts as left; app.vision.menu, the original kind line where the table
lacks the item); after it, the answer is validated against a per-tray schema and asked once more, naming
the problem, if an item is missing, doubled or out of range (valid items of both answers are kept; an item
still missing takes the whole-tray estimate and goes to the nurse), the overall estimate is checked against
the item mean weighted by the kitchen's grams, food outside the menu becomes a warning, and an answer
without a single valid item raises like v1 does. One log line per estimate says how much context it had.

Switches:
    LEFTOVER_PROMPT=v1      the original prompt and answer format, without the checks above
    LEFTOVER_HINTS=check    with LEFTOVER_PREPROCESS=vision: local numbers not in the prompt, compared after
    LEFTOVER_CROPS=1        close-ups of the containers the local pipeline paired, after the two photos
"""

from __future__ import annotations

import base64
import importlib
import inspect
import json
import logging
import os
import re
import statistics
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, create_model

from app.tray import align_pair, intake
from app.tray.items import BREAD, COUNTABLE, LOOSE, SOUP, display_name, item_kind, planned_portion, planned_portion_amount
from app.tray.tag_reader import jpeg_bytes, load_image, resize_long

log = logging.getLogger(__name__)

# Samples disagreeing by more than this on an item -> ask the nurse.
MAX_SPREAD = 0.25
# v2: overall estimate vs the portion-weighted item mean; LEFTOVER_HINTS=check: model vs local measurement.
# A gap above this -> ask the nurse.
MAX_GAP = 0.30
# LEFTOVER_HINTS=hybrid: clinical-impact thresholds for escalating a model vs local disagreement.
HYBRID_MIN_KJ = 150.0
HYBRID_MIN_PROTEIN_G = 5.0
HYBRID_MIN_SHARE = 0.08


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


class ItemObservation(BaseModel):
    """LEFTOVER_PROMPT=v2: what the model saw before it gives the number (fields are generated in order)."""

    model_config = ConfigDict(extra="forbid")
    before: str = Field(description="What and how much of this item is in BEFORE, a few words")
    after: str = Field(description="What is left of it in AFTER, a few words")
    fraction_left: float = Field(ge=0, le=1, description="Share of the served amount still on the tray in AFTER, "
                                                         "0.0 (all eaten) to 1.0 (untouched), steps of 0.05")
    confidence: Literal["high", "medium", "low"]


def reply_model_v2(n: int) -> type[BaseModel]:
    """Answer schema for a tray of n items: items is an object with required keys item_1 ... item_n, so a
    schema-following model cannot skip or repeat one. Observations come before the overall number."""
    strict = ConfigDict(extra="forbid")
    keys = {f"item_{i}": (ItemObservation, ...) for i in range(1, n + 1)}
    items = create_model("TrayItems", __config__=strict, **keys)
    return create_model(
        "LeftoverReplyV2", __config__=strict,
        same_tray=(bool, LeftoverReply.model_fields["same_tray"]),
        items=(items, ...),
        overall_fraction_left=(float, Field(ge=0, le=1, description=LeftoverReply.model_fields[
            "overall_fraction_left"].description)),
        extra_food_seen=(str, LeftoverReply.model_fields["extra_food_seen"]),
    )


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
class MealContext:
    """The kitchen's meal context for the tray's items (app.vision.menu, app/vision/kontext_jidel.csv)."""

    lines: list[str | None]  # per item; None = not in the kitchen table -> today's kind line
    rules: list[str]  # what counts as left, for the forms present
    shared_plate: list[int]  # item numbers usually served together on one plate
    grams: list[float | None] = field(default_factory=list)  # per item: the kitchen's planned portion


def _meal_context(recipes: list) -> MealContext | None:
    """Pure csv lookup (no torch); the api image may lack app.vision or the table -> None, never raises."""
    try:
        menu = importlib.import_module("app.vision.menu")
        comps = menu.components_for_recipes(recipes)
        if not any(comps):
            return None
        return MealContext([menu.component_line_en(c, energy=False) if c else None for c in comps],
                           menu.rules_en(comps), [i for i, c in enumerate(comps, 1) if c and c.nadoba == "plate"],
                           [c.gramy_norma if c else None for c in comps])
    except Exception as exc:
        log.warning("meal context unavailable, the prompt goes without it: %r", exc)
        return None


def build_prompt_v2(recipes: list, context: MealContext | None = None) -> str:
    """LEFTOVER_PROMPT=v2: per item the kitchen context line (form, container, planned grams) and its rules
    where the table knows the item, today's kind line and rule where not; observations before numbers.
    Like v1 the model sees no nutrients."""
    lines, kinds = [], []
    for i, r in enumerate(recipes, 1):
        name = r["name"] if isinstance(r, dict) else r.name
        line = context.lines[i - 1] if context else None
        if line is None:
            kinds.append(item_kind(name))
            portion = planned_portion(name)
            line = (f"{display_name(name)}  [kind: {kinds[-1]}" + (f"; normal portion {portion}" if portion else "")
                    + "]")
        lines.append(f"{i}. {line}")
    rules = "\n".join(f"- {rule}" for rule in [KIND_RULES[k] for k in dict.fromkeys(kinds)]
                      + (context.rules if context else []))
    plate = context.shared_plate if context else []
    together = (f"Items {', '.join(map(str, plate))} are usually served together on one plate.\n"
                if len(plate) > 1 else "")
    return f"""You help a hospital nutrition team measure how much a patient ate.

Image 1 is the patient's tray as served (BEFORE). Image 2 is the same tray after the meal (AFTER).
The kitchen menu says the tray holds these items:
{chr(10).join(lines)}
{together}
Answer every item under its key item_<number> (item_1 ... item_{len(recipes)}), filling the fields in this order:
- before: what and how much of the item you see in BEFORE, a few words;
- after: what is left of it in AFTER, a few words;
- fraction_left: the share of the served amount still on the tray in AFTER (1.0 = untouched, 0.5 = half left,
  0.0 = completely eaten);
- confidence.

What counts as left:
{rules}

General rules:
- The AFTER photo may be taken from a slightly different angle or distance; compare amounts, not pixels.
- Items may have been moved between compartments or plates; follow the food, not the position.
- Packaging, peels, cores, bones, napkins and cutlery are not food.
- If the menu item is not visible in BEFORE (the kitchen sometimes swaps an item), judge the food that takes its
  place, set confidence "low" and say so in after.
- same_tray is false only if the photos clearly show different meals.
- overall_fraction_left: your single quick estimate for the whole tray, independent of the item list.
- Use steps of 0.05; do not round everything to quarters.
"""


CROPS_NOTE = """- The images after the first two are close-ups of single containers, BEFORE then AFTER, labelled
  with the numbers of the items inside; use them for detail, the whole tray is in images 1 and 2.
"""

CV_CROPS_NOTE = """- The images after the first two are aligned BEFORE/AFTER close-ups of individual plates or bowls
  from the tray; use them for fine detail (soup level, sauce smears, partial pieces), the whole tray is in images 1 and 2.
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


def _meal_context_with_tag(recipes: list, tag: dict | None) -> MealContext | None:
    """Apply tray-tag context (e.g. diet 2 = diet 4 dishes with substituted bread) onto _meal_context."""
    ctx = _meal_context(recipes)
    if ctx is None or not tag or str(tag.get("diet", "")).strip() != "2":
        return ctx
    try:
        menu = importlib.import_module("app.vision.menu")
        comps = menu.components_for_recipes(recipes)
    except Exception:
        return ctx
    lines = list(ctx.lines)
    swapped = False
    for i, c in enumerate(comps):
        if c is not None and c.kategorie == "pecivo" and lines[i] is not None:
            swapped = True
            lines[i] = lines[i].replace(c.prompt, "bread slices or bread roll", 1)
    rules = list(ctx.rules)
    if swapped:
        rules.append("label diet 2 uses diet 4 dishes with substituted bread (e.g. rye slices instead of rolls); "
                     "judge the actual bread served on the tray.")
    return MealContext(lines=lines, rules=rules, shared_plate=ctx.shared_plate, grams=ctx.grams)


class LlmBackend:
    """LangChain vision chat model with structured output (see app.llm.vision_model)."""

    def __init__(self, model: str | None = None, temperature: float | None = None):
        from app import config
        from app.llm import vision_model

        self.name = model or config.LEFTOVER_MODEL
        temp = config.LEFTOVER_TEMPERATURE if temperature is None else temperature
        extra = {"thinking_level": config.LEFTOVER_THINKING} if config.LEFTOVER_THINKING else {}
        self._base = vision_model(self.name, timeout=config.LEFTOVER_TIMEOUT, max_retries=1, temperature=temp,
                                  **extra)
        self._llm = self._base.with_structured_output(LeftoverReply)

    def ask(self, prompt: str, before: bytes, after: bytes, schema: type[BaseModel] | None = None,
            crops: list[dict] | None = None) -> dict:
        """schema: per-tray answer model (v2), bound for this call; an answer that fails it comes back as
        its raw JSON (or {}) for the caller's validation. crops: container close-ups after the photos."""
        from app.llm import invoke_with_retry

        def image(data: bytes) -> dict:
            return {"type": "image", "base64": base64.b64encode(data).decode(), "mime_type": "image/jpeg"}

        content = [{"type": "text", "text": "BEFORE (as served):"}, image(before),
                   {"type": "text", "text": "AFTER (after the meal):"}, image(after)]
        for crop in crops or []:
            if "items" in crop:
                label = "items " + ", ".join(map(str, crop["items"]))
            else:
                label = str(crop.get("label") or "dish")
            content += [{"type": "text", "text": f"Close-up of {label}, BEFORE:"}, image(crop["before"]),
                        {"type": "text", "text": f"Close-up of {label}, AFTER:"}, image(crop["after"])]
        message = {"role": "user", "content": [*content, {"type": "text", "text": prompt}]}
        if schema is not None:
            # include_raw: a reply that fails the schema (Gemini does not guarantee it) lands in parsing_error
            out = invoke_with_retry(self._base.with_structured_output(schema, include_raw=True), [message]) or {}
            parsed = out.get("parsed")
            return parsed.model_dump() if isinstance(parsed, BaseModel) else _raw_json(out.get("raw"))
        reply = invoke_with_retry(self._llm, [message])
        if reply is None:
            raise RuntimeError("leftover model returned no parseable answer")
        return reply.model_dump() if isinstance(reply, BaseModel) else dict(reply)


def _prepare(image: bytes | str | Image.Image, max_edge: int) -> bytes:
    return jpeg_bytes(resize_long(load_image(image), max_edge), quality=88)


def combine(recipes: list, replies: list[dict], fallback: float | None = None) -> tuple[list[dict], list[str]]:
    """Per-item median over model replies. Returns item rows and warnings. An item no reply estimated
    takes `fallback` (v2: the model's whole-tray estimate) or counts as untouched; the nurse confirms either."""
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
        elif fallback is None:
            frac, spread = 1.0, 0.0
            warnings.append(f"model gave no estimate for '{display_name(name)}'; assumed untouched")
        else:
            frac, spread = fallback, 0.0
            warnings.append(f"model gave no estimate for '{display_name(name)}'; used the whole-tray estimate "
                            f"{fallback:.2f}")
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


def _crops(before: bytes, after: bytes, recipes: list) -> list[dict] | None:
    """LEFTOVER_CROPS=1: close-ups of the containers the local pipeline paired (app.vision.hints); else None."""
    try:
        return importlib.import_module("app.vision.hints").container_crops(before, after, recipes)
    except Exception:
        return None


def _setting(name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = os.getenv(name, "").strip().lower()
    return value if value in allowed else default


def _ask(backend, prompt: str, before: bytes, after: bytes, **extra) -> dict:
    """backend.ask with the optional schema/crops only when set and accepted, so backends with the
    3-argument ask(prompt, before, after) keep working (they get neither)."""
    extra = {k: v for k, v in extra.items() if v is not None}
    params = inspect.signature(backend.ask).parameters if extra else {}
    if not any(p.kind is p.VAR_KEYWORD for p in params.values()):
        extra = {k: v for k, v in extra.items() if k in params}
    return backend.ask(prompt, before, after, **extra)


def _raw_json(message) -> dict:
    """JSON object in a raw chat message (an answer that failed the schema), or {}."""
    content = getattr(message, "content", "")
    if isinstance(content, list):
        content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _v2_items(reply: dict, n: int) -> tuple[list[dict], list[str]]:
    """Items of a v2 reply as combine() rows (index, fraction_left, confidence, note = after) plus the
    problems: a missing, doubled, unknown or out-of-range item. Accepts the item_<i> object and, from
    backends without the schema, the v1 list."""
    raw = reply.get("items")
    if isinstance(raw, dict):
        entries = [(int(m.group(1)) if (m := re.fullmatch(r"item_(\d+)", str(k))) else -1, v) for k, v in raw.items()]
    else:
        entries = [(int(v["index"]) if isinstance(v, dict) and str(v.get("index", "")).isdigit() else -1, v)
                   for v in (raw if isinstance(raw, list) else [])]
    count = Counter(i for i, _ in entries)
    items, problems = [], []
    for i, v in entries:
        if not 1 <= i <= n or not isinstance(v, dict):
            problems.append(f"unexpected item {i if i > 0 else v!r}")
        elif count[i] > 1:
            problems.append(f"item {i} given {count[i]} times")
        elif (isinstance(v.get("fraction_left"), bool) or not isinstance(v.get("fraction_left"), (int, float))
              or not 0 <= v["fraction_left"] <= 1):
            problems.append(f"item {i}: fraction_left {v.get('fraction_left')!r} outside 0..1")
        else:
            items.append({"index": i, "fraction_left": float(v["fraction_left"]),
                          "confidence": v.get("confidence", "low"), "note": v.get("after", v.get("note", "")),
                          "before": v.get("before", "")})
    missing = [i for i in range(1, n + 1) if i not in count]
    if missing:
        problems.append("missing items " + ", ".join(map(str, missing)))
    return items, list(dict.fromkeys(problems))


RETRY_NOTE = """
Your previous answer could not be used: {problems}.
Answer again with every key item_1 ... item_{n} exactly once and each fraction_left between 0.0 and 1.0.
"""


def _ask_v2(backend, prompt: str, before: bytes, after: bytes, n: int, crops, warnings: list[str]) -> dict:
    """v2: ask with the tray's schema; a missing, doubled or out-of-range item -> ask once more, telling the
    model what was wrong. A complete second answer is used as it is. Still not complete: the valid items of
    both answers stay (the later one wins) and the rest fall to combine()'s fallback + needs_confirmation;
    no valid item at all -> RuntimeError, as v1 when the model gives no parseable answer."""
    schema = reply_model_v2(n)
    kept: dict[int, dict] = {}
    ask = prompt
    for _ in range(2):
        reply = _ask(backend, ask, before, after, schema=schema, crops=crops)
        items, problems = _v2_items(reply, n)
        if not problems:
            return {**reply, "items": items}
        kept.update({item["index"]: item for item in items})
        ask = prompt + RETRY_NOTE.format(problems="; ".join(problems), n=n)
    if not kept:
        raise RuntimeError("leftover model returned no parseable answer")
    if len(kept) < n:
        warnings.append("model answer incomplete after a retry: " + "; ".join(problems))
    else:
        warnings.append("model answer completed from two attempts")
    return {**reply, "items": [kept[i] for i in sorted(kept)]}


NO_EXTRA_FOOD = {"", "none", "no", "nothing", "n/a", "na", "-", "none seen", "no extra food"}


def _extra_food(replies: list[dict]) -> str:
    """What the replies name as food outside the menu, without the ways of saying 'nothing'."""
    seen = [str(r.get("extra_food_seen") or "").strip() for r in replies]
    return "; ".join(dict.fromkeys(s for s in seen if s.lower().rstrip(".") not in NO_EXTRA_FOOD))


def _preprocess_and_crops(before: bytes, after: bytes, recipes: list) -> tuple[list[dict] | None, str, list[dict] | None]:
    """Single-pass local vision pipeline returning both hints and paired container close-ups."""
    try:
        hints_mod = importlib.import_module("app.vision.hints")
        if hasattr(hints_mod, "leftover_hints_and_crops"):
            hints, crops = hints_mod.leftover_hints_and_crops(before, after, recipes)
            block = hints_mod.prompt_block(hints) if hints else ""
            return (hints or None), block, (crops or None)
    except Exception:
        return None, "", None
    hints, block = _preprocess(before, after, recipes)
    return hints, block, _crops(before, after, recipes)


def _check_hints(rows: list[dict], hints: list[dict]) -> list[str]:
    """LEFTOVER_HINTS=check: the local measurement stayed out of the prompt; where it and the model differ by
    more than MAX_GAP the item becomes low confidence (-> needs_confirmation). Hints follow the recipe order."""
    warnings = []
    for row, hint in zip(rows, hints):
        local = hint.get("fraction_left")
        if local is not None and row["estimated"] and abs(row["fraction_left"] - local) > MAX_GAP:
            row["confidence"] = "low"
            warnings.append(f"model and local measurement disagree on '{display_name(row['name'])}': "
                            f"model {row['fraction_left']:.2f}, local {local:.2f}")
    return warnings


def _recipe_val(recipe: Any, key: str) -> float:
    return float((recipe.get(key) if isinstance(recipe, dict) else getattr(recipe, key, 0.0)) or 0.0)


def _hybrid_hints(rows: list[dict], hints: list[dict], recipes: list) -> list[str]:
    """LEFTOVER_HINTS=hybrid: form-aware blend of VLM + local CV (heaps with confident local measurement)
    and clinical-impact-weighted disagreement escalation (kJ / protein g at stake, not a flat gap on garnish)."""
    warnings = []
    total_kj = sum(_recipe_val(r, "energy_kj") for r in recipes)
    for row, hint, rec in zip(rows, hints, recipes):
        local = hint.get("fraction_left")
        if local is None or not row["estimated"]:
            continue
        vlm_val = row["fraction_left"]
        gap = abs(vlm_val - local)
        forma = hint.get("forma", "")
        method = str(hint.get("method", ""))
        # Blend only on heaps where local CV has a narrow calibrated interval ("ok").
        if forma == "hromada" and hint.get("confidence") == "ok" and gap <= MAX_GAP:
            w_local = 0.5 if "depth" in method else 0.35
            row["fraction_left"] = round((1.0 - w_local) * vlm_val + w_local * local, 3)
        if gap > MAX_GAP:
            kj = _recipe_val(rec, "energy_kj")
            prot = _recipe_val(rec, "protein_g")
            delta_kj = gap * kj
            delta_prot = gap * prot
            impactful = (total_kj <= 0 or delta_kj >= HYBRID_MIN_KJ or delta_prot >= HYBRID_MIN_PROTEIN_G
                         or (total_kj > 0 and delta_kj / total_kj >= HYBRID_MIN_SHARE))
            if impactful:
                row["confidence"] = "low"
                warnings.append(f"model and local measurement disagree on '{display_name(row['name'])}': "
                                f"model {vlm_val:.2f}, local {local:.2f}")
    return warnings


def _quorum(run, samples: int, quorum: int | None, grace: float) -> list:
    """Run `run` `samples` times in parallel; return once `quorum` runs succeeded plus up to `grace` seconds
    for the rest, so one slow model call does not hold the whole tray. Calls still running are abandoned
    (their threads finish in the background, the answer is dropped). A failed run only counts against the
    quorum: when the quorum can no longer be reached, the first failure is raised."""
    need = min(samples, max(1, quorum or samples // 2 + 1))
    pool = ThreadPoolExecutor(max_workers=samples)
    try:
        pending = {pool.submit(run) for _ in range(samples)}
        done_ok, errors = [], []
        deadline = None
        while pending:
            timeout = None if deadline is None else max(0.0, deadline - time.monotonic())
            done, pending = wait(pending, timeout=timeout, return_when=FIRST_COMPLETED)
            if not done:  # grace period over
                break
            for f in done:
                (errors if f.exception() else done_ok).append(f)
            if len(done_ok) + len(pending) < need:
                raise errors[0].exception()
            if deadline is None and len(done_ok) >= need:
                deadline = time.monotonic() + grace
        if pending:
            log.info("leftovers: used %d of %d samples, %d still running after a %.1fs grace",
                     len(done_ok), samples, len(pending), grace)
        return [f.result() for f in done_ok]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def estimate_leftovers(before, after, recipes: list, *, backend=None, samples: int | None = None,
                       max_edge: int | None = None, tag: dict | None = None) -> LeftoverResult:
    from app import config

    if not recipes:
        raise ValueError("no menu items for this tray")
    samples = max(1, samples or config.LEFTOVER_SAMPLES)
    if backend is None:
        temp = 0.2 if (samples > 1 and "LEFTOVER_TEMPERATURE" not in os.environ) else None
        backend = LlmBackend(temperature=temp)
    edge = max_edge or config.LEFTOVER_MAX_EDGE
    b, a = _prepare(before, edge), _prepare(after, edge)
    v2 = _setting("LEFTOVER_PROMPT", "v2", ("v1", "v2")) == "v2"
    aligned = False
    if v2 and os.getenv("LEFTOVER_ALIGN", "1").strip() != "0":
        a, aligned = align_pair.align_after_to_before(b, a)
        if aligned and os.getenv("LEFTOVER_TIGHT_CROP", "1").strip() != "0":
            b, a, _ = align_pair.tight_crop_pair(b, a, max_edge=edge)
    context = (_meal_context_with_tag(recipes, tag) if tag is not None else _meal_context(recipes)) if v2 else None
    prompt = build_prompt_v2(recipes, context) if v2 else build_prompt(recipes)
    hints = None
    crops = None
    preprocess = os.getenv("LEFTOVER_PREPROCESS", "").strip().lower() == "vision"
    hints_mode = _setting("LEFTOVER_HINTS", "prompt", ("prompt", "check", "hybrid"))
    want_crops = os.getenv("LEFTOVER_CROPS", "").strip() == "1"
    want_cv_crops = v2 and os.getenv("LEFTOVER_CV_CROPS", "").strip() == "1"
    if preprocess and want_crops:
        hints, block, crops = _preprocess_and_crops(b, a, recipes)
        prompt += "" if hints_mode in ("check", "hybrid") else block
    else:
        if preprocess:
            hints, block = _preprocess(b, a, recipes)
            prompt += "" if hints_mode in ("check", "hybrid") else block
        if want_crops:
            crops = _crops(b, a, recipes)
    if not crops and want_cv_crops and aligned:
        crops = align_pair.opencv_container_crops(b, a)
    if crops:
        prompt += CROPS_NOTE if any("items" in c for c in crops) else CV_CROPS_NOTE

    t0 = time.time()
    retried: list[str] = []

    def _run_sample() -> tuple[dict, list[str]]:
        sample_retried: list[str] = []
        if v2:
            return _ask_v2(backend, prompt, b, a, len(recipes), crops, sample_retried), sample_retried
        return _ask(backend, prompt, b, a, crops=crops), sample_retried

    if samples == 1:
        reply, sample_retried = _run_sample()
        replies = [reply]
        retried.extend(sample_retried)
    else:
        results = _quorum(_run_sample, samples, config.LEFTOVER_QUORUM, config.LEFTOVER_GRACE)
        replies = [r for r, _ in results]
        for _, sample_retried in results:
            retried.extend(sample_retried)
    overall = [intake.clamp_fraction(r["overall_fraction_left"]) for r in replies
               if r.get("overall_fraction_left") is not None]
    # v2: an item the model left out takes its whole-tray estimate, a better guess than "untouched"
    rows, warnings = combine(recipes, replies, fallback=round(statistics.median(overall), 3) if v2 and overall else None)
    warnings[:0] = list(dict.fromkeys(retried))
    if preprocess and hints is None:
        warnings.append("local vision preprocessing unavailable")
    if hints_mode == "check" and hints:
        warnings += _check_hints(rows, hints)
    elif hints_mode == "hybrid" and hints:
        warnings += _hybrid_hints(rows, hints, recipes)
    if want_crops and not crops:
        warnings.append("container close-ups unavailable")

    same_tray = sum(bool(r.get("same_tray", True)) for r in replies) * 2 > len(replies) - 1  # majority (ties: same)
    extra = "; ".join(dict.fromkeys(r.get("extra_food_seen", "").strip() for r in replies if r.get("extra_food_seen")))

    if not same_tray:
        warnings.append("BEFORE and AFTER look like different trays")
    if v2 and _extra_food(replies):  # the menu may not match the tray; how often models fill this is not measured
        warnings.append("food in the photos that is not on the menu: " + _extra_food(replies))
    low = [display_name(r["name"]) for r in rows if r["confidence"] == "low"]
    if low:
        warnings.append("low confidence: " + ", ".join(low))
    unsteady = [display_name(r["name"]) for r in rows if r["spread"] > MAX_SPREAD]
    if unsteady:
        warnings.append("estimates disagree between samples: " + ", ".join(unsteady))
    inconsistent = False
    # weights: the kitchen's grams where the context table has the item, else the portion in the recipe name
    grams = [*(context.grams if context else []), *[None] * len(rows)]
    weights = [g or (r.get("portion") or {}).get("amount") for g, r in zip(grams, rows)]
    fill_missing_portions(rows, grams)
    if v2 and overall and all(weights):  # an item without a known portion: no fair weighting, skip
        item_mean = sum(w * r["fraction_left"] for w, r in zip(weights, rows)) / sum(weights)
        inconsistent = abs(statistics.median(overall) - item_mean) > MAX_GAP
        if inconsistent:
            warnings.append(f"overall estimate {statistics.median(overall):.2f} disagrees with the portion-weighted "
                            f"item mean {item_mean:.2f}")

    totals = intake.eaten(recipes, [r["fraction_left"] for r in rows])
    for row, eaten_row in zip(rows, totals["items"]):
        row.update({k: eaten_row[k] for k in intake.NUTRIENTS})  # eaten amounts per item
    needs_confirmation = bool(not same_tray or low or unsteady or inconsistent
                              or any(not r["estimated"] for r in rows))
    log.info("leftovers: prompt %s, meal context %s/%d items, %d warning(s), needs_confirmation=%s",
             "v2" if v2 else "v1", sum(bool(line) for line in context.lines) if context else 0, len(rows),
             len(warnings), needs_confirmation)
    return LeftoverResult(
        items=rows,
        overall_fraction_left=round(statistics.median(overall), 3) if overall else None,
        same_tray=same_tray,
        extra_food_seen=extra,
        intake={k: v for k, v in totals.items() if k != "items"},
        needs_confirmation=needs_confirmation,
        warnings=warnings,
        model=getattr(backend, "name", type(backend).__name__),
        samples=len(replies),
        seconds=round(time.time() - t0, 1),
        raw=replies,
        preprocess=hints,
    )


def fill_missing_portions(rows: list[dict], grams: list) -> None:
    """Items whose name and the portion table give no weight (fruit, flora packs) take the kitchen
    context's planned grams, so the nurse can correct them in grams too. Known portions stay as they are."""
    for row, g in zip(rows, grams):
        if not row.get("portion") and g:
            row["portion"] = {"amount": float(round(g)), "unit": "g"}


def with_portions(items: list[dict]) -> list[dict]:
    """Stored item rows with missing portions filled (name first, then the kitchen context), so
    estimates saved before portions existed can be corrected in grams as well."""
    rows = [{**r, "portion": r.get("portion") or planned_portion_amount(r.get("name", ""))} for r in items]
    if any(not r["portion"] for r in rows):
        context = _meal_context([r.get("name", "") for r in rows])
        if context:
            fill_missing_portions(rows, context.grams)
    return rows


def recompute(recipes: list, items: list[dict], fractions_left: list[float]) -> dict[str, Any]:
    """Nurse correction: new fractions for the same items -> updated item rows + intake."""
    totals = intake.eaten(recipes, fractions_left)
    rows = []
    for row, eaten_row in zip(items, totals["items"]):
        rows.append({**row, "fraction_left": eaten_row["fraction_left"], "confidence": "confirmed",
                     **{k: eaten_row[k] for k in intake.NUTRIENTS}})
    return {"items": rows, "intake": {k: v for k, v in totals.items() if k != "items"}}
