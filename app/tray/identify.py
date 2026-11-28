from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.tray import fhir_store, menu
from app.tray.tag_reader import FALLBACK_NOTES, TagReading, normalise_meal, read_tag, validate


_dates: tuple[str, ...] = ()
_dates_at: float = 0.0
_DATES_TTL_S = 300.0


def _menu_dates() -> tuple[str, ...]:
    # Cached for 5 minutes once non-empty: picks up newly loaded menus without restarting the api.
    global _dates, _dates_at
    now = time.monotonic()
    if not _dates or (now - _dates_at) > _DATES_TTL_S:
        _dates = tuple(menu.menu_dates())
        _dates_at = now
    return _dates


@dataclass
class TrayMatch:
    tag: TagReading
    recipes: list[menu.Recipe] = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    patient_id: str | None = None
    nutrition_order_id: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.tag.valid and not self.tag.needs_confirmation and bool(self.recipes)

    def dict(self) -> dict:
        return {
            "ok": self.ok,
            "needs_confirmation": self.tag.needs_confirmation or not self.tag.valid,
            "tag": self.tag.dict(),
            "recipes": [r.dict() for r in self.recipes],
            "totals": self.totals,
            "fhir": {"patient": self.patient_id, "nutrition_order": self.nutrition_order_id},
            "warnings": self.warnings,
        }


def identify_tray(image_bytes: bytes, patient_id: str | None = None, persist: bool = True,
                  backend=None) -> TrayMatch:
    """Read the tray tag, look the meal up on the menu and (with a patient) save a NutritionOrder.

    The photo itself is already in IRIS (Binary + DocumentReference, stored by the api).
    """
    tag = read_tag(image_bytes, backend=backend, known_dates=list(_menu_dates()),
                   meal_candidates=menu.meal_candidates)
    match = TrayMatch(tag=tag, patient_id=patient_id, warnings=list(tag.errors) + [n for n in tag.notes if n not in FALLBACK_NOTES])
    if not tag.valid:
        match.warnings.append("tag not read reliably; needs manual confirmation")
        return match

    match.recipes = menu.lookup(tag.date, tag.diet, tag.meal)
    match.totals = menu.totals(match.recipes)
    if not match.recipes:
        match.warnings.append(f"no menu entry for diet {tag.diet}, meal {tag.meal}, {tag.date}")
        return match
    if tag.needs_confirmation:
        match.warnings.append("tag and plate disagree; needs manual confirmation, nothing stored")
        return match

    if persist and patient_id:
        order = fhir_store.save_nutrition_order(patient_id, tag, match.recipes, match.totals)
        match.nutrition_order_id = order["id"]
    return match


def confirm_tray(date: str, diet: int, meal: str, patient_id: str | None = None,
                 persist: bool = True) -> TrayMatch:
    """Manual nurse confirmation/override when the paper tag was unreadable or disagreed with the plate."""
    meal_code = normalise_meal(meal) or meal.strip()
    tag = TagReading(diet=int(diet), meal=meal_code, date=date.strip(), source="manual")
    errs = validate(tag, known_dates=None)
    if errs:
        raise ValueError("; ".join(errs))
    recipes = menu.lookup(tag.date, tag.diet, tag.meal)
    if not recipes:
        raise ValueError(f"no menu entry for diet {tag.diet}, meal {tag.meal}, {tag.date}")
    totals = menu.totals(recipes)
    match = TrayMatch(tag=tag, recipes=recipes, totals=totals, patient_id=patient_id)
    if persist and patient_id:
        order = fhir_store.save_nutrition_order(patient_id, tag, recipes, totals)
        match.nutrition_order_id = order["id"]
    return match
