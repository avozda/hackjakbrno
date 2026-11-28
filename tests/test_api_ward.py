"""QUARANTINE (ward-beta): beds, patient <-> bed and the address on the tray, against an in-memory FHIR."""

import json

import pytest
from fastapi.testclient import TestClient

from app.api import fhir, main, tray, ward

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


class Res:
    def __init__(self, status_code: int, body: dict | None = None):
        self.status_code, self._body = status_code, body
        self.content = json.dumps(body).encode() if body is not None else b""
        self.text = self.content.decode()
        self.headers: dict = {}

    def json(self):
        return self._body


def _matches(r: dict, key: str, value: str) -> bool:
    if key in ("_count",):
        return True
    if key == "_tag":
        system, code = value.split("|")
        return any(t.get("system") == system and t.get("code") == code for t in (r.get("meta") or {}).get("tag", []))
    if key == "identifier":
        system, code = value.split("|")
        return any(i.get("system") == system and i.get("value") == code for i in r.get("identifier", []))
    if key == "status":
        return r.get("status") in value.split(",")
    if key == "location":
        return any(loc["location"]["reference"] == value for loc in r.get("location", []))
    if key in ("subject", "patient"):
        return (r.get("subject") or r.get("for") or {}).get("reference") == value
    if key == "code":
        system, code = value.split("|")
        return any(c.get("system") == system and c.get("code") == code for c in r.get("code", {}).get("coding", []))
    raise AssertionError(f"unsupported search param {key}")


class FakeFhirHttp:
    """Enough of the IRIS FHIR REST API for fhir.py and ward.py."""

    def __init__(self):
        self.db: dict[tuple[str, str], dict] = {}
        self.next_id = 100

    def add(self, resource: dict) -> dict:
        self.next_id += 1
        resource = {**resource, "id": resource.get("id") or str(self.next_id)}
        self.db[(resource["resourceType"], resource["id"])] = resource
        return resource

    def of(self, rtype: str) -> list[dict]:
        return [r for (t, _), r in self.db.items() if t == rtype]

    async def post(self, rtype, json=None, headers=None):
        cond = (headers or {}).get("If-None-Exist")
        if cond:
            key, value = cond.split("=", 1)
            found = [r for r in self.of(rtype) if _matches(r, key, value)]
            if found:
                return Res(200, found[0])
        return Res(201, self.add(json))

    async def put(self, path, json=None):
        rtype, rid = path.split("/")
        self.db[(rtype, rid)] = {**json, "id": rid}
        return Res(200, self.db[(rtype, rid)])

    async def get(self, path, params=None):
        if "/" in path:
            r = self.db.get(tuple(path.split("/")))
            return Res(200, r) if r else Res(404, {})
        found = [r for r in self.of(path) if all(_matches(r, k, str(v)) for k, v in (params or {}).items())]
        return Res(200, {"entry": [{"resource": r} for r in found]})

    async def aclose(self):
        pass


@pytest.fixture
def fake(monkeypatch):
    f = FakeFhirHttp()
    f.add({"resourceType": "Patient", "id": "p1", "identifier": [{"system": fhir.WRISTBAND_SYSTEM, "value": "aa11"}]})
    f.add({"resourceType": "Patient", "id": "p2", "identifier": [{"system": fhir.WRISTBAND_SYSTEM, "value": "bb22"}]})
    monkeypatch.setattr(fhir, "client", lambda: f)
    monkeypatch.setattr(tray, "unfinished_task_ids", lambda: [])
    monkeypatch.setattr(main.leftovers, "unfinished_task_ids", lambda: [])
    monkeypatch.setattr(tray, "process_task", lambda task_id: None)
    return f


def test_demo_layout_is_idempotent_and_tagged(fake):
    with TestClient(main.app) as c:
        first = c.post("/v1/ward/demo").json()
        second = c.post("/v1/ward/demo").json()
    assert first == second
    locations = fake.of("Location")
    assert len(locations) == first["locations"] == 1 + 4 + 10
    assert all(ward.QUARANTINE_TAG in loc["meta"]["tag"] for loc in locations)


def test_assign_moves_patient_and_frees_bed(fake):
    with TestClient(main.app) as c:
        c.post("/v1/ward/demo")
        assert c.put("/v1/ward/beds/INT2-12-A/patient", json={"patient_id": "p1"}).status_code == 200
        assert c.get("/v1/ward/patients/p1/bed").json()["short"] == "12A"
        c.put("/v1/ward/beds/INT2-12-B/patient", json={"patient_id": "p1"})
        c.put("/v1/ward/beds/INT2-12-B/patient", json={"patient_id": "p1"})  # same bed again: no-op
        assert c.get("/v1/ward/patients/p1/bed").json()["bed_code"] == "INT2-12-B"
        c.put("/v1/ward/beds/INT2-12-B/patient", json={"patient_id": "p2"})  # takes the bed over
        assert c.get("/v1/ward/patients/p1/bed").json()["bed_code"] is None
        assert c.get("/v1/ward/beds/INT2-12-B").json()["occupant"]["code"] == "bb22"
        assert c.delete("/v1/ward/beds/INT2-12-B/patient").json() == {"finished": 1}
        assert c.get("/v1/ward/beds/INT2-12-B").json()["occupant"] is None
        assert c.put("/v1/ward/beds/INT2-99-Z/patient", json={"patient_id": "p1"}).status_code == 404
        assert c.put("/v1/ward/beds/INT2-12-A/patient", json={"patient_id": "nope"}).status_code == 404
    active = [e for e in fake.of("Encounter") if e["status"] == "in-progress"]
    assert active == []
    assert all(ward.QUARANTINE_TAG in e["meta"]["tag"] for e in fake.of("Encounter"))


def test_bed_photo_puts_address_on_the_tray(fake):
    with TestClient(main.app) as c:
        c.post("/v1/ward/demo")
        assert c.post("/v1/ward/beds/INT2-11-C/photos", files={"file": ("t.jpg", JPEG)}).status_code == 409
        c.put("/v1/ward/beds/INT2-11-C/patient", json={"patient_id": "p1"})
        r = c.post("/v1/ward/beds/INT2-11-C/photos", files={"file": ("t.jpg", JPEG)})
        assert r.status_code == 201, r.text
        doc = r.json()["document_reference_id"]
        assert r.json()["address"]["short"] == "11C"
        a = c.get(f"/v1/ward/photos/{doc}/address").json()
        assert (a["label"], a["source"]) == ("Pokoj 11 · lůžko C", "tray")
        # The existing endpoints see an ordinary tray.
        assert c.get(f"/v1/photos/{doc}/tray").json()["status"] == "requested"
        board = c.get("/v1/ward/wards/INT2/board").json()
        assert c.get("/v1/ward/wards/NOPE/board").status_code == 404
    task = next(t for t in fake.of("Task"))
    assert task["for"]["reference"] == "Patient/p1"
    assert task["location"]["display"] == "Pokoj 11 · lůžko C"
    bed = next(b for room in board["rooms"] for b in room["beds"] if b["bed_code"] == "INT2-11-C")
    assert bed["occupant"]["tray"]["state"] == "reading"
    assert [r["code"] for r in board["rooms"]] == ["INT2-11", "INT2-12", "INT2-13", "INT2-14"]


def test_tray_from_patient_app_gets_the_current_bed(fake):
    with TestClient(main.app) as c:
        c.post("/v1/ward/demo")
        doc = c.post("/v1/patients/p1/photos", files={"file": ("t.jpg", JPEG)}).json()["document_reference_id"]
        assert c.get(f"/v1/ward/photos/{doc}/address").json() == {"bed_code": None, "label": None, "source": None}
        c.put("/v1/ward/beds/INT2-13-A/patient", json={"patient_id": "p1"})
        a = c.get(f"/v1/ward/photos/{doc}/address").json()
        assert (a["short"], a["source"]) == ("13A", "current-bed")
        assert c.get("/v1/ward/beds/INT2-13-A").json()["occupant"]["tray"]["state"] == "reading"


def test_tray_state_after_leftovers():
    before = {"id": "t1", "status": "completed", "focus": {"reference": "DocumentReference/d1"},
              "output": [{"type": {"text": "tray-match"},
                          "valueString": json.dumps({"tag": {"meal": "Ob", "date": "2026-11-28", "diet": 3}})}]}
    after = {"id": "t2", "status": "completed", "focus": {"reference": "DocumentReference/d2"},
             "identifier": [{"system": fhir.LEFTOVERS_OF_SYSTEM, "value": "d1"}],
             "output": [{"type": {"text": "leftovers"},
                         "valueString": json.dumps({"intake": {"percent_eaten": {"energy": 40}}})}]}
    assert ward.tray_state([], []) == {"state": "none"}
    assert ward.tray_state([before], [])["state"] == "unmatched"  # tag read, no recipes: after photo would be 409
    before["output"][0]["valueString"] = json.dumps({"tag": {"meal": "Ob", "date": "2026-11-28", "diet": 3},
                                                      "recipes": [{"name": "polévka"}]})
    assert ward.tray_state([before], [])["state"] == "served"
    failed = {**after, "id": "t3", "status": "failed", "output": []}
    assert ward.tray_state([before], [failed])["state"] == "served"  # estimate failed: collect again
    assert ward.tray_state([before], [after, failed])["state"] == "collected"
    s = ward.tray_state([before], [after])
    assert (s["state"], s["meal"], s["eaten_percent"], s["after_document_reference_id"]) == ("collected", "Ob", 40, "d2")


def test_rejects_bad_codes(fake):
    with TestClient(main.app) as c:
        assert c.put("/v1/ward/layout", json={"ward": "X Y", "rooms": []}).status_code == 422
        assert c.get("/v1/ward/beds/..%2Fetc").status_code == 404


def test_search_follows_next_links(fake):
    pages = {"Location": Res(200, {"entry": [{"resource": {"id": "1"}}], "link": [{"relation": "next", "url": "page2"}]}),
             "page2": Res(200, {"entry": [{"resource": {"id": "2"}}]})}

    class Paged:
        async def get(self, path, params=None):
            return pages[path]

    import asyncio
    assert [r["id"] for r in asyncio.run(ward.search_all(Paged(), "Location", {}))] == ["1", "2"]


def test_address_without_patient_reference_is_empty(fake):
    with TestClient(main.app) as c:
        c.post("/v1/ward/demo")
        c.put("/v1/ward/beds/INT2-12-A/patient", json={"patient_id": "p2"})
        fake.add({"resourceType": "Task", "identifier": [{"system": fhir.TASK_ID_SYSTEM, "value": "d9"}],
                  "focus": {"reference": "DocumentReference/d9"}, "status": "completed"})
        assert c.get("/v1/ward/photos/d9/address").json()["bed_code"] is None


def test_patients_list_in_order_with_state(fake):
    fake.add({"resourceType": "Flag", "status": "active",
              "identifier": [{"system": ward.FLAG_ID_SYSTEM, "value": "p2"}]})
    with TestClient(main.app) as c:
        c.post("/v1/patients/p1/photos", files={"file": ("t.jpg", JPEG)})
        r = c.get("/v1/ward/patients", params={"ids": "p2,p1,nope,p2"}).json()["patients"]
        assert c.get("/v1/ward/patients", params={"ids": "a b"}).status_code == 422
        assert c.get("/v1/ward/patients", params={"ids": ""}).status_code == 422
    assert [(p["patient_id"], p["code"], p["found"], p["low_intake"]) for p in r] == [
        ("p2", "bb22", True, True), ("p1", "aa11", True, False), ("nope", None, False, False)]
    assert r[1]["tray"]["state"] == "reading" and r[0]["tray"]["state"] == "none"
