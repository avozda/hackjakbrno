"""Meal context table (training/build_meal_context.py), menu.meal_context and vision intake/risk."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.vision import intake, menu
from app.vision.intake import Interval
from training import build_meal_context as b

SAT = "2026-11-28"


@pytest.fixture(scope="module")
def table():
    return b.build()


# ---------------------------------------------------------------- table
def test_table_covers_week_diets_and_matches_kitchen_energy(table):
    assert sorted(table["datum"].unique()) == [f"2026-11-{d}" for d in range(23, 30)]
    assert sorted(table["dieta"].unique()) == ["3", "4", "9"]
    assert table.height == 245  # one row per recipe row of nutricni-hodnoty-receptury-doplnene.csv
    assert table.columns == b.COLUMNS
    assert table["gramy_zdroj"].is_in(["nazev", "doplneni", "norma", "suroviny", "odhad"]).all()
    assert table["gramy_norma"].null_count() == 0


def test_shares_sum_to_one_per_tray(table):
    import polars as pl

    sums = table.group_by("datum", "dieta", "podnos").agg(pl.col("podil_kj").sum())
    assert sums["podil_kj"].min() > 0.998 and sums["podil_kj"].max() < 1.002


def test_prompts_unique_within_every_tray(table):
    import polars as pl

    dup = table.group_by("datum", "dieta", "podnos").agg(
        (pl.col("prompt").n_unique() == pl.len()).alias("ok"))
    assert dup["ok"].all(), dup.filter(~pl.col("ok"))


def test_diet9_second_meals_ride_on_first_tray(table):
    import polars as pl

    sub = table.filter((pl.col("dieta") == "9") & pl.col("jidlo").is_in(["Př", "V2"]))
    assert sub.height > 0
    assert set(zip(sub["jidlo"], sub["podnos"])) <= {("Př", "Sn"), ("V2", "Ve")}


@pytest.mark.parametrize(("name", "kat", "forma"), [
    ("*polévka celerová krémová N + D", "polevka", "tekute"),
    ("*rizoto s masem,zeleninou a sýrem d.3,9,BLP", "smisene", "hromada"),
    ("*těstoviny špecle", "priloha", "hromada"),
    ("*krůtí frikasé se zeleninou D", "maso", "hromada"),
    ("*máslo (10 g) 1 ks", "balene", "balene"),
    ("*jogurt bílý 1 ks", "balene", "balene"),
    ("*džem dia 1ks", "balene", "balene"),
    ("*ROHLIK_rohlík 1 ks", "pecivo", "celek"),
    ("*ROHLIK_rohlík 2ks", "pecivo", "kusy"),
    ("*CHLEB_chléb 0,12", "pecivo", "kusy"),
    ("*sýr Eidam 50g kg", "balene", "kusy"),
    ("*sýr Eidam 50g ks", "balene", "kusy"),
    ("*šunka vakuovaná 0,10", "balene", "kusy"),
    ("*salám šunkový zauzený", "balene", "kusy"),
    ("*šunka mini 50g", "balene", "balene"),
    ("*žemlovka s tvarohem a jablky D", "smisene", "hromada"),
    ("*vepřové maso - pečené(k zelenině)-D", "maso", "kusy"),
    ("*jablko", "ovoce", "celek"),
    ("salát okurkový - N", "zelenina", "hromada"),
    ("*MLEKO_mléko svačina", "napoj", "tekute"),
])
def test_category_rules(name, kat, forma):
    assert b.category(name) == (kat, forma)


def test_fixed_prompt_disambiguations():
    assert menu.describe("*pomazánka z rybího filé N") == "fish spread"
    assert menu.describe("*pečené filé na bylinkách D") == "baked fish fillet with herbs"
    assert menu.describe("*CHLEB FINSKÝ_chléb") == "dark rye bread slices"


@pytest.mark.parametrize(("text", "meat", "grams"), [
    ("85-95g", None, 90), ("200g/250g", None, 200), ("120g/60g", None, 120), ("80,120,160g", None, 120),
    ("50/80g", "kuř", 80), ("50/80g", "vepř", 50), ("200ml", None, 200),
])
def test_norm_range_rules(text, meat, grams):
    assert b.parse_norm(text, meat)[0] == grams


@pytest.mark.parametrize(("name", "grams"), [
    ("*máslo (10 g) 2 ks", 20), ("*chléb_chléb 0,12", 120), ("*šunka 0,05 kg", 50),
    ("*šunka vakuovaná 0,10", 100), ("*jogurt dia 150g", 150), ("*rizoto s masem d.3,9,blp", None),
])
def test_name_grams(name, grams):
    assert b.name_grams(name.lower()) == grams


def test_saturday_lunch_portions(table):
    import polars as pl

    sat = table.filter((pl.col("datum") == SAT) & (pl.col("podnos") == "Ob"))
    by = {(r["dieta"], r["receptura"]): r for r in sat.iter_rows(named=True)}
    riz = by[("3", "*rizoto s masem,zeleninou a sýrem d.3,9,BLP")]
    assert riz["gramy_zdroj"] == "suroviny" and 300 < riz["gramy_norma"] < 500  # no norm for risotto
    assert riz["podil_kj"] == pytest.approx(3491.5 / (3491.5 + 855.6 + 226.56), abs=1e-4)
    assert by[("3", "*polévka celerová krémová N + D")]["gramy_norma"] == 200
    assert by[("9", "*salát zelný s koprem")]["gramy_norma"] == 120
    spe = by[("4", "*těstoviny špecle")]
    assert (spe["gramy_norma"], spe["gramy_zdroj"]) == (120, "doplneni")  # kitchen-stated, not the 200 g norm
    assert by[("4", "*krůtí frikasé se zeleninou D")]["gramy_norma"] == 250


def test_meat_with_gravy_adds_sauce_norm(table):
    import polars as pl

    sv = table.filter(pl.col("receptura") == "*hovězí svíčková D").row(0, named=True)
    assert sv["gramy_norma"] == 50 + 200  # beef 50 g + Omáčky 200 g (milk-thickened)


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
def test_eaten_point_and_interval():
    comps = menu.meal_context(SAT, "Ob", "3")  # rizoto, polévka, salát
    r = intake.eaten(comps, [(0.5, 0.4, 0.6), 0.0, None])
    served = 3491.5 + 855.6 + 226.56
    assert r.kj_porce == pytest.approx(served)
    assert r.kj.point == pytest.approx(0.5 * 3491.5 + 855.6)
    assert r.kj.lo == pytest.approx(0.4 * 3491.5 + 855.6)  # salát unknown -> 0 eaten at worst
    assert r.kj.hi == pytest.approx(0.6 * 3491.5 + 855.6 + 226.56)  # ... and all eaten at best
    assert r.bilkoviny_g.point == pytest.approx(0.5 * 43.13 + 6.43)
    assert r.podil_porce.point == pytest.approx(r.kj.point / served)
    assert r.items[2].left == Interval(1.0, 0.0, 1.0)


def test_eaten_accepts_tray_style_dicts_and_clamps():
    r = intake.eaten([{"energy_kj": 1000, "protein_g": 10}], [(1.4, -0.2, 0.9)])
    assert r.kj == Interval(0.0, 0.0, 1000.0)
    with pytest.raises(ValueError):
        intake.eaten([{"kj": 1}], [])


def test_eaten_empty_tray():
    r = intake.eaten([], [])
    assert r.kj_porce == 0 and r.podil_porce == Interval(0.0, 0.0, 0.0)


# ---------------------------------------------------------------- risk
@pytest.mark.parametrize(("history", "stav"), [
    ([0.3, 0.4], intake.RIZIKO),
    ([0.9, 0.3, 0.5], intake.RIZIKO),  # 50 % counts as low
    ([0.2, 0.3, 0.9, 0.8, 0.7], intake.OK),  # only the last 3 count
    ([0.3, 0.9, 0.8], intake.OK),
    ([(0.45, 0.4, 0.55), 0.3, 0.9], intake.NEJISTE),  # interval across the line: no alarm
    ([(0.45, 0.4, 0.55), (0.5, 0.45, 0.6), 0.9], intake.NEJISTE),
    ([(0.45, 0.4, 0.5), 0.3, 0.9], intake.RIZIKO),  # interval entirely ≤ 50 %
    ([0.2], intake.MALO_DAT),
    ([], intake.MALO_DAT),
])
def test_risk_rule(history, stav):
    assert intake.risk(history).stav == stav


def test_risk_from_intake_objects():
    comps = menu.meal_context(SAT, "Ob", "3")
    low = intake.eaten(comps, [0.8, 0.8, 0.8])
    assert intake.risk([low, low]).stav == intake.RIZIKO


# ---------------------------------------------------------------- gram uncertainty
def test_gram_interval_contains_point_and_widens_on_disagreement(table):
    import polars as pl

    t = table.filter(pl.col("gramy_min").is_not_null())
    assert t.height == table.height
    assert (t["gramy_min"] <= t["gramy_norma"]).all() and (t["gramy_norma"] <= t["gramy_max"]).all()
    sal = table.filter((pl.col("datum") == SAT) & (pl.col("receptura") == "*salát zelný s koprem")).row(0, named=True)
    assert sal["gramy_max"] == pytest.approx(sal["gramy_suroviny"])  # 310 g from ingredients vs 120 g norm
    maslo = table.filter(pl.col("receptura") == "*máslo (10 g) 1 ks").row(0, named=True)
    assert (maslo["gramy_min"], maslo["gramy_max"]) == (9.5, 10.5)


def test_two_rolls_counted_from_energy_are_pieces(table):
    import polars as pl

    two = table.filter((pl.col("receptura") == "*GRAHAM_grahamová banketka") & (pl.col("gramy_norma") == 40))
    assert two.height and (two["forma"] == "kusy").all()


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


def test_hints_prompt_block_adds_context_without_touching_measurement_lines():
    from app.vision import hints

    h = [{"name": "*polévka celerová krémová N + D", "fraction_left": 0.4, "confidence": "ok", "method": "level"}]
    plain = hints.prompt_block(h, with_context=False)
    full = hints.prompt_block(h, with_context=True)
    assert hints.prompt_block(h) == plain  # default: the measurement only, as app/tray/leftovers.py v1 had it
    assert full.startswith(plain) and "Meal context from the hospital kitchen" in full
    assert "Meal context" not in plain
    assert hints.context_block(["*neznámé jídlo"]) == ""
    est = hints.to_estimates(h)[0]
    assert (est.source, est.confidence, est.interval()) == ("vision", "medium", Interval(0.4, 0.2, pytest.approx(0.6)))


# ---------------------------------------------------------------- shared estimator schema
def test_leftover_estimate_intervals_and_aliases():
    E = intake.LeftoverEstimate
    assert E("x", 0.5, 0.3, 0.6, "low").interval() == Interval(0.5, 0.3, 0.6)  # explicit interval wins
    assert E("x", 0.5, confidence="high").interval() == Interval(0.5, 0.4, 0.6)
    assert E("x", 0.9, confidence="low").interval() == Interval(0.9, pytest.approx(0.55), 1.0)
    assert E("x", None).interval() == Interval(1.0, 0.0, 1.0)
    assert E("x", 0.3).interval() == Interval(0.3, 0.0, 1.0)  # unknown confidence: anything possible
    g = E.from_dict({"index": 1, "name": "a", "fraction_left": "0.25", "confidence": "medium", "note": "n"}, "gemini")
    assert (g.recipe, g.fraction_left, g.confidence, g.source) == ("a", 0.25, "medium", "gemini")
    assert E.from_dict({"name": "a", "fraction_left": None, "confidence": "neurceno"}).confidence == "unknown"
    assert E.from_dict(g.to_dict()) == g
    assert set(intake.ESTIMATE_JSON_SCHEMA["required"]) <= set(g.to_dict())


def test_eaten_from_estimates_is_order_free_and_missing_is_unknown():
    comps = menu.meal_context(SAT, "Ob", "3")  # rizoto, polévka, salát
    est = [{"recipe": "salát okurkový - N", "fraction_left": 0.0, "lo": 0.0, "hi": 0.0, "confidence": "high"},
           intake.LeftoverEstimate("*rizoto s masem,zeleninou a sýrem d.3,9,BLP", 0.5, 0.4, 0.6, "medium", "local_llm")]
    r = intake.eaten_from_estimates(comps, est)
    assert r.kj.point == pytest.approx(0.5 * 3491.5 + 226.56)  # soup missing -> assumed untouched
    assert r.kj.hi == pytest.approx(0.6 * 3491.5 + 855.6 + 226.56)
    assert r.items[1].left == Interval(1.0, 0.0, 1.0)


def test_gram_source_matches_where_the_number_comes_from(table):
    prefix = {"nazev": "gramáž z názvu", "doplneni": "doplnění:", "norma": "gramaz:",
              "suroviny": ("balení", "suroviny ÷"), "odhad": "typická"}
    for zdroj, note in zip(table["gramy_zdroj"], table["poznamka"], strict=True):
        assert note.startswith(prefix[zdroj]), (zdroj, note)


# ---------------------------------------------------------------- forced per-tray answer schema
def _answer(comps, frac="0.5", **over):
    items = {intake.item_key(c): {"category": intake.zadani_category(c), "seen_after": "about half left",
                                  "fraction_left": frac, "confidence": "medium"} for c in comps}
    items.update(over)
    return {"items": items}


@pytest.mark.parametrize(("dieta", "keys", "cats"), [
    ("3", ["rizoto s masem,zeleninou a sýrem d.3,9,BLP", "polévka celerová krémová N + D", "salát okurkový - N"],
     ["smisene", "polevka", "zelenina"]),
    ("4", ["krůtí frikasé se zeleninou D", "polévka celerová krémová N + D", "těstoviny špecle"],
     ["maso", "polevka", "priloha"]),
    ("9", ["rizoto s masem,zeleninou a sýrem d.3,9,BLP", "polévka celerová krémová N + D", "salát zelný s koprem"],
     ["smisene", "polevka", "zelenina"]),
])
def test_schema_for_saturday_lunch(dieta, keys, cats):
    comps = menu.meal_context(SAT, "Ob", dieta)
    s = intake.estimate_schema_for(comps)
    items = s["properties"]["items"]
    assert s["required"] == ["items"] and s["additionalProperties"] is False
    assert list(items["properties"]) == keys and items["required"] == keys and items["additionalProperties"] is False
    for k, cat in zip(keys, cats, strict=True):
        it = items["properties"][k]
        assert list(it["properties"]) == ["category", "seen_after", "fraction_left", "confidence"]  # observe first
        assert it["properties"]["category"]["enum"] == [cat]
        assert it["properties"]["fraction_left"]["enum"] == [f"{i / 10:g}" for i in range(11)] + ["unknown"]
        assert it["properties"]["confidence"]["enum"] == ["high", "medium", "low"]
        assert it["additionalProperties"] is False
    assert intake.parse_estimates(comps, _answer(comps))[0].fraction_left == 0.5


def test_schema_uses_only_portable_keywords():
    import json

    s = json.dumps(intake.estimate_schema_for(menu.meal_context(SAT, "Sn", "9")))
    for kw in ("minLength", "maxLength", "const", "anyOf", "minimum", "maximum", '"number"'):
        assert kw not in s


def test_pack_items_have_coarse_scale():
    comps = menu.meal_context(SAT, "Sn", "9")
    s = intake.estimate_schema_for(comps)["properties"]["items"]["properties"]
    assert s["máslo (10 g) 1 ks"]["properties"]["fraction_left"]["enum"] == ["0", "0.5", "1", "unknown"]
    bad = _answer(comps, **{"máslo (10 g) 1 ks": {"category": "ostatni", "seen_after": "opened",
                                                  "fraction_left": "0.3", "confidence": "low"}})
    with pytest.raises(intake.EstimateSchemaError, match="máslo.*not on the scale"):
        intake.parse_estimates(comps, bad)


def _set(i, field, value):
    return lambda a, k: a["items"][k[i]].__setitem__(field, value)


@pytest.mark.parametrize(("mutate", "msg"), [
    (lambda a, k: a["items"].pop(k[0]), "missing item: rizoto"),
    (lambda a, k: a["items"].__setitem__("guláš", dict(a["items"][k[1]])), "item not on this tray: guláš"),
    (_set(0, "fraction_left", "0.33"), "not on the scale"),
    (_set(0, "fraction_left", 0.33), "not on the scale"),
    (_set(0, "fraction_left", "lots"), "not on the scale"),
    (_set(0, "fraction_left", 1.5), "outside 0..1"),
    (_set(0, "confidence", "sure"), "confidence 'sure'"),
    (lambda a, k: a["items"][k[0]].pop("seen_after"), "missing field seen_after"),
    (_set(0, "seen_after", " "), "non-empty"),
    (_set(0, "grams", 100), "unexpected field grams"),
    (_set(0, "category", "maso"), "should be 'smisene'"),
])
def test_answer_off_schema_is_rejected(mutate, msg):
    comps = menu.meal_context(SAT, "Ob", "3")
    ans = _answer(comps)
    mutate(ans, [intake.item_key(c) for c in comps])
    with pytest.raises(intake.EstimateSchemaError, match=msg):
        intake.parse_estimates(comps, ans)


def test_answer_text_numbers_on_scale_and_unknown():
    import json

    comps = menu.meal_context(SAT, "Ob", "3")
    ans = _answer(comps)
    k = [intake.item_key(c) for c in comps]
    ans["items"][k[0]] = dict(ans["items"][k[0]], fraction_left=0.2)  # a number exactly on the scale is accepted
    ans["items"][k[2]] = dict(ans["items"][k[2]], fraction_left="unknown")
    est = intake.parse_estimates(comps, json.dumps(ans, ensure_ascii=False), "x")
    assert [e.fraction_left for e in est] == [0.2, 0.5, None]
    assert est[2].interval() == Interval(1.0, 0.0, 1.0)
    with pytest.raises(intake.EstimateSchemaError, match="not JSON"):
        intake.parse_estimates(comps, "{oops")


def test_from_dict_rejects_instead_of_filling():
    E = intake.LeftoverEstimate
    with pytest.raises(intake.EstimateSchemaError):
        E.from_dict({"name": "a", "fraction_left": "lots"})
    with pytest.raises(intake.EstimateSchemaError):
        E.from_dict({"name": "a", "fraction_left": 0.5, "confidence": "certain"})
    with pytest.raises(intake.EstimateSchemaError):
        E.from_dict({"name": "a", "fraction_left": 0.55}, scale=intake.SCALE)
    assert E.from_dict({"name": "a", "fraction_left": None, "confidence": "neurceno"}).fraction_left is None


def test_ask_validated_retries_then_unknown():
    comps = menu.meal_context(SAT, "Ob", "3")
    answers = iter([{"items": {}}, _answer(comps, frac="0.9")])
    est, errs = intake.ask_validated(comps, lambda: next(answers), "fake", retries=1)
    assert [e.fraction_left for e in est] == [0.9] * 3 and len(errs) == 1
    est, errs = intake.ask_validated(comps, lambda: {"items": {}}, "fake", retries=1)
    assert len(errs) == 2 and all(e.fraction_left is None and e.interval() == Interval(1.0, 0.0, 1.0) for e in est)
    assert "off schema" in est[0].note


def test_backend_request_shapes_carry_the_same_schema():
    s = intake.estimate_schema_for(menu.meal_context(SAT, "Ob", "4"))
    assert intake.ollama_request(s) == {"format": s}
    rf = intake.openai_request(s)["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["schema"] is s and rf["json_schema"]["strict"]
    assert intake.vllm_extra_body(s) == {"structured_outputs": {"json": s}}

    class FakeModel:
        def with_structured_output(self, schema, method):
            return (schema, method)

    assert intake.langchain_structured(FakeModel(), s) == (s, "json_schema")


def test_vlm_estimate_tray_sends_context_and_schema(monkeypatch):
    import json as js

    from app.vision import vlm

    comps = menu.meal_context(SAT, "Ob", "9")
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": js.dumps(_answer(comps, frac="0.1"), ensure_ascii=False)}}

    def post(url, json, timeout):
        sent.update(json)
        return Resp()

    monkeypatch.setattr(vlm.requests, "post", post)
    est, errs = vlm.estimate_tray(b"b", b"a", comps, model="m")
    assert errs == [] and [e.fraction_left for e in est] == [0.1] * 3 and est[0].source == "ollama:m"
    assert sent["format"] == intake.estimate_schema_for(comps)
    assert "dressing or brine" in sent["messages"][0]["content"]
    assert len(sent["messages"][0]["images"]) == 2


def test_summary_by_challenge_category():
    comps = menu.meal_context(SAT, "Ob", "3")
    r = intake.eaten(comps, [0.5, 0.0, 1.0])
    s = intake.summary_by_category(comps, r)
    assert set(s) == {"smisene", "polevka", "zelenina"}
    assert s["smisene"]["kj"] == pytest.approx(0.5 * 3491.5) and s["zelenina"]["kj"] == 0
