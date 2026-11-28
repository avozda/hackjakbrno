"""Tray results without the vision model, for end-to-end tests (the app's debug menu).

A photo uploaded with `X-Fake-AI: 1` (and ALLOW_FAKE_AI on) gets a Task input "fake-ai" (see
app/api/fhir.py). Its tag is taken from the menu instead of being read from the photo, and its
leftovers are given instead of estimated. Everything else (NutritionOrder, intake Observation,
Flag, nurse correction) runs as usual. Results are marked with model / tag source "fake-ai".

Spec (all optional): {"tag": "3/Ob/2026-11-23" (date "*": any menu day), "left": [0.5, 0, 1], "at": "<ISO time>",
"flags": ["different-tray", "unsure"]}; missing parts are random. "at" dates the intake
Observation (a simulated longer stay); "different-tray" makes same_tray false, "unsure" marks the
first item low-confidence (the nurse's "check" path).
"""

from __future__ import annotations

import random

from app.tray import fhir_store, intake, menu
from app.tray.identify import TrayMatch, _menu_dates
from app.tray.leftovers import LeftoverResult, combine
from app.tray.tag_reader import TagReading

MODEL = "fake-ai"
MEALS = ("Sn", "Ob", "Ve")
DIETS = (3, 3, 2, 9)  # diet 3 most often, like the real wards
FRACTIONS = (0.0, 0.0, 0.25, 0.5, 0.75, 1.0)


def _tag(spec: dict) -> tuple[int, str, str, list]:
    if spec.get("tag"):
        diet, meal, date = str(spec["tag"]).split("/", 2)
        if date == "*":  # any menu day with this diet and meal (a simulated stay outside the menu's dates)
            days = list(_menu_dates())
            random.shuffle(days)
            for day in days:
                recipes = menu.lookup(day, int(diet), meal)
                if recipes:
                    return int(diet), meal, day, recipes
        return int(diet), meal, date, menu.lookup(date, int(diet), meal)
    dates = list(_menu_dates())
    for _ in range(40):
        diet, meal, date = random.choice(DIETS), random.choice(MEALS), random.choice(dates)
        recipes = menu.lookup(date, diet, meal)
        if recipes:
            return diet, meal, date, recipes
    raise ValueError("fake-ai: no menu entry found")


def tray_match(spec: dict, patient_id: str | None) -> TrayMatch:
    diet, meal, date, recipes = _tag(spec)
    tag = TagReading(diet=diet, meal=meal, date=date, source=MODEL)
    match = TrayMatch(tag=tag, recipes=recipes, totals=menu.totals(recipes), patient_id=patient_id)
    if not recipes:
        tag.errors.append(f"no menu entry for diet {diet}, meal {meal}, {date}")
        match.warnings.append(tag.errors[-1])
        return match
    if patient_id:
        match.nutrition_order_id = fhir_store.save_nutrition_order(patient_id, tag, recipes, match.totals)["id"]
    return match


def leftovers_result(recipes: list, spec: dict) -> LeftoverResult:
    given = [float(x) for x in spec.get("left") or []]
    left = [given[i] if i < len(given) else random.choice(FRACTIONS) for i in range(len(recipes))]
    flags = set(spec.get("flags") or [])
    reply = {"items": [{"index": i, "fraction_left": f, "confidence": "low" if i == 1 and "unsure" in flags else "high",
                        "note": MODEL} for i, f in enumerate(left, 1)]}
    rows, warnings = combine(recipes, [reply])
    totals = intake.eaten(recipes, [r["fraction_left"] for r in rows])
    for row, eaten_row in zip(rows, totals["items"]):
        row.update({k: eaten_row[k] for k in intake.NUTRIENTS})
    return LeftoverResult(
        items=rows,
        overall_fraction_left=round(sum(left) / len(left), 3) if left else None,
        same_tray="different-tray" not in flags,
        extra_food_seen="",
        intake={k: v for k, v in totals.items() if k != "items"},
        needs_confirmation="unsure" in flags or "different-tray" in flags,
        warnings=warnings,
        model=MODEL,
    )
