"""Our local vision pipeline as a prior for the leftover LLM (app/tray/leftovers.py, LEFTOVER_PREPROCESS=vision).

    hints = leftover_hints(before_jpeg, after_jpeg, recipes)   # one dict per recipe, or None
    prompt += prompt_block(hints)          # measurement as a prior (with_context=True: + meal context)
    crops = container_crops(before_jpeg, after_jpeg, recipes)   # close-ups of paired containers, or None
    estimates = to_estimates(hints)        # shared estimator schema (app.vision.intake)

Never raises: missing torch/weights, a bad photo or any pipeline error -> None, and the LLM runs as
without it. Unmeasured items keep fraction_left None (never 0). Photos stay on this machine.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

CONFIDENCES = ("ok", "nizka", "neurceno")
CONFIDENCE_EN = {"ok": "normal", "nizka": "low"}


def _hints_from_analysis(recipes: list[Any], res: Any) -> list[dict[str, Any]] | None:
    if len(res.components) != len(recipes):
        log.warning("vision hints: %d results for %d recipes", len(res.components), len(recipes))
        return None
    out = []
    for r, c in zip(recipes, res.components):  # pipeline keeps the components' order
        name = r["name"] if isinstance(r, dict) else r.name
        conf = c.confidence if c.confidence in CONFIDENCES else "nizka"
        left = None if c.remaining is None or conf == "neurceno" else round(min(1.0, max(0.0, float(c.remaining))), 3)
        row: dict[str, Any] = {"name": name, "fraction_left": left,
                               "confidence": "neurceno" if left is None else conf,
                               "method": str(c.method)}
        forma = getattr(c, "forma", "")
        if forma:
            row["forma"] = forma
        out.append(row)
    return out


def leftover_hints(before_jpeg: bytes, after_jpeg: bytes, recipes: list[Any]) -> list[dict[str, Any]] | None:
    """recipes: app.tray.menu.Recipe objects or their .dict() (as estimate_leftovers gets them)."""
    try:
        if not recipes:
            return None
        from app.vision import pipeline  # heavy (cv2, torch, weights) only when switched on
        from app.vision.inference_adapter import components_from_recipes

        comps = components_from_recipes(recipes)
        res = pipeline.analyze(pipeline.load_rgb(before_jpeg), pipeline.load_rgb(after_jpeg), comps)
        return _hints_from_analysis(recipes, res)
    except Exception:
        log.warning("vision hints failed", exc_info=True)
        return None


def leftover_hints_and_crops(
    before_jpeg: bytes, after_jpeg: bytes, recipes: list[Any]
) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
    """Single-pass pipeline run returning both per-item hints and paired container close-ups."""
    try:
        if not recipes:
            return None, None
        from app.vision import pipeline
        from app.vision.inference_adapter import components_from_recipes

        comps = components_from_recipes(recipes)
        before, after = pipeline.load_rgb(before_jpeg), pipeline.load_rgb(after_jpeg)
        res = pipeline.analyze(before, after, comps)
        hints = _hints_from_analysis(recipes, res)
        paired = sorted(getattr(res, "paired_boxes", None) or [], key=lambda p: -float(p.get("area", 0.0)))
        crops = [{"items": list(p["items"]),
                  "before": _crop_jpeg(before, p["before_box"]),
                  "after": _crop_jpeg(after, p["after_box"])} for p in paired[:CROP_MAX]]
        return hints, (crops or None)
    except Exception:
        log.warning("vision hints+crops failed", exc_info=True)
        return None, None


def context_block(recipes: list[Any]) -> str:
    """The kitchen meal context (app.vision.menu.context_block) for the tray's recipes, numbered as the
    leftover prompt numbers them. Light (csv only, no torch); "" when the table or a match is missing,
    or on any error, so the prompt is then exactly as without it."""
    try:
        from app.vision import menu

        names = [r if isinstance(r, str) else (r.get("name", "") if isinstance(r, dict) else r.name) for r in recipes]
        comps = menu.components_for_recipes(recipes)
        return "\n" + menu.context_block(comps, names) if any(comps) else ""
    except Exception:
        log.warning("meal context failed", exc_info=True)
        return ""


def to_estimates(hints: list[dict[str, Any]]) -> list[Any]:
    """The pipeline's hints in the shared estimator schema (app.vision.intake.LeftoverEstimate)."""
    from app.vision.intake import LeftoverEstimate

    return [LeftoverEstimate.from_dict(h, source="vision") for h in hints]


def prompt_block(hints: list[dict[str, Any]], with_context: bool = False) -> str:
    """Appended to the leftover prompt: the local measurement per item, framed as a prior only.
    with_context=True also appends the kitchen meal context for the same items (for callers whose
    prompt has none; app/tray/leftovers.py v2 puts the context into its item list instead)."""
    from app.tray.items import display_name

    lines = []
    for i, h in enumerate(hints, 1):
        if h["fraction_left"] is None:
            lines.append(f"{i}. {display_name(h['name'])}: could not be measured")
        else:
            lines.append(f"{i}. {display_name(h['name'])}: about {round(h['fraction_left'] * 100)} % left "
                         f"(local confidence: {CONFIDENCE_EN.get(h['confidence'], 'low')})")
    return f"""
Independent local measurement (an area-based image analysis that ran before you; it can be wrong,
e.g. with stacked, mashed or moved food or a changed camera angle).
Treat it only as a prior, not the answer: judge every item from the photos yourself
and override these numbers whenever the photos disagree.
{chr(10).join(lines)}
""" + (context_block([h["name"] for h in hints]) if with_context else "")


CROP_MAX_EDGE = 512
CROP_MAX = 4
CROP_PAD = 0.08  # share of the box size added on each side, so the rim stays in the close-up


def container_crops(before_jpeg: bytes, after_jpeg: bytes, recipes: list[Any]) -> list[dict[str, Any]] | None:
    """Close-ups of the containers the pipeline found AND paired between the photos, for the leftover
    LLM: [{"items": [1-based item numbers in it], "before": jpeg, "after": jpeg}], largest container
    first, at most CROP_MAX, long edge <= CROP_MAX_EDGE. Repeats the pipeline's container stages
    (detection, registration, pairing, recipe assignment) because its Analysis does not expose them;
    keep in step with pipeline.analyze. Never raises: no torch/weights, nothing paired, any error -> None."""
    try:
        if not recipes:
            return None
        from app.vision import align, containers, pipeline  # heavy, only when switched on
        from app.vision.inference_adapter import components_from_recipes

        comps = components_from_recipes(recipes)
        before, after = pipeline.load_rgb(before_jpeg), pipeline.load_rgb(after_jpeg)
        extra = pipeline._item_prompts(comps)
        cb = containers.find_containers(before, extra)
        cb += containers.free_food(before, cb)
        reg = align.register(before, after)
        det = containers.find_containers(after, extra)
        if pipeline.PAIRING == "content":
            ca, pairs, _, _ = pipeline._pair_by_content(before, after, cb, det, reg, {})
        else:
            ca, pairs, _, _ = pipeline._pair_by_position(before, after, cb, det, reg)
        by_container = pipeline._assign_to_containers(before, cb, comps)
        paired = [(ib, idx) for ib, idx in by_container.items() if idx and pairs.get(ib) is not None]
        paired.sort(key=lambda t: -cb[t[0]].area)
        out = [{"items": [j + 1 for j in sorted(idx)], "before": _crop_jpeg(before, cb[ib].box),
                "after": _crop_jpeg(after, ca[pairs[ib]].box)} for ib, idx in paired[:CROP_MAX]]
        return out or None
    except Exception:
        log.warning("container crops failed", exc_info=True)
        return None


def _crop_jpeg(img: Any, box: tuple[float, float, float, float]) -> bytes:
    import io

    from PIL import Image

    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    px, py = (x1 - x0) * CROP_PAD, (y1 - y0) * CROP_PAD
    l, t = max(0, int(x0 - px)), max(0, int(y0 - py))
    r, b = min(w, int(x1 + px + 1)), min(h, int(y1 + py + 1))
    crop = Image.fromarray(img[t:b, l:r])
    crop.thumbnail((CROP_MAX_EDGE, CROP_MAX_EDGE))
    buf = io.BytesIO()
    crop.save(buf, "JPEG", quality=88)
    return buf.getvalue()
