# SPDX-License-Identifier: Apache-2.0
"""the adjective check in the real loop: real window, real capture, real click. the model is a SCRIPTED stand-in
(test-only FakeProvider) that deliberately points at the wrong twin, which is the one mistake this check is for."""
import time

import pytest

from fixtures.client import state_delta
from pawdive.models.fake import FakeProvider
from pawdive.platform import windows as W


def point_at(rig, eid) -> str:
    l, t, r, b = rig.fx.element_rect(eid)
    wi = W.window_info(rig.fx.hwnd)
    nx = round(((l + r) / 2 - wi.client.left) / wi.client.width * 1000)
    ny = round(((t + b) / 2 - wi.client.top) / wi.client.height * 1000)
    return '<tool_call>\n{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": [%d, %d]}}\n</tool_call>' % (nx, ny)


def run(rig, text, wrong):
    rig.ensure_ready()
    rig.ctl.provider = FakeProvider([point_at(rig, wrong)] * 3)
    before, seq0 = rig.fx.state(), rig.log.seq
    res = rig.ctl.submit(text).wait(20)
    time.sleep(0.3)
    return res, state_delta(before, rig.fx.state()), rig.log.find("lookalike", seq0)


@pytest.fixture(scope="module", autouse=True)
def twins(rig):
    rig.use("dev5")
    yield
    rig.ctl.provider = None


@pytest.fixture(autouse=True)
def clean(rig):
    keep = rig.ctl.cfg
    rig.prepare()
    W.bring_to_foreground(rig.fx.hwnd)
    time.sleep(0.1)
    yield
    rig.ctl.provider = None
    rig.ctl.cfg = keep


@pytest.mark.parametrize("text,wrong,right", [
    ("click the yellow star icon", "dx_star_outline", "ico_star"),
    ("click the solid star icon", "dx_star_outline", "ico_star"),
    ("click the large paw icon", "dx_paw_small", "ico_paw"),
])
def test_the_click_lands_on_the_twin_the_words_describe(rig, text, wrong, right):
    res, delta, logged = run(rig, text, wrong)
    assert delta == {f"canvas.icons.{right}": True}, delta
    assert res.steps[0].adjective == "moved" and logged and logged[-1]["outcome"] == "moved"
    assert res.status == "unconfirmed"          # it still can't *know* a painted star is the right star, and says so


def test_a_right_answer_is_left_exactly_where_it_was(rig):
    res, delta, logged = run(rig, "click the yellow star icon", "ico_star")
    assert delta == {"canvas.icons.ico_star": True} and logged[-1]["outcome"] == "confirmed"


def test_no_adjective_means_the_check_has_no_say(rig):
    res, delta, logged = run(rig, "click the star icon", "dx_star_outline")
    assert "canvas.icons.ico_star" not in delta and delta.get("canvas.distractor_hits") == 1
    assert all(e["outcome"] == "none" for e in logged)


def test_with_the_check_off_the_wrong_twin_gets_clicked(rig):
    # this is the miss it exists to fix, kept reproducible
    cfg = rig.ctl.cfg
    rig.ctl.cfg = cfg.model_copy(update={"model": cfg.model.model_copy(update={"adjective_check": False})})
    res, delta, logged = run(rig, "click the yellow star icon", "dx_star_outline")
    assert "canvas.icons.ico_star" not in delta and delta.get("canvas.distractor_hits") == 1 and not logged


def test_the_log_line_carries_no_words_from_the_screen_or_the_user(rig):
    _, _, logged = run(rig, "click the yellow star icon", "dx_star_outline")
    line = " ".join(str(v) for v in logged[-1].values()).lower()
    assert "star" not in line and "yellow" not in line
