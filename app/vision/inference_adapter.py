"""Adapter: the vision pipeline as an `app.inference.model.Model` (attribute `name`,
`predict(request: dict) -> dict`). Nothing in app/inference has to change to use it except
choosing it (see docs/napojeni-inference.md).

What `predict` expects in `request` (one tray = one before/after pair):

    images, one of these per phase (first match wins):
      "before_image_b64" / "after_image_b64"    JPEG/PNG as base64
      "before_path" / "after_path"              local file (tests, batch runs)
      "before_binary_id" / "after_binary_id"    FHIR Binary id; needs `fetch_image` passed to the adapter
    components, one of:
      "recipes": [{"name", "energy_kj", "protein_g", ...}]   e.g. [r.dict() for r in app.tray.menu.lookup(...)]
      "menu": {"date": "2026-11-23", "meal": "Ob", "diet": "3"}   fallback: the kitchen CSVs in this repo

Output keeps the inference service's keys (`model`, `components[{name, eaten_fraction}]`,
`confidence` 0..1) and adds the vision fields. Components the pipeline could not measure have
`eaten_fraction: null` and `confidence_label: "neurceno"`: never a number that looks like an estimate.
Tray totals cover measured components only: `complete: false` + `components_unmeasured` +
`energy_kj_unknown` / `protein_g_unknown` (served amounts missing from the sum) say so, and when
nothing was measured `energy_kj_eaten` / `energy_kcal_eaten` / `protein_g_eaten` are null.
Only one photo present -> `status: "waiting_for_pair"`, no components (recipes not needed yet).
Photos are processed in memory on this machine; nothing is sent anywhere.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from app.vision.menu import Component, classify, components as csv_components

CONFIDENCE_SCORE = {"ok": 1.0, "nizka": 0.5, "neurceno": 0.0}


def components_from_recipes(recipes: Iterable[Any]) -> list[Component]:
    """app.tray.menu.Recipe objects or their .dict() -> pipeline Components (form, container and
    SigLIP prompt derived from the recipe name, nutrients carried over)."""
    out: list[Component] = []
    for r in recipes:
        d = r if isinstance(r, dict) else r.dict()
        form, container, prompt = classify(d["name"])
        out.append(Component(
            recipe=d["name"], form=form, container=container, prompt=prompt,
            energy_kj=float(d.get("energy_kj") or 0), protein_g=float(d.get("protein_g") or 0),
            carbs_g=float(d.get("carbs_g") or 0), fat_g=float(d.get("fat_g") or 0),
        ))
    return out


class VisionModel:
    name = "vision-pipeline-v1"

    def __init__(self, fetch_image: Callable[[str], bytes] | None = None) -> None:
        self._fetch = fetch_image

    def _image(self, request: dict[str, Any], phase: str) -> bytes | None:
        if request.get(f"{phase}_image_b64"):
            return base64.b64decode(request[f"{phase}_image_b64"])
        if request.get(f"{phase}_path"):
            return Path(request[f"{phase}_path"]).read_bytes()
        if request.get(f"{phase}_binary_id"):
            if self._fetch is None:
                raise ValueError(f"{phase}_binary_id given but the adapter has no fetch_image")
            return self._fetch(request[f"{phase}_binary_id"])
        return None

    def _components(self, request: dict[str, Any]) -> list[Component]:
        if request.get("recipes"):
            return components_from_recipes(request["recipes"])
        m = request.get("menu") or {}
        if m:
            return csv_components(str(m["date"]), str(m["meal"]), str(m["diet"]))
        raise ValueError("request needs 'recipes' or 'menu' {date, meal, diet}")

    def predict(self, request: dict[str, Any]) -> dict[str, Any]:
        before, after = self._image(request, "before"), self._image(request, "after")
        if before is None or after is None:
            # checked before the menu lookup: a single-photo event may arrive without recipes
            return {"model": self.name, "status": "waiting_for_pair", "components": [], "confidence": 0.0,
                    "warnings": ["Chybí fotka " + ("před" if before is None else "po") + " jídlem."]}
        comps = self._components(request)
        if not comps:
            raise ValueError("no components for this tray (empty menu)")

        from app.vision import pipeline  # heavy imports only when a real pair arrives

        res = pipeline.analyze(pipeline.load_rgb(before), pipeline.load_rgb(after), comps)
        items = []
        for c in res.components:
            items.append({
                "name": c.recipe,
                "eaten_fraction": None if c.remaining is None else round(1 - c.remaining, 3),
                "recipe": c.recipe,
                "form": c.form,
                "remaining_fraction": None if c.remaining is None else round(c.remaining, 3),
                "energy_kj_eaten": None if c.energy_kj_eaten is None else round(c.energy_kj_eaten, 1),
                "protein_g_eaten": None if c.protein_g_eaten is None else round(c.protein_g_eaten, 2),
                "confidence_label": c.confidence,
                "method": c.method,
            })
        conf = sum(CONFIDENCE_SCORE.get(i["confidence_label"], 0.0) for i in items) / max(1, len(items))
        # The pipeline's totals add unmeasured components as 0 eaten. A tray where nothing could
        # be measured must not read as "the patient ate nothing": the totals are null then, and a
        # partly measured tray says how much served energy is missing from the sum.
        served = {k.recipe: k for k in comps}
        unmeasured = [c for c in res.components if c.remaining is None]
        unknown_kj = sum(served[c.recipe].energy_kj for c in unmeasured if c.recipe in served)
        unknown_protein = sum(served[c.recipe].protein_g for c in unmeasured if c.recipe in served)
        any_measured = len(unmeasured) < len(res.components)
        warnings = list(res.warnings)
        if unmeasured:
            n = len(unmeasured)
            what = "1 složku" if n == 1 else f"{n} složky" if n < 5 else f"{n} složek"
            warnings.append(
                f"Součet je neúplný: {what} se nepodařilo změřit, {unknown_kj:.0f} kJ z podaných "
                f"{res.energy_kj_served:.0f} kJ v něm chybí."
            )
        return {
            "model": self.name,
            "status": "done",
            "components": items,
            "confidence": round(conf, 2),
            "complete": not unmeasured,
            "components_unmeasured": len(unmeasured),
            "energy_kj_eaten": round(res.energy_kj_eaten, 1) if any_measured else None,
            "energy_kcal_eaten": round(res.energy_kj_eaten / 4.184, 1) if any_measured else None,
            "protein_g_eaten": round(res.protein_g_eaten, 2) if any_measured else None,
            "energy_kj_unknown": round(unknown_kj, 1),
            "protein_g_unknown": round(unknown_protein, 2),
            "energy_kj_served": round(res.energy_kj_served, 1),
            "protein_g_served": round(res.protein_g_served, 2),
            "warnings": warnings,
        }
