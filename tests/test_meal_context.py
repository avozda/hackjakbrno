"""menu.meal_context: the kitchen meal context (app/vision/kontext_jidel.csv)."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.vision import menu

SAT = "2026-11-28"




# ---------------------------------------------------------------- table










def test_fixed_prompt_disambiguations():
    assert menu.describe("*pomazánka z rybího filé N") == "fish spread"
    assert menu.describe("*pečené filé na bylinkách D") == "baked fish fillet with herbs"
    assert menu.describe("*CHLEB FINSKÝ_chléb") == "dark rye bread slices"










# ---------------------------------------------------------------- meal_context
def test_meal_context_saturday_diets():
    d3 = menu.meal_context(SAT, "Ob", "3")
    assert [c.kategorie for c in d3] == ["smisene", "polevka", "zelenina"]
    assert sum(c.podil_kj for c in d3) == pytest.approx(1, abs=1e-3)
    assert d3[0].kj == pytest.approx(3491.5) and d3[0].bilkoviny_g == pytest.approx(43.13)
    d2 = menu.meal_context(SAT, "Ob", "2")
    assert {c.receptura for c in d2} == {c.receptura for c in menu.meal_context(SAT, "Ob", 4)}


def test_meal_context_diet9_brings_second_meal():
    sn = menu.meal_context(SAT, "Sn", "9")
    assert {c.jidlo for c in sn} == {"Sn", "Př"}


def test_meal_context_unknown_diet_is_union_without_duplicates():
    u = menu.meal_context(SAT, "Ob", None)
    names = {c.receptura for c in u}
    for d in "349":
        assert {c.receptura for c in menu.meal_context(SAT, "Ob", d)} <= names
    assert len({c.prompt for c in u}) == len(u)
    assert sum(c.podil_kj for c in u) == pytest.approx(1, abs=1e-3)


def test_meal_context_defaults_from_clock():
    lunch = menu.meal_context(None, None, "3", now=datetime(2026, 11, 28, 12, 30))
    assert [c.receptura for c in lunch] == [c.receptura for c in menu.meal_context(SAT, "Ob", "3")]
    assert menu.meal_now(datetime(2026, 11, 28, 7)) == "Sn"
    assert menu.meal_now(datetime(2026, 11, 28, 18)) == "Ve"
    assert menu.meal_context("2030-01-01", "Ob", "3") == []


def test_label2_bread_prompt_is_generic():
    ve = menu.meal_context(SAT, "Ve", "2")
    bread = [c for c in ve if c.kategorie == "pecivo"]
    assert bread and all(c.prompt == "bread slices or bread roll" for c in bread)


def test_existing_classify_unchanged():
    assert menu.classify("*máslo (10 g) 1 ks")[2] == "butter portion"
    assert menu.classify("*polévka celerová krémová N + D")[2] == "soup"


# ---------------------------------------------------------------- intake






# ---------------------------------------------------------------- risk




# ---------------------------------------------------------------- gram uncertainty




# ---------------------------------------------------------------- text block for any VLM
def test_context_block_lists_items_and_form_rules():
    block = menu.context_block(menu.meal_context(SAT, "Ob", "9"))
    lines = block.splitlines()
    assert lines[1].startswith("1. risotto with pork") and "likely 292-542 g" in lines[1]
    assert "estimated from ingredients" in lines[1] and "69 % of the tray's energy" in lines[1]
    assert "dressing or brine" in block and "ONE item" in block and "surface level" in block
    assert "portion pack" not in block  # no packaged item on this tray
    assert menu.context_block([]) == ""


def test_components_for_recipes_matches_name_and_nearest_energy():
    from app.tray.menu import Recipe

    one = Recipe("V2", "*GRAHAM_grahamová banketka", 201.2, 2.0, 8.8, 0.04)
    two = {"name": "*GRAHAM_grahamová banketka", "energy_kj": 402.4}
    a, b_, missing = menu.components_for_recipes([one, two, "*neznámé jídlo"])
    assert (a.gramy_norma, b_.gramy_norma, missing) == (20, 40, None)
    block = menu.context_block([a, b_, missing], ["x", "y", "*neznámé jídlo"])
    assert "3. neznámé jídlo: not in the kitchen context table" in block




# ---------------------------------------------------------------- shared estimator schema






# ---------------------------------------------------------------- forced per-tray answer schema








def _set(i, field, value):
    return lambda a, k: a["items"][k[i]].__setitem__(field, value)














