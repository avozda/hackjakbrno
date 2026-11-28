"""LEFTOVER_PREPROCESS=vision: our local pipeline as a prior for the leftover LLM. No weights, no network."""

import importlib
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from app.tray import leftovers
from app.tray.menu import Recipe

RECIPES = [
    Recipe("Ob", "*polévka drůbeží s drobením N + D", 271.57, 4.66, 9.06, 0.75),
    Recipe("Ob", "*vepřová pečeně selská N", 1633.40, 27.99, 7.74, 27.15),
    Recipe("Ob", "*brambory vařené N", 510.00, 3.80, 26.20, 0.20),
    Recipe("Ob", "*kapusta - N", 492.42, 2.20, 7.06, 9.25),
]


@pytest.fixture(autouse=True)
def _original_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests cover the LEFTOVER_PREPROCESS switch against the original prompt (v1). The default
    prompt is v2 now; it and its switches are covered in tests/test_leftovers_context.py."""
    monkeypatch.setenv("LEFTOVER_PROMPT", "v1")


def jpeg(color=(200, 200, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "JPEG")
    return buf.getvalue()


class FakeBackend:
    name = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def ask(self, prompt, before, after):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def reply(fracs, conf="high", same=True, overall=0.5):
    return {"same_tray": same, "overall_fraction_left": overall, "extra_food_seen": "",
            "items": [{"index": i, "fraction_left": f, "confidence": conf, "note": f"n{i}"}
                      for i, f in enumerate(fracs, 1) if f is not None]}

HINTS = [
    {"name": RECIPES[0].name, "fraction_left": 0.4, "confidence": "ok", "method": "soup_level"},
    {"name": RECIPES[1].name, "fraction_left": None, "confidence": "neurceno", "method": "not_found"},
    {"name": RECIPES[2].name, "fraction_left": 0.0, "confidence": "nizka", "method": "area"},
    {"name": RECIPES[3].name, "fraction_left": 1.0, "confidence": "ok", "method": "area"},
]


def run(monkeypatch, env, hints=None, raises=False):
    calls = []
    hints_mod = importlib.import_module("app.vision.hints")

    def fake(before, after, recipes):
        calls.append(recipes)
        if raises:
            raise RuntimeError("boom")
        return hints

    monkeypatch.setattr(hints_mod, "leftover_hints", fake)
    if env is None:
        monkeypatch.delenv("LEFTOVER_PREPROCESS", raising=False)
    else:
        monkeypatch.setenv("LEFTOVER_PREPROCESS", env)
    backend = FakeBackend([reply([0.0, 1.0, 0.25, 0.0])])
    result = leftovers.estimate_leftovers(jpeg(), jpeg(), RECIPES, backend=backend, samples=1)
    return result, backend.prompts[0], calls


def baseline():
    backend = FakeBackend([reply([0.0, 1.0, 0.25, 0.0])])
    return leftovers.estimate_leftovers(jpeg(), jpeg(), RECIPES, backend=backend, samples=1).dict()


def strip_time(d):
    return {k: v for k, v in d.items() if k != "seconds"}


@pytest.mark.parametrize("env", [None, "", "off", "llm"])
def test_off_never_calls_pipeline_and_prompt_unchanged(monkeypatch, env):
    result, prompt, calls = run(monkeypatch, env, hints=HINTS)
    assert calls == []
    assert prompt == leftovers.build_prompt(RECIPES)
    assert "preprocess" not in result.dict()
    assert strip_time(result.dict()) == strip_time(baseline())


def test_on_adds_prompt_block_and_result_key(monkeypatch):
    monkeypatch.delenv("LEFTOVER_PREPROCESS", raising=False)
    base = baseline()
    result, prompt, calls = run(monkeypatch, "vision", hints=HINTS)
    assert len(calls) == 1
    assert prompt.startswith(leftovers.build_prompt(RECIPES))
    assert "1. polévka drůbeží s drobením N + D: about 40 % left (local confidence: normal)" in prompt
    assert "2. vepřová pečeně selská N: could not be measured" in prompt
    assert "3. brambory vařené N: about 0 % left (local confidence: low)" in prompt
    assert "4. kapusta - N: about 100 % left (local confidence: normal)" in prompt
    assert "can be wrong" in prompt and "not the answer" in prompt
    d = result.dict()
    assert d["preprocess"] == HINTS
    assert strip_time({k: v for k, v in d.items() if k != "preprocess"}) == strip_time(base)


@pytest.mark.parametrize("kwargs", [{"hints": None}, {"hints": []}, {"raises": True}])
def test_on_without_hints_behaves_as_off(monkeypatch, kwargs):
    monkeypatch.delenv("LEFTOVER_PREPROCESS", raising=False)
    base = baseline()
    result, prompt, calls = run(monkeypatch, "vision", **kwargs)
    assert len(calls) == 1
    assert prompt == leftovers.build_prompt(RECIPES)
    d = result.dict()
    assert "preprocess" not in d
    assert d["warnings"] == base["warnings"] + ["local vision preprocessing unavailable"]
    assert strip_time({k: v for k, v in d.items() if k != "warnings"}) == strip_time(
        {k: v for k, v in base.items() if k != "warnings"})


def test_on_with_hints_module_missing(monkeypatch):
    monkeypatch.setenv("LEFTOVER_PREPROCESS", "vision")
    real = importlib.import_module

    def no_vision(name, *a, **kw):
        if name.startswith("app.vision"):
            raise ModuleNotFoundError(name)
        return real(name, *a, **kw)

    monkeypatch.setattr(importlib, "import_module", no_vision)
    backend = FakeBackend([reply([0.0, 1.0, 0.25, 0.0])])
    r = leftovers.estimate_leftovers(jpeg(), jpeg(), RECIPES, backend=backend, samples=1)
    assert backend.prompts[0] == leftovers.build_prompt(RECIPES)
    assert "preprocess" not in r.dict()


# --- leftover_hints itself (pipeline mocked) ---

def comp(recipe, remaining, confidence="ok", method="area"):
    return SimpleNamespace(recipe=recipe, remaining=remaining, confidence=confidence, method=method)


def test_leftover_hints_maps_in_order_and_keeps_none(monkeypatch):
    from app.vision import hints, pipeline

    seen = {}

    def analyze(before, after, comps):
        seen["comps"] = [c.recipe for c in comps]
        return SimpleNamespace(components=[comp(c.recipe, r, conf, m) for c, (r, conf, m) in zip(comps, [
            (0.4, "ok", "soup_level"), (None, "neurceno", "not_found"), (0.0, "nizka", "area"),
            (0.987654, "ok", "area")])])

    monkeypatch.setattr(pipeline, "load_rgb", lambda data: data)
    monkeypatch.setattr(pipeline, "analyze", analyze)
    out = hints.leftover_hints(b"b", b"a", RECIPES)
    assert seen["comps"] == [r.name for r in RECIPES]
    assert [h["name"] for h in out] == [r.name for r in RECIPES]
    assert [h["fraction_left"] for h in out] == [0.4, None, 0.0, 0.988]
    assert [h["confidence"] for h in out] == ["ok", "neurceno", "nizka", "ok"]
    assert out[1]["method"] == "not_found"
    # dict recipes (as stored in the Task JSON) work too
    assert hints.leftover_hints(b"b", b"a", [r.dict() for r in RECIPES]) == out


def test_leftover_hints_none_on_failure(monkeypatch):
    from app.vision import hints, pipeline

    monkeypatch.setattr(pipeline, "load_rgb", lambda data: data)

    def boom(*a, **kw):
        raise RuntimeError("no weights")

    monkeypatch.setattr(pipeline, "analyze", boom)
    assert hints.leftover_hints(b"b", b"a", RECIPES) is None
    assert hints.leftover_hints(b"b", b"a", []) is None
    # pipeline returning a different number of components -> no partial mapping
    monkeypatch.setattr(pipeline, "analyze", lambda b, a, c: SimpleNamespace(components=[comp("x", 0.5)]))
    assert hints.leftover_hints(b"b", b"a", RECIPES) is None
