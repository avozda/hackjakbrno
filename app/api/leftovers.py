"""Background leftover estimation for an after-meal photo (runs in the api's threadpool).

The api stores the after photo (linked to the before photo) and a FHIR Task, then schedules
`process_task`. That loads both photos and the before photo's tray match (menu items) from IRIS,
asks the vision model what fraction of each item is left, computes eaten nutrients, stores an
intake Observation and writes the outcome into the Task. The app polls GET /v1/photos/{id}/leftovers.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.api.fhir import LEFTOVERS_CODE, LEFTOVERS_ID_SYSTEM, LEFTOVERS_OF_SYSTEM, TASK_ID_SYSTEM, TASK_SYSTEM, fake_ai_spec
from app.api.tray import _photo_bytes, _ref_id, _save
from app.tray import fake_ai, fhir_store, leftovers

log = logging.getLogger("api.leftovers")

Resource = dict[str, Any]
LOW_INTAKE_PERCENT = fhir_store.LOW_INTAKE_PERCENT
LOW_INTAKE_MEALS = fhir_store.LOW_INTAKE_MEALS


def _sync_patient_flag(patient_id: str, s) -> dict | None:
    """Evaluate the 2-of-3 low-intake rule from stored Observations and sync the FHIR Flag."""
    try:
        obs = fhir_store.intake_observations(patient_id, s)
        summary = intake_summary(obs)
        return fhir_store.sync_low_intake_flag(patient_id, active=summary["low_intake"],
                                               reason=summary["rule"], s=s)
    except Exception:
        log.warning("could not sync low-intake Flag for Patient/%s", patient_id, exc_info=True)
        return None


def output(task: Resource, name: str) -> Any:
    for o in task.get("output") or []:
        if o.get("type", {}).get("text") == name:
            return json.loads(o["valueString"]) if "valueString" in o else o.get("valueReference")
    return None


def before_doc_id(task: Resource) -> str | None:
    for i in task.get("input") or []:
        if i.get("type", {}).get("text") == "before-photo":
            return _ref_id(i["valueReference"]["reference"], "DocumentReference")
    return None


def tray_match_for(s, before_id: str) -> dict:
    """The before photo's tray match (menu items etc.), or raise if it isn't usable."""
    task = fhir_store._search_one(s, "Task", {"identifier": f"{TASK_ID_SYSTEM}|{before_id}"})
    if not task:
        raise RuntimeError(f"no tray job for before photo DocumentReference/{before_id}")
    match = output(task, "tray-match")
    if task.get("status") != "completed" or not match:
        raise RuntimeError(f"before photo DocumentReference/{before_id} has no tray match yet")
    if not match.get("recipes"):
        raise RuntimeError("before photo was not matched to menu items")
    return match


def process_task(task_id: str, backend=None) -> None:
    """Run one leftovers Task to completion. Never raises: failures end up in the Task."""
    s = fhir_store._session()
    try:
        task = fhir_store.get("Task", task_id, s)
    except Exception:
        log.exception("Task/%s: cannot load", task_id)
        return
    if task.get("status") in ("completed", "failed", "cancelled"):
        return
    try:
        task = _save(s, task, "in-progress")
        after_id = _ref_id(task["focus"]["reference"], "DocumentReference")
        before_id = before_doc_id(task)
        patient_id = _ref_id(task["for"]["reference"], "Patient")
        match = tray_match_for(s, before_id)
        fake = fake_ai_spec(task)
        if fake is not None:
            result = fake_ai.leftovers_result(match["recipes"], fake)
        else:
            result = leftovers.estimate_leftovers(_photo_bytes(s, before_id), _photo_bytes(s, after_id),
                                                  match["recipes"], backend=backend, tag=match.get("tag"))
        data = result.dict()
        obs = fhir_store.save_intake_observation(fhir_store.intake_observation(
            patient_id, after_id, before_id, data, tag=match.get("tag"),
            nutrition_order_id=(match.get("fhir") or {}).get("nutrition_order"), at=(fake or {}).get("at")), s)
        flag = _sync_patient_flag(patient_id, s)
        data["fhir"] = {"observation": obs["id"], **({"flag": flag["id"]} if flag and flag.get("id") else {})}
        _save(s, task, "completed", output=[
            {"type": {"text": "leftovers"}, "valueString": json.dumps(data, ensure_ascii=False)},
            {"type": {"text": "intake-observation"}, "valueReference": {"reference": f"Observation/{obs['id']}"}},
        ], businessStatus={"text": "needs_confirmation" if result.needs_confirmation else "ok"})
        log.info("Task/%s done: energy eaten %s%%, protein %s%% (%.1fs, %s)", task_id,
                 result.intake["percent_eaten"]["energy"], result.intake["percent_eaten"]["protein"],
                 result.seconds, result.model)
    except Exception as e:
        log.exception("Task/%s failed", task_id)
        try:
            _save(s, task, "failed", statusReason={"text": str(e)[:500]}, businessStatus={"text": "error"})
        except Exception:
            log.exception("Task/%s: could not record the failure", task_id)


def correct(after_id: str, fractions_left: list[float]) -> dict:
    """Nurse-confirmed fractions: recompute intake, update the Task result and the Observation."""
    s = fhir_store._session()
    task = fhir_store._search_one(s, "Task", {"identifier": f"{LEFTOVERS_ID_SYSTEM}|{after_id}"})
    if not task:
        raise LookupError(f"no leftovers job for DocumentReference/{after_id}")
    data = output(task, "leftovers")
    if task.get("status") != "completed" or not data:
        raise ValueError("leftovers not estimated yet")
    if len(fractions_left) != len(data["items"]):
        raise ValueError(f"expected {len(data['items'])} fractions, got {len(fractions_left)}")
    before_id = before_doc_id(task)
    match = tray_match_for(s, before_id)
    # Preserve the original model prediction before applying nurse corrections (audit / active learning).
    data.setdefault("model_items", [dict(item) for item in data["items"]])
    if "intake" in data:
        data.setdefault("model_intake", dict(data["intake"]))
    data.update(leftovers.recompute(match["recipes"], data["items"], fractions_left))
    data["needs_confirmation"] = False
    data["confirmed"] = True
    patient_id = _ref_id(task["for"]["reference"], "Patient")
    obs = fhir_store.save_intake_observation(fhir_store.intake_observation(
        patient_id, after_id, before_id, data, tag=match.get("tag"),
        nutrition_order_id=(match.get("fhir") or {}).get("nutrition_order"), confirmed=True), s)
    flag = _sync_patient_flag(patient_id, s)
    data["fhir"] = {"observation": obs["id"], **({"flag": flag["id"]} if flag and flag.get("id") else {})}
    outputs = [o for o in task.get("output") or [] if o.get("type", {}).get("text") != "leftovers"]
    outputs.insert(0, {"type": {"text": "leftovers"}, "valueString": json.dumps(data, ensure_ascii=False)})
    _save(s, task, "completed", output=outputs, businessStatus={"text": "confirmed"})
    return data


def discard(after_id: str, retake_before: bool = False) -> dict:
    """Throw away an after photo taken of the wrong tray (or paired with the wrong before photo).

    The leftovers Task and its intake Observation become cancelled, so the meal no longer counts
    and the tray waits for an after photo again. `retake_before`: the before photo was the wrong one,
    so its tray Task is cancelled as well and a new before photo starts over."""
    s = fhir_store._session()
    task = fhir_store._search_one(s, "Task", {"identifier": f"{LEFTOVERS_ID_SYSTEM}|{after_id}"})
    if not task:
        raise LookupError(f"no leftovers job for DocumentReference/{after_id}")
    if task.get("status") in ("requested", "in-progress"):
        raise ValueError("leftovers are still being estimated")
    reason = {"text": "before photo retaken" if retake_before else "after photo retaken"}
    if task.get("status") != "cancelled":
        _save(s, task, "cancelled", statusReason=reason)
    obs_ref = output(task, "intake-observation")
    if obs_ref:
        obs = fhir_store.get("Observation", _ref_id(obs_ref["reference"], "Observation"), s)
        if obs.get("status") != "cancelled":
            fhir_store._write(s, "PUT", f"Observation/{obs['id']}",
                              {k: v for k, v in obs.items() if k != "meta"} | {"status": "cancelled"})
    before_id = before_doc_id(task)
    if retake_before and before_id:
        before_task = fhir_store._search_one(s, "Task", {"identifier": f"{TASK_ID_SYSTEM}|{before_id}"})
        if before_task and before_task.get("status") != "cancelled":
            _save(s, before_task, "cancelled", statusReason=reason)
    patient_id = _ref_id(task["for"]["reference"], "Patient")
    _sync_patient_flag(patient_id, s)
    return {"after_document_reference_id": after_id, "before_document_reference_id": before_id,
            "before_cancelled": bool(retake_before and before_id)}


def unfinished_task_ids() -> list[str]:
    s = fhir_store._session()
    bundle = fhir_store._check(s.get(fhir_store._url("Task"), params={
        "code": f"{TASK_SYSTEM}|{LEFTOVERS_CODE}", "status": "requested,in-progress", "_count": 100}))
    return [e["resource"]["id"] for e in bundle.get("entry") or []]


def task_view(task: Resource) -> dict:
    """What GET /v1/photos/{id}/leftovers returns."""
    out: dict[str, Any] = {"status": task.get("status"), "task_id": task.get("id"),
                           "updated_at": task.get("lastModified")}
    data = output(task, "leftovers")
    if data:
        if data.get("items"):
            data = {**data, "items": leftovers.with_portions(data["items"])}
        out["result"] = data
    if task.get("status") == "failed":
        out["error"] = (task.get("statusReason") or {}).get("text")
    return out


def pick_open_tray(tray_tasks: list[Resource], leftover_tasks: list[Resource]) -> Resource | None:
    """Newest completed, menu-matched before-photo Task that has no after photo yet."""
    done = {i["value"] for t in leftover_tasks for i in t.get("identifier", [])
            if i.get("system") == LEFTOVERS_OF_SYSTEM and t.get("status") not in ("failed", "cancelled")}
    for t in tray_tasks:  # newest first
        doc = _ref_id(t.get("focus", {}).get("reference"), "DocumentReference")
        match = output(t, "tray-match")
        if t.get("status") == "completed" and match and match.get("recipes") and doc not in done:
            return t
    return None


def _component(obs: Resource, code: str) -> float | None:
    for c in obs.get("component") or []:
        if any(cd.get("code") == code for cd in c.get("code", {}).get("coding", [])):
            return c.get("valueQuantity", {}).get("value")
    return None


def intake_summary(observations: list[Resource], flag: Resource | None = None) -> dict:
    """Per-day totals and the low-intake flag from a patient's intake Observations."""
    obs = sorted((o for o in observations if o.get("status") != "cancelled"),
                 key=lambda o: o.get("effectiveDateTime") or "")
    days: dict[str, dict] = {}
    meals = []
    for o in obs:
        day = (o.get("effectiveDateTime") or "")[:10]
        d = days.setdefault(day, {"date": day, "meals": 0, "energy_kj": 0.0, "protein_g": 0.0})
        d["meals"] += 1
        d["energy_kj"] = round(d["energy_kj"] + (_component(o, "energy-eaten") or 0), 1)
        d["protein_g"] = round(d["protein_g"] + (_component(o, "protein-eaten") or 0), 1)
        photos = [r.get("reference", "").split("/")[-1] for r in o.get("derivedFrom") or []]
        note = ((o.get("note") or [{}])[0].get("text") or "").split()
        meals.append({"at": o.get("effectiveDateTime"), "observation": o.get("id"), "status": o.get("status"),
                      "energy_percent": _component(o, "energy-percent-eaten"),
                      "protein_percent": _component(o, "protein-percent-eaten"),
                      # links the nurse needs to open the estimate for review (photos: before, after)
                      "before_document_reference_id": photos[0] if len(photos) > 0 else None,
                      "after_document_reference_id": photos[1] if len(photos) > 1 else None,
                      "meal": note[1] if len(note) > 1 and note[0] == "meal" else None})
    last = meals[-3:]
    low = sum(1 for m in last if m["energy_percent"] is not None and m["energy_percent"] <= LOW_INTAKE_PERCENT)
    out = {"days": list(days.values()), "recent_meals": last[::-1], "meals": meals[::-1][:30],
           "low_intake": low >= LOW_INTAKE_MEALS,
           "rule": f"{LOW_INTAKE_MEALS} of the last 3 meals at or below {LOW_INTAKE_PERCENT}% of served energy"}
    if flag is not None:
        out["fhir_flag"] = {
            "id": flag.get("id"),
            "status": flag.get("status"),
            "period": flag.get("period"),
        }
    return out

