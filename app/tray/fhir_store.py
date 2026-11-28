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

_HEADERS = {
    "Content-Type": "application/fhir+json",
    "Accept": "application/fhir+json",
    "Prefer": "return=representation",
}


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


def _search(s, resource: str, params: dict) -> list[dict]:
    bundle = _check(s.get(_url(resource), params=params))
    return [e["resource"] for e in bundle.get("entry") or []]


def _search_one(s, resource: str, params: dict) -> dict | None:
    entries = _search(s, resource, params)
    return entries[0] if entries else None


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


# --- Meal intake (leftover estimate) as an Observation -----------------------------------------
OBS_SYSTEM = "urn:stoptusinapp:observation"
OBS_CODE = "meal-intake"
INTAKE_ID_SYSTEM = "urn:stoptusinapp:meal-intake"  # identifier value = after-photo DocumentReference id
ITEM_SYSTEM = "urn:stoptusinapp:item-fraction-left"
INTERP_SYSTEM = "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation"
FLAG_ID_SYSTEM = "urn:stoptusinapp:low-intake-flag"  # identifier value = Patient id
FLAG_CATEGORY_SYSTEM = "http://terminology.hl7.org/CodeSystem/flag-category"
FLAG_CODE_SYSTEM = "urn:stoptusinapp:flag"
FLAG_CODE = "low-meal-intake"
LOW_INTAKE_PERCENT = 50  # a meal at or below this share of served energy counts as low
LOW_INTAKE_MEALS = 2  # ... this many of the last 3 meals -> active FHIR Flag
_UCUM = "http://unitsofmeasure.org"


def _quantity(value, unit: str) -> dict:
    return {"value": value, "unit": unit, "system": _UCUM, "code": unit}


def _interpretation(energy_pct: float | None) -> list[dict] | None:
    if energy_pct is None:
        return None
    if energy_pct <= LOW_INTAKE_PERCENT:
        return [{"coding": [{"system": INTERP_SYSTEM, "code": "L", "display": "Low"}],
                 "text": f"Low meal intake (<= {LOW_INTAKE_PERCENT}% of served energy)"}]
    return [{"coding": [{"system": INTERP_SYSTEM, "code": "N", "display": "Normal"}],
             "text": "Normal meal intake"}]


def intake_observation(patient_id: str, after_doc_id: str, before_doc_id: str, leftovers: dict,
                       tag: dict | None = None, nutrition_order_id: str | None = None,
                       confirmed: bool = False, effective_datetime: str | None = None) -> dict:
    """Observation of what a patient ate from one tray. `leftovers` is LeftoverResult.dict()."""
    eaten = leftovers["intake"]["eaten"]
    pct = leftovers["intake"]["percent_eaten"]
    components = [
        {"code": {"coding": [{"system": NUTRIENT_SYSTEM, "code": f"{code}-eaten"}], "text": f"{code} eaten"},
         "valueQuantity": _quantity(eaten[key], unit)}
        for key, code, unit in NUTRIENTS
    ]
    for code, value in (("energy-percent-eaten", pct.get("energy")), ("protein-percent-eaten", pct.get("protein"))):
        if value is not None:
            components.append({"code": {"coding": [{"system": NUTRIENT_SYSTEM, "code": code}], "text": code},
                               "valueQuantity": _quantity(value, "%")})
    for item in leftovers["items"]:
        components.append({"code": {"coding": [{"system": ITEM_SYSTEM, "code": str(item["index"])}],
                                    "text": item["name"]},
                           "valueQuantity": _quantity(item["fraction_left"], "1")})
    meal = (tag or {}).get("meal")
    method = "nurse-confirmed" if confirmed else f"photo-ai:{leftovers.get('model', '')}"
    energy_pct = pct.get("energy")
    obs = {
        "resourceType": "Observation",
        "identifier": [{"system": INTAKE_ID_SYSTEM, "value": after_doc_id}],
        "status": "final" if confirmed else "preliminary",
        "category": [{"coding": [{"system": OBS_SYSTEM, "code": "nutrition", "display": "Nutrition"}],
                      "text": "nutrition"}],
        "code": {"coding": [{"system": OBS_SYSTEM, "code": OBS_CODE}], "text": "Meal intake from tray photos"},
        "subject": {"reference": f"Patient/{patient_id}"},
        "effectiveDateTime": effective_datetime or _now(),
        "valueQuantity": _quantity(energy_pct if energy_pct is not None else 0, "%"),
        "method": {"text": method},
        "derivedFrom": [{"reference": f"DocumentReference/{before_doc_id}"},
                        {"reference": f"DocumentReference/{after_doc_id}"}],
        "component": components,
    }
    interp = _interpretation(energy_pct)
    if interp:
        obs["interpretation"] = interp
    if meal:
        obs["note"] = [{"text": f"meal {meal} {(tag or {}).get('date', '')}".strip()}]
    if nutrition_order_id:
        obs["basedOn"] = [{"reference": f"NutritionOrder/{nutrition_order_id}"}]
    return obs


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_intake_observation(body: dict, s=None) -> dict:
    """Create or update (same after photo) the intake Observation.

    Preserves the original effectiveDateTime on update so confirming an older meal does not
    shift it into today's daily total or reorder the sliding 3-meal alert window.
    """
    s = s or _session()
    existing = _search_one(s, "Observation", {"identifier": f"{INTAKE_ID_SYSTEM}|{body['identifier'][0]['value']}"})
    if existing:
        body = {**body, "id": existing["id"]}
        if existing.get("effectiveDateTime"):
            body["effectiveDateTime"] = existing["effectiveDateTime"]
        if body["status"] == "final" and existing.get("status") in ("preliminary", "final", "amended"):
            body["status"] = "amended" if existing.get("status") in ("final", "amended") else "final"
        return _write(s, "PUT", f"Observation/{existing['id']}", body)
    return _write(s, "POST", "Observation", body)


def latest_patient_diet(patient_id: str, s=None) -> tuple[int, str] | None:
    """Return (diet, YYYY-MM-DD) from the patient's newest NutritionOrder, or None."""
    s = s or _session()
    orders = _search(s, "NutritionOrder", {"patient": f"Patient/{patient_id}", "_count": 20})
    orders.sort(key=lambda o: o.get("dateTime") or "", reverse=True)
    for o in orders:
        dt = (o.get("dateTime") or "")[:10]
        types = (o.get("oralDiet") or {}).get("type") or []
        for t in types:
            for c in t.get("coding") or []:
                if c.get("system") == DIET_SYSTEM and c.get("code"):
                    try:
                        return int(c["code"]), dt
                    except ValueError:
                        continue
    return None


def intake_observations(patient_id: str, s=None, count: int = 100) -> list[dict]:
    s = s or _session()
    return _search(s, "Observation", {
        "patient": f"Patient/{patient_id}", "code": f"{OBS_SYSTEM}|{OBS_CODE}", "_count": count})


# --- Low-intake clinical alert as a FHIR Flag -------------------------------------------------


def low_intake_flag(patient_id: str, active: bool, reason: str | None = None,
                    existing: dict | None = None) -> dict:
    """FHIR Flag representing the patient's low meal intake / malnutrition risk alert."""
    now = _now()
    start = ((existing or {}).get("period") or {}).get("start") or now
    period: dict[str, str] = {"start": start}
    if not active:
        period["end"] = now
    text = reason or f"Low meal intake: {LOW_INTAKE_MEALS} of last 3 meals <= {LOW_INTAKE_PERCENT}% of served energy"
    flag: dict = {
        "resourceType": "Flag",
        "identifier": [{"system": FLAG_ID_SYSTEM, "value": patient_id}],
        "status": "active" if active else "inactive",
        "category": [{"coding": [{"system": FLAG_CATEGORY_SYSTEM, "code": "clinical", "display": "Clinical"}],
                      "text": "Clinical"}],
        "code": {"coding": [{"system": FLAG_CODE_SYSTEM, "code": FLAG_CODE, "display": "Low meal intake"}],
                 "text": text},
        "subject": {"reference": f"Patient/{patient_id}"},
        "period": period,
    }
    if existing and existing.get("id"):
        flag["id"] = existing["id"]
    return flag


def get_low_intake_flag(patient_id: str, s=None) -> dict | None:
    s = s or _session()
    return _search_one(s, "Flag", {"identifier": f"{FLAG_ID_SYSTEM}|{patient_id}"})


def sync_low_intake_flag(patient_id: str, active: bool, reason: str | None = None, s=None) -> dict | None:
    """Create/activate or deactivate the patient's canonical low-intake FHIR Flag."""
    s = s or _session()
    existing = get_low_intake_flag(patient_id, s)
    if not active and (not existing or existing.get("status") == "inactive"):
        return existing
    body = low_intake_flag(patient_id, active=active, reason=reason, existing=existing)
    if existing and existing.get("id"):
        return _write(s, "PUT", f"Flag/{existing['id']}", body)
    return _write(s, "POST", "Flag", body)
