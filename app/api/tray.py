"""Background tray-tag reading for a stored photo (runs in the api's threadpool).

The api stores the photo (Binary + DocumentReference) and a FHIR Task, then schedules
`process_task`. That reads the image back from IRIS, runs the tag reader (model on Modal, or
local Ollama in dev), looks the meal up on the menu, saves a NutritionOrder and writes the
outcome into the Task. The app polls the Task through GET /v1/photos/{id}/tray.
"""

from __future__ import annotations

import base64
import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.api.fhir import TASK_CODE, TASK_SYSTEM, fake_ai_spec
from app.tray import fake_ai, fhir_store
from app.tray.identify import identify_tray

log = logging.getLogger("api.tray")

Resource = dict[str, Any]


def _ref_id(ref: str | None, rtype: str) -> str | None:
    if not ref:
        return None
    parts = ref.split("/_history")[0].split("/")
    return parts[-1] if len(parts) >= 2 and parts[-2] == rtype else None


def _save(s, task: Resource, status: str, **fields) -> Resource:
    task = {**task, **fields, "status": status,
            "lastModified": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    task.pop("meta", None)
    return fhir_store._write(s, "PUT", f"Task/{task['id']}", task)


def _photo_bytes(s, document_id: str) -> bytes:
    doc = fhir_store.get("DocumentReference", document_id, s)
    binary_id = _ref_id(doc["content"][0]["attachment"]["url"], "Binary")
    if not binary_id:
        raise RuntimeError(f"DocumentReference/{document_id} has no Binary attachment")
    binary = fhir_store.get("Binary", binary_id, s)
    return base64.b64decode(binary["data"])


def process_task(task_id: str) -> None:
    """Run one tray Task to completion. Never raises: failures end up in the Task."""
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
        document_id = _ref_id(task["focus"]["reference"], "DocumentReference")
        patient_id = _ref_id(task["for"]["reference"], "Patient")
        fake = fake_ai_spec(task)
        if fake is not None:
            match = fake_ai.tray_match(fake, patient_id)
        else:
            match = identify_tray(_photo_bytes(s, document_id), patient_id=patient_id)
        result = match.dict()
        outputs = [{"type": {"text": "tray-match"}, "valueString": json.dumps(result, ensure_ascii=False)}]
        if match.nutrition_order_id:
            outputs.append({"type": {"text": "nutrition-order"},
                            "valueReference": {"reference": f"NutritionOrder/{match.nutrition_order_id}"}})
        _save(s, task, "completed", output=outputs,
              businessStatus={"text": "ok" if match.ok else "needs_confirmation"})
        log.info("Task/%s done: diet=%s meal=%s date=%s ok=%s (%.1fs)", task_id, match.tag.diet,
                 match.tag.meal, match.tag.date, match.ok, match.tag.seconds)
    except Exception as e:
        log.exception("Task/%s failed", task_id)
        try:
            _save(s, task, "failed", statusReason={"text": str(e)[:500]}, businessStatus={"text": "error"})
        except Exception:
            log.exception("Task/%s: could not record the failure", task_id)


def unfinished_task_ids() -> list[str]:
    """Tasks left requested/in-progress (e.g. the api restarted mid-job), to be re-run."""
    s = fhir_store._session()
    bundle = fhir_store._check(s.get(fhir_store._url("Task"), params={
        "code": f"{TASK_SYSTEM}|{TASK_CODE}", "status": "requested,in-progress", "_count": 100}))
    return [e["resource"]["id"] for e in bundle.get("entry") or []]


def task_view(task: Resource) -> dict:
    """What GET /v1/photos/{id}/tray returns."""
    out: dict[str, Any] = {"status": task.get("status"), "task_id": task.get("id"),
                           "updated_at": task.get("lastModified")}
    for o in task.get("output") or []:
        if o.get("type", {}).get("text") == "tray-match" and o.get("valueString"):
            out["result"] = json.loads(o["valueString"])
    if task.get("status") == "failed":
        out["error"] = (task.get("statusReason") or {}).get("text")
    return out
