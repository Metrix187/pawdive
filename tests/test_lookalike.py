# SPDX-License-Identifier: Apache-2.0
"""the adjective check, on pictures drawn right here. no window, no model: a point goes in the way a model would
give it, and what matters is where the press ends up."""
import math

import numpy as np
import pytest
from PIL import Image, ImageDraw

from pawdive.perception import lookalike as L

BG, TILE, EDGE, INK = (35, 31, 43), (52, 47, 64), (74, 69, 86), (241, 238, 245)
YELLOW, RED, BLUE, GREEN = (255, 209, 102), (230, 57, 70), (47, 111, 237), (42, 157, 79)


def star(d, c, r, fill=None, outline=None):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.42
        pts.append((c[0] + rad * math.cos(a), c[1] + rad * math.sin(a)))
    d.polygon(pts, fill=fill, outline=outline, width=2 if outline else 0) if outline else d.polygon(pts, fill=fill)


def paw(d, c, k, fill):
    d.ellipse((c[0] - k * 0.62, c[1] + k * 0.35 - k * 0.5, c[0] + k * 0.62, c[1] + k * 0.35 + k * 0.5), fill=fill)
    for dx, dy in ((-0.75, -0.25), (-0.27, -0.72), (0.27, -0.72), (0.75, -0.25)):
        d.ellipse((c[0] + dx * k - k * 0.22, c[1] + dy * k - k * 0.27, c[0] + dx * k + k * 0.22, c[1] + dy * k + k * 0.27), fill=fill)


def board(draw_on, cols=4, rows=2, tile=(110, 86)):
    """a grid of bordered tiles, like a toolbar. draw_on gets (draw, {name: centre}) and paints what it likes."""
    pad = 12
    im = Image.new("RGB", (pad + cols * (tile[0] + pad), pad + rows * (tile[1] + pad)), BG)
    d = ImageDraw.Draw(im)
    at = {}
    for r in range(rows):
        for c in range(cols):
            x, y = pad + c * (tile[0] + pad), pad + r * (tile[1] + pad)
            d.rounded_rectangle((x, y, x + tile[0], y + tile[1]), 10, fill=TILE, outline=EDGE, width=1)
            at[(c, r)] = (x + tile[0] // 2, y + tile[1] // 2)
    draw_on(d, at)
    return np.asarray(im), at


def near(p, c, tol=14):
    return abs(p[0] - c[0]) <= tol and abs(p[1] - c[1]) <= tol


@pytest.mark.parametrize("phrase,want", [
    ("click the yellow star icon", {"colour": "yellow"}), ("click the large paw icon", {"size": "big"}),
    ("right-click the tiny grey bell", {"colour": "grey", "size": "small"}), ("click the hollow circle", {"fill": "hollow"}),
    ("click the solid moon icon", {"fill": "solid"}), ("click the Apply button", {}), ("click the star icon", {}),
    ("click the biggest gray square", {"colour": "grey", "size": "big"}),
])
def test_what_the_words_ask_for(phrase, want):
    assert L.qualifier(phrase) == want


@pytest.mark.parametrize("phrase,want", [
    ("add one more Black beans", {}),
    ("click the Large text switch", {}),
    ('remove "Green tea"', {}),
    ("click the yellow star next to Black beans", {"colour": "yellow"}),
    ("Yellow star", {"colour": "yellow"}),              # first word of a sentence gets a capital anyway
    ("CLICK THE YELLOW STAR", {"colour": "yellow"}),
])
def test_a_colour_inside_a_name_is_not_a_request(phrase, want):
    assert L.qualifier(phrase) == want


@pytest.mark.parametrize("rgb,name,yes", [
    ((255, 209, 102), "yellow", True), ((255, 209, 102), "blue", False), ((239, 71, 111), "red", True), ((230, 57, 70), "red", True),
    ((47, 111, 237), "blue", True), ((42, 157, 79), "green", True), ((6, 214, 160), "green", True), ((58, 134, 255), "red", False),
    ((245, 245, 245), "white", True), ((20, 20, 24), "black", True), ((128, 128, 130), "grey", True), ((128, 128, 130), "yellow", False),
    ((241, 238, 245), "yellow", False), ((255, 140, 30), "orange", True), ((150, 60, 220), "purple", True),
])
def test_colour_names(rgb, name, yes):
    assert L.is_colour(rgb, name) is yes


def test_the_yellow_one_wins_when_the_model_points_at_the_outline():
    def paint(d, at):
        star(d, at[(0, 0)], 24, fill=YELLOW)
        star(d, at[(2, 1)], 24, outline=INK)
        d.ellipse((at[(1, 0)][0] - 24, at[(1, 0)][1] - 24, at[(1, 0)][0] + 24, at[(1, 0)][1] + 24), fill=RED)
        paw(d, at[(3, 0)], 22, INK)
    rgb, at = board(paint)
    got = L.pick(rgb, at[(2, 1)], "click the yellow star icon")
    assert got.outcome == "moved" and near(got.point, at[(0, 0)])
    # and pointed at the right one to begin with, it stays exactly where it was
    same = L.pick(rgb, (at[(0, 0)][0] + 5, at[(0, 0)][1] - 3), "click the yellow star icon")
    assert same.outcome == "confirmed" and same.point == (at[(0, 0)][0] + 5, at[(0, 0)][1] - 3)


def test_filled_and_hollow_are_told_apart_by_how_much_ink_there_is():
    def paint(d, at):
        star(d, at[(0, 0)], 24, fill=INK)
        star(d, at[(1, 1)], 24, outline=INK)
    rgb, at = board(paint)
    assert near(L.pick(rgb, at[(1, 1)], "click the solid star icon").point, at[(0, 0)])
    assert near(L.pick(rgb, at[(0, 0)], "click the hollow star").point, at[(1, 1)])
    assert L.pick(rgb, at[(0, 0)], "click the solid star icon").outcome == "confirmed"


@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_large_and_small_of_a_shape_made_of_several_bits(scale):
    def paint(d, at):
        paw(d, at[(0, 0)], 22 * scale, INK)
        paw(d, at[(3, 1)], 12 * scale, INK)
        d.ellipse((at[(1, 0)][0] - 30, at[(1, 0)][1] - 30, at[(1, 0)][0] + 30, at[(1, 0)][1] + 30), fill=BLUE)     # big, round, not a paw
    rgb, at = board(paint, tile=(int(110 * scale), int(86 * scale)))
    big = L.pick(rgb, at[(3, 1)], "click the large paw icon")
    assert big.outcome == "moved" and near(big.point, at[(0, 0)], 18)
    small = L.pick(rgb, at[(0, 0)], "click the small paw icon")
    assert small.outcome == "moved" and near(small.point, at[(3, 1)], 18)
    assert L.pick(rgb, at[(0, 0)], "click the big paw icon").outcome == "confirmed"


def test_a_bigger_thing_of_another_kind_is_not_a_contender():
    def paint(d, at):
        paw(d, at[(0, 0)], 18, INK)
        d.rectangle((at[(1, 0)][0] - 34, at[(1, 0)][1] - 30, at[(1, 0)][0] + 34, at[(1, 0)][1] + 30), fill=INK)
        star(d, at[(2, 0)], 30, fill=INK)
    rgb, at = board(paint)
    got = L.pick(rgb, at[(0, 0)], "click the large paw icon")
    assert got.point == at[(0, 0)] and got.outcome in ("kept", "confirmed")


def test_wrong_colour_and_no_twin_means_hands_off():
    def paint(d, at):
        star(d, at[(0, 0)], 24, fill=BLUE)
        d.ellipse((at[(1, 0)][0] - 24, at[(1, 0)][1] - 24, at[(1, 0)][0] + 24, at[(1, 0)][1] + 24), fill=YELLOW)   # yellow, not a star
    rgb, at = board(paint)
    got = L.pick(rgb, at[(0, 0)], "click the yellow star icon")
    assert got.outcome == "kept" and got.point == at[(0, 0)]


def test_two_that_both_fit_is_nobodys_call():
    def paint(d, at):
        star(d, at[(0, 0)], 24, outline=INK)
        star(d, at[(1, 0)], 24, fill=YELLOW)
        star(d, at[(2, 0)], 24, fill=YELLOW)
    rgb, at = board(paint)
    got = L.pick(rgb, at[(0, 0)], "click the yellow star icon")
    assert got.outcome == "kept" and got.point == at[(0, 0)]


def test_same_sized_twins_are_left_alone():
    def paint(d, at):
        paw(d, at[(0, 0)], 20, INK)
        paw(d, at[(1, 0)], 21, INK)
    rgb, at = board(paint)
    assert L.pick(rgb, at[(0, 0)], "click the large paw icon").point == at[(0, 0)]


def test_no_adjective_no_opinion_and_empty_space_is_left_alone():
    def paint(d, at):
        star(d, at[(0, 0)], 24, fill=YELLOW)
    rgb, at = board(paint)
    assert L.pick(rgb, at[(0, 0)], "click the star icon").outcome == "none"
    off = L.pick(rgb, at[(3, 1)], "click the yellow star icon")       # an empty tile
    assert off.outcome in ("no_shape", "kept") and off.point == at[(3, 1)]


def test_light_backgrounds_and_noise_dont_break_it():
    rng = np.random.default_rng(7)
    global BG, TILE, EDGE, INK
    keep = (BG, TILE, EDGE, INK)
    BG, TILE, EDGE, INK = (235, 231, 241), (255, 255, 255), (201, 195, 212), (30, 27, 36)
    try:
        def paint(d, at):
            star(d, at[(0, 0)], 24, fill=YELLOW)
            star(d, at[(2, 1)], 24, outline=INK)
        rgb, at = board(paint)
    finally:
        BG, TILE, EDGE, INK = keep
    noisy = np.clip(rgb.astype(np.int16) + rng.integers(-4, 5, rgb.shape), 0, 255).astype(np.uint8)
    assert near(L.pick(noisy, at[(2, 1)], "click the yellow star icon").point, at[(0, 0)])


def test_it_is_quick_on_a_canvas_sized_picture():
    def paint(d, at):
        for i, (c, r) in enumerate(at):
            (star if i % 2 else paw)(d, at[(c, r)], 22, YELLOW if i % 3 else INK)
    rgb, at = board(paint, cols=6, rows=4)
    L.pick(rgb, at[(0, 0)], "click the large paw icon")      # first call pays for numpy warming up
    assert L.pick(rgb, at[(0, 0)], "click the large paw icon").ms < 150


# ---- round three: things the drawn-picture sweep caught (scripts/experiments/lookalike_sweep.py)

def bell(d, c, s, fill):
    d.pieslice((c[0] - s * 0.8, c[1] - s, c[0] + s * 0.8, c[1] + s * 0.9), 180, 360, fill=fill)
    d.rectangle((c[0] - s * 0.8, c[1] - s * 0.06, c[0] + s * 0.8, c[1] + s * 0.5), fill=fill)
    d.rectangle((c[0] - s * 0.95, c[1] + s * 0.5, c[0] + s * 0.95, c[1] + s * 0.66), fill=fill)
    d.ellipse((c[0] - s * 0.2, c[1] + s * 0.72, c[0] + s * 0.2, c[1] + s * 1.08), fill=fill)


def heart(d, c, r, fill):
    d.ellipse((c[0] - r, c[1] - r * 0.9, c[0], c[1] + r * 0.1), fill=fill)
    d.ellipse((c[0], c[1] - r * 0.9, c[0] + r, c[1] + r * 0.1), fill=fill)
    d.polygon([(c[0] - r * 0.96, c[1] - r * 0.2), (c[0] + r * 0.96, c[1] - r * 0.2), (c[0], c[1] + r)], fill=fill)


@pytest.mark.parametrize("scale", [0.8, 1.0, 1.5])
def test_a_bell_does_not_lose_to_a_big_round_button(scale):
    # a bell and a circle are both roundish blobs, and the circle is bigger. "the large bell" is still the bell
    def paint(d, at):
        bell(d, at[(0, 0)], 18 * scale, INK)
        bell(d, at[(3, 1)], 18 * scale * 0.55, INK)
        r = 25 * scale
        d.ellipse((at[(2, 0)][0] - r, at[(2, 0)][1] - r, at[(2, 0)][0] + r, at[(2, 0)][1] + r), fill=INK)
    rgb, at = board(paint, tile=(int(110 * scale), int(86 * scale)))
    stays = L.pick(rgb, at[(0, 0)], "click the large bell icon")
    assert stays.point == at[(0, 0)] and stays.outcome == "confirmed"
    moved = L.pick(rgb, at[(3, 1)], "click the large bell icon")
    assert moved.outcome == "moved" and near(moved.point, at[(0, 0)], int(16 * scale))
    # and with no second bell at all, the circle still isn't one
    def lonely(d, at):
        bell(d, at[(0, 0)], 18 * scale, INK)
        r = 25 * scale
        d.ellipse((at[(2, 0)][0] - r, at[(2, 0)][1] - r, at[(2, 0)][0] + r, at[(2, 0)][1] + r), fill=INK)
    rgb, at = board(lonely, tile=(int(110 * scale), int(86 * scale)))
    assert L.pick(rgb, at[(0, 0)], "click the large bell icon").point == at[(0, 0)]


def test_the_red_heart_not_the_blue_one():
    def paint(d, at):
        heart(d, at[(1, 0)], 22, (239, 71, 111))
        heart(d, at[(3, 1)], 22, (58, 134, 255))
        d.ellipse((at[(0, 1)][0] - 22, at[(0, 1)][1] - 22, at[(0, 1)][0] + 22, at[(0, 1)][1] + 22), fill=RED)      # red, not a heart
    rgb, at = board(paint)
    got = L.pick(rgb, at[(3, 1)], "right-click the red heart icon")
    assert got.outcome == "moved" and near(got.point, at[(1, 0)])
    assert L.pick(rgb, at[(1, 0)], "click the red heart icon").outcome == "confirmed"
    assert near(L.pick(rgb, at[(1, 0)], "click the blue heart icon").point, at[(3, 1)])


def test_a_small_paw_is_still_a_paw():
    # at this size the toes run into the pad, and squeezed into a box it stops looking like its big brother
    def paint(d, at):
        paw(d, at[(0, 0)], 16, INK)
        paw(d, at[(3, 1)], 16 * 0.55, INK)
        bell(d, at[(2, 0)], 15, INK)
    rgb, at = board(paint, tile=(88, 70))
    got = L.pick(rgb, at[(3, 1)], "click the large paw icon")
    assert got.outcome == "moved" and near(got.point, at[(0, 0)], 12)


@pytest.mark.parametrize("rgb,name,yes", [((220, 20, 60), "red", True), ((255, 105, 180), "red", False),
                                          ((255, 105, 180), "pink", True), ((239, 71, 111), "pink", True)])
def test_crimson_is_red(rgb, name, yes):
    assert L.is_colour(rgb, name) is yes
