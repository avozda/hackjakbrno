"""Correctness of the parts around the vision pipeline: menu lookup, tray totals, soup formula.

Each test pins a defect found in the audit of 28. 11. 2026 (no model weights needed).
"""

from __future__ import annotations

import base64
import csv

import cv2
import numpy as np
import pytest

from app.vision import amount, menu, pipeline
from app.vision import inference_adapter as ia


def _overview() -> list[dict[str, str]]:
    with (menu.DATA_DIR / "fotky-prehled.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _num(x: str) -> float:
    return float(x.replace(",", "."))


TWO_MEAL_TRAYS = [r for r in _overview() if "+" in r["jidla_na_podnosu"]]


@pytest.mark.parametrize("row", TWO_MEAL_TRAYS, ids=lambda r: f"{r['datum']}_{r['jidla_na_podnosu']}_d{r['stitek_dieta']}")
def test_two_meal_tray_gets_both_meals(row: dict[str, str]) -> None:
    """Diet 9 trays carry two meals at once (CTI-ME.txt): Sn + Př, Ve + V2. The label names only
    the first one; looking up that meal alone dropped the snack / second dinner (up to -24 % kJ).
    Only these rows are compared with the overview: elsewhere the overview holds the printed
    values and the menu the corrected ones (column `zmena`), which differ on purpose."""
    comps = menu.components(row["datum"], row["stitek_jidlo"], row["stitek_dieta"])
    assert len(comps) == int(row["receptur_v_jidelnicku"])
    assert sum(c.energy_kj for c in comps) == pytest.approx(_num(row["energie_kj_jidelnicek"]), abs=0.6)


def test_two_meal_trays_exist_in_overview() -> None:
    assert len(TWO_MEAL_TRAYS) >= 3  # the parametrised test above must not pass by being empty


def test_menu_meals_on_tray() -> None:
    assert menu.meals_on_tray("Sn", "9") == ("Sn", "Př")
    assert menu.meals_on_tray("Ve", "9") == ("Ve", "V2")
    assert menu.meals_on_tray("Ob", "9") == ("Ob",)
    assert menu.meals_on_tray("Sn", "3") == ("Sn",)


@pytest.mark.parametrize("b", [1.0, 1.2, -0.1])
def test_soup_bottom_outside_range_is_rejected(monkeypatch: pytest.MonkeyPatch, b: float) -> None:
    """b = 1 divided by zero and b > 1 silently returned "everything left"."""
    monkeypatch.setenv("VISION_SOUP_BOTTOM", str(b))
    with pytest.raises(ValueError, match="VISION_SOUP_BOTTOM"):
        amount.soup_bottom()
    with pytest.raises(ValueError):
        amount.soup_share(0.5, b)


def test_soup_share_endpoints() -> None:
    assert amount.soup_share(1.0, 0.72) == pytest.approx(1.0)
    assert amount.soup_share(0.72**2, 0.72) == pytest.approx(0.0)  # level at the bottom radius
    assert amount.soup_share(0.25, 0.0) == pytest.approx(0.125)  # cone to a point: A^1.5


def _jpg_b64() -> str:
    ok, buf = cv2.imencode(".jpg", np.full((40, 60, 3), 128, np.uint8))
    assert ok
    return base64.b64encode(buf.tobytes()).decode()


RECIPES = [
    {"meal": "Ob", "name": "*vepřová pečeně selská N", "energy_kj": 1633.4, "protein_g": 27.99},
    {"meal": "Ob", "name": "*polévka drůbeží s drobením N + D", "energy_kj": 271.57, "protein_g": 4.66},
]


def _fake(monkeypatch: pytest.MonkeyPatch, remaining: list[float | None]) -> None:
    def analyze(before, after, comps, debug=None):  # type: ignore[no-untyped-def]
        res = []
        for c, r in zip(comps, remaining):
            if r is None:
                res.append(pipeline.ComponentResult(c.recipe, c.form, None, None, None, "container_missing", None, None,
                                                    confidence="neurceno"))
            else:
                res.append(pipeline.ComponentResult(c.recipe, c.form, "plate", r, 1 - r, "lgbm",
                                                    (1 - r) * c.energy_kj, (1 - r) * c.protein_g, 0.1, 0.05, "ok"))
        return pipeline.Analysis(
            components=res,
            energy_kj_eaten=sum(x.energy_kj_eaten or 0.0 for x in res),
            protein_g_eaten=sum(x.protein_g_eaten or 0.0 for x in res),
            energy_kj_served=sum(c.energy_kj for c in comps), protein_g_served=sum(c.protein_g for c in comps),
        )

    monkeypatch.setattr(pipeline, "analyze", analyze)


def _predict() -> dict[str, object]:
    return ia.VisionModel().predict({"before_image_b64": _jpg_b64(), "after_image_b64": _jpg_b64(), "recipes": RECIPES})


def test_nothing_measured_is_not_reported_as_nothing_eaten(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every container missing in the after photo used to give energy_kj_eaten 0.0 with no flag,
    which reads as "the patient ate nothing"."""
    _fake(monkeypatch, [None, None])
    out = _predict()
    assert out["complete"] is False and out["components_unmeasured"] == 2
    assert out["energy_kj_eaten"] is None and out["energy_kcal_eaten"] is None and out["protein_g_eaten"] is None
    assert out["energy_kj_unknown"] == pytest.approx(1633.4 + 271.57, abs=0.1)
    assert any("neúpln" in w for w in out["warnings"])  # type: ignore[union-attr]


def test_partly_measured_total_is_flagged_as_lower_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake(monkeypatch, [0.25, None])
    out = _predict()
    assert out["complete"] is False and out["components_unmeasured"] == 1
    assert out["energy_kj_eaten"] == pytest.approx(0.75 * 1633.4, abs=0.1)  # measured part only
    assert out["energy_kj_unknown"] == pytest.approx(271.6, abs=0.1)
    assert out["protein_g_unknown"] == pytest.approx(4.66, abs=0.01)
    assert any("neúpln" in w for w in out["warnings"])  # type: ignore[union-attr]


def test_fully_measured_total_is_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake(monkeypatch, [0.25, 1.0])
    out = _predict()
    assert out["complete"] is True and out["components_unmeasured"] == 0
    assert out["energy_kj_unknown"] == 0.0 and not any("neúpln" in w for w in out["warnings"])  # type: ignore[union-attr]


def test_single_photo_without_menu_waits_instead_of_raising() -> None:
    """A photo event arrives before the tray's recipes are known: still "waiting_for_pair"
    (docs/napojeni-inference.md), not a ValueError."""
    out = ia.VisionModel().predict({"before_image_b64": _jpg_b64()})
    assert out["status"] == "waiting_for_pair" and out["components"] == []
