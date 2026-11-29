"""menu.components: kitchen menu lookup."""

from __future__ import annotations

from app.vision import menu








def test_menu_monday_lunch_diet3() -> None:
    comps = menu.components("2026-11-23", "Ob", "3")
    by = {c.recipe: c for c in comps}
    assert set(by) == {
        "*brambory vařené N", "*kapusta - N", "*polévka drůbeží s drobením N + D", "*vepřová pečeně selská N",
    }
    assert by["*polévka drůbeží s drobením N + D"].form == "tekute"
    assert by["*polévka drůbeží s drobením N + D"].container == "bowl"
    assert by["*vepřová pečeně selská N"].form == "platek"
    assert by["*brambory vařené N"].form == "kusy"
    assert abs(sum(c.energy_kj for c in comps) - 2907.39) < 0.5  # fotky-prehled.csv


def test_label_diet_2_maps_to_menu_diet_4() -> None:
    assert menu.components("2026-11-23", "Ob", "2") == menu.components("2026-11-23", "Ob", "4")




