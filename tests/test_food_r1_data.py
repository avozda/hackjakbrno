"""Food-R1 training-data tools: synthetic filter + split by source photo, and the JSONL validator."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from training import check_food_r1_jsonl as chk
from training import make_food_r1_jsonl as mk


def _syn_dir(tmp: Path) -> Path:
    rows = ["id,datum,jidlo,dieta,receptura,gramy_pred,gramy_po,synteticke,simulovano"]
    for photo in ("111", "222", "333", "444"):
        for v in ("v00", "v01"):
            tid = f"syn_{photo}_{v}"
            (tmp / f"{tid}_pred.jpg").write_bytes(b"x")
            (tmp / f"{tid}_po.jpg").write_bytes(b"x")
            rows += [f"{tid},2026-11-23,Ob,3,*maso,100,40.0,1,1", f"{tid},2026-11-23,Ob,3,*mazani v krabicce,100,100.0,1,0"]
    (tmp / "vahy.csv").write_text("\n".join(rows), encoding="utf-8")
    return tmp


def test_synthetic_drops_unsimulated_items(tmp_path: Path) -> None:
    out = mk.fnusa_samples(_syn_dir(tmp_path))
    assert len(out) == 8
    assert all(list(left) == ["*maso"] and left["*maso"] == 40 for *_, left in out)


def test_split_by_source_photo_not_by_pair(tmp_path: Path) -> None:
    samples = mk.fnusa_samples(_syn_dir(tmp_path))
    sources = [mk.syn_source(b) for _, b, _, _ in samples]
    assert sorted(set(sources)) == ["111", "222", "333", "444"]
    val = mk.pick_val_sources(sources, 2)
    assert len(val) == 2 and val < set(sources)
    assert val == mk.pick_val_sources(list(reversed(sources)), 2)  # deterministic
    assert mk.pick_val_sources(sources, 0) == set() and mk.pick_val_sources(["1"], 1) == set()


def _sample(before: Path, after: Path, left: dict[str, int]) -> str:
    return json.dumps(mk.sample(before, after, left, None), ensure_ascii=False)


def test_validator_accepts_generated_and_flags_defects(tmp_path: Path) -> None:
    b, a = tmp_path / "2024-07-02_1_pre.png", tmp_path / "2024-07-02_1_post.png"
    b.write_bytes(b"x"), a.write_bytes(b"x")
    good = _sample(b, a, {"first course": 10, "second course": 0})
    wrong_prompt = json.loads(good)
    wrong_prompt["messages"][1]["content"] += " extra"
    keys_off = json.loads(good)
    keys_off["messages"][2]["content"] = '{"first course": 10}'
    float_val = json.loads(good)
    float_val["messages"][2]["content"] = '{"first course": 10.5, "second course": 0}'
    missing_img = json.loads(good)
    missing_img["images"][1] = str(tmp_path / "nope.png")
    one_img = json.loads(good)
    one_img["images"] = one_img["images"][:1]
    f = tmp_path / "t.jsonl"
    f.write_text("\n".join([good] + [json.dumps(x) for x in (wrong_prompt, keys_off, float_val, missing_img, one_img)] + ["not json"]),
                 encoding="utf-8")
    errors: list[str] = []
    rows = chk.check_file(f, None, errors)
    assert len(rows) == 1 and rows[0]["line"] == 1
    assert len(errors) == 6
    joined = "\n".join(errors)
    for needle in ("prompt text differs", "answer keys", "ints 0..100", "image missing", "images, adapter sends 2"):
        assert needle in joined


class _Dies(BaseHTTPRequestHandler):
    """Answers the first `ok_calls` requests, then answers HTTP 503 (endpoint dies mid-batch)."""

    calls = 0
    ok_calls = 2

    def do_POST(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers["Content-Length"]))
        type(self).calls += 1
        if type(self).calls <= type(self).ok_calls:
            code, body = 200, json.dumps({"choices": [{"message": {"content": '{"first course": 10, "second course": 20, "side dish": 30}'},
                                                        "finish_reason": "stop"}]}).encode()
        else:
            code, body = 503, b"gone"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        pass


def test_eval_survives_endpoint_dying_mid_batch_and_resumes(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    import csv
    import sys
    import threading
    from http.server import HTTPServer

    import cv2
    import numpy as np

    from app.vision import food_r1
    from training import eval_food_r1

    rows = []
    for i in range(4):
        b, a = tmp_path / f"2024-07-02_{i}_pre.png", tmp_path / f"2024-07-02_{i}_post.png"
        cv2.imwrite(str(b), np.full((48, 64, 3), 90 + i, np.uint8)), cv2.imwrite(str(a), np.full((48, 64, 3), 40, np.uint8))
        rows.append(_sample(b, a, {"first course": 5, "second course": 50, "side dish": 80}))
    jl = tmp_path / "test.jsonl"
    jl.write_text("\n".join(rows), encoding="utf-8")

    _Dies.calls, _Dies.ok_calls = 0, 2
    srv = HTTPServer(("127.0.0.1", 0), _Dies)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(food_r1, "URL", f"http://127.0.0.1:{srv.server_port}/v1")
    monkeypatch.setattr(food_r1, "MODEL", "stand-in")
    monkeypatch.setattr(food_r1.time, "sleep", lambda _s: None)
    monkeypatch.setattr(eval_food_r1, "REPO", tmp_path)
    monkeypatch.setattr(eval_food_r1, "CACHE", tmp_path / "answers.jsonl")
    (tmp_path / "runs").mkdir()
    monkeypatch.setattr(sys, "argv", ["eval_food_r1", "--jsonl", str(jl)])

    eval_food_r1.main()  # endpoint dies after 2 answers: the run goes on, 2 trays are "not answered"
    out = capsys.readouterr().out
    assert "STAND-IN" in out and "2 request failures" in out
    res = list(csv.DictReader((tmp_path / "runs" / "food_r1_stand_in_test.csv").open(encoding="utf-8")))
    assert len(res) == 12
    answered = [r for r in res if r["pred"] not in ("", "None")]
    assert len(answered) == 6 and {r["tray"] for r in answered} == {"2024-07-02_0_pre.png", "2024-07-02_1_pre.png"}
    assert all(r["confidence"] == "neurceno" for r in res if r not in answered)

    _Dies.ok_calls = 99  # endpoint is back: only the 2 missing trays are asked, the 2 answered ones come from the cache
    before = _Dies.calls
    eval_food_r1.main()
    assert _Dies.calls - before == 2
    res = list(csv.DictReader((tmp_path / "runs" / "food_r1_stand_in_test.csv").open(encoding="utf-8")))
    assert all(r["pred"] not in ("", "None") for r in res)
    srv.shutdown()


def test_visual_token_arithmetic() -> None:
    from training.check_food_r1_template import visual_tokens

    assert visual_tokens(640, 480) == 300  # 20 x 15 tokens of 32 px
    assert visual_tokens(1280, 960) == 1200
    capped = visual_tokens(1280, 960, 1024 * 1024)
    assert 900 <= capped <= 1024  # IMAGE_MAX_TOKEN_NUM=1024 is a cap, never exceeded
    assert visual_tokens(64, 48) >= 64  # tiny photos are scaled up to min_pixels (65 536 px = 64 tokens)


def test_train_and_serve_text_are_identical_with_the_models_own_template(tmp_path: Path) -> None:
    import pytest

    from training import check_food_r1_template as t
    from training.datasets import REPO

    tpl = REPO / "models" / "Food-R1" / "chat_template.jinja"
    if not tpl.exists():
        pytest.skip("Food-R1 chat_template.jinja not downloaded")
    b, a = tmp_path / "b.png", tmp_path / "a.png"
    row = mk.sample(b, a, {"first course": 10, "side dish": 70}, None)
    recipes = ["first course", "side dish"]
    serve, train = t.render(tpl.read_text(encoding="utf-8"), t.serve_messages(recipes)), t.train_text(row, tpl.read_text(encoding="utf-8"))
    assert serve == train
    assert serve.endswith("<|im_start|>assistant\n") and serve.count("<|image_pad|>") == 2 and "<think>" not in serve


def test_validator_group_helpers() -> None:
    assert chk.day_or_source(["x/2024-07-02_1201_pre.png", "y"]) == "day:2024-07-02"
    assert chk.day_or_source(["x/syn_414522_v03_pred.jpg", "y"]) == "syn:414522"
    assert chk.components_of(mk.sample(Path("a"), Path("b"), {"x y": 1, "z": 2}, None)["messages"][1]["content"]) == ["x y", "z"]  # type: ignore[index]
