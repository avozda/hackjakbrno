"""The Food-R1 adapter against a fake OpenAI-compatible endpoint (no model needed).

Checks the wire format (two images + prompt), parsing of a reasoning-style answer, missing
components, and that the pipeline keeps its own estimate when the endpoint is down.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.vision import food_r1, pipeline
from app.vision.menu import Component

SEEN: list[dict[str, object]] = []
AUTH: list[str | None] = []


class _Fake(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        AUTH.append(self.headers.get("Authorization"))
        answer = '<think>meat untouched, potatoes half</think>\n```json\n{"*pečeně": 100, "*brambory": 48}\n```'
        data = json.dumps({"choices": [{"message": {"content": answer}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture()
def fake_url(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(food_r1, "URL", f"http://127.0.0.1:{srv.server_port}/v1")
    yield
    srv.shutdown()


def test_adapter_wire_format_and_parse(fake_url: None) -> None:
    SEEN.clear()
    out = food_r1.estimate(b"BEFORE", b"AFTER", ["*pečeně", "*brambory", "*polévka"])
    assert out == {"*pečeně": 1.0, "*brambory": 0.48, "*polévka": None}
    content = SEEN[0]["messages"][1]["content"]  # type: ignore[index]
    assert [c["type"] for c in content] == ["image_url", "image_url", "text"]
    assert "*polévka" in content[2]["text"]


def test_training_answer_roundtrips_through_parser() -> None:
    recipes = ["*a", "*b"]
    assert food_r1.parse(food_r1.answer_json({"*a": 0, "*b": 75}), recipes) == {"*a": 0.0, "*b": 0.75}


R = ["*vepřová pečeně selská N", "*brambory vařené N", "*polévka"]


def test_parse_name_variants_unique_match() -> None:
    # case, diacritics, missing '*' and trailing space differ: unique match is accepted
    txt = '{"VEPROVA PECENE SELSKA N": 10, "brambory vařené n ": 20, "*polévka": 30}'
    assert food_r1.parse(txt, R) == {R[0]: 0.1, R[1]: 0.2, R[2]: 0.3}


def test_parse_ambiguous_recipe_names_are_not_guessed() -> None:
    rec = ["*Kuře", "*kure"]  # differ only in case/diacritics
    out, issues = food_r1.parse_ex('{"kure": 40}', rec)
    assert out == {"*Kuře": None, "*kure": None} and issues
    # exact key still wins
    assert food_r1.parse('{"*kure": 40}', rec) == {"*Kuře": None, "*kure": 0.4}


def test_parse_values_strings_percent_comma() -> None:
    out = food_r1.parse('{"a": "50%", "b": "12,5 %", "c": "75"}', ["a", "b", "c"])
    assert out == {"a": 0.5, "b": 0.125, "c": 0.75}


def test_parse_bad_values_are_none() -> None:
    txt = '{"a": "half", "b": null, "c": true, "d": [10], "e": "about 50"}'
    assert food_r1.parse(txt, list("abcde")) == dict.fromkeys("abcde")


def test_parse_out_of_range_and_fraction_are_none() -> None:
    out = food_r1.parse('{"a": 120, "b": -30, "c": 0.48, "d": 100.4, "e": 0}', list("abcde"))
    assert out["a"] is None and out["b"] is None
    assert out["c"] is None  # 0.48: a fraction or 0.48 %? not guessed
    assert out["d"] == 1.0 and out["e"] == 0.0  # rounding noise at the edges is fine


def test_parse_nan_inf_none() -> None:
    assert food_r1.parse('{"a": NaN, "b": Infinity}', ["a", "b"]) == {"a": None, "b": None}


def test_parse_unclosed_think_is_all_none() -> None:
    txt = '<think>maybe {"a": 10} but let me look again, the potatoes are'
    out, issues = food_r1.parse_ex(txt, ["a"])
    assert out == {"a": None} and "not closed" in issues[0]


def test_parse_closing_tag_only() -> None:
    # templates that open <think> inside the prompt return only the closing tag
    assert food_r1.parse('reasoning {"a": 99}\n</think>\n{"a": 20}', ["a"]) == {"a": 0.2}


def test_parse_native_food_r1_think_answer_wrapper() -> None:
    txt = '<think>meat {"a": 99} gone</think>\n<answer>{"a": 15, "b": 60}</answer>'
    assert food_r1.parse(txt, ["a", "b"]) == {"a": 0.15, "b": 0.6}
    # the model's own sentence format (zero-shot, not fine-tuned) has no component percentages: all None
    sentence = "<think>x</think><answer>The dish is stew, and has 3 ingredients in total. They have a total of 420 kcal.</answer>"
    out, issues = food_r1.parse_ex(sentence, ["a"])
    assert out == {"a": None} and issues


def test_parse_answer_block_not_closed_is_none() -> None:
    out, issues = food_r1.parse_ex('<think>x</think><answer>{"a": 15', ["a"])
    assert out == {"a": None} and "not closed" in issues[0]


def test_parse_two_objects_last_wins_and_braces_in_prose() -> None:
    txt = 'Draft {"a": 90}. Final answer {x} is: {"a": 40, "b": 10}'
    assert food_r1.parse(txt, ["a", "b"]) == {"a": 0.4, "b": 0.1}


def test_parse_object_without_components_is_ignored() -> None:
    txt = '{"a": 40}\n{"note": "done"}'
    assert food_r1.parse(txt, ["a"]) == {"a": 0.4}


def test_parse_python_literal_and_trailing_comma() -> None:
    assert food_r1.parse("{'a': 40, 'b': 10,}", ["a", "b"]) == {"a": 0.4, "b": 0.1}


def test_parse_no_json_or_foreign_keys() -> None:
    assert food_r1.parse("I cannot tell.", ["a"]) == {"a": None}
    assert food_r1.parse('{"x": 5}', ["a"]) == {"a": None}
    assert food_r1.parse("", ["a"]) == {"a": None}


def test_parse_partial_answer_keeps_what_it_has() -> None:
    out, issues = food_r1.parse_ex('{"a": 40}', ["a", "b"])
    assert out == {"a": 0.4, "b": None} and any("missing" in i for i in issues)


def test_duplicate_key_uses_exact_over_fuzzy() -> None:
    # exact name present and a fuzzy twin: the exact one is used, the twin is ignored
    assert food_r1.parse('{"*a": 10, "A": 90}', ["*a"]) == {"*a": 0.1}


def _comps() -> list[Component]:
    return [Component("*pečeně", "platek", "plate", "meat", 1000, 20, 0, 0),
            Component("*brambory", "kusy", "plate", "potatoes", 500, 4, 0, 0)]


def test_pipeline_override_uses_endpoint(fake_url: None) -> None:
    import numpy as np

    img = np.zeros((32, 32, 3), np.uint8)
    res: dict[int, pipeline.ComponentResult] = {}
    warnings: list[str] = []
    pipeline._apply_food_r1(img, img, _comps(), res, warnings)
    assert res[0].remaining == 1.0 and res[0].method == "food_r1"
    assert abs(res[1].energy_kj_eaten - 260.0) < 1e-6  # (1 - 0.48) * 500
    assert warnings == []


class _Flaky(BaseHTTPRequestHandler):
    calls = 0
    mode = "5xx_then_ok"

    def do_POST(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers["Content-Length"]))
        type(self).calls += 1
        if self.mode == "5xx_then_ok" and self.calls == 1:
            code, body = 503, b"busy"
        elif self.mode == "400":
            code, body = 400, b"too many images"
        elif self.mode == "length":
            code, body = 200, json.dumps({"choices": [{"message": {"content": '{"a": 1'}, "finish_reason": "length"}]}).encode()
        elif self.mode == "garbage":
            code, body = 200, b"<html>proxy</html>"
        else:
            code, body = 200, json.dumps({"choices": [{"message": {"content": '{"a": 30}'}, "finish_reason": "stop"}]}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        pass


def _flaky(monkeypatch: pytest.MonkeyPatch, mode: str) -> HTTPServer:
    _Flaky.calls, _Flaky.mode = 0, mode
    srv = HTTPServer(("127.0.0.1", 0), _Flaky)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(food_r1, "URL", f"http://127.0.0.1:{srv.server_port}/v1")
    monkeypatch.setattr(food_r1.time, "sleep", lambda _s: None)
    return srv


def test_retry_on_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    srv = _flaky(monkeypatch, "5xx_then_ok")
    assert food_r1.estimate(b"B", b"A", ["a"]) == {"a": 0.3} and _Flaky.calls == 2
    srv.shutdown()


def test_no_retry_on_4xx(monkeypatch: pytest.MonkeyPatch) -> None:
    srv = _flaky(monkeypatch, "400")
    with pytest.raises(Exception):
        food_r1.estimate(b"B", b"A", ["a"])
    assert _Flaky.calls == 1
    srv.shutdown()


def test_truncated_answer_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    srv = _flaky(monkeypatch, "length")
    with pytest.raises(food_r1.EndpointError, match="cut off"):
        food_r1.estimate(b"B", b"A", ["a"])
    srv.shutdown()


def test_non_openai_answer_raises_endpoint_error(monkeypatch: pytest.MonkeyPatch) -> None:
    srv = _flaky(monkeypatch, "garbage")
    with pytest.raises(food_r1.EndpointError, match="unexpected"):
        food_r1.estimate(b"B", b"A", ["a"])
    srv.shutdown()


def test_api_key_sent_as_bearer_only_when_set(fake_url: None, monkeypatch: pytest.MonkeyPatch) -> None:
    AUTH.clear()
    food_r1.estimate(b"B", b"A", ["*pečeně"])
    monkeypatch.setattr(food_r1, "API_KEY", "secret-key")
    food_r1.estimate(b"B", b"A", ["*pečeně"])
    assert AUTH == [None, "Bearer secret-key"]


def test_request_carries_model_max_tokens_and_image_order(fake_url: None) -> None:
    SEEN.clear()
    food_r1.estimate(b"BEFORE", b"AFTER", ["*pečeně"])
    body = SEEN[0]
    assert body["model"] == food_r1.MODEL and body["max_tokens"] == food_r1.MAX_TOKENS and body["temperature"] == 0
    urls = [c["image_url"]["url"] for c in body["messages"][1]["content"][:2]]  # type: ignore[index]
    import base64
    assert [base64.b64decode(u.split(",", 1)[1]) for u in urls] == [b"BEFORE", b"AFTER"]


def test_pipeline_keeps_own_estimate_when_endpoint_down(monkeypatch: pytest.MonkeyPatch) -> None:
    import numpy as np

    monkeypatch.setattr(food_r1, "URL", "http://127.0.0.1:9/v1")  # nothing listens there
    monkeypatch.setattr(food_r1, "TIMEOUT", 2.0)
    img = np.zeros((32, 32, 3), np.uint8)
    own = pipeline.ComponentResult("*pečeně", "platek", "plate", 0.3, 0.7, "lgbm", 700.0, 14.0)
    res = {0: own}
    warnings: list[str] = []
    pipeline._apply_food_r1(img, img, _comps(), res, warnings)
    assert res[0] is own and len(warnings) == 1
