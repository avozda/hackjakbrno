"""The nurse's recent-patient list: the state of several patients in one call.

GET /v1/ward/patients?ids=1,2,3 (the path comes from the ward-beta experiment, kept so installed
apps keep working). Read only: newest tray Task, its leftovers Task and the low-intake Flag per
patient. Returns no wristband code: the app has it, and the code is the patient's key.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request

from app.api import fhir, leftovers, tray
from app.tray.fhir_store import FLAG_ID_SYSTEM

Resource = dict[str, Any]

router = APIRouter(prefix="/v1/ward", tags=["nurse: recent patients"])

MAX_PATIENTS = 50
PATIENT_ID = re.compile(r"[A-Za-z0-9.-]{1,64}")


def _ref_id(ref: str | None) -> str | None:
    return ref.split("/_history")[0].split("/")[-1] if ref else None


def tray_state(trays: list[Resource], lefts: list[Resource]) -> dict:
    """The newest tray of a patient as the board shows it."""
    trays = [t for t in trays if t.get("status") != "cancelled"]
    lefts = [lt for lt in lefts if lt.get("status") != "cancelled"]
    if not trays:
        return {"state": "none"}
    t = trays[0]
    view = tray.task_view(t)
    tag = (view.get("result") or {}).get("tag") or {}
    before = _ref_id(t.get("focus", {}).get("reference"))
    afters = [lt for lt in lefts if any(i.get("value") == before for i in lt.get("identifier", [])
                                        if i.get("system") == fhir.LEFTOVERS_OF_SYSTEM)]
    after = next((lt for lt in afters if lt.get("status") != "failed"), afters[0] if afters else None)
    out: dict[str, Any] = {"before_document_reference_id": before, "tray_status": view["status"],
                           "meal": tag.get("meal"), "date": tag.get("date"), "diet": tag.get("diet"),
                           "at": t.get("authoredOn")}
    if view["status"] == "failed":
        out["state"] = "failed"
        return out
    if view["status"] == "completed" and not (view.get("result") or {}).get("recipes"):
        out["state"] = "unmatched"  # tag read but not on the menu: the after photo would be refused
        return out
    if after is None:
        out["state"] = "served" if view["status"] == "completed" else "reading"
        return out
    lv = leftovers.task_view(after)
    out["after_document_reference_id"] = _ref_id(after.get("focus", {}).get("reference"))
    out["leftovers_status"] = lv["status"]
    energy = (((lv.get("result") or {}).get("intake") or {}).get("percent_eaten") or {}).get("energy")
    if energy is not None:
        out["eaten_percent"] = energy
    out["state"] = {"completed": "collected", "failed": "served"}.get(lv["status"], "estimating")
    return out


async def patient_state(http: httpx.AsyncClient, patient_id: str) -> dict:
    patient, trays, lefts, flags = await asyncio.gather(
        fhir.get_patient(http, patient_id),
        fhir.patient_tasks(http, patient_id, fhir.TASK_CODE),
        fhir.patient_tasks(http, patient_id, fhir.LEFTOVERS_CODE),
        fhir._search(http, "Flag", {"identifier": f"{FLAG_ID_SYSTEM}|{patient_id}"}))
    return {"patient_id": patient_id, "found": patient is not None, "tray": tray_state(trays, lefts),
            "low_intake": any(f.get("status") == "active" for f in flags)}


@router.get("/patients")
async def get_patients(ids: str, request: Request):
    """State of several patients at once (the nurse's recent list): ?ids=1,2,3, in that order."""
    wanted = list(dict.fromkeys(i.strip() for i in ids.split(",") if i.strip()))
    if not wanted or len(wanted) > MAX_PATIENTS or not all(PATIENT_ID.fullmatch(i) for i in wanted):
        raise HTTPException(422, f"ids: 1-{MAX_PATIENTS} comma-separated Patient ids")
    http = request.app.state.fhir
    return {"patients": await asyncio.gather(*(patient_state(http, pid) for pid in wanted))}
