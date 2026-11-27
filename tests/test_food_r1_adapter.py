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


class _Fake(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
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
