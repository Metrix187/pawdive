# SPDX-License-Identifier: Apache-2.0
import json
import threading

import numpy as np
import pytest

from pawdive.bench.common import pct, summarize
from pawdive.config import Config, load_config
from pawdive.core.log import EventLog
from pawdive.models.base import ModelRequest
from pawdive.models.fake import FakeProvider
from pawdive.models.templates import build_messages, parse_reply
from pawdive.perception.capture import Frame
from pawdive.perception.change import ChangeDetector, region_changed
from pawdive.platform.windows import Rect
from pawdive.voice.asr import normalize


def tool(args: dict, name: str = "computer_use") -> str:
    return "<tool_call>\n" + json.dumps({"name": name, "arguments": args}) + "\n</tool_call>"


# ---- model reply parsing

def test_click_is_normalised_to_unit_coordinates():
    r = parse_reply("qwen3vl", "ground", tool({"action": "left_click", "coordinate": [500, 250]}))
    assert r.ok and r.kind == "click" and r.point == (0.5, 0.25)


def test_mai_ui_grounding_format():
    r = parse_reply("mai_ui", "ground", '<grounding_think>the star</grounding_think><answer>{"coordinate": [999, 0]}</answer>')
    assert r.ok and r.point == (1.0, 0.0)
    assert not parse_reply("mai_ui", "ground", "the star is at 500, 500").ok


@pytest.mark.parametrize("text", [
    "", "I clicked it for you!", "<tool_call>{not json}</tool_call>", "<tool_call>[1,2]</tool_call>",
    tool({"action": "left_click", "coordinate": [1001, 5]}), tool({"action": "left_click", "coordinate": [-1, 5]}),
    tool({"action": "left_click", "coordinate": ["5", 5]}), tool({"action": "left_click", "coordinate": [5]}),
    tool({"action": "left_click"}), tool({"action": "type", "text": ""}), tool({"action": "key", "keys": "enter"}),
    tool({"action": "scroll", "pixels": 0}),
    '<tool_call>{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": [NaN, 5]}}</tool_call>',
])
def test_garbage_is_invalid_not_guessed(text):
    r = parse_reply("gui_owl", "agent", text)
    assert not r.ok and r.kind == "invalid" and r.point is None


@pytest.mark.parametrize("text", [
    tool({"cmd": "calc.exe"}, name="shell"), tool({"action": "exec", "text": "format c:"}),
    tool({"action": "open_app", "text": "notepad"}), tool({"action": "swipe", "direction": "left"}),
])
def test_things_we_do_not_do_are_unsupported(text):
    r = parse_reply("gui_owl", "agent", text)
    assert not r.ok and r.kind == "unsupported"


def test_other_action_kinds():
    assert parse_reply("gui_owl", "agent", tool({"action": "type", "text": "hi"})).text == "hi"
    assert parse_reply("gui_owl", "agent", tool({"action": "key", "keys": ["enter"]})).keys == ("enter",)
    assert parse_reply("gui_owl", "agent", tool({"action": "scroll", "pixels": -360})).scroll == -3
    assert parse_reply("gui_owl", "agent", tool({"action": "terminate", "status": "success"})).status == "success"
    assert parse_reply("gui_owl", "agent", tool({"action": "terminate", "status": "whatever"})).status == "failure"
    assert parse_reply("gui_owl", "agent", tool({"action": "wait", "time": 900})).wait_s == 3.0


def test_parser_never_emits_executor_actions_only_a_neutral_reply():
    r = parse_reply("gui_owl", "agent", tool({"action": "left_click", "coordinate": [1, 1], "shell": "calc"}))
    assert r.kind == "click" and not hasattr(r, "shell")


def test_prompt_carries_the_user_words_and_one_image():
    req = ModelRequest("click the star icon", b"\x89PNG fake", (640, 400), "ground")
    for fam in ("qwen3vl", "gui_owl", "mai_ui"):
        msgs = build_messages(fam, req)
        blob = json.dumps(msgs)
        assert "click the star icon" in blob and blob.count("data:image/png;base64") == 1 and msgs[0]["role"] == "system"


def test_fake_provider_is_labelled_and_cancellable():
    p = FakeProvider([tool({"action": "left_click", "coordinate": [1, 1]})], delay_s=5)
    assert p.is_fake and "FAKE" in p.name
    cancel = threading.Event()
    threading.Timer(0.05, cancel.set).start()
    r = p.infer(ModelRequest("x", b"", (1, 1)), cancel)
    assert r.cancelled and not r.ok


# ---- event log

def test_content_is_reduced_to_length_and_hash(tmp_path):
    log = EventLog(tmp_path / "e.jsonl")
    log.emit("intent", text="type my diary into the Note field", source="typed", nested={"transcript": "hello world", "n": 3},
             items=[{"name": "Secret button"}])
    log.close()
    line = (tmp_path / "e.jsonl").read_text(encoding="utf-8")
    assert "diary" not in line and "hello world" not in line and "Secret button" not in line
    rec = json.loads(line)
    assert rec["text_len"] == 33 and len(rec["text_hash"]) == 10 and rec["nested"]["transcript_len"] == 11 and rec["nested"]["n"] == 3
    assert rec["source"] == "typed" and rec["seq"] == 1 and rec["t_ns"] > 0


def test_bytes_never_get_serialised(tmp_path):
    log = EventLog(tmp_path / "e.jsonl")
    log.emit("frame", pixels=b"\x00" * 5000, audio=bytearray(320))
    log.close()
    rec = json.loads((tmp_path / "e.jsonl").read_text(encoding="utf-8"))
    assert rec["pixels"] == "<5000 bytes>" and rec["audio"] == "<320 bytes>"


def test_keep_content_is_opt_in(tmp_path):
    log = EventLog(tmp_path / "e.jsonl", keep_content=True)
    log.emit("intent", text="click Apply")
    assert log.find("intent")[0]["text"] == "click Apply"
    log.close()


def test_sequence_numbers_are_monotonic_across_threads():
    log = EventLog()
    ts = [threading.Thread(target=lambda: [log.emit("x") for _ in range(200)]) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    seqs = [r["seq"] for r in log.records]
    assert seqs == list(range(1, 1601))


# ---- change detection

def _frame(arr, region=Rect(0, 0, 1920, 1080), fid=0):
    return Frame(fid, 0, region, arr)


def _blank(v=30):
    return np.full((1080, 1920, 4), v, dtype=np.uint8)


def test_first_frame_counts_as_changed_then_identical_frames_do_not():
    d = ChangeDetector()
    assert d.feed(_frame(_blank())).changed
    c = d.feed(_frame(_blank()))
    assert not c.changed and c.fraction == 0.0 and c.bbox is None


def test_a_real_change_is_found_and_boxed():
    d = ChangeDetector()
    d.feed(_frame(_blank()))
    b = _blank()
    b[400:500, 800:1000] = 220
    c = d.feed(_frame(b))
    assert c.changed and c.bbox.left <= 800 and c.bbox.right >= 1000 and c.bbox.top <= 400 and c.bbox.bottom >= 500
    assert c.bbox.width < 400 and c.cost_ms < 50


def test_tiny_flicker_is_below_threshold():
    d = ChangeDetector()
    d.feed(_frame(_blank()))
    b = _blank()
    b[10:14, 10:14] = 255
    assert not d.feed(_frame(b)).changed


def test_our_own_overlay_cannot_fake_a_change():
    d = ChangeDetector()
    d.mask_rects = [Rect(1500, 0, 1920, 300)]
    d.feed(_frame(_blank()))
    b = _blank()
    b[20:280, 1520:1900] = 250
    assert not d.feed(_frame(b)).changed


def test_moving_the_region_resets_the_comparison():
    d = ChangeDetector()
    d.feed(_frame(_blank()))
    assert d.feed(_frame(_blank(), Rect(10, 0, 1930, 1080))).changed


def test_region_changed_looks_only_where_asked():
    a, b = _blank(), _blank()
    b[100:140, 100:140] = 200
    assert region_changed(_frame(a), _frame(b), Rect(90, 90, 150, 150))
    assert not region_changed(_frame(a), _frame(b), Rect(600, 600, 700, 700))


# ---- config, stats, transcript tidy-up

def test_default_config_loads_and_is_safe_by_default():
    c = load_config()
    assert c.session.fixture_only and not c.privacy.log_text_content and not c.privacy.fixture_diagnostics
    assert c.voice.mode == "push_to_talk" and c.session.stop_hotkey == "ctrl+alt+esc"
    assert "delete" in c.policy.risky_words and "cmd.exe" in c.policy.denied_process_names


def test_config_rejects_typos_and_nonsense(tmp_path):
    with pytest.raises(Exception):
        Config.model_validate({"sesion": {"fixture_only": False}})
    with pytest.raises(Exception):
        Config.model_validate({"capture": {"fps": 500}})
    with pytest.raises(Exception):
        Config.model_validate({"capture": {"fps": 5, "min_fps": 10}})
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.toml")


def test_config_digest_tracks_content():
    a = load_config()
    b = a.model_copy(update={"model": a.model.model_copy(update={"ctx": 2048})})
    assert a.digest() == load_config().digest() != b.digest()


def test_percentiles_are_real_observations():
    xs = [float(i) for i in range(1, 101)]
    assert pct(xs, 50) == 50 and pct(xs, 95) == 95 and pct(xs, 100) == 100 and pct([], 50) is None
    s = summarize([3.0, None, 1.0, 2.0])
    assert s["n"] == 3 and s["p50"] == 2.0 and s["max"] == 3.0
    assert summarize([]) == {"n": 0}


def test_transcript_normalising():
    assert normalize("  CLICK   THE EXPORT P D F BUTTON ") == "click the export pdf button"
    assert normalize("OKAY CLICK O K") == "ok click ok"
