"""IRIS FHIR repository access for the api service.

IRIS is the blob store: an image is a FHIR Binary, and a DocumentReference carries its
metadata, points at "Binary/<id>" and at the Patient via `subject`. Two requests rather
than one transaction Bundle, because IRIS does not rewrite urn:uuid placeholders inside
Attachment.url.
"""

import base64
import json
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from app import config

# Identifier system for the code on the patient's wristband QR (see wristband/).
WRISTBAND_SYSTEM = "urn:stoptusinapp:wristband"
# Wristband codes are random hex; reject anything else (URLs, product barcodes) before it
# reaches a FHIR search.
WRISTBAND_CODE = re.compile(r"^[A-Za-z0-9._-]{4,128}$")

Resource = dict[str, Any]


class FhirError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=config.FHIR_BASE_URL.rstrip("/") + "/",
        auth=(config.IRIS_USERNAME, config.IRIS_PASSWORD),
        headers={"Accept": "application/fhir+json", "Content-Type": "application/fhir+json"},
        timeout=30.0,
    )


async def _create(http: httpx.AsyncClient, resource: Resource, if_none_exist: str | None = None) -> Resource:
    """POST a resource and return it as stored. `if_none_exist` = FHIR conditional create."""
    rtype = resource["resourceType"]
    headers = {"Prefer": "return=representation"}
    if if_none_exist:
        headers["If-None-Exist"] = if_none_exist
    res = await http.post(rtype, json=resource, headers=headers)
    if res.status_code not in (200, 201):
        raise FhirError(f"POST {rtype} failed: HTTP {res.status_code} {res.text[:300]}")
    if res.content:
        return res.json()
    match = re.search(rf"{rtype}/([^/]+)", res.headers.get("location", ""))
    if not match:
        raise FhirError(f"POST {rtype}: no body and no Location header")
    return {**resource, "id": match.group(1)}


def wristband_code(patient: Resource) -> str | None:
    return next(
        (i.get("value") for i in patient.get("identifier", []) if i.get("system") == WRISTBAND_SYSTEM),
        None,
    )


async def get_or_create_patient(http: httpx.AsyncClient, code: str) -> Resource:
    if not WRISTBAND_CODE.match(code):
        raise FhirError("Not a wristband code", status_code=422)
    return await _create(
        http,
        {"resourceType": "Patient", "identifier": [{"system": WRISTBAND_SYSTEM, "value": code}]},
        if_none_exist=f"identifier={WRISTBAND_SYSTEM}|{code}",
    )


async def get_patient(http: httpx.AsyncClient, patient_id: str) -> Resource | None:
    res = await http.get(f"Patient/{patient_id}")
    if res.status_code in (404, 410):
        return None
    if res.status_code != 200:
        raise FhirError(f"GET Patient/{patient_id} failed: HTTP {res.status_code}")
    return res.json()


async def store_plate_photo(
    http: httpx.AsyncClient, patient: Resource, data: bytes, content_type: str, filename: str,
    after_of: str | None = None,
) -> tuple[Resource, Resource]:
    """Store the image (Binary), then its metadata (DocumentReference). Returns both.

    `after_of`: DocumentReference id of the same tray's before-meal photo (this is the after photo).
    """
    binary = await _create(
        http,
        {"resourceType": "Binary", "contentType": content_type, "data": base64.b64encode(data).decode()},
    )
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    code = wristband_code(patient)
    document = await _create(
        http,
        {
            "resourceType": "DocumentReference",
            "status": "current",
            "subject": {
                "reference": f"Patient/{patient['id']}",
                **({"identifier": {"system": WRISTBAND_SYSTEM, "value": code}} if code else {}),
            },
            "type": {"text": "Plate photo after meal" if after_of else "Plate photo"},
            "description": "Plate photo after meal" if after_of else "Plate photo",
            **({"relatesTo": [{"code": "appends", "target": {"reference": f"DocumentReference/{after_of}"}}]}
               if after_of else {}),
            "date": now,
            "content": [
                {
                    "attachment": {
                        "contentType": content_type,
                        "url": f"Binary/{binary['id']}",
                        "size": len(data),
                        "title": filename,
                        "creation": now,
                    }
                }
            ],
        },
    )
    return binary, document


# --- Tray tag-reading jobs: one FHIR Task per stored photo ---------------------------------
# Task.status: requested -> in-progress -> completed | failed. The full result (TrayMatch)
# is in Task.output as JSON; app/api/tray.py does the work.

TASK_SYSTEM = "urn:stoptusinapp:task"
TASK_CODE = "tray-tag-reading"
TASK_ID_SYSTEM = "urn:stoptusinapp:tray-task"  # identifier value = DocumentReference id


def tray_task(patient_id: str, document_id: str) -> Resource:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "resourceType": "Task",
        "identifier": [{"system": TASK_ID_SYSTEM, "value": document_id}],
        "status": "requested",
        "intent": "order",
        "code": {"coding": [{"system": TASK_SYSTEM, "code": TASK_CODE}], "text": "Read tray tag"},
        "focus": {"reference": f"DocumentReference/{document_id}"},
        "for": {"reference": f"Patient/{patient_id}"},
        "authoredOn": now,
        "lastModified": now,
    }


# Uploads with X-Fake-AI (app/tray/fake_ai.py) carry their spec as a Task input, so a job resumed
# after an api restart is still faked.
FAKE_AI_INPUT = "fake-ai"


def with_fake_ai(task: Resource, fake: dict | None) -> Resource:
    if fake is not None:
        task["input"] = [*(task.get("input") or []),
                         {"type": {"text": FAKE_AI_INPUT}, "valueString": json.dumps(fake)}]
    return task


def fake_ai_spec(task: Resource) -> dict | None:
    for item in task.get("input") or []:
        if (item.get("type") or {}).get("text") == FAKE_AI_INPUT:
            return json.loads(item.get("valueString") or "{}")
    return None


async def create_tray_task(http: httpx.AsyncClient, patient_id: str, document_id: str,
                           fake: dict | None = None) -> Resource:
    return await _create(http, with_fake_ai(tray_task(patient_id, document_id), fake))


async def get_tray_task(http: httpx.AsyncClient, document_id: str) -> Resource | None:
    res = await http.get("Task", params={"identifier": f"{TASK_ID_SYSTEM}|{document_id}"})
    if res.status_code != 200:
        raise FhirError(f"Task search failed: HTTP {res.status_code} {res.text[:300]}")
    entries = res.json().get("entry") or []
    return entries[0]["resource"] if entries else None


# --- Leftover jobs: one Task per after-meal photo ----------------------------------------------
# Task.focus = after photo, Task.input "before-photo" = the before photo; result JSON in
# Task.output "leftovers" (+ the intake Observation). app/api/leftovers.py does the work.

LEFTOVERS_CODE = "tray-leftovers"
LEFTOVERS_ID_SYSTEM = "urn:stoptusinapp:leftovers-task"  # identifier value = after DocumentReference id
LEFTOVERS_OF_SYSTEM = "urn:stoptusinapp:leftovers-of"  # identifier value = before DocumentReference id


def leftovers_task(patient_id: str, after_doc_id: str, before_doc_id: str) -> Resource:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "resourceType": "Task",
        "identifier": [{"system": LEFTOVERS_ID_SYSTEM, "value": after_doc_id},
                       {"system": LEFTOVERS_OF_SYSTEM, "value": before_doc_id}],
        "status": "requested",
        "intent": "order",
        "code": {"coding": [{"system": TASK_SYSTEM, "code": LEFTOVERS_CODE}], "text": "Estimate leftovers"},
        "focus": {"reference": f"DocumentReference/{after_doc_id}"},
        "for": {"reference": f"Patient/{patient_id}"},
        "input": [{"type": {"text": "before-photo"},
                   "valueReference": {"reference": f"DocumentReference/{before_doc_id}"}}],
        "authoredOn": now,
        "lastModified": now,
    }


async def create_leftovers_task(http: httpx.AsyncClient, patient_id: str, after_doc_id: str,
                                before_doc_id: str, fake: dict | None = None) -> Resource:
    return await _create(http, with_fake_ai(leftovers_task(patient_id, after_doc_id, before_doc_id), fake))


async def _search(http: httpx.AsyncClient, rtype: str, params: dict) -> list[Resource]:
    res = await http.get(rtype, params=params)
    if res.status_code != 200:
        raise FhirError(f"{rtype} search failed: HTTP {res.status_code} {res.text[:300]}")
    return [e["resource"] for e in res.json().get("entry") or []]


async def get_leftovers_task(http: httpx.AsyncClient, after_doc_id: str) -> Resource | None:
    found = await _search(http, "Task", {"identifier": f"{LEFTOVERS_ID_SYSTEM}|{after_doc_id}"})
    return found[0] if found else None


async def patient_tasks(http: httpx.AsyncClient, patient_id: str, code: str) -> list[Resource]:
    """A patient's tray Tasks of one kind (TASK_CODE or LEFTOVERS_CODE), newest first."""
    found = await _search(http, "Task", {"patient": f"Patient/{patient_id}", "code": f"{TASK_SYSTEM}|{code}",
                                         "_count": 100})
    return sorted(found, key=lambda t: t.get("authoredOn") or "", reverse=True)


async def get_photo(http: httpx.AsyncClient, document_id: str) -> tuple[bytes, str] | None:
    """Image bytes + content type of a stored plate photo."""
    res = await http.get(f"DocumentReference/{document_id}")
    if res.status_code in (404, 410):
        return None
    if res.status_code != 200:
        raise FhirError(f"GET DocumentReference/{document_id} failed: HTTP {res.status_code}")
    url = res.json()["content"][0]["attachment"]["url"]
    res = await http.get(url.split("/_history")[0])
    if res.status_code != 200:
        raise FhirError(f"GET {url} failed: HTTP {res.status_code}")
    binary = res.json()
    return base64.b64decode(binary["data"]), binary.get("contentType", "image/jpeg")
