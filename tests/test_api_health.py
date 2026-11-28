"""GET /health says which commit runs and whether the kitchen meal context loaded.

A missing context is silent in app/tray/leftovers.py (the prompt falls back to the lines without
kitchen context), so this is the only check of a deploy from outside.
"""

from __future__ import annotations

import sys

import pytest
from fastapi.testclient import TestClient

from app.api import main


def _health() -> dict:
    response = TestClient(main.app).get("/health")  # no `with`: the lifespan (FHIR client) is not needed
    assert response.status_code == 200
    return response.json()


def test_health_reports_the_deployed_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "31e9574c0ffee0000000000000000000000000ab")
    out = _health()
    assert out["status"] == "ok"
    assert out["commit"] == "31e9574"


def test_health_says_whether_fake_ai_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main.config, "ALLOW_FAKE_AI", False)
    assert _health()["fake_ai"] is False


def test_health_without_a_commit_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)
    assert _health()["commit"] is None


def test_health_counts_the_meal_context_rows() -> None:
    assert _health()["meal_context_rows"] > 0


def test_health_stays_ok_when_the_meal_context_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "app.vision.menu", None)  # import_module raises ImportError
    out = _health()
    assert out["status"] == "ok"
    assert out["meal_context_rows"] == 0


def test_health_reports_zero_rows_when_the_table_is_gone(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from app.vision import menu

    monkeypatch.setattr(menu, "_load_context_from_iris", lambda: None)
    monkeypatch.setattr(menu, "CONTEXT_CSV", tmp_path / "kontext_jidel.csv")
    menu._context_rows.cache_clear()
    try:
        out = _health()
        assert out["meal_context_rows"] == 0
        assert out["meal_context_source"] == "none"
    finally:
        menu._context_rows.cache_clear()
