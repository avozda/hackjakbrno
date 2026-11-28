"""Eaten energy/protein with an interval, and the low-intake risk rule. Pure arithmetic, no model.

eaten = Σ (1 − left_i) × recipe_i, where left_i is the estimated fraction left of component i as a
point and an interval [lo, hi]. The interval is propagated by interval arithmetic (worst case:
every component at its own bound at once), i.e. conservative, not a statistical CI; with one
dominant component (risotto = 76 % of the lunch energy) the two are close anyway.

Components may be `menu.MealComponent` (kj, bilkoviny_g), `menu.Component` / tray recipes
(energy_kj, protein_g) or plain dicts with either set of keys.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

KJ_KEYS = ("kj", "energy_kj")
PROTEIN_KEYS = ("bilkoviny_g", "protein_g")

RISK_THRESHOLD = 0.5  # share of the portion's energy eaten; at or below = low intake
RISK_WINDOW = 3  # last evaluated meals considered
RISK_MIN_HITS = 2  # low meals among them that raise the alarm

RIZIKO, NEJISTE, OK, MALO_DAT = "riziko", "nejiste", "ok", "malo_dat"


@dataclass(frozen=True)
class Interval:
    point: float
    lo: float
    hi: float

    @property
    def width(self) -> float:
        return self.hi - self.lo


@dataclass(frozen=True)
class ComponentIntake:
    left: Interval  # fraction left
    kj: Interval  # eaten
    bilkoviny_g: Interval  # eaten


@dataclass(frozen=True)
class Intake:
    kj: Interval  # eaten energy
    bilkoviny_g: Interval  # eaten protein
    podil_porce: Interval  # eaten share of the portion's energy (0..1)
    kj_porce: float  # served energy
    bilkoviny_porce_g: float  # served protein
    items: tuple[ComponentIntake, ...]


# ---------------------------------------------------------------- estimator output (shared schema)
# Every estimator (hosted VLM, local LLM, our vision pipeline, a nurse) returns one LeftoverEstimate
# per tray component; intake takes them from anyone. confidence without lo/hi -> DEFAULT_HALF_WIDTH
# around the point (placeholder until calibrated on weighed pairs).
CONFIDENCES = ("high", "medium", "low", "unknown")
CONFIDENCE_ALIASES = {"ok": "medium", "normal": "medium", "nizka": "low", "neurceno": "unknown",
                      "vysoka": "high", "stredni": "medium", "confirmed": "high", "none": "unknown"}
DEFAULT_HALF_WIDTH = {"high": 0.10, "medium": 0.20, "low": 0.35}

ESTIMATE_JSON_SCHEMA: dict[str, Any] = {  # for structured output of any LLM
    "type": "object",
    "properties": {
        "recipe": {"type": "string", "description": "component name exactly as in the meal context"},
        "fraction_left": {"type": ["number", "null"], "minimum": 0, "maximum": 1,
                          "description": "share of the served amount still on the tray, 1 = untouched"},
        "lo": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
        "hi": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
        "confidence": {"type": "string", "enum": list(CONFIDENCES)},
        "source": {"type": "string", "description": "estimator id, e.g. gemini, local_llm, vision, nurse"},
        "note": {"type": "string"},
    },
    "required": ["recipe", "fraction_left", "confidence"],
}


@dataclass(frozen=True)
class LeftoverEstimate:
    """One component's estimated fraction left, from any estimator."""

    recipe: str
    fraction_left: float | None  # None = not measured
    lo: float | None = None
    hi: float | None = None
    confidence: str = "unknown"  # high | medium | low | unknown
    source: str = ""  # gemini | local_llm | vision | own_model | nurse | ...
    note: str = ""

    def interval(self) -> Interval:
        conf = normalize_confidence(self.confidence)
        if self.fraction_left is None or conf == "unknown" and (self.lo is None or self.hi is None):
            point = 1.0 if self.fraction_left is None else self.fraction_left
            return as_left((point, 0.0, 1.0))
        if self.lo is not None and self.hi is not None:
            return as_left((self.fraction_left, self.lo, self.hi))
        h = DEFAULT_HALF_WIDTH.get(conf, 0.5)
        return as_left((self.fraction_left, self.fraction_left - h, self.fraction_left + h))

    def to_dict(self) -> dict[str, Any]:
        return {"recipe": self.recipe, "fraction_left": self.fraction_left, "lo": self.lo, "hi": self.hi,
                "confidence": normalize_confidence(self.confidence), "source": self.source, "note": self.note}

    @classmethod
    def from_dict(cls, d: dict[str, Any], source: str = "", scale: Sequence[float] | None = None) -> LeftoverEstimate:
        """Accepts this schema and the existing shapes: Gemini ItemEstimate/combine rows (name,
        fraction_left, confidence high/medium/low) and app.vision.hints (confidence ok/nizka/neurceno).

        Never fills a value in silently: a fraction that is not a number in [0, 1] (or not on `scale`
        when given), "unknown" aside, or an unrecognised confidence raises EstimateSchemaError. The
        caller then asks again or records the item as unknown (1.0 in [0, 1])."""
        if not isinstance(d, dict):
            raise EstimateSchemaError(f"estimate must be an object, got {type(d).__name__}")
        recipe = str(d.get("recipe") or d.get("receptura") or d.get("name") or "")
        frac = _fraction(d.get("fraction_left"), scale, recipe)
        lo, hi = (_fraction(d.get(k), None, recipe, k) for k in ("lo", "hi"))
        conf_raw = d.get("confidence")
        conf = normalize_confidence(conf_raw)
        if conf_raw not in (None, "") and conf == "unknown" and str(conf_raw).strip().lower() not in (
                "unknown", *(k for k, v in CONFIDENCE_ALIASES.items() if v == "unknown")):
            raise EstimateSchemaError(f"{recipe}: confidence {conf_raw!r} not one of {CONFIDENCES}")
        return cls(recipe=recipe, fraction_left=frac, lo=lo, hi=hi, confidence=conf,
                   source=str(d.get("source") or source),
                   note=str(d.get("note") or d.get("seen_after") or d.get("method") or ""))


class EstimateSchemaError(ValueError):
    """An estimator answer that does not fit the schema (missing/extra item, value off the scale...)."""


def _fraction(v: Any, scale: Sequence[float] | None, recipe: str, field: str = "fraction_left") -> float | None:
    if v is None or (isinstance(v, str) and v.strip().lower() in (UNKNOWN, "")):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise EstimateSchemaError(f"{recipe}: {field} {v!r} is not a number") from None
    if not 0.0 <= x <= 1.0:
        raise EstimateSchemaError(f"{recipe}: {field} {x} outside 0..1")
    if scale is not None and not any(abs(x - s) < 1e-9 for s in scale):
        raise EstimateSchemaError(f"{recipe}: {field} {x} not on the scale {[_label(s) for s in scale]}")
    return x


def normalize_confidence(value: Any) -> str:
    c = str(value or "unknown").strip().lower()
    c = CONFIDENCE_ALIASES.get(c, c)
    return c if c in CONFIDENCES else "unknown"


# ---------------------------------------------------------------- per-tray response schema
# The estimator's answer is forced (where the backend can) and always validated against a schema
# built for the concrete tray: exactly its recipes, nothing more, nothing missing.
#
# Scale: steps of 0.1. Rounding to the scale then costs at most 5 percentage points of a portion,
# below the error of any estimator we have (pipeline dev MAE 7.8 %); quarter steps would cost up to
# 12.5 points, i.e. 436 kJ on the Saturday risotto (76 % of the lunch), enough to flip the 50 %
# risk rule on its own. Portion packs only 0 / 0.5 / 1 (unopened, partly used, empty): a photo
# cannot see finer inside a pack. "unknown" is always allowed: better than a made-up number.
#
# Only keywords that every backend's docs show are used (objects, required, string enums,
# additionalProperties false; checked 28. 11. in the Ollama, vLLM, Gemini and OpenAI docs): the
# fraction is a STRING enum ("0".."1", "unknown") because numeric enums are not documented for all of
# them. Anything a backend does not enforce, parse_estimates() rejects.
SCALE = tuple(round(i / 10, 1) for i in range(11))
PACK_SCALE = (0.0, 0.5, 1.0)
UNKNOWN = "unknown"
ANSWER_CONFIDENCES = ("high", "medium", "low")
# Challenge categories for the per-component summary; our finer kategorie map onto them.
ZADANI_KATEGORIE = ("polevka", "maso", "priloha", "zelenina", "smisene", "ostatni")
KATEGORIE_ZADANI = {"polevka": "polevka", "maso": "maso", "priloha": "priloha", "zelenina": "zelenina",
                    "smisene": "smisene", "pecivo": "priloha", "omacka": "priloha", "ovoce": "zelenina",
                    "balene": "ostatni", "napoj": "ostatni"}
SEEN_AFTER_HINT = "what is visible of this item in the AFTER photo, max 12 words, before you give the number"


def _label(x: float) -> str:
    return f"{x:g}"


def _attr(c: Any, key: str) -> str:
    v = c.get(key) if isinstance(c, dict) else getattr(c, key, "")
    return str(v or "")


def item_key(component: Any) -> str:
    """The key of a component in the answer: its recipe name without the kitchen's leading '*'."""
    return _name(component).lstrip("* ").strip()


def scale_for(component: Any) -> tuple[float, ...]:
    return PACK_SCALE if _attr(component, "forma") == "balene" else SCALE


def zadani_category(component: Any) -> str:
    return KATEGORIE_ZADANI.get(_attr(component, "kategorie"), "ostatni")


def estimate_schema_for(components: Sequence[Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """JSON schema of the answer for this tray: {"items": {<recipe>: {category, seen_after,
    fraction_left, confidence}}} with every recipe required and no other key. Field order is the
    decoding order of constrained backends: observation first, then the number. `extra` adds required
    top-level fields after "items" (e.g. the hosted model's same_tray; validated by the caller)."""
    keys = [item_key(c) for c in components]
    if len(set(keys)) != len(keys):
        raise ValueError(f"duplicate component names on one tray: {keys}")
    props: dict[str, Any] = {}
    for c, k in zip(components, keys, strict=True):
        props[k] = {
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": [zadani_category(c)]},
                "seen_after": {"type": "string", "description": SEEN_AFTER_HINT},
                "fraction_left": {"type": "string", "enum": [_label(s) for s in scale_for(c)] + [UNKNOWN],
                                  "description": "share of the served amount still left: 1 = untouched, "
                                                 "0 = all eaten, unknown = cannot be judged from the photos"},
                "confidence": {"type": "string", "enum": list(ANSWER_CONFIDENCES)},
            },
            "required": ["category", "seen_after", "fraction_left", "confidence"],
            "additionalProperties": False,
        }
    extra = extra or {}
    return {
        "type": "object",
        "properties": {"items": {"type": "object", "properties": props, "required": keys,
                                 "additionalProperties": False}, **extra},
        "required": ["items", *extra],
        "additionalProperties": False,
    }


def parse_estimates(components: Sequence[Any], answer: Any, source: str = "") -> list[LeftoverEstimate]:
    """Validate an answer against estimate_schema_for(components) and return one estimate per
    component, in the components' order. Raises EstimateSchemaError listing every problem."""
    if isinstance(answer, (str, bytes)):
        try:
            answer = json.loads(answer)
        except json.JSONDecodeError as e:
            raise EstimateSchemaError(f"answer is not JSON: {e}") from None
    if not isinstance(answer, dict) or not isinstance(answer.get("items"), dict):
        raise EstimateSchemaError("answer must be an object with an 'items' object")
    items: dict[str, Any] = answer["items"]
    keys = [item_key(c) for c in components]
    errors = [f"missing item: {k}" for k in keys if k not in items]
    errors += [f"item not on this tray: {k}" for k in items if k not in keys]
    out = []
    for c, k in zip(components, keys, strict=True):
        it = items.get(k)
        if it is None:
            continue
        if not isinstance(it, dict):
            errors.append(f"{k}: must be an object")
            continue
        fields = {"category", "seen_after", "fraction_left", "confidence"}
        errors += [f"{k}: missing field {f}" for f in sorted(fields - it.keys())]
        errors += [f"{k}: unexpected field {f}" for f in sorted(it.keys() - fields)]
        if "category" in it and it["category"] != zadani_category(c):
            errors.append(f"{k}: category {it['category']!r} should be {zadani_category(c)!r}")
        if "seen_after" in it and not (isinstance(it["seen_after"], str) and it["seen_after"].strip()):
            errors.append(f"{k}: seen_after must be a non-empty text")
        if it.get("confidence") not in ANSWER_CONFIDENCES:
            errors.append(f"{k}: confidence {it.get('confidence')!r} not one of {ANSWER_CONFIDENCES}")
        raw = it.get("fraction_left")
        if isinstance(raw, str) and raw not in [_label(s) for s in scale_for(c)] + [UNKNOWN]:
            errors.append(f"{k}: fraction_left {raw!r} not on the scale {[_label(s) for s in scale_for(c)]}")
            continue
        try:
            est = LeftoverEstimate.from_dict(
                {"recipe": _name(c), "fraction_left": raw, "confidence": it.get("confidence"),
                 "note": it.get("seen_after", "")}, source=source, scale=scale_for(c))
        except EstimateSchemaError as e:
            errors.append(str(e))
            continue
        out.append(est)
    if errors:
        raise EstimateSchemaError("; ".join(errors))
    return out


def unknown_estimates(components: Sequence[Any], source: str = "", note: str = "") -> list[LeftoverEstimate]:
    """'Cannot tell' for every component: 1.0 left in [0, 1], never a made-up number."""
    return [LeftoverEstimate(_name(c), None, confidence=UNKNOWN, source=source, note=note) for c in components]


def ask_validated(components: Sequence[Any], ask: Callable[[], Any], source: str = "",
                  retries: int = 1) -> tuple[list[LeftoverEstimate], list[str]]:
    """Call an estimator (ask() returns its raw answer), validate, ask again up to `retries` times;
    if it still does not fit, every component is unknown. Returns (estimates, schema errors seen)."""
    errors: list[str] = []
    for _ in range(retries + 1):
        try:
            return parse_estimates(components, ask(), source), errors
        except EstimateSchemaError as e:
            errors.append(str(e))
    return unknown_estimates(components, source, f"answer off schema: {errors[-1]}"), errors


# How each backend gets the same schema (request fragments; the schema itself is identical).
def ollama_request(schema: dict[str, Any]) -> dict[str, Any]:
    """Ollama /api/chat or /api/generate: top-level `format` takes the JSON schema."""
    return {"format": schema}


def openai_request(schema: dict[str, Any], name: str = "tray_leftovers") -> dict[str, Any]:
    """OpenAI-compatible chat/completions (OpenAI, vLLM, Ollama /v1, llama.cpp server): response_format."""
    return {"response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}}


def vllm_extra_body(schema: dict[str, Any]) -> dict[str, Any]:
    """vLLM's own field (v0.12+, replaces guided_json): extra_body={"structured_outputs": {"json": ...}}."""
    return {"structured_outputs": {"json": schema}}


def langchain_structured(model: Any, schema: dict[str, Any]) -> Any:
    """LangChain chat model (Gemini via langchain-google-genai passes a dict as response_json_schema;
    checked in the installed 4.5.3 source). Returns a runnable whose invoke() gives a dict."""
    return model.with_structured_output(schema, method="json_schema")


def summary_by_category(components: Sequence[Any], result: Intake) -> dict[str, dict[str, float]]:
    """Eaten kJ / protein (point, lo, hi) summed by challenge category (ZADANI_KATEGORIE)."""
    out: dict[str, dict[str, float]] = {}
    for c, it in zip(components, result.items, strict=True):
        s = out.setdefault(zadani_category(c), dict.fromkeys(
            ("kj", "kj_lo", "kj_hi", "bilkoviny_g", "bilkoviny_lo", "bilkoviny_hi", "kj_porce"), 0.0))
        s["kj"] += it.kj.point
        s["kj_lo"] += it.kj.lo
        s["kj_hi"] += it.kj.hi
        s["bilkoviny_g"] += it.bilkoviny_g.point
        s["bilkoviny_lo"] += it.bilkoviny_g.lo
        s["bilkoviny_hi"] += it.bilkoviny_g.hi
        s["kj_porce"] += _value(c, KJ_KEYS)
    return out


def _name(component: Any) -> str:
    for k in ("receptura", "name", "recipe"):
        v = component.get(k) if isinstance(component, dict) else getattr(component, k, None)
        if v:
            return str(v)
    return ""


def eaten_from_estimates(components: Sequence[Any], estimates: Sequence[LeftoverEstimate | dict[str, Any]]) -> Intake:
    """Like eaten(), but estimates are matched to components by recipe name (order-free); a component
    without an estimate counts as unknown (1.0 in [0, 1]). Duplicate names are matched in order."""
    pool: dict[str, list[LeftoverEstimate]] = {}
    for e in estimates:
        est = e if isinstance(e, LeftoverEstimate) else LeftoverEstimate.from_dict(e)
        pool.setdefault(est.recipe, []).append(est)
    left = [pool[n].pop(0) if pool.get(n := _name(c)) else None for c in components]
    return eaten(components, left)


def _value(component: Any, keys: Sequence[str]) -> float:
    for k in keys:
        v = component.get(k) if isinstance(component, dict) else getattr(component, k, None)
        if v is not None:
            return float(v)
    return 0.0


def _clamp(x: float) -> float:
    return min(1.0, max(0.0, x))


def as_left(value: Any) -> Interval:
    """Fraction left as an Interval. LeftoverEstimate -> its interval; float -> zero width;
    (point, lo, hi); None/garbage -> 1.0 in [0, 1]
    (unknown: assume nothing eaten, never overstate intake, but say we don't know)."""
    if isinstance(value, LeftoverEstimate):
        return value.interval()
    if isinstance(value, Interval):
        p, lo, hi = value.point, value.lo, value.hi
    elif isinstance(value, (tuple, list)) and len(value) == 3:
        p, lo, hi = value
    else:
        try:
            p = lo = hi = float(value)
        except (TypeError, ValueError):
            return Interval(1.0, 0.0, 1.0)
    try:
        p, lo, hi = _clamp(float(p)), _clamp(float(lo)), _clamp(float(hi))
    except (TypeError, ValueError):
        return Interval(1.0, 0.0, 1.0)
    lo, hi = min(lo, p, hi), max(lo, p, hi)
    return Interval(p, lo, hi)


def eaten(components: Sequence[Any], left: Sequence[Any]) -> Intake:
    """Eaten kJ, protein and share of the portion, each as point + interval."""
    if len(components) != len(left):
        raise ValueError(f"{len(components)} components but {len(left)} fractions left")
    items = []
    kj_served = prot_served = 0.0
    kj = [0.0, 0.0, 0.0]  # point, lo, hi
    prot = [0.0, 0.0, 0.0]
    for comp, raw in zip(components, left, strict=True):
        f = as_left(raw)
        k, p = _value(comp, KJ_KEYS), _value(comp, PROTEIN_KEYS)
        kj_served += k
        prot_served += p
        # eaten is largest when least is left: lo of eaten uses hi of left
        e = (1 - f.point, 1 - f.hi, 1 - f.lo)
        ck = Interval(*(k * x for x in e))
        cp = Interval(*(p * x for x in e))
        for acc, c in ((kj, ck), (prot, cp)):
            acc[0] += c.point
            acc[1] += c.lo
            acc[2] += c.hi
        items.append(ComponentIntake(f, ck, cp))
    share = Interval(*(x / kj_served for x in kj)) if kj_served else Interval(0.0, 0.0, 0.0)
    return Intake(Interval(*kj), Interval(*prot), share, kj_served, prot_served, tuple(items))


@dataclass(frozen=True)
class Risk:
    stav: str  # riziko | nejiste | ok | malo_dat
    nizke: int  # meals surely at or below the threshold
    nejiste: int  # meals whose interval straddles the threshold
    hodnoceno: int  # meals in the window
    duvod: str


def _as_share(x: Any) -> Interval:
    if isinstance(x, Intake):
        return x.podil_porce
    return as_left(x)  # same clamping/ordering; here the numbers mean "share eaten"


def risk(history: Sequence[Any], threshold: float = RISK_THRESHOLD, window: int = RISK_WINDOW,
         min_hits: int = RISK_MIN_HITS) -> Risk:
    """Low-intake rule over the patient's evaluated meals, oldest first.

    history items: Intake, share eaten as float, or (point, lo, hi). Of the last `window` meals, a
    meal is low when its whole interval is ≤ threshold and uncertain when the interval crosses it.
    riziko: ≥ min_hits surely low; nejiste: only counting uncertain meals reaches min_hits (never an
    alarm on its own); malo_dat: fewer than min_hits meals evaluated; ok otherwise."""
    recent = [_as_share(x) for x in history][-window:]
    low = sum(1 for s in recent if s.hi <= threshold)
    unsure = sum(1 for s in recent if s.lo <= threshold < s.hi)
    pct = f"{threshold:.0%}"
    if low >= min_hits:
        return Risk(RIZIKO, low, unsure, len(recent), f"{low} z {len(recent)} jídel ≤ {pct} energie porce")
    if low + unsure >= min_hits:
        return Risk(NEJISTE, low, unsure, len(recent),
                    f"{low} jistě a {unsure} možná ≤ {pct}: interval přes hranici, ověřit")
    if len(recent) < min_hits:
        return Risk(MALO_DAT, low, unsure, len(recent), f"hodnoceno {len(recent)} jídel, třeba {min_hits}")
    return Risk(OK, low, unsure, len(recent), f"{low} z {len(recent)} jídel ≤ {pct}")
