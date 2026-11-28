"""Upload -> FHIR Task -> background tag reading -> GET /v1/photos/{id}/tray, with FHIR faked."""

import base64
import json

import pytest
from fastapi.testclient import TestClient

from app.api import main, tray
from app.tray.identify import TrayMatch
from app.tray.tag_reader import TagReading

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


class FakeFhir:
    """In-memory stand-in for the IRIS FHIR server, used by both the async and the sync code."""

    def __init__(self):
        self.db: dict[tuple[str, str], dict] = {("Patient", "p1"): {"resourceType": "Patient", "id": "p1"}}
        self.next_id = 100

    def add(self, resource: dict) -> dict:
        self.next_id += 1
        resource = {**resource, "id": str(self.next_id)}
        self.db[(resource["resourceType"], resource["id"])] = resource
        return resource


@pytest.fixture
def fake(monkeypatch):
    f = FakeFhir()

    async def get_patient(http, pid):
        return f.db.get(("Patient", pid))

    async def store_plate_photo(http, patient, data, content_type, filename):
        binary = f.add({"resourceType": "Binary", "contentType": content_type, "data": base64.b64encode(data).decode()})
        doc = f.add({"resourceType": "DocumentReference", "content": [{"attachment": {"url": f"Binary/{binary['id']}"}}]})
        return binary, doc

    async def create_tray_task(http, pid, doc_id, fake=None):
        return f.add(main.fhir.with_fake_ai(main.fhir.tray_task(pid, doc_id), fake))

    async def get_tray_task(http, doc_id):
        return next((r for (t, _), r in f.db.items() if t == "Task" and r["focus"]["reference"] == f"DocumentReference/{doc_id}"), None)

    monkeypatch.setattr(main.fhir, "get_patient", get_patient)
    monkeypatch.setattr(main.fhir, "store_plate_photo", store_plate_photo)
    monkeypatch.setattr(main.fhir, "create_tray_task", create_tray_task)
    monkeypatch.setattr(main.fhir, "get_tray_task", get_tray_task)
    monkeypatch.setattr(tray, "unfinished_task_ids", lambda: [])
    # sync side (background task)
    monkeypatch.setattr(tray.fhir_store, "_session", lambda: None)
    monkeypatch.setattr(tray.fhir_store, "get", lambda rtype, rid, s=None: f.db[(rtype, rid)])

    def write(s, method, path, body):
        rtype, rid = path.split("/")
        f.db[(rtype, rid)] = body
        return body

    monkeypatch.setattr(tray.fhir_store, "_write", write)
    return f


def test_upload_then_poll_completed(fake, monkeypatch):
    seen = {}

    def identify(image_bytes, patient_id=None, **kw):
        seen["bytes"], seen["patient"] = image_bytes, patient_id
        return TrayMatch(tag=TagReading(diet=3, meal="Ob", date="2026-11-24"), patient_id=patient_id,
                         nutrition_order_id="no1")

    monkeypatch.setattr(tray, "identify_tray", identify)
    with TestClient(main.app) as client:
        r = client.post("/v1/patients/p1/photos", files={"file": ("t.jpg", JPEG, "image/jpeg")})
        assert r.status_code == 201, r.text
        doc_id = r.json()["document_reference_id"]
        assert r.json()["tray"]["status"] == "requested"

        # TestClient runs background tasks before returning, so the job is already done.
        s = client.get(f"/v1/photos/{doc_id}/tray").json()

    assert seen == {"bytes": JPEG, "patient": "p1"}
    assert s["status"] == "completed"
    assert s["result"]["tag"]["meal"] == "Ob"
    task = next(r for (t, _), r in fake.db.items() if t == "Task")
    assert task["businessStatus"]["text"] == "needs_confirmation"  # no recipes in this fake match
    assert {"reference": "NutritionOrder/no1"} in [o.get("valueReference") for o in task["output"]]


def test_failure_is_recorded(fake, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("model down")

    monkeypatch.setattr(tray, "identify_tray", boom)
    with TestClient(main.app) as client:
        doc_id = client.post("/v1/patients/p1/photos", files={"file": ("t.jpg", JPEG)}).json()["document_reference_id"]
        s = client.get(f"/v1/photos/{doc_id}/tray").json()
    assert s["status"] == "failed"
    assert "model down" in s["error"]


def test_rejects_non_images_and_unknown_patients(fake):
    with TestClient(main.app) as client:
        assert client.post("/v1/patients/p1/photos", files={"file": ("t.txt", b"hello")}).status_code == 415
        assert client.post("/v1/patients/nope/photos", files={"file": ("t.jpg", JPEG)}).status_code == 404
        assert client.get("/v1/photos/999/tray").status_code == 404


def test_task_view_parses_result():
    task = {"id": "t", "status": "completed", "lastModified": "x",
            "output": [{"type": {"text": "tray-match"}, "valueString": json.dumps({"ok": True})}]}
    assert tray.task_view(task) == {"status": "completed", "task_id": "t", "updated_at": "x", "result": {"ok": True}}
