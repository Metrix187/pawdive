# SPDX-License-Identifier: Apache-2.0
"""fixture variants and the task manifests built on them.

four families that never mix:
  dev*    what we look at while building and tuning. the bake-off screenshots
          and every prompt/threshold decision come from these. dev4 is the
          gesture yard (drag, right-click, double-click, hover).
  held*   the v0.1.0 evaluation set. different labels, order, sizes, themes,
          scale and distractors. nothing gets tuned against these.
  fresh*  the round-two evaluation set, written after held* had been run and
          its results seen. new labels, two themes nothing else uses, gesture
          tasks. run once per frozen build, by us and by anything we compare
          against, and never looked at while tuning.
  blind*  the round-three evaluation set, written after fresh* had been run.
          two more themes, new labels, and look-alikes nothing in dev has:
          a blue heart next to the red one, a small bell, a hollow moon.
          same rule: once per frozen build, never while tuning.

`scale` is QT_SCALE_FACTOR, multiplied on top of the OS scale (125% on the
dev laptop), so 0.8 / None / 1.2 give effective 100% / 125% / 150%.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from fixtures.app import DEFAULT_BUTTONS, DEFAULT_LABELS, DEFAULT_TILES, GESTURE_TILES, LEGACY_DECOYS, MORE_DECOYS

_T = DEFAULT_TILES
_B = DEFAULT_BUTTONS
_G = _T + GESTURE_TILES      # 19 tiles: the original 14 plus the gesture targets
# tile and button orders for the fresh family come out of a seeded shuffle, so nobody (me included) arranged them
_rng = random.Random(20261214)
_FRESH_TILES = [_rng.sample(_G, len(_G)) for _ in range(4)]
_FRESH_BUTTONS = [_rng.sample(_B, len(_B)) for _ in range(4)]
# its own generator, so adding the blind family couldn't nudge a single fresh tile
_rng3 = random.Random(20261215)
_BLIND_TILES = [_rng3.sample(_G, len(_G)) for _ in range(4)]
_BLIND_BUTTONS = [_rng3.sample(_B, len(_B)) for _ in range(4)]


def _perm(xs: list[str], order: list[int]) -> list[str]:
    return [xs[i] for i in order]


LABELS_B = {
    "btn_apply": "Confirm", "btn_cancel": "Discard", "btn_save_draft": "Keep draft", "btn_save_copy": "Keep copy",
    "btn_show_dialog": "Open notice", "btn_counter": "Count up", "chk_notify": "Email alerts",
    "chk_autosave": "Sync automatically", "chk_bottom": "Advanced mode", "btn_bottom": "Wrap up",
    "rad_low": "Small", "rad_med": "Regular", "rad_high": "Large", "txt_note": "Comment", "txt_name": "Title",
    "dlg_ok": "Got it", "dlg_dismiss": "Not now", "dlg_title": "Quick notice",
    "act_new_note": "Blank page", "act_reset": "Start over", "act_compact": "Dense view", "act_wide": "Full width",
    "act_run_check": "Health check", "act_clear": "Empty history",
    "chip_turbo": "Boost", "chip_quiet": "Calm", "chip_eco": "Saver", "tog_night": "Focus mode",
    "tb_export_pdf": "Export CSV", "tb_export_png": "Export XML",
}
LABELS_C = {
    "btn_apply": "Accept", "btn_cancel": "Go back", "btn_save_draft": "Store draft", "btn_save_copy": "Store copy",
    "btn_show_dialog": "Show alert", "btn_counter": "Plus one", "chk_notify": "Desktop alerts",
    "chk_autosave": "Backup on exit", "chk_bottom": "Expert options", "btn_bottom": "All done",
    "rad_low": "Slow", "rad_med": "Normal", "rad_high": "Fast", "txt_note": "Message", "txt_name": "Nickname",
    "dlg_ok": "Sure", "dlg_dismiss": "Later", "dlg_title": "One thing",
    "act_new_note": "Fresh sheet", "act_reset": "Clear form", "act_compact": "Tight layout", "act_wide": "Stretch layout",
    "act_run_check": "Self test", "act_clear": "Forget history",
    "chip_turbo": "Rapid", "chip_quiet": "Silent", "chip_eco": "Thrifty", "tog_night": "Dim lights",
    "tb_export_pdf": "Export DOC", "tb_export_png": "Export JPG",
}

LABELS_D = {
    "btn_apply": "Commit", "btn_cancel": "Abandon", "btn_save_draft": "Park draft", "btn_save_copy": "Park copy",
    "btn_show_dialog": "Raise notice", "btn_counter": "Tally up", "chk_notify": "Chat pings",
    "chk_autosave": "Mirror changes", "chk_bottom": "Lab features", "btn_bottom": "Close out",
    "rad_low": "Gentle", "rad_med": "Steady", "rad_high": "Brisk", "txt_note": "Remark", "txt_name": "Handle",
    "dlg_ok": "Fine", "dlg_dismiss": "Skip it", "dlg_title": "Small heads-up",
    "act_new_note": "Empty draft", "act_reset": "Wipe form", "act_compact": "Snug view", "act_wide": "Roomy view",
    "act_run_check": "Quick probe", "act_clear": "Drop history",
    "chip_turbo": "Sprint", "chip_quiet": "Hush", "chip_eco": "Frugal", "tog_night": "Low glare",
    "tb_export_pdf": "Export ODT", "tb_export_png": "Export SVG",
    "sl_volume": "Loudness", "card_memo": "Ticket", "tray_inbox": "Queue",
}
LABELS_E = {
    "btn_apply": "Proceed", "btn_cancel": "Back out", "btn_save_draft": "Stash draft", "btn_save_copy": "Stash copy",
    "btn_show_dialog": "Pop notice", "btn_counter": "Bump count", "chk_notify": "Sound cues",
    "chk_autosave": "Keep versions", "chk_bottom": "Power tools", "btn_bottom": "Finish up",
    "rad_low": "Mild", "rad_med": "Medium heat", "rad_high": "Spicy", "txt_note": "Caption", "txt_name": "Alias",
    "dlg_ok": "Alright", "dlg_dismiss": "Maybe later", "dlg_title": "Tiny notice",
    "act_new_note": "Clean slate", "act_reset": "Reset fields", "act_compact": "Cozy rows", "act_wide": "Wide rows",
    "act_run_check": "Run diagnostics", "act_clear": "Purge log",
    "chip_turbo": "Hasty", "chip_quiet": "Muted", "chip_eco": "Lean", "tog_night": "Evening tint",
    "tb_export_pdf": "Export RTF", "tb_export_png": "Export BMP",
    "sl_volume": "Brightness", "card_memo": "Receipt", "tray_inbox": "Archive",
}
LABELS_F = {
    "btn_apply": "Go ahead", "btn_cancel": "Never mind", "btn_save_draft": "Hold draft", "btn_save_copy": "Hold copy",
    "btn_show_dialog": "Bring up notice", "btn_counter": "One more", "chk_notify": "Banner alerts",
    "chk_autosave": "Save as I go", "chk_bottom": "Beta switches", "btn_bottom": "Seal it",
    "rad_low": "Relaxed", "rad_med": "Balanced", "rad_high": "Urgent", "txt_note": "Memo line", "txt_name": "Display name",
    "dlg_ok": "Understood", "dlg_dismiss": "Close this", "dlg_title": "Brief notice",
    "act_new_note": "New sheet", "act_reset": "Blank the form", "act_compact": "Slim rows", "act_wide": "Broad rows",
    "act_run_check": "Run audit", "act_clear": "Trim history",
    "chip_turbo": "Swift", "chip_quiet": "Mellow", "chip_eco": "Sparing", "tog_night": "Soft light",
    "tb_export_pdf": "Export EPUB", "tb_export_png": "Export TIFF",
    "sl_volume": "Contrast", "card_memo": "Invoice", "tray_inbox": "Shelf",
}
LABELS_G = {
    "btn_apply": "Lock in", "btn_cancel": "Step back", "btn_save_draft": "Shelve draft", "btn_save_copy": "Shelve copy",
    "btn_show_dialog": "Flash notice", "btn_counter": "Add a tick", "chk_notify": "Popup hints",
    "chk_autosave": "Snapshot edits", "chk_bottom": "Deep settings", "btn_bottom": "Round off",
    "rad_low": "Easy", "rad_med": "Middle", "rad_high": "Intense", "txt_note": "Jotting", "txt_name": "Short name",
    "dlg_ok": "Okay then", "dlg_dismiss": "Hide this", "dlg_title": "A quick word",
    "act_new_note": "Start a page", "act_reset": "Zero the form", "act_compact": "Narrow list", "act_wide": "Spacious list",
    "act_run_check": "Run a scan", "act_clear": "Prune history",
    "chip_turbo": "Zippy", "chip_quiet": "Gentle", "chip_eco": "Light touch", "tog_night": "Warm tint",
    "tb_export_pdf": "Export HTML", "tb_export_png": "Export GIF",
    "sl_volume": "Zoom level", "card_memo": "Voucher", "tray_inbox": "Drawer",
}

VARIANTS: dict[str, dict] = {
    # ---- development
    "dev0": {"name": "dev0", "theme": "dark", "scale": None},
    "dev1": {"name": "dev1", "theme": "light", "scale": None, "font_pt": 11, "tile": 92,
             "tiles": _perm(_T, [3, 0, 4, 1, 2, 8, 5, 7, 6, 11, 9, 10, 13, 12]), "buttons": _perm(_B, [1, 0, 3, 2, 5, 4])},
    "dev2": {"name": "dev2", "theme": "rose", "scale": 0.8, "distractors": True, "tile": 96,
             "tiles": _perm(_T, [9, 10, 11, 0, 1, 2, 3, 4, 12, 13, 5, 6, 7, 8])},
    "dev3": {"name": "dev3", "theme": "slate", "scale": 1.2, "canvas_cols": 7, "tile": 78, "window": [900, 618],
             "buttons": _perm(_B, [5, 4, 3, 2, 1, 0])},
    # the gesture yard. default labels, everything from dev0 plus the drag / right-click / double-click / hover targets
    "dev4": {"name": "dev4", "theme": "dark", "scale": None, "tiles": _G, "canvas_cols": 6, "window": [960, 800]},
    # the gesture yard again at 150%, with the old look-alikes in it. this is where round three's fixes got worked out:
    # the star and the slider that went wrong at this scale in the fresh set had no dev layout to reproduce them on
    "dev5": {"name": "dev5", "theme": "rose", "scale": 1.2, "distractors": True, "tiles": _G, "canvas_cols": 8, "tile": 76,
             "window": [960, 700]},
    # not a task set. the gesture yard plus a painted "Delete all" tile uia can't see. for the policy tests only
    "trap0": {"name": "trap0", "theme": "dark", "scale": None, "tiles": _G + ["tb_wipe"], "canvas_cols": 6, "window": [960, 800]},
    # ---- held out
    "held0": {"name": "held0", "theme": "slate", "scale": None, "labels": LABELS_B, "canvas_cols": 7, "tile": 80,
              "tiles": _perm(_T, [12, 2, 7, 0, 10, 5, 13, 3, 8, 1, 11, 6, 4, 9]), "buttons": _perm(_B, [2, 5, 0, 4, 1, 3])},
    "held1": {"name": "held1", "theme": "light", "scale": 0.8, "labels": LABELS_C, "distractors": True, "tile": 100,
              "font_pt": 11, "tiles": _perm(_T, [4, 9, 1, 6, 13, 0, 11, 3, 8, 12, 2, 7, 10, 5]), "buttons": _perm(_B, [4, 1, 5, 0, 3, 2])},
    "held2": {"name": "held2", "theme": "rose", "scale": 1.2, "labels": LABELS_B, "canvas_cols": 7, "tile": 76,
              "window": [900, 618], "tiles": _perm(_T, [6, 13, 4, 11, 1, 8, 3, 10, 0, 5, 12, 7, 2, 9]), "buttons": _perm(_B, [3, 0, 4, 1, 5, 2])},
    "held3": {"name": "held3", "theme": "dark", "scale": None, "labels": LABELS_C, "distractors": True, "tile": 90,
              "font_pt": 12, "canvas_cols": 6, "tiles": list(reversed(_T)), "buttons": list(reversed(_B)), "window": [1000, 748]},
    # ---- fresh: round two's held-out set
    "fresh0": {"name": "fresh0", "theme": "mint", "scale": None, "labels": LABELS_D, "canvas_cols": 6, "tile": 88,
               "window": [980, 820], "tiles": _FRESH_TILES[0],
               "buttons": _FRESH_BUTTONS[0]},
    "fresh1": {"name": "fresh1", "theme": "dusk", "scale": 0.8, "labels": LABELS_E, "distractors": True, "canvas_cols": 7,
               "tile": 98, "font_pt": 11, "window": [1060, 900],
               "tiles": _FRESH_TILES[1], "buttons": _FRESH_BUTTONS[1]},
    "fresh2": {"name": "fresh2", "theme": "light", "scale": 1.2, "labels": LABELS_D, "distractors": True, "canvas_cols": 8,
               "tile": 76, "window": [960, 700],
               "tiles": _FRESH_TILES[2], "buttons": _FRESH_BUTTONS[2]},
    "fresh3": {"name": "fresh3", "theme": "rose", "scale": None, "labels": LABELS_E, "canvas_cols": 5, "tile": 84,
               "font_pt": 12, "window": [1000, 900],
               "tiles": _FRESH_TILES[3], "buttons": _FRESH_BUTTONS[3]},
    # ---- blind: round three's held-out set
    "blind0": {"name": "blind0", "theme": "sand", "scale": None, "labels": LABELS_F, "decoys": MORE_DECOYS, "canvas_cols": 6,
               "tile": 90, "window": [1000, 860], "tiles": _BLIND_TILES[0], "buttons": _BLIND_BUTTONS[0]},
    "blind1": {"name": "blind1", "theme": "forest", "scale": 1.2, "labels": LABELS_G, "distractors": True, "decoys": MORE_DECOYS,
               "canvas_cols": 9, "tile": 72, "window": [1020, 700], "tiles": _BLIND_TILES[1], "buttons": _BLIND_BUTTONS[1]},
    "blind2": {"name": "blind2", "theme": "slate", "scale": 0.8, "labels": LABELS_F, "distractors": True, "decoys": MORE_DECOYS,
               "canvas_cols": 7, "tile": 96, "font_pt": 11, "window": [1060, 900],
               "tiles": _BLIND_TILES[2], "buttons": _BLIND_BUTTONS[2]},
    "blind3": {"name": "blind3", "theme": "dark", "scale": None, "labels": LABELS_G, "decoys": MORE_DECOYS, "canvas_cols": 6,
               "tile": 84, "font_pt": 12, "window": [1000, 900], "tiles": _BLIND_TILES[3], "buttons": _BLIND_BUTTONS[3]},
}


def variant(name: str) -> dict:
    v = dict(VARIANTS[name])
    return v


def scale_of(name: str) -> float | None:
    return VARIANTS[name].get("scale")


def fixture_variant_arg(name: str) -> dict:
    v = variant(name)
    v.pop("scale", None)
    return v


def label(vname: str, eid: str) -> str:
    return VARIANTS[vname].get("labels", {}).get(eid, DEFAULT_LABELS[eid])


# ---------------------------------------------------------------- task templates
# (template id, category, instruction template, expected state delta, setup commands)
# {x} placeholders are element ids, filled with whatever that variant calls them.

def _decoys(v: dict) -> set[str]:
    return set(LEGACY_DECOYS if v.get("distractors") else []) | set(v.get("decoys", []))


def _templates(decoys: set[str]) -> dict[str, tuple]:
    # where a look-alike is on screen, the instruction says which one, the way a person would
    star = "click the yellow star icon" if "dx_star_outline" in decoys else "click the star icon"
    paw = "click the large paw icon" if "dx_paw_small" in decoys else "click the paw icon"
    heart = "the red heart icon" if "dx_heart_blue" in decoys else "the heart icon"
    bell = "the large bell icon" if "dx_bell_small" in decoys else "the bell icon"
    moon = "the solid moon icon" if "dx_moon_outline" in decoys else "the moon icon"
    return {
        "F1": ("fast", "click {btn_apply}", {"buttons.btn_apply": 1}, []),
        "F2": ("fast", "turn on {chk_notify}", {"checks.chk_notify": True}, []),
        "F3": ("fast", "turn off {chk_autosave}", {"checks.chk_autosave": False}, []),
        "F4": ("fast", "select {rad_high}", {"radio": "rad_high"}, []),
        "F5": ("fast", "type {phrase} into the {txt_note} field", {"text.txt_note": "{phrase}"}, []),
        "F6": ("fast", "open the {menu_view} menu and choose {act_compact}", {"compact": True}, []),
        "F7": ("fast", "press {btn_counter}", {"buttons.btn_counter": 1}, []),
        "F8": ("fast", "click {dlg_dismiss}", {"dialog_open": False, "dialog_result": "dismiss"}, [{"cmd": "press", "id": "btn_show_dialog"}]),
        "F9": ("fast", "scroll down in the list", {"scrolled": True}, []),
        "F10": ("fast", "from the {menu_tools} menu choose {act_run_check}", {"menu.act_run_check": 1}, []),
        "F11": ("fast", "click {btn_save_copy}", {"buttons.btn_save_copy": 1}, []),
        "F12": ("fast", "select {rad_low}", {"radio": "rad_low"}, []),
        "F13": ("fast", "type {phrase} into the {txt_name} field", {"text.txt_name": "{phrase}"}, []),
        "V1": ("visual", star, {"canvas.icons.ico_star": True}, []),
        "V2": ("visual", paw, {"canvas.icons.ico_paw": True}, []),
        "V3": ("visual", f"click {heart}", {"canvas.icons.ico_heart": True}, []),
        "V4": ("visual", f"click {moon}", {"canvas.icons.ico_moon": True}, []),
        "V5": ("visual", f"click {bell}", {"canvas.icons.ico_bell": True}, []),
        "V6": ("visual", "click the {chip_turbo} chip", {"canvas.mode": "chip_turbo"}, []),
        "V7": ("visual", "turn on {tog_night}", {"canvas.night": True}, []),
        "V8": ("visual", "click the blue circle", {"canvas.color": "sw_blue"}, []),
        "V9": ("visual", "click the red circle", {"canvas.color": "sw_red"}, []),
        "V10": ("visual", "click the green circle", {"canvas.color": "sw_green"}, []),
        "V11": ("visual", "click the {tb_export_png} button", {"canvas.tb_export_png": 1}, []),
        "V12": ("visual", "click the {chip_eco} chip", {"canvas.mode": "chip_eco"}, []),
        "V13": ("visual", "click the {tb_export_pdf} button", {"canvas.tb_export_pdf": 1}, []),
        "M1": ("multi", "turn on {chk_notify} then select {rad_high}", {"checks.chk_notify": True, "radio": "rad_high"}, []),
        "M2": ("multi", star + " then click {btn_apply}", {"canvas.icons.ico_star": True, "buttons.btn_apply": 1}, []),
        "M3": ("multi", "type {phrase} into the {txt_name} field then click {btn_save_draft}",
               {"text.txt_name": "{phrase}", "buttons.btn_save_draft": 1}, []),
        "M4": ("multi", "click the {chip_turbo} chip then click " + heart, {"canvas.mode": "chip_turbo", "canvas.icons.ico_heart": True}, []),
        "M5": ("multi", "open the {menu_view} menu and choose {act_wide} then click {btn_cancel}", {"wide": True, "buttons.btn_cancel": 1}, []),
        "M6": ("multi", "scroll down in the list then turn on {chk_bottom}", {"scrolled": True, "checks.chk_bottom": True}, []),
        "M7": ("multi", "turn on {tog_night} then click the blue circle then press {btn_counter}",
               {"canvas.night": True, "canvas.color": "sw_blue", "buttons.btn_counter": 1}, []),
        # gestures. all on the hand-painted canvas, so nothing here can be done through accessibility
        "G1": ("gesture", f"right-click {heart}", {"canvas.pins.ico_heart": True}, []),
        "G2": ("gesture", "double-click the folder icon", {"canvas.folder_open": True}, []),
        "G3": ("gesture", "hover over the info icon", {"canvas.tip": True}, []),
        "G4": ("gesture", "drag the {sl_volume} slider all the way to the right", {"canvas.slider": "high"}, []),
        "G5": ("gesture", "drag the {sl_volume} slider all the way to the left", {"canvas.slider": "low"}, []),
        "G6": ("gesture", "drag the {card_memo} card onto the {tray_inbox} tray", {"canvas.filed": True}, []),
        "G7": ("gesture", f"right-click {bell}", {"canvas.pins.ico_bell": True}, []),
        "G8": ("gesture", f"right-click {moon}", {"canvas.pins.ico_moon": True}, []),
        "M8": ("multi", "drag the {card_memo} card onto the {tray_inbox} tray then click {btn_apply}",
               {"canvas.filed": True, "buttons.btn_apply": 1}, []),
        "M9": ("multi", "double-click the folder icon then turn on {chk_notify}", {"canvas.folder_open": True, "checks.chk_notify": True}, []),
        # the same two look-alikes asked for in other words. dev only
        "V14": ("visual", "click the solid star icon", {"canvas.icons.ico_star": True}, []),
        "V15": ("visual", "click the big paw icon", {"canvas.icons.ico_paw": True}, []),
    }


PHRASES = ["hello world", "soft paws", "lunch at noon", "blue kettle", "seven ducks", "quiet morning"]

# which templates run on which variant. dev and held get different mixes on purpose
PLAN = {
    "dev0": ["F1", "F2", "F5", "F6", "F9", "V1", "V2", "V6", "V8", "M1", "M2"],
    "dev1": ["F3", "F4", "F8", "F10", "V3", "V7", "V11", "V9", "M3", "M4"],
    "dev2": ["F7", "F11", "F12", "V1", "V2", "V4", "V12", "V10", "M5", "M6"],
    "dev3": ["F13", "F1", "F6", "V5", "V13", "V8", "V3", "M7", "M2"],
    # 30 held-out tasks: 12 fast, 12 visual-only, 6 multi-step
    "held0": ["F1", "F5", "F6", "F9", "V1", "V6", "V8", "V11", "M1", "M2"],
    "held1": ["F2", "F4", "F10", "V2", "V3", "V7", "M3", "M4"],
    "held2": ["F3", "F8", "F13", "V4", "V9", "V12", "M5"],
    "held3": ["F7", "F12", "V5", "V10", "M6"],
    "dev4": ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "M8", "M9", "V6", "V3"],
    # 48 fresh tasks: 12 accessible, 15 visual-only, 14 gestures, 7 multi-step
    "fresh0": ["F1", "F5", "F6", "V1", "V6", "V8", "V11", "G1", "G4", "G6", "M1", "M8"],
    "fresh1": ["F2", "F4", "F10", "V2", "V3", "V7", "V13", "G2", "G3", "G5", "G7", "M3", "M9"],
    "fresh2": ["F3", "F8", "F13", "V1", "V4", "V9", "V12", "G6", "G8", "G4", "M5", "M2"],
    "fresh3": ["F7", "F12", "F9", "V5", "V10", "V6", "G1", "G2", "G3", "G5", "M6"],
    "dev5": ["V1", "V2", "V14", "V15", "V3", "G1", "G3", "G4", "G5", "G6", "M2"],
    # 51 blind tasks: 12 accessible, 17 visual-only, 14 gestures, 8 multi-step
    "blind0": ["F1", "F5", "F6", "V3", "V5", "V4", "V8", "V11", "G1", "G4", "G6", "M1", "M8"],
    "blind1": ["F2", "F4", "F10", "V1", "V2", "V3", "V7", "V13", "G2", "G3", "G5", "G7", "M3", "M9"],
    "blind2": ["F3", "F8", "F13", "V1", "V4", "V9", "V12", "G6", "G8", "G4", "M5", "M2"],
    "blind3": ["F7", "F12", "F9", "V5", "V10", "V6", "G1", "G2", "G3", "G5", "M6", "M4"],
}


def tasks_for(vname: str) -> list[dict]:
    v = VARIANTS[vname]
    tpl = _templates(_decoys(v))
    out = []
    for i, tid in enumerate(PLAN[vname]):
        cat, text, expect, setup = tpl[tid]
        phrase = PHRASES[(i + len(vname) + ord(vname[-1])) % len(PHRASES)]
        ids = {k: label(vname, k) for k in DEFAULT_LABELS}
        instruction = text.format(phrase=phrase, **ids)
        exp = {k: (phrase if val == "{phrase}" else val) for k, val in expect.items()}
        out.append({"id": f"{vname}-{tid}", "variant": vname, "template": tid, "category": cat,
                    "visual_only": cat in ("visual", "gesture"), "instruction": instruction, "expect": exp, "setup": setup,
                    "steps": instruction.count(" then ") + 1})
    return out


FAMILIES = ("dev", "held", "fresh", "blind")
HELD_OUT = ("held", "fresh", "blind")      # run once per frozen build, ledgered, never tuned on


def all_tasks(family: str) -> list[dict]:
    return [t for v in PLAN if v.startswith(family) for t in tasks_for(v)]


def write_manifests(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for fam in FAMILIES:
        (folder / f"{fam}_tasks.json").write_text(json.dumps(
            {"family": fam, "variants": {k: v for k, v in VARIANTS.items() if k.startswith(fam)}, "tasks": all_tasks(fam)},
            indent=1), encoding="utf-8")


if __name__ == "__main__":
    write_manifests(Path(__file__).parent / "tasks")
    for fam in FAMILIES:
        ts = all_tasks(fam)
        print(fam, len(ts), "tasks |", sum(t["category"] == "fast" for t in ts), "fast,",
              sum(t["category"] == "visual" for t in ts), "visual-only,", sum(t["category"] == "gesture" for t in ts), "gesture,",
              sum(t["category"] == "multi" for t in ts), "multi-step")
