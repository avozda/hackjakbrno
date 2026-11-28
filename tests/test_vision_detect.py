"""Detection and assignment rules of app/vision (no model weights needed)."""

from __future__ import annotations

import numpy as np
import pytest

from app.vision import components, containers, pipeline
from app.vision.menu import Component

SHAPE = (400, 600)


def _cont(kind: str, box: tuple[int, int, int, int]) -> containers.Container:
    m = np.zeros(SHAPE, bool)
    x0, y0, x1, y1 = box
    m[y0:y1, x0:x1] = True
    return containers.Container(kind, tuple(float(v) for v in box), 0.5, m, None)  # type: ignore[arg-type]


def _comp(name: str, form: str, cont: str) -> Component:
    return Component(name, form, cont, name, 0, 0, 0, 0)


def _assign(monkeypatch: pytest.MonkeyPatch, cs: list[containers.Container], comps: list[Component],
            scores: list[list[float]], food_boxes: list[tuple[int, int, int, int]]) -> dict[int, list[str]]:
    monkeypatch.setattr(components, "siglip_scores", lambda crops, prompts: np.asarray(scores, np.float32))
    food = np.zeros(SHAPE, bool)
    for x0, y0, x1, y1 in food_boxes:
        food[y0:y1, x0:x1] = True
    img = np.zeros((*SHAPE, 3), np.uint8)
    out = pipeline._assign_to_containers(img, cs, comps, food)
    return {i: sorted(comps[j].recipe for j in v) for i, v in out.items()}


@pytest.mark.parametrize("tray", [
    # FNUSA trays where two items shared one prompt and SigLIP swapped them (IoU 0 for both)
    ["*máslo flora", "*šunka mini 50g", "*jablko", "*TOUST 4 PL_chléb"],
    ["*GRAHAM_grahamová banketka", "*CHLEB_chléb 0,12", "*máslo (10 g) 1 ks", "*sýr žervé 50g", "*jablko"],
    ["*hruška", "*CHLEB_chléb 0,12", "*pomazánka hermelínová", "*GRAHAM_grahamová banketka", "*sýr Eidam 50g kg"],
])
def test_items_on_one_tray_get_distinct_prompts(tray: list[str]) -> None:
    from app.vision.menu import classify

    prompts = [classify(r)[2] for r in tray]
    assert len(set(prompts)) == len(prompts), prompts


def test_specific_prompt_keeps_form_and_container() -> None:
    from app.vision.menu import classify

    assert classify("*máslo flora")[:2] == ("kase", "box")
    assert classify("*CHLEB_chléb 0,12")[:2] == ("kusy", "plate")
    assert classify("*jablko")[:2] == ("celek", "box")
    assert classify("*vepřová pečeně selská N") == ("platek", "plate", "cooked meat")  # no override


def _look(seed: int) -> np.ndarray:
    return np.random.default_rng(seed).normal(size=384).astype(np.float32)


def _noisy(f: np.ndarray, seed: int, amount: float = 0.3) -> np.ndarray:
    return (f + amount * np.random.default_rng(seed).normal(size=f.shape)).astype(np.float32)


PLATE_A, PLATE_B, PLATE_C = (20, 20, 180, 180), (220, 20, 380, 180), (420, 200, 580, 360)


def test_pairing_follows_the_food_when_plates_swap_places() -> None:
    # FLIC 2024-07-08_1202: the tray is turned 180 degrees and the plates change places; the
    # leftovers still look like the served food
    pasta, salad = _look(1), _look(2)
    before = [_cont("plate", PLATE_A), _cont("plate", PLATE_B)]
    after = [_cont("plate", PLATE_A), _cont("plate", PLATE_B)]
    got = containers.match_by_content(before, [pasta, salad], after, [_noisy(salad, 3), _noisy(pasta, 4)], 720.0, np.eye(3))
    assert got == {0: 1, 1: 0}


def test_eaten_plate_pairs_with_the_empty_one_not_with_leftovers() -> None:
    meat, veg = _look(5), _look(6)
    before = [_cont("plate", PLATE_A), _cont("plate", PLATE_B)]
    after = [_cont("plate", PLATE_A), _cont("plate", PLATE_C)]  # A: empty, C: the veg plate moved there
    got = containers.match_by_content(before, [meat, veg], after, [None, _noisy(veg, 7)], 720.0, np.eye(3))
    assert got == {0: 0, 1: 1}


def test_plate_gone_from_the_tray_stays_unpaired() -> None:
    # three plates served, the two emptied ones stacked: only one empty plate and the side dish left
    a, b, c = _look(8), _look(9), _look(10)
    before = [_cont("plate", PLATE_A), _cont("plate", PLATE_B), _cont("plate", PLATE_C)]
    after = [_cont("plate", PLATE_A), _cont("plate", PLATE_C)]
    got = containers.match_by_content(before, [a, b, c], after, [None, _noisy(c, 11)], 720.0, None)
    assert got[2] == 1 and len(got) == 2 and set(got) & {0, 1}


def test_bowl_and_cup_labels_of_one_compartment_still_pair() -> None:
    # FNUSA WA0012 (synthetic after): the apple's round compartment came as "bowl" before and "cup"
    # after; with a bite taken the looks differ more (1 - cos = 0.41) and the label penalty pushed
    # the pair over the threshold -> reported as cleared away, 0 % left instead of 23 %
    apple = _look(12)
    bitten = _noisy(apple, 13, 1.2)
    cos = float(apple @ bitten / (np.linalg.norm(apple) * np.linalg.norm(bitten)))
    assert 0.3 < 1 - cos < 0.65  # a clearly changed look
    before = [_cont("bowl", (0, 0, 200, 200))]
    after = [_cont("cup", (5, 5, 195, 195))]
    w = containers.PairingWeights(unmatched=(1 - cos) + 0.15)  # leaves room for size, not for a label penalty
    assert containers.match_by_content(before, [apple], after, [bitten], 720.0, None, w) == {0: 0}
    plate = [_cont("plate", (5, 5, 195, 195))]  # a different kind of container still costs extra
    assert containers.match_by_content(before, [apple], plate, [bitten], 720.0, None, w) == {}


def _fake_models(monkeypatch: pytest.MonkeyPatch, after_containers: list[containers.Container]) -> None:
    """analyze() without model weights: two items (soup in a bowl on the left, yogurt in a box on
    the right); 'food features' are derived from the crop's grey level, so a leftover keeps its look."""
    from app.vision import align, amount, food

    before_cs = [_cont("bowl", (0, 0, 300, 400)), _cont("box", (300, 0, 600, 400))]
    monkeypatch.setattr(containers, "find_containers", lambda img, extra=None: before_cs if img[0, 0, 0] == 50 and img[0, 599, 0] == 150 else after_containers)
    monkeypatch.setattr(containers, "free_food", lambda img, known, *a, **k: [])
    monkeypatch.setattr(align, "register", lambda b, a: align.Registration(np.eye(3), 0, False))

    def food_grid(cr):  # type: ignore[no-untyped-def]
        f = np.zeros((4, 4, 8), np.float32)
        f[..., int(cr.img.mean()) // 40] = 1.0
        return f, np.ones((4, 4), bool), np.ones(cr.img.shape[:2], bool)

    monkeypatch.setattr(pipeline, "_food_grid", food_grid)
    monkeypatch.setattr(components, "assign_before", lambda img, f, g, prompts: (np.zeros((4, 4), np.int32), f.reshape(-1, 8)[:1]))
    monkeypatch.setattr(components, "siglip_scores", lambda crops, prompts: np.eye(len(crops), len(prompts), dtype=np.float32) * 5)
    monkeypatch.setattr(food, "food_prob", lambda img, side=448: np.ones(img.shape[:2], np.float32))
    monkeypatch.setattr(amount, "remaining", lambda o: (0.5, "lgbm"))


def _photos() -> tuple[np.ndarray, np.ndarray]:
    before = np.zeros((*SHAPE, 3), np.uint8)
    before[:, :300], before[:, 300:] = 50, 150
    after = np.zeros((*SHAPE, 3), np.uint8)
    after[:, :300] = 50  # the bowl with leftovers is there, the yogurt box was cleared away
    return before, after


def test_container_cleared_away_stays_unknown_by_default_and_can_opt_in_to_eaten(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "PAIRING", "content")
    _fake_models(monkeypatch, [_cont("bowl", (0, 0, 300, 400))])
    comps = [Component("soup", "tekute", "bowl", "soup", 400, 4, 0, 0), Component("yogurt", "kase", "box", "yogurt", 300, 9, 0, 0)]
    # Hospital default ("unknown"): never assume 100 % eaten when a container may have been set aside.
    monkeypatch.setattr(pipeline, "CONTAINER_GONE_POLICY", "unknown")
    res = pipeline.analyze(*_photos(), comps)
    soup, yog = res.components
    assert soup.method.startswith("soup") and soup.remaining is not None
    assert (yog.remaining, yog.eaten, yog.method, yog.confidence) == (None, None, "container_gone", "neurceno")
    assert yog.energy_kj_eaten is None and yog.protein_g_eaten is None
    assert any("odložil stranou" in w for w in res.warnings)

    # Canteen opt-in ("eaten"): counts missing container as eaten with low confidence.
    monkeypatch.setattr(pipeline, "CONTAINER_GONE_POLICY", "eaten")
    res_eaten = pipeline.analyze(*_photos(), comps)
    _, yog_eaten = res_eaten.components
    assert (yog_eaten.remaining, yog_eaten.eaten, yog_eaten.method, yog_eaten.confidence) == (0.0, 1.0, "container_gone", "nizka")
    assert yog_eaten.energy_kj_eaten == 300 and yog_eaten.protein_g_eaten == 9
    assert any("bere se jako dojedená" in w for w in res_eaten.warnings)


def test_nothing_paired_stays_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    # an after photo without any container (wrong or empty photo) must not turn into "all eaten"
    monkeypatch.setattr(pipeline, "PAIRING", "content")
    _fake_models(monkeypatch, [])
    comps = [Component("soup", "tekute", "bowl", "soup", 400, 4, 0, 0), Component("yogurt", "kase", "box", "yogurt", 300, 9, 0, 0)]
    res = pipeline.analyze(*_photos(), comps)
    for c in res.components:
        assert (c.remaining, c.eaten, c.confidence, c.method) == (None, None, "neurceno", "container_missing")
    assert res.energy_kj_eaten == 0.0


def test_item_is_not_given_the_plate_reserved_for_plate_components(monkeypatch: pytest.MonkeyPatch) -> None:
    # FNUSA WA0012: SigLIP likes the big bread plate for "butter" (0.2) far more than the butter
    # itself (-5.2); butter won the plate, was then dropped as "plate kept for plate components"
    # and ended up not found although its own blob was there
    cs = [_cont("plate", (0, 0, 300, 300)), _cont("free", (400, 300, 460, 360))]
    comps = [_comp("bread", "kusy", "plate"), _comp("butter", "kase", "box")]
    got = _assign(monkeypatch, cs, comps, [[-0.5, 0.2], [-11.3, -5.2]], [(50, 50, 250, 250), (400, 300, 460, 360)])
    assert got == {0: ["bread"], 1: ["butter"]}


def test_empty_container_does_not_take_a_served_item(monkeypatch: pytest.MonkeyPatch) -> None:
    # FNUSA motion_photo_3480: an empty round compartment ("cup", no food) took the cottage-cheese
    # dessert, the butter then had nowhere to go. In the BEFORE photo every served item holds food.
    cs = [
        _cont("plate", (0, 0, 300, 300)),
        _cont("cup", (320, 0, 420, 100)),  # empty compartment
        _cont("free", (450, 0, 490, 40)),  # butter
        _cont("free", (450, 200, 560, 320)),  # dessert
    ]
    comps = [_comp("butter", "kase", "box"), _comp("dessert", "kase", "box"), _comp("roll", "kusy", "plate")]
    scores = [[-1.0, -8.4, 0.2], [-5.8, -6.9, -8.5], [-9.8, -14.4, -15.8], [-4.0, -7.1, -13.2]]
    got = _assign(monkeypatch, cs, comps, scores, [(50, 50, 250, 250), (450, 0, 490, 40), (450, 200, 560, 320)])
    assert got == {0: ["roll"], 2: ["butter"], 3: ["dessert"]}


def _det(kind: str, box: tuple[float, float, float, float], score: float) -> tuple[str, tuple[float, float, float, float], float]:
    return kind, box, score


def test_tray_detected_as_box_is_dropped() -> None:
    # FNUSA WA0013: the whole tray comes as "a plastic box" (51 % of the photo, below the 60 % cap)
    # and swallows the apple, butter and ham; it encloses the plate, so it is the tray
    w, h = 960, 1280
    cands = [_det("plate", (177, 273, 688, 760), 0.45), _det("box", (0, 219, 960, 918), 0.38)]
    kept = containers.filter_detections(cands, w, h)
    assert [d[0] for d in kept] == ["plate"]


def test_tray_with_higher_score_does_not_eat_the_plate() -> None:
    w, h = 960, 1280
    cands = [_det("box", (0, 219, 960, 918), 0.50), _det("plate", (177, 273, 688, 760), 0.45)]
    kept = containers.filter_detections(cands, w, h)
    assert [d[0] for d in kept] == ["plate"]


def test_small_part_of_a_container_is_still_merged() -> None:
    # a food heap on a plate detected as "a bowl" stays a part of the plate
    w, h = 640, 480
    cands = [_det("plate", (100, 100, 300, 300), 0.6), _det("bowl", (150, 150, 250, 250), 0.4)]
    kept = containers.filter_detections(cands, w, h)
    assert [d[0] for d in kept] == ["plate"]


def test_duplicate_label_and_whole_photo_dropped() -> None:
    w, h = 640, 480
    cands = [
        _det("plate", (100, 100, 300, 300), 0.6),
        _det("bowl", (102, 98, 298, 305), 0.5),  # same object, other label
        _det("box", (0, 0, 640, 480), 0.4),  # whole photo
    ]
    kept = containers.filter_detections(cands, w, h)
    assert [d[0] for d in kept] == ["plate"]
