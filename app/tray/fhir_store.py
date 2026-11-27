from __future__ import annotations

import requests

from app import config

ORDER_SYSTEM = "urn:fnusa:tray-meal"
DIET_SYSTEM = "urn:fnusa:diet"
MEAL_SYSTEM = "urn:fnusa:meal"
NUTRIENT_SYSTEM = "urn:fnusa:nutrient"
MEAL_NAMES = {"Sn": "snídaně", "Ob": "oběd", "Ve": "večeře", "Př": "přesnídávka", "V2": "druhá večeře"}
NUTRIENTS = [("energy_kj", "energy", "kJ"), ("protein_g", "protein", "g"),
             ("carbs_g", "carbohydrate", "g"), ("fat_g", "fat", "g")]

_HEADERS = {"Content-Type": "application/fhir+json", "Accept": "application/fhir+json"}


class FhirError(RuntimeError):
    pass


def _session() -> requests.Session:
    s = requests.Session()
    s.auth = (config.IRIS_USERNAME, config.IRIS_PASSWORD)
    s.headers.update(_HEADERS)
    return s


def _url(path: str) -> str:
    return config.FHIR_BASE_URL.rstrip("/") + "/" + path.lstrip("/")


def _check(r: requests.Response) -> dict:
    if r.status_code >= 400:
        try:
            issues = [i.get("diagnostics") or i.get("details", {}).get("text") for i in r.json().get("issue", [])]
        except Exception:
            issues = [r.text[:500]]
        raise FhirError(f"{r.request.method} {r.url} -> {r.status_code}: {issues}")
    return r.json() if r.content else {}


def _write(s, method: str, path: str, body: dict) -> dict:
    r = s.request(method, _url(path), json=body)
    data = _check(r)
    if data.get("id"):
        return data
    loc = r.headers.get("Location") or r.headers.get("Content-Location")
    if not loc:
        raise FhirError(f"{method} {path}: no body and no Location header")
    parts = loc.split("/_history")[0].rstrip("/").split("/")
    return _check(s.get(_url(f"{parts[-2]}/{parts[-1]}")))


def _search_one(s, resource: str, params: dict) -> dict | None:
    bundle = _check(s.get(_url(resource), params=params))
    entries = bundle.get("entry") or []
    return entries[0]["resource"] if entries else None


def nutrition_order(patient_id: str, tag, recipes, totals: dict) -> dict:
    # One order per patient, day and meal: re-photographing the same tray updates it.
    order_key = f"{patient_id}:{tag.date}:{tag.meal}"
    return {
        "resourceType": "NutritionOrder",
        "identifier": [{"system": ORDER_SYSTEM, "value": order_key}],
        "status": "active",
        "intent": "order",
        "patient": {"reference": f"Patient/{patient_id}"},
        "dateTime": f"{tag.date}T00:00:00Z",
        "oralDiet": {
            "type": [{"coding": [{"system": DIET_SYSTEM, "code": str(tag.diet), "display": f"dieta {tag.diet}"}],
                      "text": f"dieta {tag.diet}"}],
            "schedule": [{"event": [tag.date],
                          "code": {"coding": [{"system": MEAL_SYSTEM, "code": tag.meal}],
                                   "text": MEAL_NAMES.get(tag.meal, tag.meal)}}],
            "nutrient": [{"modifier": {"coding": [{"system": NUTRIENT_SYSTEM, "code": code}], "text": code},
                          "amount": {"value": totals[key], "unit": unit, "system": "http://unitsofmeasure.org",
                                     "code": unit}}
                         for key, code, unit in NUTRIENTS],
        },
        "note": [{"text": f"{r.meal} | {r.name} | {r.energy_kj:.2f} kJ | protein {r.protein_g:.2f} g | "
                          f"carbs {r.carbs_g:.2f} g | fat {r.fat_g:.2f} g"} for r in recipes],
    }


def save_nutrition_order(patient_id: str, tag, recipes, totals: dict, s=None) -> dict:
    s = s or _session()
    body = nutrition_order(patient_id, tag, recipes, totals)
    existing = _search_one(s, "NutritionOrder", {"identifier": f"{ORDER_SYSTEM}|{body['identifier'][0]['value']}"})
    if existing:
        body["id"] = existing["id"]
        return _write(s, "PUT", f"NutritionOrder/{existing['id']}", body)
    return _write(s, "POST", "NutritionOrder", body)


def get(resource: str, rid: str, s=None) -> dict:
    return _check((s or _session()).get(_url(f"{resource}/{rid}")))
