"""Tests for amount-eaten recognition improvements across VLM and local vision pipelines."""

from __future__ import annotations

import importlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

from app import config
from app.tray import align_pair, leftovers
from app.tray.menu import Recipe
from app.vision import amount, components, containers, depth, food, geometry, hints, pipeline
from training import fit_soup


def _encode(bgr: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert ok
    return buf.tobytes()


def _solid_jpeg(color=(180, 180, 180)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buf, "JPEG")
    return buf.getvalue()


# ---------------------------------------------------------------- OpenCV BEFORE<-AFTER alignment
def test_align_after_to_before_warps_shifted_tray():
    # Use a real FNUSA tray photo (resized) shifted/rotated like a handheld AFTER capture.
    photo = Path(__file__).resolve().parents[1] / "hack-jak-brno-kolik-toho-pacient-snedl" / "fotky" / "IMG-20261124-WA0013.jpg"
    img = cv2.imread(str(photo), cv2.IMREAD_COLOR)
    assert img is not None
    img = cv2.resize(img, (640, 480), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]

    M = cv2.getRotationMatrix2D((w / 2, h / 2), 6.0, 0.96)
    M[0, 2] += 18.0
    M[1, 2] -= 12.0
    shifted = cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REFLECT)

    b_jpg, a_jpg = _encode(img), _encode(shifted)
    aligned_jpg, ok = align_pair.align_after_to_before(b_jpg, a_jpg)
    assert ok is True
    aligned = cv2.imdecode(np.frombuffer(aligned_jpg, np.uint8), cv2.IMREAD_COLOR)
    crop = (slice(80, h - 80), slice(80, w - 80))
    err_before = float(np.abs(img[crop].astype(float) - shifted[crop].astype(float)).mean())
    err_after = float(np.abs(img[crop].astype(float) - aligned[crop].astype(float)).mean())
    assert err_after < err_before * 0.25


def test_align_after_to_before_falls_back_on_textureless_images():
    b, a = _solid_jpeg((200, 200, 200)), _solid_jpeg((100, 100, 100))
    out, ok = align_pair.align_after_to_before(b, a)
    assert ok is False and out == a


# ---------------------------------------------------------------- VLM: temp=0, diet-2 context, hybrid, single-pass
def test_llm_backend_uses_deterministic_temperature(monkeypatch):
    captured = {}

    class DummyModel:
        def with_structured_output(self, schema, **kw):
            return self

    def fake_vision_model(spec=None, **kwargs):
        captured.update(kwargs)
        return DummyModel()

    monkeypatch.setattr("app.llm.vision_model", fake_vision_model)
    leftovers.LlmBackend("gemini-test")
    assert config.LEFTOVER_TEMPERATURE == 0.0
    assert captured["temperature"] == 0.0


def test_diet2_tag_adds_bread_swap_context(monkeypatch):
    monkeypatch.delenv("LEFTOVER_PREPROCESS", raising=False)
    monkeypatch.delenv("LEFTOVER_CROPS", raising=False)
    recipes = [
        Recipe("Ve", "*banán ks", 371.0, 1.1, 22.8, 0.3),
        Recipe("Ve", "*pomazánka zakarpatská D", 1539.58, 25.52, 2.44, 28.8),
        Recipe("Ve", "*ROHLIK_rohlík 2ks", 892.68, 6.02, 43.86, 0.86),
    ]
    prompts = []

    class FakeBackend:
        name = "fake"

        def ask(self, prompt, before, after, schema=None, crops=None):
            prompts.append(prompt)
            return {
                "same_tray": True, "overall_fraction_left": 0.5, "extra_food_seen": "",
                "items": {f"item_{i}": {"before": "full", "after": "half", "fraction_left": 0.5, "confidence": "high"}
                          for i in range(1, 4)},
            }

    leftovers.estimate_leftovers(_solid_jpeg(), _solid_jpeg(), recipes, backend=FakeBackend(),
                                 tag={"diet": 2, "meal": "Ve", "date": "2026-11-23"})
    p = prompts[0]
    assert "bread slices or bread roll" in p
    assert "label diet 2 uses diet 4 dishes with substituted bread" in p


def test_hybrid_hints_weights_disagreement_by_clinical_impact_and_blends_heaps(monkeypatch):
    monkeypatch.setenv("LEFTOVER_PREPROCESS", "vision")
    monkeypatch.setenv("LEFTOVER_HINTS", "hybrid")
    monkeypatch.delenv("LEFTOVER_CROPS", raising=False)
    recipes = [
        Recipe("Ob", "*vepřová pečeně selská N", 1633.40, 27.99, 7.74, 27.15),  # high impact
        Recipe("Ob", "*rizoto s masem,zeleninou a sýrem d.3,9,BLP", 3491.50, 43.13, 0, 0),  # confident heap blend
        Recipe("Ob", "salát okurkový - N", 226.56, 0.61, 0, 0),  # tiny kJ/protein -> do not escalate
    ]
    fake_h = [
        {"name": recipes[0].name, "fraction_left": 0.8, "confidence": "ok", "method": "lgbm", "forma": "kusy"},
        {"name": recipes[1].name, "fraction_left": 0.6, "confidence": "ok", "method": "lgbm+depth", "forma": "hromada"},
        {"name": recipes[2].name, "fraction_left": 0.5, "confidence": "ok", "method": "lgbm", "forma": "hromada"},
    ]
    monkeypatch.setattr(hints, "leftover_hints", lambda b, a, r: fake_h)

    class FakeBackend:
        name = "fake"

        def ask(self, prompt, before, after, schema=None, crops=None):
            return {
                "same_tray": True, "overall_fraction_left": 0.35, "extra_food_seen": "",
                "items": {
                    "item_1": {"before": "meat", "after": "gone", "fraction_left": 0.2, "confidence": "high"},  # gap 0.6 on 1633 kJ!
                    "item_2": {"before": "heap", "after": "half", "fraction_left": 0.4, "confidence": "high"},  # gap 0.2 -> blend 0.5/0.5 = 0.5
                    "item_3": {"before": "salad", "after": "gone", "fraction_left": 0.0, "confidence": "high"},  # gap 0.5 on 226 kJ (113 kJ < 150, 2.1% < 8%)
                },
            }

    res = leftovers.estimate_leftovers(_solid_jpeg(), _solid_jpeg(), recipes, backend=FakeBackend())
    assert res.items[0]["confidence"] == "low"  # escalated: pork disagreement matters clinically
    assert res.items[1]["fraction_left"] == pytest.approx(0.5)  # 0.5*0.4 + 0.5*0.6 (+depth heap blend)
    assert res.items[2]["confidence"] == "high"  # NOT escalated: 113 kJ / 0.3 g protein swing is negligible
    assert any("vepřová pečeně" in w for w in res.warnings)
    assert not any("salát okurkový" in w for w in res.warnings)


def test_preprocess_and_crops_runs_pipeline_once(monkeypatch):
    monkeypatch.setenv("LEFTOVER_PREPROCESS", "vision")
    monkeypatch.setenv("LEFTOVER_CROPS", "1")
    monkeypatch.setenv("LEFTOVER_HINTS", "check")
    calls = []
    recipes = [Recipe("Ob", "*brambory vařené N", 510.0, 3.8, 26.2, 0.2)]

    def fake_analyze(b, a, comps):
        calls.append(1)
        return SimpleNamespace(
            components=[SimpleNamespace(recipe=comps[0].recipe, remaining=0.5, confidence="ok", method="lgbm", forma="kusy")],
            paired_boxes=[{"items": [1], "before_box": (10.0, 10.0, 60.0, 50.0), "after_box": (10.0, 10.0, 60.0, 50.0), "area": 2000.0}],
        )

    monkeypatch.setattr(pipeline, "analyze", fake_analyze)
    seen_crops = []

    class FakeBackend:
        name = "fake"

        def ask(self, prompt, before, after, schema=None, crops=None):
            seen_crops.append(crops)
            return {
                "same_tray": True, "overall_fraction_left": 0.5, "extra_food_seen": "",
                "items": {"item_1": {"before": "full", "after": "half", "fraction_left": 0.5, "confidence": "high"}},
            }

    res = leftovers.estimate_leftovers(_solid_jpeg(), _solid_jpeg(), recipes, backend=FakeBackend())
    assert calls == [1]  # single pipeline pass!
    assert seen_crops[0] is not None and seen_crops[0][0]["items"] == [1]
    assert res.preprocess and res.preprocess[0]["fraction_left"] == 0.5


# ---------------------------------------------------------------- Local CV: v2 default, rectification, depth, SAM2, debris, soup curve
def test_default_amount_model_is_v2():
    assert amount.MODEL_PATH.name == "amount_lgbm_v2.txt"
    assert amount.pipeline_source() == "pipeline_v2"


def test_rectified_crop_and_carried_labels_roundtrip():
    h, w = 400, 600
    mask = np.zeros((h, w), np.uint8)
    cv2.ellipse(mask, (300, 200), (140, 80), 25.0, 0, 360, 1, -1)
    m_bool = mask.astype(bool)
    ell = geometry.fit_ellipse(m_bool)
    assert ell is not None
    c = containers.Container("plate", (150.0, 110.0, 450.0, 290.0), 0.9, m_bool, ell)
    img = np.zeros((h, w, 3), np.uint8)
    crb = pipeline._crop(img, c)
    assert crb.M is not None and crb.img.shape[0] == crb.img.shape[1]

    # Identity homography between identical rectified crops must carry a labelled patch to the same spot.
    lab_b = np.full((16, 16), -1, np.int32)
    lab_b[6:10, 6:10] = 1
    carried = pipeline._carried_labels(lab_b, crb, crb, (16, 16), np.eye(3))
    assert (carried[7:9, 7:9] == 1).all()


def test_depth_volume_distinguishes_tall_mound_from_flat_smear(monkeypatch):
    h, w = 120, 120
    yy, xx = np.mgrid[0:h, 0:w]
    container = ((xx - 60) ** 2 + (yy - 60) ** 2) <= 50 ** 2
    food_m = ((xx - 60) ** 2 + (yy - 60) ** 2) <= 25 ** 2

    # Slightly tilted plate base plane in depth space.
    base_plane = (0.2 + 0.1 * (xx / w) - 0.05 * (yy / h)).astype(np.float32)
    mound_before = base_plane + np.where(food_m, 0.55, 0.0).astype(np.float32)
    smear_after = base_plane + np.where(food_m, 0.06, 0.0).astype(np.float32)  # same 2D area, 1/9th height!

    vb, hb, _ = depth.food_volume_stats(mound_before, food_m, container)
    va, ha, _ = depth.food_volume_stats(smear_after, food_m, container)
    assert vb > 0 and va / vb < 0.15 and ha < hb * 0.15

    monkeypatch.setattr(amount, "_booster", lambda: None)  # isolate 2D area_ratio vs 3D depth blend
    o_2d = amount.PairObs("sypke", "plate", area_before=0.25, area_after=0.25)
    o_3d = amount.PairObs("sypke", "plate", area_before=0.25, area_after=0.25, vol_before=vb, vol_after=va)
    r_2d, m_2d = amount.remaining(o_2d)
    r_3d, m_3d = amount.remaining(o_3d)
    assert r_2d == pytest.approx(1.0) and m_2d == "area_ratio"
    assert r_3d < 0.72 and m_3d == "area_ratio+depth"


def test_sam2_refine_accepts_good_mask_and_rejects_full_plate_leak(monkeypatch):
    h, w = 100, 100
    container = np.ones((h, w), bool)
    prob = np.zeros((h, w), np.float32)
    prob[30:70, 30:70] = 0.9
    img = np.zeros((h, w, 3), np.uint8)

    import torch

    def mock_sam(returned_mask: np.ndarray):
        class FakeProc:
            def __call__(self, **kw):
                return {"original_sizes": [(h, w)]}

            def post_process_masks(self, pred, sizes, max_sprinkle_area=80):
                return [torch.from_numpy(returned_mask)[None, None]]

        class FakeModel:
            def __call__(self, **kw):
                return SimpleNamespace(pred_masks=torch.zeros((1, 1, 1, h, w)))

        monkeypatch.setattr("app.vision.models.sam2", lambda: (FakeProc(), FakeModel()))

    good = np.zeros((h, w), bool)
    good[32:68, 32:68] = True
    mock_sam(good)
    assert np.array_equal(food.refine_food_mask(img, prob, container), good)

    leaked = np.ones((h, w), bool)  # whole plate leaked -> rejected by IoU & coverage guard
    mock_sam(leaked)
    assert np.array_equal(food.refine_food_mask(img, prob, container), prob > 0.5)


def test_assign_after_rejects_dissimilar_debris():
    feats = np.zeros((2, 2, 4), np.float32)
    feats[0, 0] = [1.0, 0.0, 0.0, 0.0]  # matches food centroid 0
    feats[1, 1] = [0.0, 0.0, 1.0, 0.0]  # orthogonal debris (napkin/cutlery)
    fmask = np.array([[True, False], [False, True]])
    cents = np.array([[1.0, 0.0, 0.0, 0.0]], np.float32)
    lab = components.assign_after(feats, fmask, cents, min_sim=0.25)
    assert lab[0, 0] == 0 and lab[1, 1] == -1


def test_soup_empirical_curve_overrides_cone_and_is_monotonic(tmp_path: Path, monkeypatch):
    soup_file = tmp_path / "soup.json"
    curve = fit_soup._monotonic_curve(np.array([0.5, 0.7, 0.85, 1.0]), np.array([0.1, 0.45, 0.40, 1.0]))
    ys = [p[1] for p in curve]
    assert ys == sorted(ys)  # non-decreasing even on noisy input

    soup_file.write_text(json.dumps({"bottom": 0.72, "curve": [[0.0, 0.0], [0.5, 0.2], [1.0, 1.0]]}), encoding="utf-8")
    monkeypatch.setattr(amount, "SOUP_PATH", soup_file)
    monkeypatch.delenv("VISION_SOUP_BOTTOM", raising=False)
    r, method = amount.soup_remaining(amount.PairObs("tekute", "bowl", 0.5, 0.25))
    assert method == "soup_curve_calibrated" and r == pytest.approx(0.2)


# ---------------------------------------------------------------- Parallel multi-sample & pure-OpenCV tight-crop/dishes
def test_parallel_multi_sample_runs_concurrently_and_takes_median(monkeypatch):
    import threading

    monkeypatch.delenv("LEFTOVER_PREPROCESS", raising=False)
    monkeypatch.delenv("LEFTOVER_CROPS", raising=False)
    monkeypatch.delenv("LEFTOVER_CV_CROPS", raising=False)
    recipes = [Recipe("Ob", "*brambory vařené N", 510.0, 3.8, 26.2, 0.2)]
    barrier = threading.Barrier(3, timeout=3.0)
    vals = iter([0.2, 0.5, 0.3])
    lock = threading.Lock()

    class ConcurrentBackend:
        name = "concurrent-fake"

        def ask(self, prompt, before, after, schema=None, crops=None):
            # If samples ran sequentially, this barrier would raise BrokenBarrierError after timeout.
            barrier.wait()
            with lock:
                f = next(vals)
            return {
                "same_tray": True, "overall_fraction_left": f, "extra_food_seen": "",
                "items": {"item_1": {"before": "full", "after": "left", "fraction_left": f, "confidence": "high"}},
            }

    res = leftovers.estimate_leftovers(_solid_jpeg(), _solid_jpeg(), recipes, backend=ConcurrentBackend(), samples=3)
    assert res.samples == 3
    assert res.items[0]["fraction_left"] == pytest.approx(0.3)  # median([0.2, 0.5, 0.3])
    assert res.items[0]["spread"] == pytest.approx(0.3)
    assert res.needs_confirmation is True  # spread 0.30 > MAX_SPREAD 0.25


def test_tight_crop_pair_crops_wide_tray_and_keeps_tight_tray():
    fotky = Path(__file__).resolve().parents[1] / "hack-jak-brno-kolik-toho-pacient-snedl" / "fotky"
    wide_bytes = (fotky / "IMG-20261124-WA0013.jpg").read_bytes()
    tight_bytes = (fotky / "motion_photo_3705982869118414522.jpg").read_bytes()

    b_out, a_out, cropped = align_pair.tight_crop_pair(wide_bytes, wide_bytes, max_edge=1280)
    assert cropped is True
    img_in = cv2.imdecode(np.frombuffer(wide_bytes, np.uint8), cv2.IMREAD_COLOR)
    img_out = cv2.imdecode(np.frombuffer(b_out, np.uint8), cv2.IMREAD_COLOR)
    assert img_out is not None and max(img_out.shape[:2]) <= 1280
    # WA0013 is tall portrait (2048x1536) with floor & counter; cropped tray is landscape!
    assert img_out.shape[1] > img_out.shape[0] and img_in.shape[0] > img_in.shape[1]

    b2, a2, cropped2 = align_pair.tight_crop_pair(tight_bytes, tight_bytes, max_edge=1280)
    assert cropped2 is False and b2 == tight_bytes and a2 == tight_bytes


def test_opencv_container_crops_finds_dishes_and_wires_into_leftovers(monkeypatch):
    fotky = Path(__file__).resolve().parents[1] / "hack-jak-brno-kolik-toho-pacient-snedl" / "fotky"
    lunch_bytes = (fotky / "motion_photo_4924403541906347262.jpg").read_bytes()

    crops = align_pair.opencv_container_crops(lunch_bytes, lunch_bytes, max_crops=3, max_edge=512)
    assert crops is not None and 2 <= len(crops) <= 3
    for c in crops:
        assert c["label"].startswith("dish ")
        im = cv2.imdecode(np.frombuffer(c["before"], np.uint8), cv2.IMREAD_COLOR)
        assert im is not None and max(im.shape[:2]) <= 512

    monkeypatch.setenv("LEFTOVER_CV_CROPS", "1")
    monkeypatch.delenv("LEFTOVER_CROPS", raising=False)
    monkeypatch.delenv("LEFTOVER_PREPROCESS", raising=False)
    seen = {}

    class CaptureBackend:
        name = "capture"

        def ask(self, prompt, before, after, schema=None, crops=None):
            seen["prompt"] = prompt
            seen["crops"] = crops
            return {
                "same_tray": True, "overall_fraction_left": 0.5, "extra_food_seen": "",
                "items": {"item_1": {"before": "full", "after": "half", "fraction_left": 0.5, "confidence": "high"}},
            }

    leftovers.estimate_leftovers(lunch_bytes, lunch_bytes, [Recipe("Ob", "*brambory vařené N", 510, 3.8, 26.2, 0.2)],
                                 backend=CaptureBackend(), samples=1)
    assert seen["crops"] and len(seen["crops"]) >= 2
    assert leftovers.CV_CROPS_NOTE in seen["prompt"]
