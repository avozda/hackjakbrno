"""Fast checks of the deterministic parts of app/vision (no model weights needed)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.vision import amount, geometry, menu


def _ellipse_mask(cx: int, cy: int, a: int, b: int, ang: float, shape: tuple[int, int] = (600, 800)) -> np.ndarray:
    m = np.zeros(shape, np.uint8)
    cv2.ellipse(m, (cx, cy), (a, b), ang, 0, 360, 1, -1)
    return m.astype(bool)


@pytest.mark.parametrize("ang", [0.0, 30.0, 75.0])
def test_ellipse_maps_to_circle(ang: float) -> None:
    m = _ellipse_mask(400, 300, 220, 130, ang)
    e = geometry.fit_ellipse(m)
    assert e is not None
    warped = geometry.warp_mask(m, geometry.ellipse_to_circle(e))
    circle = _ellipse_mask(geometry.CANON_R, geometry.CANON_R, geometry.CANON_R, geometry.CANON_R, 0, warped.shape)
    iou = (warped & circle).sum() / (warped | circle).sum()
    assert iou > 0.97


def test_area_fraction_is_tilt_free() -> None:
    # the same "food" covering half of the plate, seen straight and tilted, gives the same fraction
    straight = _ellipse_mask(400, 300, 200, 200, 0)
    tilted = _ellipse_mask(400, 300, 200, 120, 0)
    half_s = straight & (np.arange(800)[None, :] < 400)
    half_t = tilted & (np.arange(800)[None, :] < 400)
    fs = geometry.area_in_canon(half_s, geometry.fit_ellipse(straight))  # type: ignore[arg-type]
    ft = geometry.area_in_canon(half_t, geometry.fit_ellipse(tilted))  # type: ignore[arg-type]
    assert abs(fs - 0.5) < 0.02 and abs(ft - 0.5) < 0.02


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


def test_soup_truncated_cone() -> None:
    assert abs(amount.soup_share(0.25, 0.0) - 0.25**1.5) < 1e-9  # b = 0: cone to a point
    assert amount.soup_share(1.0, 0.72) == 1.0  # served level
    assert amount.soup_share(0.72**2, 0.72) == 0.0  # surface shrank to the bottom: empty
    assert amount.soup_share(0.3, 0.72) == 0.0  # below the bottom (mask noise): clipped
    mid = amount.soup_share(0.86**2, 0.72)
    assert 0.3 < mid < 0.6  # half-way down the wall holds less than half (narrower part)


def test_area_ratio_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(amount, "_booster", lambda: None)
    o = amount.PairObs(form="kase", container="plate", area_before=0.4, area_after=0.1)
    r, method = amount.remaining(o)
    assert method == "area_ratio" and abs(r - 0.25) < 1e-9
    assert amount.remaining(amount.PairObs("kase", "plate", 0.4, 0.0)) == (0.0, "empty")
    assert len(amount.features(o)) == len(amount.FEATURE_NAMES)
