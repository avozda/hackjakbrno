from app.tray.tag_reader import TagReading, normalise_date, normalise_meal, validate

MENU = ["2026-11-23", "2026-11-24", "2026-11-25"]


def test_cut_off_year_completed_from_menu():
    assert normalise_date("24.11.202", MENU) == "2026-11-24"
    assert normalise_date("Datum: 23.11.2", MENU) == "2026-11-23"
    assert normalise_date("25. 11.", MENU) == "2026-11-25"


def test_full_year_kept():
    assert normalise_date("24.11.2025", MENU) == "2025-11-24"


def test_bad_dates():
    assert normalise_date("", MENU) is None
    assert normalise_date("41.11.202", MENU) is None


def test_meal_codes():
    assert normalise_meal("Ob") == "Ob"
    assert normalise_meal("Jídlo: Sn") == "Sn"
    assert normalise_meal("večeře") == "Ve"
    assert normalise_meal("OB") == "Ob"
    assert normalise_meal("svačina") == "Sv"
    assert normalise_meal("přesnídávka") == "Př"
    assert normalise_meal("druhá večeře") == "V2"


def test_validate():
    assert validate(TagReading(diet=3, meal="Ob", date="2026-11-24"), MENU) == []
    assert validate(TagReading(diet=4, meal="Sv", date="2026-11-24"), MENU) == []
    assert validate(TagReading(diet=9, meal="V2", date="2026-11-24"), MENU) == []
    assert len(validate(TagReading(diet=5, meal="Xx", date="2026-12-01"), MENU)) == 3


def test_dish_label():
    from app.tray.tag_reader import dish_label

    assert dish_label("*polévka drůbeží s drobením N + D") == "polévka drůbeží s drobením"
    assert dish_label("ROHLÍK NOPAL_rohlík") == "rohlík"
    assert dish_label("*brambory s pažitkou a máslem D-čerstvá") == "brambory s pažitkou a máslem čerstvá"
    assert dish_label("*sýr Eidam 50g kg") == "sýr Eidam 50g"


def test_needs_plate_check(monkeypatch):
    from app.tray.tag_reader import needs_plate_check

    monkeypatch.delenv("PLATE_CHECK_BELOW_PX", raising=False)
    assert not needs_plate_check(TagReading(crop_long_px=240))
    assert needs_plate_check(TagReading(crop_long_px=120))
    assert needs_plate_check(TagReading(crop_long_px=240, crop_rotated_retry=True))
    assert not needs_plate_check(TagReading(crop_long_px=None))
    monkeypatch.setenv("PLATE_CHECK_BELOW_PX", "300")
    assert needs_plate_check(TagReading(crop_long_px=240))


def test_plate_disagreement_keeps_tag_and_flags():
    from app.tray.tag_reader import _apply_plate

    r = TagReading(diet=9, meal="Sn", date="2026-11-25")
    _apply_plate(r, "Ve")
    assert r.meal == "Sn" and r.needs_confirmation


def test_plate_fills_missing_meal():
    from app.tray.tag_reader import _apply_plate

    r = TagReading(diet=3, meal=None, date="2026-11-24")
    _apply_plate(r, "Ob")
    assert r.meal == "Ob" and not r.needs_confirmation
