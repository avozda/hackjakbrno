"""IRIS FHIR repository access for the api service.

IRIS is the blob store: an image is a FHIR Binary, and a DocumentReference carries its
metadata, points at "Binary/<id>" and at the Patient via `subject`. Two requests rather
than one transaction Bundle, because IRIS does not rewrite urn:uuid placeholders inside
Attachment.url.
"""

import base64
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
    http: httpx.AsyncClient, patient: Resource, data: bytes, content_type: str, filename: str
) -> tuple[Resource, Resource]:
    """Store the image (Binary), then its metadata (DocumentReference). Returns both."""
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
            "type": {"text": "Plate photo"},
            "description": "Plate photo",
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


async def create_tray_task(http: httpx.AsyncClient, patient_id: str, document_id: str) -> Resource:
    return await _create(http, tray_task(patient_id, document_id))


async def get_tray_task(http: httpx.AsyncClient, document_id: str) -> Resource | None:
    res = await http.get("Task", params={"identifier": f"{TASK_ID_SYSTEM}|{document_id}"})
    if res.status_code != 200:
        raise FhirError(f"Task search failed: HTTP {res.status_code} {res.text[:300]}")
    entries = res.json().get("entry") or []
    return entries[0]["resource"] if entries else None
