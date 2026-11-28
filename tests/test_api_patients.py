"""The nurse's recent-patient list (app/api/patients.py), against an in-memory FHIR."""

import json

import pytest
from fastapi.testclient import TestClient

from app.api import fhir, main, patients, tray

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
    """Enough of the IRIS FHIR REST API for fhir.py and patients.py."""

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


def test_tray_state_after_leftovers():
    before = {"id": "t1", "status": "completed", "focus": {"reference": "DocumentReference/d1"},
              "output": [{"type": {"text": "tray-match"},
                          "valueString": json.dumps({"tag": {"meal": "Ob", "date": "2026-11-28", "diet": 3}})}]}
    after = {"id": "t2", "status": "completed", "focus": {"reference": "DocumentReference/d2"},
             "identifier": [{"system": fhir.LEFTOVERS_OF_SYSTEM, "value": "d1"}],
             "output": [{"type": {"text": "leftovers"},
                         "valueString": json.dumps({"intake": {"percent_eaten": {"energy": 40}}})}]}
    assert patients.tray_state([], []) == {"state": "none"}
    assert patients.tray_state([before], [])["state"] == "unmatched"  # tag read, no recipes: after photo would be 409
    before["output"][0]["valueString"] = json.dumps({"tag": {"meal": "Ob", "date": "2026-11-28", "diet": 3},
                                                      "recipes": [{"name": "polévka"}]})
    assert patients.tray_state([before], [])["state"] == "served"
    failed = {**after, "id": "t3", "status": "failed", "output": []}
    assert patients.tray_state([before], [failed])["state"] == "served"  # estimate failed: collect again
    assert patients.tray_state([before], [after, failed])["state"] == "collected"
    s = patients.tray_state([before], [after])
    assert (s["state"], s["meal"], s["eaten_percent"], s["after_document_reference_id"]) == ("collected", "Ob", 40, "d2")


def test_patients_list_in_order_with_state(fake):
    fake.add({"resourceType": "Flag", "status": "active",
              "identifier": [{"system": patients.FLAG_ID_SYSTEM, "value": "p2"}]})
    with TestClient(main.app) as c:
        c.post("/v1/patients/p1/photos", files={"file": ("t.jpg", JPEG)})
        r = c.get("/v1/ward/patients", params={"ids": "p2,p1,nope,p2"}).json()["patients"]
        assert c.get("/v1/ward/patients", params={"ids": "a b"}).status_code == 422
        assert c.get("/v1/ward/patients", params={"ids": ""}).status_code == 422
    assert [(p["patient_id"], p["found"], p["low_intake"]) for p in r] == [
        ("p2", True, True), ("p1", True, False), ("nope", False, False)]
    assert all("code" not in p for p in r)  # the wristband code is the patient's key: never listed
    assert r[1]["tray"]["state"] == "reading" and r[0]["tray"]["state"] == "none"
