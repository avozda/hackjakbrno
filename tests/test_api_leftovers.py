"""Before photo -> after photo -> background leftovers -> poll -> nurse correction, with FHIR faked."""

import base64
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api import leftovers, main, tray
from app.tray import fake_ai, fhir_store
from app.tray.identify import TrayMatch
from app.tray.menu import Recipe
from app.tray.tag_reader import TagReading


def jpeg(color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "JPEG")
    return buf.getvalue()


BEFORE, AFTER = jpeg((250, 250, 250)), jpeg((20, 20, 20))
RECIPES = [Recipe("Ob", "*vepřová pečeně selská N", 1633.40, 27.99, 7.74, 27.15),
           Recipe("Ob", "*brambory vařené N", 510.00, 3.80, 26.20, 0.20)]


class FakeFhir:
    def __init__(self):
        self.db: dict[tuple[str, str], dict] = {("Patient", "p1"): {"resourceType": "Patient", "id": "p1"}}
        self.next_id = 100

    def add(self, resource: dict) -> dict:
        self.next_id += 1
        resource = {**resource, "id": str(self.next_id)}
        self.db[(resource["resourceType"], resource["id"])] = resource
        return resource

    def by_identifier(self, rtype, ident):
        system, value = ident.split("|")
        return [r for (t, _), r in self.db.items() if t == rtype
                and any(i.get("system") == system and i.get("value") == value for i in r.get("identifier", []))]


class FakeModel:
    name = "fake-model"

    def __init__(self):
        self.calls = []

    def ask(self, prompt, before, after):
        self.calls.append(prompt)
        return {"same_tray": True, "overall_fraction_left": 0.5, "extra_food_seen": "",
                "items": [{"index": 1, "fraction_left": 1.0, "confidence": "high", "note": "meat untouched"},
                          {"index": 2, "fraction_left": 0.0, "confidence": "high", "note": "potatoes gone"}]}


@pytest.fixture
def fake(monkeypatch):
    f = FakeFhir()
    model = FakeModel()

    async def get_patient(http, pid):
        return f.db.get(("Patient", pid))

    async def store_plate_photo(http, patient, data, content_type, filename, after_of=None):
        binary = f.add({"resourceType": "Binary", "contentType": content_type, "data": base64.b64encode(data).decode()})
        doc = f.add({"resourceType": "DocumentReference", "after_of": after_of,
                     "content": [{"attachment": {"url": f"Binary/{binary['id']}"}}]})
        return binary, doc

    async def create(http, resource):
        return f.add(resource)

    async def create_tray_task(http, pid, doc_id, fake=None):
        return f.add(main.fhir.with_fake_ai(main.fhir.tray_task(pid, doc_id), fake))

    async def create_leftovers_task(http, pid, after, before, fake=None):
        return f.add(main.fhir.with_fake_ai(main.fhir.leftovers_task(pid, after, before), fake))

    async def get_tray_task(http, doc_id):
        found = f.by_identifier("Task", f"{main.fhir.TASK_ID_SYSTEM}|{doc_id}")
        return found[0] if found else None

    async def get_leftovers_task(http, doc_id):
        found = f.by_identifier("Task", f"{main.fhir.LEFTOVERS_ID_SYSTEM}|{doc_id}")
        return found[0] if found else None

    async def patient_tasks(http, pid, code):
        return [r for (t, _), r in reversed(f.db.items()) if t == "Task"
                and r["code"]["coding"][0]["code"] == code and r["for"]["reference"] == f"Patient/{pid}"]

    for name, fn in [("get_patient", get_patient), ("store_plate_photo", store_plate_photo),
                     ("create_tray_task", create_tray_task), ("create_leftovers_task", create_leftovers_task),
                     ("get_tray_task", get_tray_task), ("get_leftovers_task", get_leftovers_task),
                     ("patient_tasks", patient_tasks)]:
        monkeypatch.setattr(main.fhir, name, fn)
    monkeypatch.setattr(tray, "unfinished_task_ids", lambda: [])
    monkeypatch.setattr(leftovers, "unfinished_task_ids", lambda: [])

    # sync side (background jobs + correction)
    monkeypatch.setattr(fhir_store, "_session", lambda: None)
    monkeypatch.setattr(fhir_store, "get", lambda rtype, rid, s=None: f.db[(rtype, rid)])

    def write(s, method, path, body):
        if method == "POST":
            return f.add(body)
        rtype, rid = path.split("/")
        f.db[(rtype, rid)] = {**body, "id": rid}
        return f.db[(rtype, rid)]

    def search_one(s, rtype, params):
        found = f.by_identifier(rtype, params["identifier"])
        return found[0] if found else None

    monkeypatch.setattr(fhir_store, "_write", write)
    monkeypatch.setattr(fhir_store, "_search_one", search_one)
    monkeypatch.setattr(tray, "identify_tray", lambda image, patient_id=None, **kw: TrayMatch(
        tag=TagReading(diet=3, meal="Ob", date="2026-11-23"), recipes=RECIPES, patient_id=patient_id,
        nutrition_order_id="no1"))
    real_process = leftovers.process_task
    monkeypatch.setattr(leftovers, "process_task", lambda task_id: real_process(task_id, backend=model))
    f.model = model
    return f


def test_before_after_poll_and_correct(fake):
    with TestClient(main.app) as client:
        before = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)}).json()
        before_id = before["document_reference_id"]

        open_tray = client.get("/v1/patients/p1/open-tray").json()
        assert open_tray["before_document_reference_id"] == before_id
        assert open_tray["tray"]["result"]["recipes"][0]["name"] == RECIPES[0].name

        r = client.post(f"/v1/photos/{before_id}/after", files={"file": ("a.jpg", AFTER)})
        assert r.status_code == 201, r.text
        after_id = r.json()["document_reference_id"]
        assert fake.db[("DocumentReference", after_id)]["after_of"] == before_id

        s = client.get(f"/v1/photos/{after_id}/leftovers").json()
        assert s["status"] == "completed", s
        res = s["result"]
        assert [i["fraction_left"] for i in res["items"]] == [1.0, 0.0]
        assert res["intake"]["eaten"]["protein_g"] == pytest.approx(3.80)
        assert res["intake"]["percent_eaten"]["protein"] == pytest.approx(12.0, abs=0.1)
        assert res["needs_confirmation"] is False

        obs = fake.db[("Observation", res["fhir"]["observation"])]
        assert obs["status"] == "preliminary"
        assert obs["basedOn"] == [{"reference": "NutritionOrder/no1"}]
        assert {"reference": f"DocumentReference/{before_id}"} in obs["derivedFrom"]

        # this tray now has an after photo -> no open tray left
        assert client.get("/v1/patients/p1/open-tray").json()["before_document_reference_id"] is None

        # nurse: actually ate half the meat
        c = client.put(f"/v1/photos/{after_id}/leftovers", json={"fractions_left": [0.5, 0.0]})
        assert c.status_code == 200, c.text
        body = c.json()["result"]
        assert body["intake"]["eaten"]["protein_g"] == pytest.approx(3.80 + 27.99 / 2, abs=0.01)
        # Original model prediction is preserved immutably for audit / active learning.
        assert [i["fraction_left"] for i in body["model_items"]] == [1.0, 0.0]
        assert body["model_intake"]["eaten"]["protein_g"] == pytest.approx(3.80)
        obs = fake.db[("Observation", res["fhir"]["observation"])]
        assert obs["status"] == "final" and obs["method"]["text"] == "nurse-confirmed"
        assert client.get(f"/v1/photos/{after_id}/leftovers").json()["result"]["confirmed"] is True

        # A second nurse correction transitions the Observation to amended and keeps model_items intact.
        c2 = client.put(f"/v1/photos/{after_id}/leftovers", json={"fractions_left": [0.25, 0.0]})
        assert c2.status_code == 200
        assert [i["fraction_left"] for i in c2.json()["result"]["model_items"]] == [1.0, 0.0]
        assert fake.db[("Observation", res["fhir"]["observation"])]["status"] == "amended"

        assert client.put(f"/v1/photos/{after_id}/leftovers", json={"fractions_left": [1]}).status_code == 409


def test_after_photo_needs_matched_before(fake, monkeypatch):
    with TestClient(main.app) as client:
        assert client.post("/v1/photos/999/after", files={"file": ("a.jpg", AFTER)}).status_code == 404
        monkeypatch.setattr(tray, "identify_tray", lambda image, patient_id=None, **kw: TrayMatch(
            tag=TagReading(diet=3, meal="Ob", date="2026-11-23"), patient_id=patient_id))
        before_id = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)}).json()[
            "document_reference_id"]
        r = client.post(f"/v1/photos/{before_id}/after", files={"file": ("a.jpg", AFTER)})
        assert r.status_code == 409
        assert client.get("/v1/photos/123/leftovers").status_code == 404


def test_model_failure_is_recorded(fake, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("quota exhausted")

    with TestClient(main.app) as client:
        before_id = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)}).json()[
            "document_reference_id"]
        monkeypatch.setattr(fake.model, "ask", boom)
        after_id = client.post(f"/v1/photos/{before_id}/after", files={"file": ("a.jpg", AFTER)}).json()[
            "document_reference_id"]
        s = client.get(f"/v1/photos/{after_id}/leftovers").json()
    assert s["status"] == "failed" and "quota" in s["error"]


def test_fake_ai_runs_the_flow_without_the_model(fake, monkeypatch):
    monkeypatch.setattr(tray, "identify_tray", lambda *a, **kw: pytest.fail("model called for a fake-ai photo"))
    monkeypatch.setattr(fake.model, "ask", lambda *a, **kw: pytest.fail("model called for a fake-ai photo"))
    looked_up = []
    monkeypatch.setattr(fake_ai.menu, "lookup", lambda date, diet, meal: looked_up.append((date, diet, meal)) or RECIPES)
    monkeypatch.setattr(fake_ai.fhir_store, "save_nutrition_order", lambda *a, **kw: {"id": "no9"})
    headers = {"X-Fake-AI": "1", "X-Fake-Tag": "3/Ob/2026-11-23"}
    with TestClient(main.app) as client:
        before = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)}, headers=headers).json()
        before_id = before["document_reference_id"]
        t = client.get(f"/v1/photos/{before_id}/tray").json()
        assert t["status"] == "completed" and t["result"]["ok"], t
        assert t["result"]["tag"]["source"] == "fake-ai" and looked_up == [("2026-11-23", 3, "Ob")]

        after = client.post(f"/v1/photos/{before_id}/after", files={"file": ("a.jpg", AFTER)},
                            headers={"X-Fake-AI": "1", "X-Fake-Left": "0.5,0"}).json()
        s = client.get(f"/v1/photos/{after['document_reference_id']}/leftovers").json()
        assert s["status"] == "completed", s
        assert [i["fraction_left"] for i in s["result"]["items"]] == [0.5, 0.0]
        assert s["result"]["model"] == "fake-ai"
        obs = fake.db[("Observation", s["result"]["fhir"]["observation"])]
        assert obs["method"]["text"] == "photo-ai:fake-ai" and obs["status"] == "preliminary"

        monkeypatch.setattr(main.config, "ALLOW_FAKE_AI", False)
        monkeypatch.setattr(tray, "identify_tray", lambda image, patient_id=None, **kw: TrayMatch(
            tag=TagReading(diet=3, meal="Ob", date="2026-11-23"), recipes=RECIPES, patient_id=patient_id))
        off = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)}, headers=headers).json()
        assert client.get(f"/v1/photos/{off['document_reference_id']}/tray").json()["result"]["tag"]["source"] != "fake-ai"


def test_fake_ai_backdates_and_flags(fake, monkeypatch):
    from datetime import datetime, timedelta, timezone
    at = (datetime.now(timezone.utc) - timedelta(days=3)).replace(microsecond=0).isoformat(timespec="seconds")
    monkeypatch.setattr(fake_ai, "_menu_dates", lambda: ["2026-11-20", "2026-11-21"])
    monkeypatch.setattr(fake_ai.menu, "lookup", lambda date, diet, meal: RECIPES if date == "2026-11-21" else [])
    monkeypatch.setattr(fake_ai.fhir_store, "save_nutrition_order", lambda *a, **kw: {"id": "no9"})
    with TestClient(main.app) as client:
        before = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)},
                             headers={"X-Fake-AI": "1", "X-Fake-Tag": "3/Ob/*"}).json()["document_reference_id"]
        assert client.get(f"/v1/photos/{before}/tray").json()["status"] == "completed"
        bad = client.post(f"/v1/photos/{before}/after", files={"file": ("a.jpg", AFTER)},
                          headers={"X-Fake-AI": "1", "X-Fake-At": "yesterday"})
        assert bad.status_code == 422
        assert client.post(f"/v1/photos/{before}/after", files={"file": ("a.jpg", AFTER)},
                           headers={"X-Fake-AI": "1", "X-Fake-Flags": "nope"}).status_code == 422
        for when in ("2099-01-01T12:00:00+00:00", "2020-01-01T12:00:00+00:00"):
            assert client.post(f"/v1/photos/{before}/after", files={"file": ("a.jpg", AFTER)},
                               headers={"X-Fake-AI": "1", "X-Fake-At": when}).status_code == 422
        after = client.post(f"/v1/photos/{before}/after", files={"file": ("a.jpg", AFTER)},
                            headers={"X-Fake-AI": "1", "X-Fake-At": at,
                                     "X-Fake-Flags": "different-tray,unsure"}).json()["document_reference_id"]
        r = client.get(f"/v1/photos/{after}/leftovers").json()["result"]
    assert r["same_tray"] is False and r["needs_confirmation"] is True
    assert r["items"][0]["confidence"] == "low"
    obs = fake.db[("Observation", r["fhir"]["observation"])]
    assert obs["effectiveDateTime"] == at


def test_fake_ai_key(fake, monkeypatch):
    monkeypatch.setattr(fake_ai.menu, "lookup", lambda date, diet, meal: RECIPES)
    monkeypatch.setattr(fake_ai.fhir_store, "save_nutrition_order", lambda *a, **kw: {"id": "no9"})
    monkeypatch.setattr(main.config, "FAKE_AI_KEY", "s3cret")
    with TestClient(main.app) as client:
        assert client.get("/health").json()["fake_ai_key"] is True
        for key in (None, "wrong"):
            headers = {"X-Fake-AI": "1", **({"X-Fake-AI-Key": key} if key else {})}
            assert client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)}, headers=headers).status_code == 403
        ok = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)},
                         headers={"X-Fake-AI": "1", "X-Fake-AI-Key": "s3cret", "X-Fake-Tag": "3/Ob/2026-11-23"})
        assert ok.status_code == 201
        assert client.get(f"/v1/photos/{ok.json()['document_reference_id']}/tray").json()["result"]["tag"]["source"] == "fake-ai"


def test_task_view_parses_result():
    task = {"id": "t", "status": "completed", "lastModified": "x",
            "output": [{"type": {"text": "leftovers"}, "valueString": json.dumps({"items": []})}]}
    assert leftovers.task_view(task) == {"status": "completed", "task_id": "t", "updated_at": "x",
                                         "result": {"items": []}}


def test_discard_wrong_tray(fake):
    with TestClient(main.app) as client:
        before_id = client.post("/v1/patients/p1/photos", files={"file": ("b.jpg", BEFORE)}).json()["document_reference_id"]
        after_id = client.post(f"/v1/photos/{before_id}/after", files={"file": ("a.jpg", AFTER)}).json()["document_reference_id"]
        obs_id = client.get(f"/v1/photos/{after_id}/leftovers").json()["result"]["fhir"]["observation"]
        assert client.get("/v1/patients/p1/open-tray").json()["before_document_reference_id"] is None

        # wrong after photo: the meal no longer counts and the tray waits for an after photo again
        r = client.post(f"/v1/photos/{after_id}/discard", json={"retake": "after"})
        assert r.status_code == 200, r.text
        assert r.json()["before_cancelled"] is False
        assert client.get(f"/v1/photos/{after_id}/leftovers").json()["status"] == "cancelled"
        assert fake.db[("Observation", obs_id)]["status"] == "cancelled"
        assert client.get("/v1/patients/p1/open-tray").json()["before_document_reference_id"] == before_id

        # a new after photo, then the before photo turns out to be the wrong one
        after2 = client.post(f"/v1/photos/{before_id}/after", files={"file": ("a.jpg", AFTER)}).json()["document_reference_id"]
        r = client.post(f"/v1/photos/{after2}/discard", json={"retake": "before"})
        assert r.json()["before_cancelled"] is True
        assert client.get(f"/v1/photos/{before_id}/tray").json()["status"] == "cancelled"
        assert client.get("/v1/patients/p1/open-tray").json()["before_document_reference_id"] is None

        assert client.post("/v1/photos/nope/discard", json={}).status_code == 404
        assert client.post(f"/v1/photos/{after2}/discard", json={"retake": "x"}).status_code == 422
