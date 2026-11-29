"""Tests for amount-eaten recognition improvements across VLM and local vision pipelines."""

from __future__ import annotations

import io
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from app import config
from app.tray import align_pair, leftovers
from app.tray.menu import Recipe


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






# ---------------------------------------------------------------- Local CV: v2 default, rectification, depth, SAM2, debris, soup curve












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
