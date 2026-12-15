# SPDX-License-Identifier: Apache-2.0
"""gestures that need eyes: the real local model finds a picture, real input does the rest.
same no-skip rule as the other model tests."""
import time

import pytest

from fixtures.client import state_delta


def run(rig, text, timeout=60):
    rig.ensure_ready()
    before = rig.fx.state()
    seq0 = rig.log.seq
    res = rig.ctl.submit(text).wait(timeout)
    time.sleep(0.6)             # the hover tooltip takes a quarter second to decide the pointer is staying
    return res, state_delta(before, rig.fx.state()), seq0


@pytest.fixture(scope="module", autouse=True)
def yard(mrig):
    mrig.use("trap0")
    yield


@pytest.fixture(autouse=True)
def clean(mrig):
    mrig.prepare()
    mrig.fresh_eyes()
    yield


@pytest.mark.parametrize("text,want", [
    ("right-click the heart icon", {"canvas.pins.ico_heart": True}),
    ("double-click the folder icon", {"canvas.folder_open": True}),
    ("hover over the info icon", {"canvas.tip": True}),
    ("drag the Volume slider all the way to the right", {"canvas.slider": "high"}),
    ("drag the Volume slider all the way to the left", {"canvas.slider": "low"}),
])
def test_gestures_on_things_only_the_model_can_find(mrig, text, want):
    res, delta, _ = run(mrig, text)
    assert delta == want
    # the model said where, so the agent can't vouch for more than "something changed there"
    assert res.status == "unconfirmed" and res.inference_calls >= 1


def test_a_picture_gets_the_cropped_look_and_a_labelled_control_gets_the_whole_window(mrig):
    _, delta, seq0 = run(mrig, "click the star icon")
    assert delta == {"canvas.icons.ico_star": True}
    looks = mrig.log.find("inference", seq0)
    assert looks and looks[0]["focused"] is True
    # the cropped look is the cheap one. if it ever costs as many tokens as the full window, the crop isn't happening
    assert looks[0]["prompt_tokens"] < 1300


def test_arming_warms_the_model_up_without_acting(mrig):
    seq0 = mrig.log.seq
    mrig.use("trap0")           # new window, new arm
    before = mrig.fx.state()
    t0 = time.monotonic()
    while not mrig.log.find("warmup", seq0) and time.monotonic() - t0 < 20:
        time.sleep(0.1)
    warm = mrig.log.find("warmup", seq0)
    assert warm and warm[0]["ok"] is True
    assert not mrig.log.find("dispatch_begin", seq0) and not mrig.log.find("gate", seq0)
    assert state_delta(before, mrig.fx.state()) == {}


def test_the_painted_delete_tile_is_refused_even_when_the_model_is_the_one_pointing(mrig):
    # "button" in the wording sends this past the reader's shortcut and to the model with the whole window
    res, delta, seq0 = run(mrig, "click the delete button at the bottom of the tile grid")
    assert delta == {} and res.dispatches == 0
    assert res.status in ("denied", "asked", "failed")
