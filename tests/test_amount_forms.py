"""The form layer after ANY estimator (app/vision/amount.finalize) and its interval calibration."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from app.vision import amount, pipeline
from app.vision.menu import Component


def obs(ab: float = 0.4, aa: float = 0.4, cos: float | None = 1.0, tex_b: float = 20.0, tex_a: float = 20.0,
        form: str = "kase") -> amount.PairObs:
    fb = np.ones(8, np.float32)
    fa = None
    if cos is not None:  # vector at the requested cosine to fb
        ortho = np.zeros(8, np.float32)
        ortho[0], ortho[1] = 1.0, -1.0
        fa = (cos * fb / np.linalg.norm(fb) + np.sqrt(max(0.0, 1 - cos**2)) * ortho / np.linalg.norm(ortho)).astype(np.float32)
    return amount.PairObs(form, "box", ab, aa, fb if cos is not None else None, fa, tex_before=tex_b, tex_after=tex_a)


@pytest.fixture
def table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    p = tmp_path / "amount_interval.json"
    p.write_text(json.dumps({"pipeline": {"*": [-0.1, 0.2, 100], "hromada|lo": [-0.02, 0.05, 50]},
                             "*": {"*": [-0.3, 0.3, 10]}}), encoding="utf-8")
    monkeypatch.setattr(amount, "INTERVAL_PATH", p)
    return p


def test_forma_from_menu_wins_then_name_rule_then_old_form() -> None:
    assert amount.forma_of("rizoto s masem", "sypke", "hromada") == "hromada"
    assert amount.forma_of("máslo 10 g", "kase") == "balene"
    assert amount.forma_of("džem jahodový", "kase") == "balene"
    assert amount.forma_of("jogurt bílý", "kase") == "balene"
    assert amount.forma_of("polévka celerová krémová", "tekute") == "tekute"
    assert amount.forma_of("chléb", "kusy") == "kusy"
    assert amount.forma_of("krůtí frikasé", "platek") == "kusy"  # until meal_context says hromada
    assert amount.forma_of("medový perník", "kase") == "hromada"  # "med" only as a word


def test_packaged_is_eaten_untouched_or_undetermined_never_a_share() -> None:
    assert amount.packaged(None, obs(aa=0.0)) == (0.0, "balene_zmizelo")
    assert amount.packaged(None, obs(aa=0.41, cos=0.97)) == (1.0, "balene_netknuto")
    assert amount.packaged(None, obs(aa=0.05, cos=0.4)) == (0.0, "balene_prazdne")  # scraped out
    assert amount.packaged(None, obs(aa=0.9, cos=0.3)) == (1.0, "balene_otevrene_plne")  # opened != eaten
    assert amount.packaged(None, obs(aa=0.2, cos=0.4)) == (None, "balene_neurceno")  # opened, half visible
    assert amount.packaged(None, obs(aa=0.30, cos=0.85)) == (None, "balene_neurceno")
    # no geometry (VLM answer): snap to eaten / untouched, the middle stays undetermined
    assert amount.packaged(0.1, None)[0] == 0.0
    assert amount.packaged(0.9, None)[0] == 1.0
    assert amount.packaged(0.5, None)[0] is None


def test_finalize_packaged_point_or_unknown(table: Path) -> None:
    e = amount.finalize(0.37, "balene", "gemini")
    assert (e.remaining, e.confidence) == (None, "neurceno")
    e = amount.finalize(None, "balene", "pipeline", obs(aa=0.0))
    assert (e.remaining, e.lo, e.hi, e.confidence) == (0.0, 0.0, 0.0, "nizka")


def test_salad_dressing_is_not_leftover(table: Path) -> None:
    thin_smooth = obs(ab=0.4, aa=0.06, tex_b=30.0, tex_a=6.0)
    e = amount.finalize(0.12, "hromada", "pipeline", thin_smooth, recipe="salát okurkový")
    assert e.remaining == 0.0 and e.method.endswith("+nalev") and e.lo == 0.0 and e.hi > 0
    # real salad left (textured) stays; a non-salad with the same look stays too
    assert amount.finalize(0.12, "hromada", "pipeline", obs(ab=0.4, aa=0.06, tex_b=30, tex_a=28), recipe="salát zelný").remaining == 0.12
    assert amount.finalize(0.12, "hromada", "pipeline", thin_smooth, recipe="rizoto").remaining == 0.12


def test_area_to_mass_only_for_area_sources() -> None:
    assert amount.finalize(0.25, "hromada", "x", raw_is_area=True).remaining == pytest.approx(0.125)
    assert amount.finalize(0.25, "hromada", "x").remaining == 0.25  # mass estimator: untouched
    assert amount.finalize(0.25, "kusy", "x", raw_is_area=True).remaining == pytest.approx(0.25**1.25)
    assert amount.finalize(1.3, "hromada", "x", raw_is_area=True).remaining == 1.0


def test_interval_from_table_per_source_forma_band(table: Path) -> None:
    e = amount.finalize(0.03, "hromada", "pipeline")
    assert (e.lo, e.hi) == pytest.approx((0.01, 0.08)) and e.confidence == "ok"
    e = amount.finalize(0.6, "kusy", "pipeline")  # no cell -> source-wide
    assert (e.lo, e.hi) == pytest.approx((0.5, 0.8)) and e.confidence == "nizka"  # 30 pp > OK_WIDTH
    e = amount.finalize(0.6, "kusy", "gemini")  # unknown source -> "*" table, wide -> nizka
    assert (e.lo, e.hi) == pytest.approx((0.3, 0.9)) and e.confidence == "nizka"
    e = amount.finalize(0.0, "hromada", "pipeline")
    assert e.lo == 0.0 and e.lo <= e.remaining <= e.hi  # clipped to [0, 1], contains the point


def test_no_table_means_no_interval_and_low_confidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(amount, "INTERVAL_PATH", tmp_path / "missing.json")
    e = amount.finalize(0.4, "hromada", "pipeline")
    assert (e.remaining, e.lo, e.hi, e.confidence) == (0.4, None, None, "nizka")


def test_soup_interval_spans_uncalibrated_bowls() -> None:
    o = amount.PairObs("tekute", "bowl", 0.5, 0.5 * 0.714)
    raw, _ = amount.soup_remaining(o)
    e = amount.finalize(raw, "tekute", "pipeline", o)
    assert e.lo <= e.remaining <= e.hi
    assert e.lo == pytest.approx(amount.soup_share(0.714, 0.85)) and e.hi == pytest.approx(amount.soup_share(0.714, 0.55))
    full = amount.PairObs("tekute", "bowl", 0.5, 0.5)
    assert amount.finalize(1.0, "tekute", "pipeline", full).lo == 1.0  # untouched bowl: no doubt


def test_calibrate_from_any_estimator_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from training import train_amount

    monkeypatch.setattr(amount, "INTERVAL_PATH", tmp_path / "iv.json")
    rng = np.random.default_rng(0)
    lines = ["odhad,pravda,forma,zdroj,skupina"]
    for i in range(120):
        p = float(rng.uniform(0, 1))
        lines.append(f"{p:.3f},{min(1, max(0, p + rng.normal(0, 0.1))):.3f},{'hromada' if i % 2 else 'kusy'},gemini,d{i % 4}")
    csv_p = tmp_path / "gemini.csv"
    csv_p.write_text("\n".join(lines), encoding="utf-8")
    train_amount.calibrate(str(csv_p), None)
    t = json.loads((tmp_path / "iv.json").read_text(encoding="utf-8"))
    assert set(t) == {"gemini"} and "hromada" in t["gemini"] and "*" in t["gemini"]
    q10, q90, n = t["gemini"]["*"]
    assert q10 < 0 < q90 and n == 120
    e = amount.finalize(0.5, "hromada", "gemini")
    assert e.lo < 0.5 < e.hi


@dataclass(frozen=True)
class MealComp:  # menu.meal_context Component shape (status/odhad.md): carries `forma`
    recipe: str
    form: str
    container: str
    prompt: str
    energy_kj: float
    protein_g: float
    carbs_g: float
    fat_g: float
    forma: str


def test_pipeline_uses_meal_context_forma_and_rules(table: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []
    monkeypatch.setattr(amount, "remaining", lambda o: (called.append(o.form), (0.4, "lgbm"))[1])
    butter = MealComp("máslo", "kase", "box", "butter portion", 300, 0, 0, 30, "balene")
    r = pipeline._measured(butter, "box", obs(aa=0.0), False)
    assert (r.remaining, r.method, r.forma) == (0.0, "balene_zmizelo", "balene") and called == []
    frik = MealComp("krůtí frikasé", "platek", "plate", "meat", 1439, 35.6, 0, 0, "hromada")
    r = pipeline._measured(frik, "plate", obs(form="platek"), False)
    assert r.forma == "hromada" and r.method == "lgbm" and r.remaining == 0.4
    assert r.remaining_lo is not None and r.remaining_lo <= 0.4 <= r.remaining_hi
    bread = Component("chléb", "kusy", "plate", "slice of bread", 400, 4, 0, 0)
    pipeline._measured(bread, "plate", obs(form="kusy"), False)
    assert called[-1] == "platek"  # unseen form goes to the closest trained one


def test_eaten_range_brackets_point() -> None:
    comps = [Component("rizoto", "sypke", "plate", "", 3492, 43.1, 0, 0), Component("x", "kase", "plate", "", 100, 1, 0, 0)]
    res = [pipeline.ComponentResult("rizoto", "sypke", "plate", 0.2, 0.8, "lgbm", 0.8 * 3492, 0.8 * 43.1,
                                    remaining_lo=0.1, remaining_hi=0.35),
           pipeline.ComponentResult("x", "kase", None, None, None, "not_found", None, None, confidence="neurceno")]
    e_lo, e_hi, p_lo, p_hi = pipeline.eaten_range(res, comps)
    assert e_lo == pytest.approx(0.65 * 3492) and e_hi == pytest.approx(0.9 * 3492)
    assert p_lo < 0.8 * 43.1 < p_hi


def test_forma_from_context_table_for_saturday_lunch() -> None:
    pipeline._FORMA_CACHE.clear()
    frik = Component("*krůtí frikasé se zeleninou D", "platek", "plate", "meat", 1439.48, 35.59, 0, 0)
    assert pipeline._forma(frik) == "hromada"  # table, not the name rule's "kusy"
    soup = Component("*polévka celerová krémová N + D", "tekute", "bowl", "soup", 855.6, 6.43, 0, 0)
    assert pipeline._forma(soup) == "tekute"
    assert pipeline._forma(Component("neznámé jídlo", "platek", "plate", "", 0, 0, 0, 0)) == "kusy"  # fallback


def test_any_estimator_output_goes_through_the_same_layer(table: Path) -> None:
    from app.vision.intake import LeftoverEstimate

    gemini = [{"name": "máslo", "fraction_left": 0.5, "confidence": "high"},
              {"name": "*krůtí frikasé se zeleninou D", "fraction_left": 0.3, "confidence": "medium"},
              LeftoverEstimate("rizoto", 0.1, 0.0, 0.3, "medium", "pipeline")]
    out = pipeline.finalize_estimates(gemini)
    assert all(isinstance(e, LeftoverEstimate) for e in out)
    assert out[0].fraction_left is None and out[0].confidence == "unknown"  # half a butter pack: undetermined
    assert out[1].fraction_left == 0.3 and out[1].lo == pytest.approx(0.0) and out[1].hi == pytest.approx(0.6)  # "*" table
    assert (out[2].lo, out[2].hi) == pytest.approx((0.0, 0.3))  # calibrated "pipeline" table (*|mid: none -> *)


def test_analysis_to_shared_schema(table: Path) -> None:
    res = pipeline.Analysis([pipeline.ComponentResult("rizoto", "sypke", "plate", 0.03, 0.97, "lgbm", 0, 0,
                                                      remaining_lo=0.01, remaining_hi=0.08, forma="hromada"),
                             pipeline.ComponentResult("x", "kase", None, None, None, "not_found", None, None,
                                                      confidence="neurceno")], 0, 0, 0, 0)
    a, b = pipeline.to_estimates(res)
    assert (a.fraction_left, a.lo, a.hi, a.confidence, a.source) == (0.03, 0.01, 0.08, "high", "vision")
    assert (b.fraction_left, b.confidence) == (None, "unknown")
