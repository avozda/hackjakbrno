"""Contract of the vision adapter for app.inference (pipeline mocked, no model weights)."""

from __future__ import annotations

import base64
import inspect

import cv2
import numpy as np
import pytest

from app.inference import model as inference_model
from app.vision import inference_adapter as ia
from app.vision import pipeline


def _jpg_b64() -> str:
    ok, buf = cv2.imencode(".jpg", np.full((40, 60, 3), 128, np.uint8))
    assert ok
    return base64.b64encode(buf.tobytes()).decode()


RECIPES = [
    {"meal": "Ob", "name": "*vepřová pečeně selská N", "energy_kj": 1633.4, "protein_g": 27.99, "carbs_g": 7.74, "fat_g": 27.15},
    {"meal": "Ob", "name": "*polévka drůbeží s drobením N + D", "energy_kj": 271.57, "protein_g": 4.66, "carbs_g": 9.06, "fat_g": 0.75},
]


@pytest.fixture()
def fake_analyze(monkeypatch: pytest.MonkeyPatch) -> list[list[object]]:
    calls: list[list[object]] = []

    def analyze(before, after, comps, debug=None):  # type: ignore[no-untyped-def]
        calls.append(comps)
        meat, soup = comps
        return pipeline.Analysis(
            components=[
                pipeline.ComponentResult(meat.recipe, meat.form, "plate", 0.25, 0.75, "lgbm",
                                         0.75 * meat.energy_kj, 0.75 * meat.protein_g, 0.1, 0.03, "ok"),
                pipeline.ComponentResult(soup.recipe, soup.form, None, None, None, "not_found", None, None,
                                         confidence="neurceno"),
            ],
            energy_kj_eaten=0.75 * meat.energy_kj, protein_g_eaten=0.75 * meat.protein_g,
            energy_kj_served=meat.energy_kj + soup.energy_kj, protein_g_served=meat.protein_g + soup.protein_g,
            warnings=["Složka nebyla na fotce nalezena."],
        )

    monkeypatch.setattr(pipeline, "analyze", analyze)
    return calls


def test_satisfies_inference_model_protocol() -> None:
    m = ia.VisionModel()
    assert isinstance(m.name, str) and m.name
    params = list(inspect.signature(m.predict).parameters)
    assert params == ["request"]
    _: inference_model.Model = m  # structural typing: same shape as PlaceholderModel


def test_predict_output_keeps_inference_keys(fake_analyze: list[list[object]]) -> None:
    out = ia.VisionModel().predict({"before_image_b64": _jpg_b64(), "after_image_b64": _jpg_b64(), "recipes": RECIPES})
    placeholder = inference_model.PlaceholderModel().predict({})
    assert set(placeholder) <= set(out)  # model, components, confidence
    assert {"name", "eaten_fraction"} <= set(out["components"][0])
    meat, soup = out["components"]
    assert meat["eaten_fraction"] == 0.75 and meat["remaining_fraction"] == 0.25
    assert meat["confidence_label"] == "ok" and meat["energy_kj_eaten"] == pytest.approx(1225.0, abs=0.1)
    assert soup["eaten_fraction"] is None and soup["confidence_label"] == "neurceno"  # never a fake number
    assert out["confidence"] == 0.5  # (1 + 0) / 2
    assert out["energy_kcal_eaten"] == pytest.approx(1225.05 / 4.184, abs=0.1)
    assert fake_analyze[0][1].form == "tekute" and fake_analyze[0][1].container == "bowl"  # Recipe -> Component


def test_recipe_objects_from_tray_menu_convert() -> None:
    from app.tray.menu import Recipe

    comps = ia.components_from_recipes([Recipe(**RECIPES[0])])
    assert comps[0].recipe == RECIPES[0]["name"] and comps[0].form == "platek"
    assert comps[0].energy_kj == RECIPES[0]["energy_kj"]


def test_only_one_photo_waits_for_pair(fake_analyze: list[list[object]]) -> None:
    out = ia.VisionModel().predict({"before_image_b64": _jpg_b64(), "recipes": RECIPES})
    assert out["status"] == "waiting_for_pair" and out["components"] == [] and fake_analyze == []


def test_binary_id_uses_injected_fetch(fake_analyze: list[list[object]]) -> None:
    raw = base64.b64decode(_jpg_b64())
    seen: list[str] = []
    m = ia.VisionModel(fetch_image=lambda bid: seen.append(bid) or raw)  # type: ignore[func-returns-value]
    out = m.predict({"before_binary_id": "b1", "after_binary_id": "b2", "recipes": RECIPES})
    assert seen == ["b1", "b2"] and out["status"] == "done"
    with pytest.raises(ValueError):
        ia.VisionModel().predict({"before_binary_id": "b1", "after_binary_id": "b2", "recipes": RECIPES})


def test_menu_csv_fallback() -> None:
    comps = ia.VisionModel()._components({"menu": {"date": "2026-11-23", "meal": "Ob", "diet": "3"}})
    assert len(comps) == 4
    with pytest.raises(ValueError):
        ia.VisionModel()._components({})
