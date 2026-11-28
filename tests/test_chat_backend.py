"""ChatBackend: the OpenAI-compatible request it sends (vLLM on Modal / Ollama) and answer parsing."""

import json

import httpx
from PIL import Image

from app import config
from app.tray.tag_reader import CHOICE_SCHEMA, READ_SCHEMA, ChatBackend, GeminiTagBackend, _ChoiceAnswer, _TagAnswer, default_backend


def backend_with(handler) -> ChatBackend:
    b = ChatBackend(model="Qwen/Qwen3-VL-2B-Instruct", base_url="https://example.modal.run/v1/", api_key="k")
    b.client = httpx.Client(base_url=b.base_url + "/", headers=b.client.headers, transport=httpx.MockTransport(handler))
    return b


def test_request_shape_and_answer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        answer = '{"diet": 3, "meal": "Ob", "date": "24.11.2026", "ward": "x"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    out = backend_with(handler).ask("read the tag", Image.new("RGB", (64, 32), "white"), READ_SCHEMA)

    assert out == {"diet": 3, "meal": "Ob", "date": "24.11.2026", "ward": "x"}
    assert seen["url"] == "https://example.modal.run/v1/chat/completions"
    assert seen["auth"] == "Bearer k"
    body = seen["body"]
    assert body["model"] == "Qwen/Qwen3-VL-2B-Instruct"
    assert body["temperature"] == 0
    assert body["response_format"]["json_schema"]["schema"] == READ_SCHEMA
    image, text = body["messages"][0]["content"]
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert text == {"type": "text", "text": "read the tag"}


def test_http_error_is_raised_with_detail():
    b = backend_with(lambda r: httpx.Response(401, text="bad key"))
    try:
        b.ask("p", Image.new("RGB", (8, 8)), READ_SCHEMA)
    except RuntimeError as e:
        assert "401" in str(e) and "bad key" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_no_auth_header_without_key():
    b = ChatBackend(model="m", base_url="http://localhost:11434/v1", api_key="")
    assert "authorization" not in b.client.headers


def test_gemini_tag_backend_reads_tag_and_plate_choice(monkeypatch):
    seen = []

    class FakeRunnable:
        def __init__(self, out):
            self.out = out

    class FakeBase:
        def with_structured_output(self, schema, **kw):
            if schema is _TagAnswer:
                return FakeRunnable(_TagAnswer(diet=3, meal="Ob", date="24.11.2026", ward="II. int"))
            return FakeRunnable(_ChoiceAnswer(choice="B"))

    captured_kwargs = {}

    def fake_vision_model(spec=None, **kwargs):
        captured_kwargs.update(kwargs)
        return FakeBase()

    def fake_invoke(runnable, messages):
        seen.append(messages)
        return runnable.out

    monkeypatch.setattr("app.llm.vision_model", fake_vision_model)
    monkeypatch.setattr("app.llm.invoke_with_retry", fake_invoke)

    be = GeminiTagBackend("gemini-4-hydrogen")
    assert be.name == "gemini-4-hydrogen"
    assert captured_kwargs["temperature"] == 0.0

    im = Image.new("RGB", (64, 32), "white")
    assert be.ask("read tag", im, READ_SCHEMA) == {"diet": 3, "meal": "Ob", "date": "24.11.2026", "ward": "II. int"}
    assert be.ask("pick meal", im, CHOICE_SCHEMA) == {"choice": "B"}
    img_part, txt_part = seen[0][0]["content"]
    assert img_part["type"] == "image" and img_part["mime_type"] == "image/jpeg" and img_part["base64"]
    assert txt_part == {"type": "text", "text": "read tag"}


def test_default_backend_uses_gemini_unless_url_set(monkeypatch):
    monkeypatch.setattr(config, "TAG_MODEL_URL", "")
    monkeypatch.setattr("app.llm.vision_model", lambda *a, **kw: type("M", (), {"with_structured_output": lambda self, s, **k: self})())
    assert isinstance(default_backend(), GeminiTagBackend)

    monkeypatch.setattr(config, "TAG_MODEL_URL", "http://localhost:11434/v1")
    be = default_backend()
    assert isinstance(be, ChatBackend) and be.base_url == "http://localhost:11434/v1"
