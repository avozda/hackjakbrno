"""Our local vision pipeline as a prior for the leftover LLM (app/tray/leftovers.py, LEFTOVER_PREPROCESS=vision).

    hints = leftover_hints(before_jpeg, after_jpeg, recipes)   # one dict per recipe, or None
    prompt += prompt_block(hints)

Never raises: missing torch/weights, a bad photo or any pipeline error -> None, and the LLM runs as
without it. Unmeasured items keep fraction_left None (never 0). Photos stay on this machine.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

CONFIDENCES = ("ok", "nizka", "neurceno")
CONFIDENCE_EN = {"ok": "normal", "nizka": "low"}


def leftover_hints(before_jpeg: bytes, after_jpeg: bytes, recipes: list[Any]) -> list[dict[str, Any]] | None:
    """recipes: app.tray.menu.Recipe objects or their .dict() (as estimate_leftovers gets them)."""
    try:
        if not recipes:
            return None
        from app.vision import pipeline  # heavy (cv2, torch, weights) only when switched on
        from app.vision.inference_adapter import components_from_recipes

        comps = components_from_recipes(recipes)
        res = pipeline.analyze(pipeline.load_rgb(before_jpeg), pipeline.load_rgb(after_jpeg), comps)
        if len(res.components) != len(comps):
            log.warning("vision hints: %d results for %d recipes", len(res.components), len(comps))
            return None
        out = []
        for r, c in zip(recipes, res.components):  # pipeline keeps the components' order
            name = r["name"] if isinstance(r, dict) else r.name
            conf = c.confidence if c.confidence in CONFIDENCES else "nizka"
            left = None if c.remaining is None or conf == "neurceno" else round(min(1.0, max(0.0, float(c.remaining))), 3)
            out.append({"name": name, "fraction_left": left, "confidence": "neurceno" if left is None else conf,
                        "method": str(c.method)})
        return out
    except Exception:
        log.warning("vision hints failed", exc_info=True)
        return None


def prompt_block(hints: list[dict[str, Any]]) -> str:
    """Appended to the leftover prompt: the local measurement per item, framed as a prior only."""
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
"""
