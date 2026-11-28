"""Item kinds, intake arithmetic and the leftover estimator with a fake model."""

import io

import pytest
from PIL import Image

from app.api import leftovers as api_leftovers
from app.tray import intake, leftovers
from app.tray.items import BREAD, COUNTABLE, LOOSE, SOUP, display_name, item_kind, planned_portion, planned_portion_amount
from app.tray.menu import Recipe

RECIPES = [
    Recipe("Ob", "*polévka drůbeží s drobením N + D", 271.57, 4.66, 9.06, 0.75),
    Recipe("Ob", "*vepřová pečeně selská N", 1633.40, 27.99, 7.74, 27.15),
    Recipe("Ob", "*brambory vařené N", 510.00, 3.80, 26.20, 0.20),
    Recipe("Ob", "*kapusta - N", 492.42, 2.20, 7.06, 9.25),
]


def jpeg(color=(200, 200, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "JPEG")
    return buf.getvalue()


@pytest.mark.parametrize("name,kind", [
    ("*polévka květáková jemná N", SOUP),
    ("*CHLEB_chléb 0,12", BREAD),
    ("*ROHLIK_rohlík 2ks", BREAD),
    ("LOUP_loupáček 2ks", BREAD),
    ("*GRAHAM_grahamová banketka", BREAD),
    ("*jablko", COUNTABLE),
    ("*banán ks", COUNTABLE),
    ("*máslo flora", COUNTABLE),
    ("*šunka mini 50g", COUNTABLE),
    ("*sýr Eidam 50g kg", COUNTABLE),
    ("*tvaroháček", COUNTABLE),
    ("*pomazánka hermelínová", LOOSE),
    ("*vepřová pečeně selská N", LOOSE),
    ("*rýže jasmínová s černou čočkou", LOOSE),
])
def test_item_kind(name, kind):
    assert item_kind(name) == kind


def test_planned_portion_and_display_name():
    assert planned_portion("*polévka rajská s rýží D-DIA") == "200 ml"
    assert planned_portion("*šunka mini 50g") == "50 g"
    assert planned_portion("LOUP_loupáček 2ks") == "2 pieces"
    assert planned_portion("*pečené filé na bylinkách D") == "150 g"
    assert planned_portion("*něco neznámého") is None
    assert display_name("*CHLEB_chléb 0,12") == "chléb 0,12"
    assert display_name("*kapusta - N") == "kapusta - N"


def test_eaten_left_meat_ate_rest():
    out = intake.eaten(RECIPES, [0.0, 1.0, 0.0, 0.0])
    assert out["eaten"]["protein_g"] == pytest.approx(4.66 + 3.80 + 2.20)
    assert out["served"]["protein_g"] == pytest.approx(38.65)
    assert out["percent_eaten"]["protein"] == pytest.approx(27.6, abs=0.05)  # "half the plate", quarter of protein
    assert out["eaten"]["energy_kcal"] == pytest.approx((271.57 + 510 + 492.42) / 4.184, abs=0.1)


def test_eaten_clamps_and_checks_length():
    out = intake.eaten(RECIPES[:2], [-0.5, "junk"])
    assert [i["fraction_left"] for i in out["items"]] == [0.0, 1.0]
    with pytest.raises(ValueError):
        intake.eaten(RECIPES, [0.5])
    # dict recipes (as stored in the Task JSON) work too
    assert intake.eaten([RECIPES[0].dict()], [0.5])["eaten"]["energy_kj"] == pytest.approx(135.79, abs=0.01)


class FakeBackend:
    name = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def ask(self, prompt, before, after):
        self.prompts.append(prompt)
        assert before.startswith(b"\xff\xd8") and after.startswith(b"\xff\xd8")
        return self.replies.pop(0)


def reply(fracs, conf="high", same=True, overall=0.5):
    return {"same_tray": same, "overall_fraction_left": overall, "extra_food_seen": "",
            "items": [{"index": i, "fraction_left": f, "confidence": conf, "note": f"n{i}"}
                      for i, f in enumerate(fracs, 1) if f is not None]}


@pytest.fixture
def original_prompt(monkeypatch):
    """LEFTOVER_PROMPT=v1: the original prompt and call pattern (one call per sample, no retry). The
    default is v2 (kitchen context, a retry on an incomplete answer), see tests/test_leftovers_context.py."""
    monkeypatch.setenv("LEFTOVER_PROMPT", "v1")


def test_estimate_single_sample(original_prompt):
    backend = FakeBackend([reply([0.0, 1.0, 0.25, 0.0])])
    r = leftovers.estimate_leftovers(jpeg(), jpeg(), RECIPES, backend=backend, samples=1)
    assert [i["fraction_left"] for i in r.items] == [0.0, 1.0, 0.25, 0.0]
    assert [i["kind"] for i in r.items] == [SOUP, LOOSE, LOOSE, LOOSE]
    assert r.items[2]["protein_g"] == pytest.approx(3.80 * 0.75, abs=0.01)  # eaten part
    assert not r.needs_confirmation and r.same_tray and r.overall_fraction_left == 0.5
    assert "1. polévka drůbeží" in backend.prompts[0] and "kind: soup" in backend.prompts[0]


def test_estimate_median_and_flags(original_prompt):
    backend = FakeBackend([reply([0.0, 1.0, 0.2, None]), reply([0.1, 0.9, 0.8, None]), reply([0.0, 1.0, 0.3, None])])
    r = leftovers.estimate_leftovers(jpeg(), jpeg(), RECIPES, backend=backend, samples=3)
    assert [i["fraction_left"] for i in r.items] == [0.0, 1.0, 0.3, 1.0]  # missing item -> assumed untouched
    assert r.items[2]["spread"] == pytest.approx(0.6)
    assert r.needs_confirmation
    assert any("disagree" in w for w in r.warnings) and any("no estimate" in w for w in r.warnings)


def test_estimate_flags_different_tray_and_low_confidence():
    r = leftovers.estimate_leftovers(jpeg(), jpeg((10, 10, 10)), RECIPES,
                                     backend=FakeBackend([reply([1, 1, 1, 1], conf="low", same=False)]))
    assert r.needs_confirmation and not r.same_tray
    assert any("different trays" in w for w in r.warnings)


def test_recompute_marks_confirmed():
    r = leftovers.estimate_leftovers(jpeg(), jpeg(), RECIPES, backend=FakeBackend([reply([0, 0, 0, 0])]))
    out = leftovers.recompute(RECIPES, r.items, [1, 1, 1, 1])
    assert out["intake"]["eaten"]["energy_kj"] == 0
    assert {i["confidence"] for i in out["items"]} == {"confirmed"}


def test_pick_open_tray_and_intake_summary():
    def tray_task(doc, status="completed", recipes=True):
        import json
        return {"focus": {"reference": f"DocumentReference/{doc}"}, "status": status,
                "output": [{"type": {"text": "tray-match"},
                            "valueString": json.dumps({"recipes": [{"name": "x"}] if recipes else []})}]}

    trays = [tray_task("3", "in-progress"), tray_task("2"), tray_task("1")]
    lefts = [{"status": "completed", "identifier": [{"system": api_leftovers.LEFTOVERS_OF_SYSTEM, "value": "2"}]}]
    assert api_leftovers.pick_open_tray(trays, lefts)["focus"]["reference"] == "DocumentReference/1"
    assert api_leftovers.pick_open_tray(trays[:2], lefts) is None

    def obs(day, pct, kj):
        return {"effectiveDateTime": f"{day}T12:00:00Z", "status": "final", "component": [
            {"code": {"coding": [{"code": "energy-eaten"}]}, "valueQuantity": {"value": kj}},
            {"code": {"coding": [{"code": "energy-percent-eaten"}]}, "valueQuantity": {"value": pct}}]}

    s = api_leftovers.intake_summary([obs("2026-11-27", 90, 2000), obs("2026-11-28", 40, 800),
                                      obs("2026-11-28", 30, 500)])
    assert s["low_intake"] is True
    assert s["days"][1] == {"date": "2026-11-28", "meals": 2, "energy_kj": 1300.0, "protein_g": 0.0}
    assert api_leftovers.intake_summary([obs("2026-11-28", 90, 1)])["low_intake"] is False


def test_intake_summary_links_meals_to_their_photos():
    o = {"effectiveDateTime": "2026-11-28T12:00:00Z", "status": "preliminary", "component": [],
         "derivedFrom": [{"reference": "DocumentReference/10"}, {"reference": "DocumentReference/12"}],
         "note": [{"text": "meal Ob 2026-11-28"}]}
    s = api_leftovers.intake_summary([o, {**o, "effectiveDateTime": "2026-11-28T18:00:00Z", "note": []}])
    newest, older = s["meals"]
    assert older["before_document_reference_id"] == "10" and older["after_document_reference_id"] == "12"
    assert older["meal"] == "Ob" and newest["meal"] is None
    assert s["recent_meals"][0]["at"] == newest["at"]  # newest first, like recent_meals


def test_planned_portion_amount():
    assert planned_portion_amount("*vepřová pečeně selská N") == {"amount": 90.0, "unit": "g"}  # 85-95 g midpoint
    assert planned_portion_amount("*brambory vařené N") == {"amount": 200.0, "unit": "g"}
    assert planned_portion_amount("*polévka drůbeží s drobením N + D") == {"amount": 200.0, "unit": "ml"}
    assert planned_portion_amount("*sýr žervé s pažitkou 50g") == {"amount": 50.0, "unit": "g"}
    assert planned_portion_amount("*ROHLIK_rohlík 1 ks") == {"amount": 40.0, "unit": "g"}
    assert planned_portion_amount("*CHLEB_chléb 0,12") == {"amount": 120.0, "unit": "g"}
    assert planned_portion_amount("*mandarinka ks") is None


def test_missing_portions_come_from_the_kitchen_context():
    rows = [{"name": "*jablko", "portion": None}, {"name": "*CHLEB_chléb 0,12", "portion": {"amount": 120.0, "unit": "g"}},
            {"name": "*máslo flora", "portion": None}, {"name": "*něco", "portion": None}]
    leftovers.fill_missing_portions(rows, [99.1, 60.0, 20.0, None])
    assert rows[0]["portion"] == {"amount": 99.0, "unit": "g"}
    assert rows[1]["portion"] == {"amount": 120.0, "unit": "g"}  # a known portion is kept
    assert rows[2]["portion"] == {"amount": 20.0, "unit": "g"}
    assert rows[3]["portion"] is None  # still unknown -> the app falls back to %


def test_stored_items_without_portions_get_them_when_read():
    items = [{"name": "*jablko", "fraction_left": 0.45}, {"name": "*CHLEB_chléb 0,12", "fraction_left": 0.4},
             {"name": "something unknown", "fraction_left": 0.0, "portion": None}]
    rows = leftovers.with_portions(items)
    assert rows[0]["portion"]["unit"] == "g" and rows[0]["portion"]["amount"] > 0
    assert rows[1]["portion"] == {"amount": 120.0, "unit": "g"}
    assert rows[2]["portion"] is None
    assert "portion" not in items[0]  # the stored rows are not touched


def _timed_runs(delays):
    """run() for _quorum: each call takes the next delay (seconds) and returns it; a delay of None raises."""
    import itertools
    import threading
    import time
    lock, it = threading.Lock(), itertools.count()

    def run():
        with lock:
            d = delays[next(it)]
        if d is None:
            raise RuntimeError("model call failed")
        time.sleep(d)
        return d
    return run


def test_quorum_does_not_wait_for_the_slowest_call():
    import time
    t0 = time.monotonic()
    out = leftovers._quorum(_timed_runs([0.05, 0.1, 5.0]), 3, None, grace=0.2)
    assert sorted(out) == [0.05, 0.1] and time.monotonic() - t0 < 1.0


def test_quorum_takes_late_calls_within_the_grace():
    assert sorted(leftovers._quorum(_timed_runs([0.01, 0.02, 0.1]), 3, None, grace=1.0)) == [0.01, 0.02, 0.1]


def test_quorum_survives_one_failure_and_raises_when_unreachable():
    assert sorted(leftovers._quorum(_timed_runs([None, 0.01, 0.02]), 3, None, grace=0.5)) == [0.01, 0.02]
    with pytest.raises(RuntimeError, match="failed"):
        leftovers._quorum(_timed_runs([None, None, 0.01]), 3, None, grace=0.5)


def test_quorum_equal_to_samples_waits_for_all():
    assert sorted(leftovers._quorum(_timed_runs([0.01, 0.01, 0.3]), 3, 3, grace=0.0)) == [0.01, 0.01, 0.3]
