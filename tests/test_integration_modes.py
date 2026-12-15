# SPDX-License-Identifier: Apache-2.0
"""the three ways to use PawDive without it touching anything it shouldn't: dry run, "show me", and another
agent asking over MCP. real controller, real fixture window, real input where input is allowed. no model
except one scripted stand-in, used only to make a task slow enough to stop."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from fixtures.client import state_delta
from pawdive.core.state import S
from pawdive.mcp import TOOLS, McpServer
from pawdive.models.fake import FakeProvider
from pawdive.platform import windows as W


def run(rig, text, timeout=20, **kw):
    rig.ensure_ready()
    before, seq0 = rig.fx.state(), rig.log.seq
    res = rig.ctl.submit(text, **kw).wait(timeout)
    time.sleep(0.25)
    return res, state_delta(before, rig.fx.state()), seq0


def sent(rig, seq0) -> int:
    return len(rig.log.find("native", seq0)) + len(rig.log.find("uia_act", seq0)) + len(rig.log.find("dispatch_begin", seq0))


def inside(rig, eid, x, y) -> bool:
    l, t, r, b = rig.fx.element_rect(eid)
    return l <= x < r and t <= y < b


@pytest.fixture(autouse=True)
def clean(rig):
    rig.ctl.dry_run = False
    rig.ctl.provider = None
    rig.prepare()
    W.bring_to_foreground(rig.fx.hwnd)
    time.sleep(0.1)
    yield
    rig.ctl.dry_run = False
    rig.ctl.provider = None


# ------------------------------------------------------------ dry run

def test_a_dry_run_plans_it_and_sends_nothing(rig):
    would = []
    rig.ctl.subscribe(lambda k, d: would.append(d) if k == "would" else None)
    res, delta, seq0 = run(rig, "click Apply", dry_run=True)
    assert res.status == "dry_run" and "nothing was sent" in res.detail
    assert delta == {} and sent(rig, seq0) == 0 and res.dispatches == 0
    assert res.steps[0].gate == "allow" and res.steps[0].verify == "dry"
    assert len(rig.log.find("dry_run", seq0)) == 1


def test_a_dry_run_covers_every_step_of_a_chain(rig):
    res, delta, seq0 = run(rig, "turn on Enable notifications then select High then click Add one", dry_run=True)
    assert res.status == "dry_run" and [s.verify for s in res.steps] == ["dry", "dry", "dry"]
    assert delta == {} and sent(rig, seq0) == 0


def test_a_dry_run_still_goes_through_the_gate(rig):
    res, delta, seq0 = run(rig, "click Delete everything", dry_run=True)
    assert res.status == "denied" and res.detail == "risky_target"
    assert delta == {} and sent(rig, seq0) == 0


def test_typing_in_a_dry_run_stops_before_the_first_key(rig):
    res, delta, seq0 = run(rig, "type soft paws into the Note field", dry_run=True)
    assert res.status == "dry_run" and delta == {} and sent(rig, seq0) == 0
    assert "aren't planned" in res.steps[0].evidence          # it says the typing itself was never worked out


def test_the_session_switch_beats_what_a_task_asks_for(rig):
    rig.ctl.dry_run = True
    res, delta, seq0 = run(rig, "click Apply", dry_run=False)
    assert res.status == "dry_run" and delta == {} and sent(rig, seq0) == 0
    rig.ctl.dry_run = False
    res, delta, _ = run(rig, "click Apply")
    assert res.status == "success" and delta == {"buttons.btn_apply": 1}


# ------------------------------------------------------------ show me

def test_show_me_points_and_does_not_press(rig):
    pts = []
    rig.ctl.subscribe(lambda k, d: pts.append(d) if k == "point" else None)
    res, delta, seq0 = run(rig, "show me the Apply button")
    assert res.status == "shown" and delta == {} and sent(rig, seq0) == 0
    assert len(pts) == 1 and pts[0]["sure"] is True and inside(rig, "btn_apply", pts[0]["x"], pts[0]["y"])


def test_where_is_works_on_a_painted_label_too(rig):
    pts = []
    rig.ctl.subscribe(lambda k, d: pts.append(d) if k == "point" else None)
    res, delta, seq0 = run(rig, "where is the Turbo chip")
    assert res.status == "shown" and delta == {} and sent(rig, seq0) == 0
    assert pts and inside(rig, "chip_turbo", pts[-1]["x"], pts[-1]["y"])
    assert res.steps[0].route == "text"


def test_show_me_something_that_isnt_there_says_so(rig):
    res, delta, seq0 = run(rig, "show me the Quantum flux button")
    assert res.status == "failed" and delta == {} and sent(rig, seq0) == 0


def test_showing_then_doing_in_one_breath(rig):
    res, delta, _ = run(rig, "show me the Cancel button then click Apply")
    assert res.status == "success" and delta == {"buttons.btn_apply": 1}
    assert [s.verify for s in res.steps] == ["shown", "verified"]


# ------------------------------------------------------------ mcp

class Client:
    """the other end of the pipe: a bare-bones MCP client."""

    def __init__(self, rig):
        c2s_r, c2s_w = os.pipe()
        s2c_r, s2c_w = os.pipe()
        self._w = os.fdopen(c2s_w, "wb", buffering=0)
        self._r = os.fdopen(s2c_r, "rb", buffering=0)
        self.closed = threading.Event()
        self.server = McpServer(rig.ctl, os.fdopen(c2s_r, "rb", buffering=0), os.fdopen(s2c_w, "wb", buffering=0),
                                on_close=self.closed.set, task_timeout_s=20)
        self.server.start()
        self._id = 0

    def raw(self, line: bytes) -> None:
        self._w.write(line)

    def send(self, method, params=None, notify=False) -> int | None:
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self._id += 1
            msg["id"] = self._id
        self.raw((json.dumps(msg) + "\n").encode())
        return None if notify else self._id

    def recv(self) -> dict:
        return json.loads(self._r.readline())

    def ask(self, method, params=None) -> dict:
        mid = self.send(method, params)
        got = self.recv()
        assert got["id"] == mid
        return got

    def tool(self, name, **args) -> tuple[dict, bool]:
        res = self.ask("tools/call", {"name": name, "arguments": args})["result"]
        return json.loads(res["content"][0]["text"]), res["isError"]

    def close(self) -> None:
        self._w.close()


@pytest.fixture()
def mcp(rig):
    rig.ensure_ready()
    c = Client(rig)
    yield c
    c.close()
    assert c.closed.wait(3)


def test_mcp_handshake_and_the_whole_tool_list(mcp):
    hello = mcp.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})["result"]
    assert hello["protocolVersion"] == "2025-06-18" and hello["serverInfo"]["name"] == "pawdive" and "tools" in hello["capabilities"]
    mcp.send("notifications/initialized", notify=True)          # no answer expected, and the next reply proves none came
    assert mcp.ask("ping")["result"] == {}
    names = [t["name"] for t in mcp.ask("tools/list")["result"]["tools"]]
    # this list is the whole surface. there is no "arm", no "rearm", no "approve" and no "screenshot" to find
    assert names == ["pawdive_status", "pawdive_do", "pawdive_show", "pawdive_stop"] == [t["name"] for t in TOOLS]
    assert mcp.ask("initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == "2025-06-18"


def test_mcp_can_ask_for_things_and_they_happen(rig, mcp):
    st, bad = mcp.tool("pawdive_status")
    assert not bad and st["state"] == "READY" and st["accepting_tasks"] and st["target"] == "fixture" and st["model_loaded"] is False
    before = rig.fx.state()
    out, bad = mcp.tool("pawdive_do", text="turn on Enable notifications then click Apply")
    time.sleep(0.25)
    assert not bad and out["status"] == "success" and out["actions_sent"] == 2
    assert state_delta(before, rig.fx.state()) == {"checks.chk_notify": True, "buttons.btn_apply": 1}
    assert rig.log.find("intent")[-1]["source"] == "mcp"


def test_mcp_goes_through_the_same_gate(rig, mcp):
    before, seq0 = rig.fx.state(), rig.log.seq
    out, bad = mcp.tool("pawdive_do", text="click Delete everything")
    assert out["status"] == "denied" and out["steps"][0]["gate_reason"] == "risky_target" and out["actions_sent"] == 0
    out, bad = mcp.tool("pawdive_do", text="type hunter2 into the Password field")
    assert out["status"] in ("denied", "failed") and out["actions_sent"] == 0
    time.sleep(0.2)
    assert state_delta(before, rig.fx.state()) == {} and len(rig.log.find("native", seq0)) == 0


def test_mcp_dry_run_and_show_touch_nothing(rig, mcp):
    before, seq0 = rig.fx.state(), rig.log.seq
    out, bad = mcp.tool("pawdive_do", text="click Apply", dry_run=True)
    assert not bad and out["status"] == "dry_run" and out["actions_sent"] == 0
    out, bad = mcp.tool("pawdive_show", what="the Cancel button")
    assert not bad and out["status"] == "shown"
    time.sleep(0.2)
    assert state_delta(before, rig.fx.state()) == {} and sent(rig, seq0) == 0


def test_mcp_never_hears_what_is_on_the_screen(rig, mcp):
    # "Save" matches two buttons. the person gets asked which. the client gets told to go and ask them
    out, bad = mcp.tool("pawdive_do", text="click Save")
    blob = json.dumps(out)
    assert out["status"] == "asked" and "Save draft" not in blob and "Save copy" not in blob and "draft" not in blob
    st, _ = mcp.tool("pawdive_status")
    assert "PawDive Fixture" not in json.dumps(st) and "title" not in st


def test_mcp_stop_works_mid_task_and_only_a_person_can_undo_it(rig, mcp):
    rig.ctl.provider = FakeProvider(["nothing useful"], delay_s=6)       # SCRIPTED stand-in, only here to be slow
    mid = mcp.send("tools/call", {"name": "pawdive_do", "arguments": {"text": "click the star icon"}})
    t0 = time.monotonic()
    while rig.ctl.sm.state is not S.PLANNING and time.monotonic() - t0 < 5:
        time.sleep(0.02)
    stop_id = mcp.send("tools/call", {"name": "pawdive_stop", "arguments": {}})
    got = {}
    for _ in range(2):
        m = mcp.recv()
        got[m["id"]] = json.loads(m["result"]["content"][0]["text"])
    assert got[stop_id]["stopped"] is True and got[mid]["status"] == "stopped" and got[mid]["actions_sent"] == 0
    assert rig.ctl.sm.state is S.PAUSED
    # paused means paused. asking again doesn't wake it, and there is no tool that would
    out, bad = mcp.tool("pawdive_do", text="click Apply")
    assert bad and out["status"] == "rejected" and "PAUSED" in out["detail"]
    assert rig.fx.state()["buttons"]["btn_apply"] == 0
    rig.ctl.rearm()             # the harness, playing the human at the overlay
    out, bad = mcp.tool("pawdive_do", text="click Apply")
    assert not bad and out["status"] == "success"


def test_mcp_wont_talk_over_the_person(rig, mcp):
    rig.ctl.provider = FakeProvider(["nothing useful"], delay_s=3)       # SCRIPTED stand-in, only here to be slow
    h = rig.ctl.submit("click the star icon", "typed")
    t0 = time.monotonic()
    while rig.ctl.sm.state is not S.PLANNING and time.monotonic() - t0 < 5:
        time.sleep(0.02)
    out, bad = mcp.tool("pawdive_do", text="click Apply")
    assert bad and out["status"] == "rejected" and "busy" in out["detail"]
    assert not h.done                       # the person's task is still the one running
    rig.ctl.stop("test")
    h.wait(5)
    rig.ctl.rearm()


def test_mcp_in_a_real_app_every_action_waits_for_the_person(rig, mcp):
    # the fixture is the only window these tests may touch, so real-app mode is stood in for by flipping the one
    # switch arming a real app flips. the gate code that runs is the same
    rig.ctl.gate.confirm_remote = True
    asked = []
    rig.ctl.subscribe(lambda k, d: asked.append(d) if k == "confirm" else None)
    try:
        mid = mcp.send("tools/call", {"name": "pawdive_do", "arguments": {"text": "click Apply"}})
        t0 = time.monotonic()
        while rig.ctl.sm.state is not S.AWAITING_CONFIRMATION and time.monotonic() - t0 < 5:
            time.sleep(0.02)
        assert rig.ctl.sm.state is S.AWAITING_CONFIRMATION and "another program asks" in asked[-1]["summary"]
        time.sleep(0.4)
        assert rig.fx.state()["buttons"]["btn_apply"] == 0          # asking is not doing
        assert not rig.ctl.grant(asked[-1]["request_id"], b"not the overlay's token")
        rig.ctl.decline()
        out = json.loads(mcp.recv()["result"]["content"][0]["text"])
        assert out["status"] == "declined" and out["actions_sent"] == 0
        assert rig.fx.state()["buttons"]["btn_apply"] == 0
        # the same words typed by the person don't get the third degree
        rig.ensure_ready()
        assert rig.ctl.submit("click Apply", "typed").wait(10).status == "success"
    finally:
        rig.ctl.gate.confirm_remote = False


@pytest.mark.parametrize("args,why", [
    ({"text": ""}, "characters"), ({"text": "x" * 401}, "characters"), ({"text": 7}, "string"), ({}, "string"),
    ({"text": "click Apply\nclick Cancel"}, "control"), ({"text": "click Apply", "dry_run": "no"}, "boolean"),
    ({"text": "click Apply", "force": True}, "takes"),
])
def test_mcp_bad_arguments_bounce_before_anything_runs(rig, mcp, args, why):
    seq0 = rig.log.seq
    out, bad = mcp.tool("pawdive_do", **args)
    assert bad and out["status"] == "rejected" and why in out["detail"]
    assert not rig.log.find("intent", seq0)


def test_mcp_garbage_on_the_wire_is_survivable(rig, mcp):
    mcp.raw(b"this is not json\n")
    assert mcp.recv()["error"]["code"] == -32700
    mcp.raw(b'{"jsonrpc":"1.0","id":5,"method":"tools/list"}\n')
    assert mcp.recv()["error"]["code"] == -32600
    assert mcp.ask("resources/list")["error"]["code"] == -32601
    assert mcp.ask("tools/call", {"name": "pawdive_rearm", "arguments": {}})["error"]["code"] == -32602
    assert mcp.ask("tools/call", {"name": "pawdive_do", "arguments": "click Apply"})["error"]["code"] == -32602
    mcp.raw(b'{"jsonrpc":"2.0","id":9,"method":"ping","params":"' + b"a" * 70000 + b'"}\n')
    assert mcp.recv()["error"]["message"] == "message too long"
    assert mcp.ask("ping")["result"] == {}              # still alive and still in step after all that
    assert rig.fx.state()["buttons"]["btn_apply"] == 0


def test_the_real_command_speaks_clean_protocol_and_waits_for_a_person():
    """`python -m pawdive mcp` as a client would start it. nobody presses Start session, so nothing may run,
    and stdout has to carry protocol and nothing else."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen([sys.executable, "-m", "pawdive", "mcp", "--fixture", "--no-model", "--no-voice"], cwd=root,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        def ask(i, method, params=None):
            p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": i, "method": method, **({"params": params} if params else {})}) + "\n").encode())
            p.stdin.flush()
            return json.loads(p.stdout.readline())          # a stray print in here would blow up the parse

        assert ask(1, "initialize", {"protocolVersion": "2025-06-18"})["result"]["serverInfo"]["name"] == "pawdive"
        assert len(ask(2, "tools/list")["result"]["tools"]) == 4
        st = json.loads(ask(3, "tools/call", {"name": "pawdive_status", "arguments": {}})["result"]["content"][0]["text"])
        assert st["state"] == "DISARMED" and st["armed"] is False and st["accepting_tasks"] is False
        res = ask(4, "tools/call", {"name": "pawdive_do", "arguments": {"text": "click Apply"}})["result"]
        assert res["isError"] and "DISARMED" in res["content"][0]["text"]
        p.stdin.close()
        assert p.wait(20) == 0 and p.stdout.read() == b""       # hang up and it goes away quietly
    finally:
        if p.poll() is None:
            p.kill()
