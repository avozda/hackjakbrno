"""Tests must not depend on the developer's local .env."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_vision_preprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    """LEFTOVER_PREPROCESS=vision in .env would run the real vision pipeline (torch, ~1 min) inside
    every leftover test. Tests that cover the switch set it themselves."""
    monkeypatch.delenv("LEFTOVER_PREPROCESS", raising=False)
