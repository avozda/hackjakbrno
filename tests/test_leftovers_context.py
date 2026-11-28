"""app/tray/leftovers.py switches LEFTOVER_PROMPT / LEFTOVER_HINTS / LEFTOVER_CROPS. Fake backends, no network."""

import hashlib
import importlib
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from app.tray import leftovers
from app.tray.menu import Recipe

RECIPES = [  # 23. 11. lunch, diet 3 (in the kitchen context table)
    Recipe("Ob", "*polévka drůbeží s drobením N + D", 271.57, 4.66, 9.06, 0.75),
    Recipe("Ob", "*vepřová pečeně selská N", 1633.40, 27.99, 7.74, 27.15),
    Recipe("Ob", "*brambory vařené N", 510.00, 3.80, 26.20, 0.20),
    Recipe("Ob", "*kapusta - N", 492.42, 2.20, 7.06, 9.25),
]
SATURDAY_D3 = [
    Recipe("Ob", "*polévka celerová krémová N + D", 855.60, 6.43, 0, 0),
    Recipe("Ob", "*rizoto s masem,zeleninou a sýrem d.3,9,BLP", 3491.50, 43.13, 0, 0),
    Recipe("Ob", "salát okurkový - N", 226.56, 0.61, 0, 0),
]
HINTS = [
    {"name": RECIPES[0].name, "fraction_left": 0.4, "confidence": "ok", "method": "soup_level"},
    {"name": RECIPES[1].name, "fraction_left": None, "confidence": "neurceno", "method": "not_found"},
    {"name": RECIPES[2].name, "fraction_left": 0.0, "confidence": "nizka", "method": "area"},
    {"name": RECIPES[3].name, "fraction_left": 1.0, "confidence": "ok", "method": "area"},
]
# sha256 of the texts produced by the committed app/tray/leftovers.py build_prompt(RECIPES) and
# app/vision/hints.py prompt_block(HINTS) before the switches existed (checked at 3b12ad6): the default
# must not drift.
HEAD_PROMPT_SHA = "46c3aaf768ff31efcd93de7b176fe7266401b6a0de3954213eca0921dae38de8"
HEAD_HINTS_BLOCK_SHA = "9a7e0213d847b0e630b3fdbd8fb282f73083617d0b46d6407c222af43ff986ab"
SWITCHES = ("LEFTOVER_PROMPT", "LEFTOVER_HINTS", "LEFTOVER_CROPS", "LEFTOVER_PREPROCESS")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def jpeg(color=(200, 200, 200), size=(64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def v1_reply(fracs, overall=0.5):
    return {"same_tray": True, "overall_fraction_left": overall, "extra_food_seen": "",
            "items": [{"index": i, "fraction_left": f, "confidence": "high", "note": f"n{i}"}
                      for i, f in enumerate(fracs, 1) if f is not None]}


def v2_reply(fracs, overall=None, conf="high", drop=()):
    items = {f"item_{i}": {"before": f"full {i}", "after": f"left {i}", "fraction_left": f, "confidence": conf}
             for i, f in enumerate(fracs, 1) if i not in drop}
    mean = sum(fracs) / len(fracs)
    return {"same_tray": True, "items": items, "overall_fraction_left": mean if overall is None else overall,
            "extra_food_seen": ""}


class OldBackend:
    """The tests' existing backend shape: ask(prompt, before, after) only."""

    name = "old"

    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def ask(self, prompt, before, after):
        self.prompts.append(prompt)
        return self.replies.pop(0)


class NewBackend(OldBackend):
    name = "new"

    def __init__(self, replies):
        super().__init__(replies)
        self.kwargs = []

    def ask(self, prompt, before, after, schema=None, crops=None):
        self.kwargs.append({"schema": schema, "crops": crops})
        return super().ask(prompt, before, after)


@pytest.fixture(autouse=True)
def _switches_off(monkeypatch):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)


def run(backend, recipes=RECIPES, **env):
    mp = pytest.MonkeyPatch()
    for k, v in env.items():
        mp.setenv(k, v)
    try:
        return leftovers.estimate_leftovers(jpeg(), jpeg(), recipes, backend=backend, samples=1)
    finally:
        mp.undo()


def fake_hints(monkeypatch, hints=HINTS):
    hints_mod = importlib.import_module("app.vision.hints")
    monkeypatch.setattr(hints_mod, "leftover_hints", lambda b, a, r: hints)
    return hints_mod


# ---------------------------------------------------------------- default v2; v1 = the committed behaviour
@pytest.mark.parametrize("env", [{}, {"LEFTOVER_PROMPT": "v3"}, {"LEFTOVER_PROMPT": "V2 "}])
def test_default_is_v2(env):
    be = NewBackend([v2_reply([0.0, 1.0, 0.25, 0.0])])
    run(be, **env)
    assert be.prompts[0] == leftovers.build_prompt_v2(RECIPES, leftovers._meal_context(RECIPES))
    assert be.kwargs[0]["schema"] is not None


@pytest.mark.parametrize("env", [{}, {"LEFTOVER_HINTS": "x"}, {"LEFTOVER_CROPS": "0"}])
def test_v1_prompt_is_the_committed_one(env):
    be = OldBackend([v1_reply([0.0, 1.0, 0.25, 0.0])])
    run(be, LEFTOVER_PROMPT="v1", **env)
    assert sha(be.prompts[0]) == HEAD_PROMPT_SHA == sha(leftovers.build_prompt(RECIPES))


def test_v1_with_preprocess_appends_the_committed_hints_block(monkeypatch):
    fake_hints(monkeypatch)
    be = OldBackend([v1_reply([0.0, 1.0, 0.25, 0.0])])
    r = run(be, LEFTOVER_PROMPT="v1", LEFTOVER_PREPROCESS="vision")
    block = be.prompts[0][len(leftovers.build_prompt(RECIPES)):]
    assert be.prompts[0].startswith(leftovers.build_prompt(RECIPES)) and sha(block) == HEAD_HINTS_BLOCK_SHA
    assert r.preprocess == HINTS and not any("disagree" in w for w in r.warnings)


def test_v1_new_backend_gets_no_extra_arguments():
    be = NewBackend([v1_reply([0.0, 1.0, 0.25, 0.0])])
    run(be, LEFTOVER_PROMPT="v1")
    assert be.kwargs == [{"schema": None, "crops": None}]


def test_v2_old_backend_v1_answer_gives_the_same_rows():
    rows = {k: run(OldBackend([v1_reply([0.0, 1.0, 0.25, 0.0], overall=0.3)]), **env).items
            for k, env in (("v1", {"LEFTOVER_PROMPT": "v1"}), ("v2", {}))}
    assert rows["v1"] == rows["v2"]


# ---------------------------------------------------------------- overall vs items (v2 only)
def test_v1_ignores_overall_vs_items():
    r = run(OldBackend([v1_reply([0.0, 0.0, 0.1, 0.0], overall=0.9)]), LEFTOVER_PROMPT="v1")
    assert not r.needs_confirmation and r.warnings == []


def test_v2_overall_vs_portion_weighted_mean():
    # kitchen context grams: soup 200, pork with gravy 240, potatoes 200, kale 150; only the pork left = 240/790
    fracs = [0.0, 1.0, 0.0, 0.0]
    r = run(NewBackend([v2_reply(fracs, overall=0.6)]), LEFTOVER_PROMPT="v2")
    assert not r.needs_confirmation and r.warnings == []  # the name's 90 g of pork (90/640 = 0.14) would flag it
    r = run(NewBackend([v2_reply(fracs, overall=0.9)]), LEFTOVER_PROMPT="v2")
    assert r.needs_confirmation
    assert "overall estimate 0.90 disagrees with the portion-weighted item mean 0.30" in r.warnings


def test_v2_overall_check_without_context_weighs_by_the_portion_in_the_name(monkeypatch):
    monkeypatch.setattr(leftovers, "_meal_context", lambda recipes: None)
    # portions from the names: soup 200 ml, pork 90 g, potatoes 200 g, kale 150 g; pork and kale left = 240/640
    r = run(NewBackend([v2_reply([0.0, 1.0, 0.0, 1.0], overall=0.9)]), LEFTOVER_PROMPT="v2")
    assert "overall estimate 0.90 disagrees with the portion-weighted item mean 0.38" in r.warnings


def test_v2_overall_check_runs_on_context_grams_where_the_name_has_no_portion():
    recipes = [*RECIPES[:3], Recipe("Ob", "*jablko", 218, 0.3, 13.8, 0.2)]  # fruit: no portion in the name
    r = run(NewBackend([v2_reply([0.0, 0.0, 0.0, 0.0], overall=0.95)]), recipes, LEFTOVER_PROMPT="v2")
    assert r.items[3]["portion"] == {"amount": 99.0, "unit": "g"}  # filled from kitchen context grams
    assert r.needs_confirmation
    assert "overall estimate 0.95 disagrees with the portion-weighted item mean 0.00" in r.warnings


def test_v2_overall_check_skipped_without_any_weight():
    recipes = [*RECIPES[:3], Recipe("Ob", "*kiwi", 218, 0.3, 13.8, 0.2)]  # not in the table, no portion in the name
    r = run(NewBackend([v2_reply([0.0, 0.0, 0.0, 0.0], overall=0.95)]), recipes, LEFTOVER_PROMPT="v2")
    assert r.items[3]["portion"] is None
    assert not r.needs_confirmation and r.warnings == []


def test_v2_no_valid_item_raises_like_v1():
    empty = {"same_tray": True, "items": {}, "overall_fraction_left": 0.5, "extra_food_seen": ""}
    be = NewBackend([empty, empty])
    with pytest.raises(RuntimeError, match="no parseable answer"):
        run(be, LEFTOVER_PROMPT="v2")
    assert len(be.prompts) == 2


# ---------------------------------------------------------------- v2 schema and conversion
def test_v2_schema_requires_every_item_in_order():
    model = leftovers.reply_model_v2(3)
    s = model.model_json_schema()
    items = s["$defs"]["TrayItems"]
    assert items["required"] == ["item_1", "item_2", "item_3"] and items["additionalProperties"] is False
    obs = s["$defs"]["ItemObservation"]
    assert list(obs["properties"]) == ["before", "after", "fraction_left", "confidence"]
    assert obs["properties"]["fraction_left"]["minimum"] == 0 and obs["properties"]["fraction_left"]["maximum"] == 1
    assert list(s["properties"]) == ["same_tray", "items", "overall_fraction_left", "extra_food_seen"]
    with pytest.raises(ValueError):
        model.model_validate(v2_reply([0.5, 0.5], overall=0.5))  # item_3 missing
    model.model_validate(v2_reply([0.5, 0.5, 0.5]))


def test_v2_sends_schema_and_converts_back():
    be = NewBackend([v2_reply([0.0, 1.0, 0.25, 0.0])])
    r = run(be, LEFTOVER_PROMPT="v2")
    assert be.kwargs[0]["schema"].model_json_schema()["$defs"]["TrayItems"]["required"] == [
        "item_1", "item_2", "item_3", "item_4"]
    assert [i["fraction_left"] for i in r.items] == [0.0, 1.0, 0.25, 0.0]
    assert [i["note"] for i in r.items] == ["left 1", "left 2", "left 3", "left 4"]  # note = after
    assert set(r.items[0]) == set(run(OldBackend([v1_reply([0.0, 1.0, 0.25, 0.0])])).items[0])  # same row contract
    assert {"portion", "note", "estimated", "energy_kj"} <= set(r.items[0])
    assert r.raw[0]["items"][0]["before"] == "full 1"
    assert not r.needs_confirmation and r.warnings == []


def test_v2_incomplete_answer_is_asked_again_once():
    be = NewBackend([v2_reply([0.0, 1.0, 0.25, 0.0], drop=(2,)), v2_reply([0.0, 1.0, 0.25, 0.0])])
    r = run(be, LEFTOVER_PROMPT="v2")
    assert len(be.prompts) == 2 and not r.needs_confirmation and r.warnings == []


def test_v2_retry_tells_the_model_what_was_wrong():
    be = NewBackend([v2_reply([0.0, 1.0, 0.25, 0.0], drop=(2,)), v2_reply([0.0, 1.0, 0.25, 0.0])])
    run(be, LEFTOVER_PROMPT="v2")
    first, second = be.prompts
    assert second.startswith(first) and second != first
    assert "missing items 2" in second[len(first):] and "item_1 ... item_4" in second[len(first):]


def test_v2_two_incomplete_answers_are_merged():
    be = NewBackend([v2_reply([0.0, 0.9, 0.25, 0.0], drop=(3,)), v2_reply([0.0, 1.0, 0.25, 0.0], drop=(2,))])
    r = run(be, LEFTOVER_PROMPT="v2")
    assert len(be.prompts) == 2
    assert [i["fraction_left"] for i in r.items] == [0.0, 0.9, 0.25, 0.0]  # item 2 from the first answer
    assert all(i["estimated"] for i in r.items) and not r.needs_confirmation
    assert r.warnings == ["model answer completed from two attempts"]


@pytest.mark.parametrize("bad", [
    v2_reply([0.0, 1.0, 0.25, 0.0], overall=0.4, drop=(2,)),
    {**v2_reply([0.0, 1.0, 0.25, 0.0], overall=0.4),
     "items": {**v2_reply([0.0, 1.0, 0.25, 0.0])["items"],
               "item_2": {"after": "x", "fraction_left": 1.4, "confidence": "high"}}},
])
def test_v2_still_incomplete_falls_back_to_the_whole_tray_estimate(bad):
    be = NewBackend([bad, bad])
    r = run(be, LEFTOVER_PROMPT="v2")
    assert len(be.prompts) == 2
    assert r.items[1]["fraction_left"] == 0.4 and not r.items[1]["estimated"] and r.items[1]["confidence"] == "low"
    assert r.needs_confirmation
    assert any("incomplete after a retry" in w for w in r.warnings)
    assert any("no estimate for 'vepřová pečeně selská N'; used the whole-tray estimate 0.40" in w for w in r.warnings)


def test_combine_without_a_fallback_assumes_untouched():
    rows, warnings = leftovers.combine(RECIPES, [v1_reply([0.0, None, 0.25, 0.0])])
    assert rows[1]["fraction_left"] == 1.0 and not rows[1]["estimated"]
    assert warnings == ["model gave no estimate for 'vepřová pečeně selská N'; assumed untouched"]


# ---------------------------------------------------------------- food outside the menu, log
@pytest.mark.parametrize(("seen", "warned"), [("a banana and a yoghurt", True), ("", False), ("None.", False),
                                              ("no", False), ("N/A", False)])
def test_v2_food_outside_the_menu_is_a_warning(seen, warned):
    reply = {**v2_reply([0.0, 1.0, 0.25, 0.0]), "extra_food_seen": seen}
    r = run(NewBackend([reply]), LEFTOVER_PROMPT="v2")
    assert r.warnings == (["food in the photos that is not on the menu: a banana and a yoghurt"] if warned else [])
    assert not r.needs_confirmation and r.extra_food_seen == seen.strip()


def test_v1_does_not_warn_about_food_outside_the_menu():
    reply = {**v1_reply([0.0, 1.0, 0.25, 0.0]), "extra_food_seen": "a banana"}
    assert run(OldBackend([reply]), LEFTOVER_PROMPT="v1").warnings == []


def test_estimate_logs_how_much_context_the_prompt_had(caplog):
    recipes = [RECIPES[0], Recipe("Ob", "*neznámý knedlík", 100, 1, 1, 1)]
    with caplog.at_level("INFO", logger="app.tray.leftovers"):
        run(NewBackend([v2_reply([0.5, 0.5])]), recipes, LEFTOVER_PROMPT="v2")
    assert "prompt v2, meal context 1/2 items" in caplog.text


def test_meal_context_failure_is_logged(monkeypatch, caplog):
    real = importlib.import_module

    def no_vision(name, *a, **kw):
        if name.startswith("app.vision"):
            raise ModuleNotFoundError(name)
        return real(name, *a, **kw)

    monkeypatch.setattr(importlib, "import_module", no_vision)
    with caplog.at_level("INFO", logger="app.tray.leftovers"):
        run(NewBackend([v2_reply([0.0, 1.0, 0.25, 0.0])]), LEFTOVER_PROMPT="v2")
    assert "meal context unavailable" in caplog.text and "meal context 0/4 items" in caplog.text


def test_v2_with_old_backend_and_doubled_item():
    doubled = v1_reply([0.0, 1.0, 0.25, 0.0])
    doubled["items"].append({"index": 3, "fraction_left": 0.9, "confidence": "low", "note": "again"})
    be = OldBackend([doubled, v1_reply([0.0, 1.0, 0.25, 0.0], overall=0.3)])
    r = run(be, LEFTOVER_PROMPT="v2")
    assert len(be.prompts) == 2 and [i["fraction_left"] for i in r.items] == [0.0, 1.0, 0.25, 0.0]


def test_v2_items_reports_every_problem():
    items, problems = leftovers._v2_items({"items": {"item_1": {"fraction_left": 0.5}, "item_9": {}, "x": {}}}, 3)
    assert [i["index"] for i in items] == [1]
    assert problems == ["unexpected item 9", "unexpected item {}", "missing items 2, 3"]


# ---------------------------------------------------------------- v2 prompt: context vs fallback
def test_v2_prompt_has_context_rules_and_no_nutrients():
    be = NewBackend([v2_reply([0.0, 1.0, 0.25, 0.0])])
    run(be, LEFTOVER_PROMPT="v2")
    p = be.prompts[0]
    assert "1. chicken broth with egg barley (Czech: polévka drůbeží s drobením N + D) - soup, liquid, bowl;" in p
    assert "Items 2, 3 are usually served together on one plate." in p
    assert "liquid in a bowl/cup" in p and "kind:" not in p
    assert "energy" not in p and "kJ" not in p and "protein" not in p
    assert "item_1 ... item_4" in p and p.index("- before:") < p.index("- fraction_left:")


def test_v2_item_outside_the_table_keeps_adams_line_and_rule():
    recipes = [RECIPES[0], Recipe("Ob", "*neznámý knedlík", 100, 1, 1, 1)]
    be = NewBackend([v2_reply([0.5, 0.5])])
    run(be, recipes, LEFTOVER_PROMPT="v2")
    p = be.prompts[0]
    assert "1. chicken broth with egg barley" in p
    assert "2. neznámý knedlík  [kind: loose; normal portion 120 g]" in p
    assert leftovers.KIND_RULES["loose"] in p and leftovers.KIND_RULES["soup"] not in p


@pytest.mark.parametrize("break_it", ["no_csv", "no_module"])
def test_v2_without_context_falls_back_to_adams_lines(monkeypatch, break_it):
    if break_it == "no_csv":
        menu = importlib.import_module("app.vision.menu")
        monkeypatch.setattr(menu, "_load_context_from_iris", lambda: None)
        monkeypatch.setattr(menu, "CONTEXT_CSV", menu.CONTEXT_CSV.with_name("does_not_exist.csv"))
        menu._context_rows.cache_clear()
        monkeypatch.setattr(menu, "_context_rows", menu._context_rows)
    else:
        real = importlib.import_module

        def no_vision(name, *a, **kw):
            if name.startswith("app.vision"):
                raise ModuleNotFoundError(name)
            return real(name, *a, **kw)

        monkeypatch.setattr(importlib, "import_module", no_vision)
    be = NewBackend([v2_reply([0.0, 1.0, 0.25, 0.0])])
    r = run(be, LEFTOVER_PROMPT="v2")
    p = be.prompts[0]
    assert "1. polévka drůbeží s drobením N + D  [kind: soup; normal portion 200 ml]" in p
    assert leftovers.KIND_RULES["soup"] in p and "item_1 ... item_4" in p
    assert [i["fraction_left"] for i in r.items] == [0.0, 1.0, 0.25, 0.0]
    if break_it == "no_csv":
        importlib.import_module("app.vision.menu")._context_rows.cache_clear()


def test_v2_bread_swap_is_no_reason_for_low_confidence():
    # 24. 11. breakfast, label 2 (menu diet 4): the menu says toast, the photo shows two slices of bread
    breakfast = [Recipe("Sn", "*jablko", 218.00, 0.30, 13.80, 0.20), Recipe("Sn", "*máslo flora", 296.00, 0.00, 0.10, 8.00),
                 Recipe("Sn", "*šunka mini 50g", 167.00, 7.05, 1.30, 0.80),
                 Recipe("Sn", "*TOUST 4 PL_chléb", 1446.38, 11.50, 61.88, 4.75)]
    p = leftovers.build_prompt_v2(breakfast, leftovers._meal_context(breakfast))
    assert "4. white toast bread slices (Czech: TOUST 4 PL_chléb) - bread, pieces" in p
    assert p.count("the swap alone is no reason for low confidence") == 1
    lunch = leftovers.build_prompt_v2(RECIPES, leftovers._meal_context(RECIPES))  # no bread on the tray
    assert "swap alone" not in lunch


def test_saturday_d3_v2_prompt_snapshot():
    p = leftovers.build_prompt_v2(SATURDAY_D3, leftovers._meal_context(SATURDAY_D3))
    assert "1. creamy celery soup (Czech: polévka celerová krémová N + D) - soup, liquid, bowl; normal portion " \
           "~200 g (kitchen norm, likely 160-240 g)" in p
    assert "2. risotto with pork, vegetables and cheese" in p and "likely 292-542 g" in p
    assert "only the surface level in the bowl counts" in p and "dressing or brine" in p and "ONE item" in p
    assert "served together" not in p  # only the risotto is on a plate


# ---------------------------------------------------------------- LEFTOVER_HINTS=check
def test_check_keeps_numbers_out_and_flags_disagreement(monkeypatch):
    fake_hints(monkeypatch)
    be = OldBackend([v1_reply([0.0, 1.0, 0.25, 0.9])])  # kapusta: model 0.9 vs local 1.0 ok; soup 0.0 vs 0.4 off
    r = run(be, LEFTOVER_PREPROCESS="vision", LEFTOVER_HINTS="check")
    v2_prompt = leftovers.build_prompt_v2(RECIPES, leftovers._meal_context(RECIPES))
    assert be.prompts[0] == v2_prompt  # the local numbers do not anchor the model
    assert "model and local measurement disagree on 'polévka drůbeží s drobením N + D': model 0.00, local 0.40" \
        in r.warnings
    assert r.items[0]["confidence"] == "low" and r.items[3]["confidence"] == "high"
    assert r.needs_confirmation and r.preprocess == HINTS


def test_check_agreement_and_prompt_mode(monkeypatch):
    fake_hints(monkeypatch)
    r = run(OldBackend([v1_reply([0.3, 1.0, 0.1, 1.0], overall=0.6)]), LEFTOVER_PREPROCESS="vision",
            LEFTOVER_HINTS="check")
    assert not r.needs_confirmation and r.warnings == []
    be = OldBackend([v1_reply([0.0, 1.0, 0.25, 0.9])])
    r = run(be, LEFTOVER_PREPROCESS="vision")  # default: numbers go into the prompt, no comparison
    assert "about 40 % left" in be.prompts[0] and not any("local measurement" in w for w in r.warnings)


# ---------------------------------------------------------------- LEFTOVER_CROPS=1
CROPS = [{"items": [2, 3], "before": jpeg(), "after": jpeg()}]


def test_crops_on_go_to_the_backend(monkeypatch):
    hints_mod = importlib.import_module("app.vision.hints")
    monkeypatch.setattr(hints_mod, "container_crops", lambda b, a, r: CROPS)
    be = NewBackend([v1_reply([0.0, 1.0, 0.25, 0.0])])
    r = run(be, LEFTOVER_CROPS="1")
    assert be.kwargs[0]["crops"] == CROPS and be.prompts[0].endswith(leftovers.CROPS_NOTE)
    assert r.warnings == []
    old = OldBackend([v1_reply([0.0, 1.0, 0.25, 0.0])])
    run(old, LEFTOVER_CROPS="1")  # a 3-argument backend still works, it just gets no close-ups
    assert len(old.prompts) == 1


def test_crops_unavailable_or_off(monkeypatch):
    hints_mod = importlib.import_module("app.vision.hints")
    calls = []
    monkeypatch.setattr(hints_mod, "container_crops", lambda b, a, r: calls.append(1))
    be = NewBackend([v1_reply([0.0, 1.0, 0.25, 0.0])])
    r = run(be, LEFTOVER_CROPS="1")
    assert calls == [1] and be.kwargs[0]["crops"] is None and "container close-ups unavailable" in r.warnings
    assert be.prompts[0] == leftovers.build_prompt_v2(RECIPES, leftovers._meal_context(RECIPES))
    run(NewBackend([v1_reply([0.0, 1.0, 0.25, 0.0])]))
    assert calls == [1]  # off: never computed


def test_container_crops_never_raises_and_crop_size():
    hints_mod = importlib.import_module("app.vision.hints")
    assert hints_mod.container_crops(b"not a jpeg", b"x", RECIPES) is None
    assert hints_mod.container_crops(jpeg(), jpeg(), []) is None
    import numpy as np

    img = np.zeros((1200, 1600, 3), dtype=np.uint8)
    out = Image.open(io.BytesIO(hints_mod._crop_jpeg(img, (100, 100, 1500, 700))))
    assert max(out.size) <= hints_mod.CROP_MAX_EDGE


# ---------------------------------------------------------------- LlmBackend.ask (LangChain mocked)
class FakeRunnable:
    def __init__(self, out):
        self.out = out


class FakeBase:
    def __init__(self, out):
        self.out, self.bound = out, []

    def with_structured_output(self, schema, include_raw=False):
        self.bound.append((schema, include_raw))
        return FakeRunnable(self.out)


@pytest.fixture
def llm_backend(monkeypatch):
    llm = importlib.import_module("app.llm")
    sent = []

    def invoke(runnable, messages):
        sent.append(messages)
        return runnable.out

    monkeypatch.setattr(llm, "invoke_with_retry", invoke)

    def make(out):
        be = object.__new__(leftovers.LlmBackend)
        be.name, be._base = "fake", FakeBase(out)
        be._llm = FakeRunnable(leftovers.LeftoverReply(same_tray=True, overall_fraction_left=0.5, items=[],
                                                       extra_food_seen=""))
        return be, sent

    return make


def test_llm_backend_binds_schema_per_call_and_parses(llm_backend):
    model = leftovers.reply_model_v2(1)
    parsed = model.model_validate(v2_reply([0.4]))
    be, sent = llm_backend({"raw": None, "parsed": parsed, "parsing_error": None})
    out = be.ask("p", jpeg(), jpeg(), schema=model, crops=CROPS)
    assert out["items"]["item_1"]["after"] == "left 1" and be._base.bound == [(model, True)]
    texts = [c["text"] for c in sent[0][0]["content"] if c["type"] == "text"]
    assert texts == ["BEFORE (as served):", "AFTER (after the meal):", "Close-up of items 2, 3, BEFORE:",
                     "Close-up of items 2, 3, AFTER:", "p"]
    assert be.ask("p", jpeg(), jpeg())["same_tray"] is True  # no schema: the v1 path, unchanged


def test_llm_backend_returns_raw_json_when_schema_fails(llm_backend):
    raw = SimpleNamespace(content=[{"type": "text", "text": json.dumps(v2_reply([1.4]))}])
    be, _ = llm_backend({"raw": raw, "parsed": None, "parsing_error": ValueError("fraction_left > 1")})
    out = be.ask("p", jpeg(), jpeg(), schema=leftovers.reply_model_v2(1))
    assert out["items"]["item_1"]["fraction_left"] == 1.4  # handed to _v2_items, which rejects it
    be, _ = llm_backend({"raw": SimpleNamespace(content="not json"), "parsed": None, "parsing_error": "x"})
    assert be.ask("p", jpeg(), jpeg(), schema=leftovers.reply_model_v2(1)) == {}
