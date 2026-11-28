"""Routine crop fallbacks are notes, not warnings the app shows."""

from app.tray import identify
from app.tray.tag_reader import CROP_NOT_FOUND, CROP_UNREADABLE, TagReading


def _identify(monkeypatch, notes):
    tag = TagReading(diet=3, meal="Ve", date="2026-11-23", source="photo", notes=list(notes))
    monkeypatch.setattr(identify, "read_tag", lambda *a, **k: tag)
    monkeypatch.setattr(identify, "_menu_dates", lambda: ("2026-11-23",))
    monkeypatch.setattr(identify.menu, "lookup", lambda *a: [object()])
    monkeypatch.setattr(identify.menu, "totals", lambda recipes: {"energy_kj": 1.0})
    return identify.identify_tray(b"", persist=False)


def test_crop_fallback_is_not_a_warning(monkeypatch):
    for note in (CROP_NOT_FOUND, CROP_UNREADABLE):
        match = _identify(monkeypatch, [note])
        assert match.ok
        assert match.warnings == []
        assert note in match.tag.notes  # still visible in the API response for debugging


def test_other_notes_stay_warnings(monkeypatch):
    match = _identify(monkeypatch, [CROP_NOT_FOUND, "meal taken from plate (Ve)"])
    assert match.warnings == ["meal taken from plate (Ve)"]
