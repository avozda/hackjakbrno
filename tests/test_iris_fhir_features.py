"""Tests for FHIR Observation validation/interpretation, Flag persistence, and analytics endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api import analytics, leftovers, main
from app.tray import fhir_store


def _sample_leftovers(energy_pct: float, protein_pct: float | None = None):
    return {
        "model": "test-model",
        "items": [{"index": 1, "name": "*vepřová pečeně selská N", "fraction_left": round(1 - energy_pct / 100.0, 2)}],
        "intake": {
            "eaten": {"energy_kj": round(16.33 * energy_pct, 1), "protein_g": round(0.28 * energy_pct, 1),
                      "carbs_g": 5.0, "fat_g": 5.0},
            "percent_eaten": {"energy": energy_pct, "protein": energy_pct if protein_pct is None else protein_pct},
        },
    }


def test_intake_observation_omits_empty_note_and_sets_interpretation():
    obs_low = fhir_store.intake_observation("p1", "a1", "b1", _sample_leftovers(35.0), tag=None)
    assert "note" not in obs_low  # empty arrays fail IRIS FHIR $validate (<HSFHIRErr>EmptyObjectOrArray)
    assert obs_low["interpretation"][0]["coding"][0]["code"] == "L"
    assert obs_low["category"][0]["coding"][0]["code"] == "nutrition"

    obs_ok = fhir_store.intake_observation("p1", "a2", "b2", _sample_leftovers(75.0), tag={"meal": "Ob", "date": "2026-11-28"})
    assert obs_ok["note"] == [{"text": "meal Ob 2026-11-28"}]
    assert obs_ok["interpretation"][0]["coding"][0]["code"] == "N"


def test_sync_low_intake_flag_lifecycle(monkeypatch):
    stored: dict[tuple[str, str], dict] = {}
    seq = {"n": 0}

    def fake_search_one(s, rtype, params):
        sys_val = params["identifier"]
        system, val = sys_val.split("|", 1)
        for (t, _), res in stored.items():
            if t == rtype and any(i.get("system") == system and i.get("value") == val for i in res.get("identifier", [])):
                return res
        return None

    def fake_write(s, method, path, body):
        if method == "POST":
            seq["n"] += 1
            res = {**body, "id": f"f{seq['n']}"}
            stored[(body["resourceType"], res["id"])] = res
            return res
        rtype, rid = path.split("/")
        res = {**body, "id": rid}
        stored[(rtype, rid)] = res
        return res

    monkeypatch.setattr(fhir_store, "_session", lambda: object())
    monkeypatch.setattr(fhir_store, "_search_one", fake_search_one)
    monkeypatch.setattr(fhir_store, "_write", fake_write)

    # Healthy patient with no existing Flag -> no Flag created
    assert fhir_store.sync_low_intake_flag("p1", active=False) is None
    assert not stored

    # Low intake -> active Flag created with period.start and no period.end
    f_active = fhir_store.sync_low_intake_flag("p1", active=True, reason="2 of 3 low")
    assert f_active["status"] == "active"
    assert "start" in f_active["period"] and "end" not in f_active["period"]
    start_ts = f_active["period"]["start"]

    # Recovery -> same Flag transitions to inactive, preserves start and sets end
    f_inactive = fhir_store.sync_low_intake_flag("p1", active=False)
    assert f_inactive["id"] == f_active["id"]
    assert f_inactive["status"] == "inactive"
    assert f_inactive["period"]["start"] == start_ts
    assert "end" in f_inactive["period"]


def test_intake_summary_includes_fhir_flag():
    flag = fhir_store.low_intake_flag("p1", active=True)
    flag["id"] = "flag-7"
    target = {"date": "2026-11-28", "diet": 9, "energy_kj": 8200.0, "protein_g": 85.0,
              "carbs_g": 220.0, "fat_g": 65.0, "energy_kcal": 1959.8}
    out = leftovers.intake_summary([], flag=flag, daily_target=target, diet=9)
    assert out["fhir_flag"]["id"] == "flag-7"
    assert out["fhir_flag"]["status"] == "active"
    assert out["diet"] == 9
    assert out["daily_target"]["carbs_g"] == 220.0


def test_analytics_endpoints(monkeypatch):
    monkeypatch.setattr(analytics, "kitchen_waste_summary", lambda conn=None, limit=50: [
        {"dish": "*vepřová pečeně selská N", "meals_observed": 3, "avg_percent_left": 60.0}
    ])
    monkeypatch.setattr(analytics, "ward_overview", lambda conn=None: {
        "source": "IRIS FHIR SQL Builder (IntakeSQL.*)", "patients_tracked": 1, "patients_flagged": 1,
        "unconfirmed_total": 0, "patients": []
    })
    monkeypatch.setattr(analytics, "alert_history", lambda conn=None, limit=50: [
        {"id": 1, "patient_id": "p1", "flag_id": "f1", "active": True}
    ])
    monkeypatch.setattr(main.tray, "unfinished_task_ids", lambda: [])
    monkeypatch.setattr(main.leftovers, "unfinished_task_ids", lambda: [])

    with TestClient(main.app) as client:
        r1 = client.get("/v1/analytics/kitchen-waste")
        assert r1.status_code == 200 and r1.json()["dishes"][0]["avg_percent_left"] == 60.0
        r2 = client.get("/v1/analytics/ward")
        assert r2.status_code == 200 and r2.json()["patients_flagged"] == 1
        r3 = client.get("/v1/analytics/alerts")
        assert r3.status_code == 200 and r3.json()["alerts"][0]["active"] is True
        assert client.get("/v1/analytics/kitchen-waste?limit=0").status_code == 422
        assert client.get("/v1/analytics/alerts?limit=500").status_code == 422
