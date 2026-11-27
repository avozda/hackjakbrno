from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from app.tray import fhir_store, menu
from app.tray.tag_reader import TagReading, read_tag


@lru_cache(maxsize=1)
def _menu_dates() -> tuple[str, ...]:
    return tuple(menu.menu_dates())


@dataclass
class TrayMatch:
    tag: TagReading
    recipes: list[menu.Recipe] = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    patient_id: str | None = None
    nutrition_order_id: str | None = None
    media_id: str | None = None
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
            "fhir": {"patient": self.patient_id, "nutrition_order": self.nutrition_order_id, "media": self.media_id},
            "warnings": self.warnings,
        }


def identify_tray(image_bytes: bytes, tray_code: str | None = None, persist: bool = True,
                  backend=None) -> TrayMatch:
    tag = read_tag(image_bytes, backend=backend, known_dates=list(_menu_dates()),
                   meal_candidates=menu.meal_candidates)
    match = TrayMatch(tag=tag, warnings=list(tag.errors) + list(tag.notes))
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

    if persist and tray_code:
        s = fhir_store._session()
        patient = fhir_store.find_patient(tray_code, s)
        if patient is None:
            match.warnings.append(f"no Patient with tray code {tray_code}; nothing stored")
            return match
        match.patient_id = patient["id"]
        order = fhir_store.save_nutrition_order(patient["id"], tray_code, tag, match.recipes, match.totals, s)
        match.nutrition_order_id = order["id"]
        media = fhir_store.save_media(patient["id"], image_bytes, order["id"],
                                      f"tray {tray_code} {tag.date} {tag.meal}", s)
        match.media_id = media["id"]
    return match
