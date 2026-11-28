"""QUARANTINE (ward-beta): wards, rooms and beds, and which patient lies where.

Experimental, additive only. Nothing outside this module depends on it; remove the
`include_router` line in main.py and run `app/scripts/purge_ward_beta.py` to drop it and its data.

FHIR model:
- Location ward (physicalType wa) > room (ro) > bed (bd), linked by `partOf`. Identifier
  `urn:stoptusinapp:location|<code>`, e.g. `INT2-12-B`. A bed QR sticker would carry that code.
- Encounter (in-progress) = a patient lying in a bed. Moving or discharging finishes it.
- A tray photo taken through `POST /v1/ward/beds/{bed}/photos` puts the bed and the Encounter on
  the tray Task (`Task.location`, `Task.encounter`), so the address travels with the tray: the
  after photo links to the before photo, and `GET /v1/ward/photos/{id}/address` reads it back.
- Every resource created here carries meta.tag `urn:stoptusinapp:quarantine|ward-beta`.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Request, UploadFile
from pydantic import BaseModel

from app.api import fhir, leftovers, tray
from app.tray.fhir_store import FLAG_ID_SYSTEM

log = logging.getLogger("api.ward")

Resource = dict[str, Any]

QUARANTINE_SYSTEM = "urn:stoptusinapp:quarantine"
QUARANTINE_CODE = "ward-beta"
QUARANTINE_TAG = {"system": QUARANTINE_SYSTEM, "code": QUARANTINE_CODE, "display": "experimental, safe to delete"}
QUARANTINE_SEARCH = f"{QUARANTINE_SYSTEM}|{QUARANTINE_CODE}"
LOCATION_SYSTEM = "urn:stoptusinapp:location"
PHYSICAL_TYPE_SYSTEM = "http://terminology.hl7.org/CodeSystem/location-physical-type"
ENCOUNTER_CLASS = {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "IMP",
                   "display": "inpatient encounter"}
CODE = re.compile(r"^[A-Za-z0-9]{1,16}$")
LOCATION_CODE = re.compile(r"^[A-Za-z0-9]{1,16}(-[A-Za-z0-9]{1,16}){0,2}$")

DEMO_LAYOUT = {"ward": "INT2", "name": "II. interní klinika",
               "rooms": [{"code": str(n), "beds": ["A", "B", "C"] if n % 2 else ["A", "B"]} for n in range(11, 15)]}

router = APIRouter(prefix="/v1/ward", tags=["quarantine: ward-beta"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ref_id(ref: str | None) -> str | None:
    return ref.split("/_history")[0].split("/")[-1] if ref else None


def _code(resource: Resource) -> str | None:
    return next((i.get("value") for i in resource.get("identifier", []) if i.get("system") == LOCATION_SYSTEM), None)


def _kind(location: Resource) -> str | None:
    return next((c.get("code") for c in (location.get("physicalType") or {}).get("coding", [])), None)


# --- Locations ---------------------------------------------------------------------------------


def location(code: str, name: str, kind: str, part_of: str | None = None) -> Resource:
    return {
        "resourceType": "Location",
        "meta": {"tag": [QUARANTINE_TAG]},
        "identifier": [{"system": LOCATION_SYSTEM, "value": code}],
        "status": "active",
        "name": name,
        "mode": "instance",
        "physicalType": {"coding": [{"system": PHYSICAL_TYPE_SYSTEM, "code": kind}]},
        **({"partOf": {"reference": f"Location/{part_of}"}} if part_of else {}),
    }


async def _ensure_location(http: httpx.AsyncClient, code: str, name: str, kind: str,
                           part_of: str | None = None) -> Resource:
    return await fhir._create(http, location(code, name, kind, part_of),
                              if_none_exist=f"identifier={LOCATION_SYSTEM}|{code}")


async def ensure_layout(http: httpx.AsyncClient, layout: dict) -> list[Resource]:
    """Create the ward, its rooms and beds if missing (idempotent). Returns all of them."""
    ward_code = layout["ward"]
    ward = await _ensure_location(http, ward_code, layout.get("name") or ward_code, "wa")
    made = [ward]
    for room in layout["rooms"]:
        room_code = f"{ward_code}-{room['code']}"
        r = await _ensure_location(http, room_code, f"Pokoj {room['code']}", "ro", ward["id"])
        made.append(r)
        for bed in room["beds"]:
            made.append(await _ensure_location(http, f"{room_code}-{bed}", f"Pokoj {room['code']} · lůžko {bed}",
                                               "bd", r["id"]))
    return made


async def search_all(http: httpx.AsyncClient, rtype: str, params: dict) -> list[Resource]:
    """Every page of a FHIR search (follows the bundle's next links)."""
    out: list[Resource] = []
    res = await http.get(rtype, params=params)
    while True:
        if res.status_code != 200:
            raise fhir.FhirError(f"{rtype} search failed: HTTP {res.status_code} {res.text[:300]}")
        bundle = res.json()
        out += [e["resource"] for e in bundle.get("entry") or []]
        nxt = next((link["url"] for link in bundle.get("link") or [] if link.get("relation") == "next"), None)
        if not nxt:
            return out
        res = await http.get(nxt)


async def all_locations(http: httpx.AsyncClient) -> list[Resource]:
    return await search_all(http, "Location", {"_tag": QUARANTINE_SEARCH, "_count": 500})


async def get_bed(http: httpx.AsyncClient, code: str) -> Resource | None:
    if not LOCATION_CODE.match(code):
        return None
    found = await fhir._search(http, "Location", {"identifier": f"{LOCATION_SYSTEM}|{code}", "_tag": QUARANTINE_SEARCH})
    return next((loc for loc in found if _kind(loc) == "bd"), None)


def address(bed: Resource) -> dict:
    """What a nurse reads: `12B`, `Pokoj 12 · lůžko B`, plus the codes."""
    code = _code(bed) or ""
    parts = code.split("-")
    return {"bed_code": code, "location_id": bed.get("id"), "label": bed.get("name"),
            "short": "".join(parts[1:]) if len(parts) == 3 else code}


# --- Encounters: patient in bed ----------------------------------------------------------------


def encounter(patient_id: str, bed: Resource) -> Resource:
    return {
        "resourceType": "Encounter",
        "meta": {"tag": [QUARANTINE_TAG]},
        "status": "in-progress",
        "class": ENCOUNTER_CLASS,
        "subject": {"reference": f"Patient/{patient_id}"},
        "location": [{"location": {"reference": f"Location/{bed['id']}", "display": bed.get("name")},
                      "status": "active", "period": {"start": _now()}}],
        "period": {"start": _now()},
    }


async def active_encounters(http: httpx.AsyncClient, **params) -> list[Resource]:
    """In-progress stays, newest first (so every caller picks the same one if two ever overlap)."""
    found = await search_all(http, "Encounter", {"_tag": QUARANTINE_SEARCH, "status": "in-progress",
                                                 "_count": 500, **params})
    return sorted(found, key=lambda e: (e.get("period") or {}).get("start") or "", reverse=True)


def bed_of(enc: Resource) -> str | None:
    for loc in enc.get("location") or []:
        if loc.get("status", "active") == "active":
            return _ref_id(loc.get("location", {}).get("reference"))
    return None


async def _finish(http: httpx.AsyncClient, enc: Resource) -> None:
    now = _now()
    body = {**enc, "status": "finished", "period": {**(enc.get("period") or {}), "end": now},
            "location": [{**loc, "status": "completed", "period": {**(loc.get("period") or {}), "end": now}}
                         for loc in enc.get("location") or []], "meta": {"tag": [QUARANTINE_TAG]}}
    res = await http.put(f"Encounter/{enc['id']}", json=body)
    if res.status_code not in (200, 201):
        raise fhir.FhirError(f"PUT Encounter/{enc['id']} failed: HTTP {res.status_code} {res.text[:300]}")


_assign_lock = asyncio.Lock()  # one api process on Railway: two nurses scanning at once can't double-book a bed


async def assign(http: httpx.AsyncClient, bed: Resource, patient_id: str) -> Resource:
    """Put the patient in the bed: ends their previous stay and whoever lay in this bed."""
    async with _assign_lock:
        return await _assign(http, bed, patient_id)


async def _assign(http: httpx.AsyncClient, bed: Resource, patient_id: str) -> Resource:
    current = await active_encounters(http, location=f"Location/{bed['id']}")
    if any(e.get("subject", {}).get("reference") == f"Patient/{patient_id}" for e in current):
        return next(e for e in current if e["subject"]["reference"] == f"Patient/{patient_id}")
    theirs = await active_encounters(http, subject=f"Patient/{patient_id}")
    for enc in {e["id"]: e for e in current + theirs}.values():
        await _finish(http, enc)
    return await fhir._create(http, encounter(patient_id, bed))


async def discharge(http: httpx.AsyncClient, bed: Resource) -> int:
    current = await active_encounters(http, location=f"Location/{bed['id']}")
    for enc in current:
        await _finish(http, enc)
    return len(current)


# --- Board -------------------------------------------------------------------------------------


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


async def _occupant(http: httpx.AsyncClient, patient_id: str) -> dict:
    patient, trays, lefts, flags = await asyncio.gather(
        fhir.get_patient(http, patient_id),
        fhir.patient_tasks(http, patient_id, fhir.TASK_CODE),
        fhir.patient_tasks(http, patient_id, fhir.LEFTOVERS_CODE),
        fhir._search(http, "Flag", {"identifier": f"{FLAG_ID_SYSTEM}|{patient_id}"}))
    return {"patient_id": patient_id, "code": fhir.wristband_code(patient) if patient else None,
            "found": patient is not None, "tray": tray_state(trays, lefts),
            "low_intake": any(f.get("status") == "active" for f in flags)}


async def board(http: httpx.AsyncClient, ward_code: str) -> dict | None:
    locs = await all_locations(http)
    ward = next((loc for loc in locs if _kind(loc) == "wa" and _code(loc) == ward_code), None)
    if ward is None:
        return None
    children: dict[str, list[Resource]] = {}
    for loc in locs:
        children.setdefault(_ref_id((loc.get("partOf") or {}).get("reference")) or "", []).append(loc)
    by_bed = {bed_of(e): e for e in await active_encounters(http)}
    rooms = sorted(children.get(ward["id"], []), key=lambda r: _code(r) or "")
    beds = {r["id"]: sorted(children.get(r["id"], []), key=lambda b: _code(b) or "") for r in rooms}
    occupied = [(b["id"], _ref_id(by_bed[b["id"]]["subject"]["reference"]))
                for bs in beds.values() for b in bs if b["id"] in by_bed]
    occupants = dict(zip([bid for bid, _ in occupied],
                         await asyncio.gather(*(_occupant(http, pid) for _, pid in occupied))))
    return {"ward": ward_code, "name": ward.get("name"), "rooms": [
        {"code": _code(r), "name": r.get("name"),
         "beds": [{**address(b), "encounter_id": (by_bed.get(b["id"]) or {}).get("id"),
                   "occupant": occupants.get(b["id"])} for b in beds[r["id"]]]}
        for r in rooms]}


# --- HTTP --------------------------------------------------------------------------------------


class RoomIn(BaseModel):
    code: str
    beds: list[str]


class LayoutIn(BaseModel):
    ward: str
    name: str | None = None
    rooms: list[RoomIn]


class AssignIn(BaseModel):
    patient_id: str


def _http(request: Request) -> httpx.AsyncClient:
    return request.app.state.fhir


async def _bed_or_404(http, bed_code: str) -> Resource:
    bed = await get_bed(http, bed_code)
    if bed is None:
        raise HTTPException(404, f"No bed {bed_code}")
    return bed


@router.put("/layout")
async def put_layout(body: LayoutIn, request: Request):
    """Create a ward with rooms and beds (idempotent; existing ones are kept)."""
    for c in [body.ward, *(r.code for r in body.rooms), *(b for r in body.rooms for b in r.beds)]:
        if not CODE.match(c):
            raise HTTPException(422, f"Codes are 1-16 letters/digits, got {c!r}")
    made = await ensure_layout(_http(request), body.model_dump())
    return {"ward": body.ward, "locations": len(made)}


@router.post("/demo")
async def demo_layout(request: Request):
    """The demo ward INT2: rooms 11-14, two or three beds each."""
    made = await ensure_layout(_http(request), DEMO_LAYOUT)
    return {"ward": DEMO_LAYOUT["ward"], "locations": len(made)}


@router.get("/wards/{ward_code}/board")
async def get_board(ward_code: str, request: Request):
    """Rooms > beds > who lies there and the state of their newest tray."""
    out = await board(_http(request), ward_code)
    if out is None:
        raise HTTPException(404, f"No ward {ward_code}")
    return out


@router.get("/beds/{bed_code}")
async def get_bed_info(bed_code: str, request: Request):
    """A bed's address and occupant; also what a bed QR sticker would resolve to."""
    http = _http(request)
    bed = await _bed_or_404(http, bed_code)
    current = await active_encounters(http, location=f"Location/{bed['id']}")
    occupant = await _occupant(http, _ref_id(current[0]["subject"]["reference"])) if current else None
    return {**address(bed), "encounter_id": current[0]["id"] if current else None, "occupant": occupant}


@router.put("/beds/{bed_code}/patient")
async def put_bed_patient(bed_code: str, body: AssignIn, request: Request):
    """Patient (from a wristband scan) lies in this bed now."""
    http = _http(request)
    bed = await _bed_or_404(http, bed_code)
    if await fhir.get_patient(http, body.patient_id) is None:
        raise HTTPException(404, f"Patient/{body.patient_id} not found")
    enc = await assign(http, bed, body.patient_id)
    log.info("Patient/%s -> bed %s (Encounter/%s)", body.patient_id, bed_code, enc["id"])
    return {**address(bed), "encounter_id": enc["id"], "patient_id": body.patient_id}


@router.delete("/beds/{bed_code}/patient")
async def delete_bed_patient(bed_code: str, request: Request):
    """Bed is free (discharge or transfer)."""
    http = _http(request)
    return {"finished": await discharge(http, await _bed_or_404(http, bed_code))}


MAX_PATIENTS = 50


@router.get("/patients")
async def get_patients(ids: str, request: Request):
    """State of several patients at once (the nurse's recent list): ?ids=1,2,3, in that order."""
    wanted = list(dict.fromkeys(i.strip() for i in ids.split(",") if i.strip()))
    if not wanted or len(wanted) > MAX_PATIENTS or not all(re.fullmatch(r"[A-Za-z0-9.-]{1,64}", i) for i in wanted):
        raise HTTPException(422, f"ids: 1-{MAX_PATIENTS} comma-separated Patient ids")
    http = _http(request)
    return {"patients": await asyncio.gather(*(_occupant(http, pid) for pid in wanted))}


@router.get("/patients/{patient_id}/bed")
async def get_patient_bed(patient_id: str, request: Request):
    """Where the patient lies now, or nulls."""
    http = _http(request)
    current = await active_encounters(http, subject=f"Patient/{patient_id}")
    bed_id = bed_of(current[0]) if current else None
    if not bed_id:
        return {"bed_code": None, "encounter_id": None}
    res = await http.get(f"Location/{bed_id}")
    if res.status_code != 200:
        return {"bed_code": None, "encounter_id": current[0]["id"]}
    return {**address(res.json()), "encounter_id": current[0]["id"]}


@router.post("/beds/{bed_code}/photos", status_code=201)
async def upload_bed_photo(bed_code: str, request: Request, background: BackgroundTasks,
                           file: UploadFile = File(...)):
    """Before-meal tray photo for whoever lies in the bed; the tray Task carries the bed."""
    from app.api import main

    http = _http(request)
    bed = await _bed_or_404(http, bed_code)
    current = await active_encounters(http, location=f"Location/{bed['id']}")
    if not current:
        raise HTTPException(409, f"Nobody lies in bed {bed_code}; scan the wristband first")
    enc = current[0]
    patient_id = _ref_id(enc["subject"]["reference"])
    data, content_type = await main.read_photo(file)
    patient = await fhir.get_patient(http, patient_id)
    if patient is None:
        raise HTTPException(404, f"Patient/{patient_id} not found")
    binary, document = await fhir.store_plate_photo(http, patient, data, content_type, file.filename or "plate.jpg")
    fake = main.fake_ai(request)
    task = fhir.with_fake_ai(fhir.tray_task(patient_id, document["id"]), fake)
    task["location"] = {"reference": f"Location/{bed['id']}", "display": bed.get("name")}
    task["encounter"] = {"reference": f"Encounter/{enc['id']}"}
    task = await fhir._create(http, task)
    background.add_task(tray.process_task, task["id"])
    log.info("bed %s: DocumentReference/%s, Task/%s", bed_code, document["id"], task["id"])
    return {"patient_id": patient_id, "document_reference_id": document["id"], "binary_id": binary["id"],
            "content_type": content_type, "size": len(data), "created_at": _now(),
            "tray": tray.task_view(task), "address": address(bed)}


@router.get("/photos/{document_reference_id}/address")
async def photo_address(document_reference_id: str, request: Request):
    """The bed a tray belongs to, from its before or after photo id (what a tray QR would show)."""
    http = _http(request)
    task = await fhir.get_tray_task(http, document_reference_id)
    if task is None:
        after = await fhir.get_leftovers_task(http, document_reference_id)
        before = leftovers.before_doc_id(after) if after else None
        task = await fhir.get_tray_task(http, before) if before else None
    if task is None:
        raise HTTPException(404, f"No tray for DocumentReference/{document_reference_id}")
    bed_id = _ref_id((task.get("location") or {}).get("reference"))
    source = "tray"
    if not bed_id:  # uploaded outside the ward view (patient app, nurse scan): the patient's bed now
        patient_ref = (task.get("for") or {}).get("reference")
        current = await active_encounters(http, subject=patient_ref) if patient_ref else []
        bed_id = bed_of(current[0]) if current else None
        source = "current-bed"
    if not bed_id:
        return {"bed_code": None, "label": None, "source": None}
    res = await http.get(f"Location/{bed_id}")
    if res.status_code != 200:
        return {"bed_code": None, "label": (task.get("location") or {}).get("display"), "source": source}
    return {**address(res.json()), "source": source}
