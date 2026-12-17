# SPDX-License-Identifier: Apache-2.0
"""the things people actually say out loud, and what each one should turn into.

the old speech set reads the task list aloud ("turn on Enable notifications"). nobody talks like that.
this one is how you'd say it to a friend at the keyboard: "can you click cancel for me", "search for red pandas".

two sets. `dev` is for listening to while fixing things. `fresh` has other phrases and other voices, was written
before the first dev run, and is only for checking whether a fix holds up.

want = the steps it should become, each (kind, name) or (kind, name, extra). the name is whatever the control
is really called on screen. extra is the text to type, the menu, or where a drag ends up.
"""
from __future__ import annotations

# what's on screen while these are said. the practice window, plus the sort of links a wiki page has
CONTROLS = {
    "button": ["Apply", "Cancel", "Save draft", "Save a copy", "Show dialog", "Add one", "Finish", "Search", "Tools", "Appearance"],
    "checkbox": ["Enable notifications", "Auto-save", "Show advanced options"],
    "radio": ["Low", "Medium", "High"],
    "edit": ["Note", "Name", "Search Wikipedia"],
    "menuitem": ["File", "View", "Tools", "New note", "Reset", "Compact mode", "Wide mode", "Run check", "Clear history"],
    "link": ["Main page", "Contents", "Current events", "Random article", "About Wikipedia", "Contact us", "Help",
             "Community portal", "Recent changes", "Talk", "Read", "Edit", "View history", "English", "Donate",
             "Privacy policy", "Himalayas", "Giant panda", "Next page", "Previous page"],
}

DEV = [
    ("Click apply.", [("click", "Apply")]),
    ("Can you click cancel for me?", [("click", "Cancel")]),
    ("Turn on notifications.", [("toggle_on", "Enable notifications")]),
    ("Turn off auto save, please.", [("toggle_off", "Auto-save")]),
    ("Select high.", [("select", "High")]),
    ("Type hello there into the note field.", [("type", "Note", "hello there")]),
    ("Click the star icon.", [("click", "star")]),
    ("Hit save draft.", [("click", "Save draft")]),
    ("Open the view menu and pick compact mode.", [("menu", "Compact mode", "View")]),
    ("Scroll down.", [("scroll", "down")]),
    ("Turn on notifications, then click apply.", [("toggle_on", "Enable notifications"), ("click", "Apply")]),
    ("Show me the cancel button.", [("show", "Cancel")]),
    ("Um, press add one.", [("click", "Add one")]),
    ("Drag the volume slider all the way to the right.", [("drag", "volume", "@right")]),
    ("I want you to click the blue circle.", [("click", "blue circle")]),
    ("Scroll down a little bit.", [("scroll", "down")]),
    ("Scroll back up to the top.", [("jump", "top")]),
    ("Go to the bottom of the page.", [("jump", "bottom")]),
    ("Go back.", [("nav", "back")]),
    ("Search for red pandas.", [("search", "", "red pandas")]),
    ("Type red pandas in the search box and press enter.", [("type", "Search Wikipedia", "red pandas"), ("key", "enter")]),
    ("Click on random article.", [("click", "Random article")]),
    ("Open current events.", [("click", "Current events")]),
    ("Go to the contents page.", [("click", "Contents")]),
    ("Click view history.", [("click", "View history")]),
    ("Where's the search box?", [("show", "Search Wikipedia")]),
    ("Press escape.", [("key", "escape")]),
    ("Click the donate link.", [("click", "Donate")]),
    ("Okay, now click on help.", [("click", "Help")]),
    ("Could you scroll up a bit?", [("scroll", "up")]),
    ("Search for the Eiffel Tower.", [("search", "", "the eiffel tower")]),
    ("Click on the talk tab.", [("click", "Talk")]),
]

FRESH = [
    ("Press cancel.", [("click", "Cancel")]),
    ("Hey, could you click apply?", [("click", "Apply")]),
    ("Please turn notifications on.", [("toggle_on", "Enable notifications")]),
    ("Switch auto save off.", [("toggle_off", "Auto-save")]),
    ("Choose medium.", [("select", "Medium")]),
    ("Type see you tomorrow in the note box.", [("type", "Note", "see you tomorrow")]),
    ("Click on the heart icon.", [("click", "heart")]),
    ("Click show dialog.", [("click", "Show dialog")]),
    ("Go to the tools menu and click run check.", [("menu", "Run check", "Tools")]),
    ("Scroll down some more.", [("scroll", "down")]),
    ("Select low and then press finish.", [("select", "Low"), ("click", "Finish")]),
    ("Where is the apply button?", [("show", "Apply")]),
    ("Uh, click save a copy.", [("click", "Save a copy")]),
    ("Double click the folder.", [("double_click", "folder")]),
    ("I'd like you to click the green circle.", [("click", "green circle")]),
    ("Scroll up.", [("scroll", "up")]),
    ("Go back to the top.", [("jump", "top")]),
    ("Scroll all the way down.", [("jump", "bottom")]),
    ("Go back a page.", [("nav", "back")]),
    ("Look up giant pandas.", [("search", "", "giant pandas")]),
    ("Type Mount Everest into the search bar then hit enter.", [("type", "Search Wikipedia", "mount everest"), ("key", "enter")]),
    ("Click main page.", [("click", "Main page")]),
    ("Open recent changes.", [("click", "Recent changes")]),
    ("Go to the community portal.", [("click", "Community portal")]),
    ("Click on privacy policy.", [("click", "Privacy policy")]),
    ("Show me where the help link is.", [("show", "Help")]),
    ("Hit enter.", [("key", "enter")]),
    ("Click the edit link.", [("click", "Edit")]),
    ("All right, click on next page.", [("click", "Next page")]),
    ("Can you scroll down a bit for me?", [("scroll", "down")]),
    ("Search for how volcanoes work.", [("search", "", "how volcanoes work")]),
    ("Refresh the page.", [("nav", "refresh")]),
]

# elevenlabs' stock voices. no voice is in both sets, and nobody's own cloned voice is used
DEV_VOICES = {"Roger": "CwhRBWXzGAHq8TQ4Fs17", "Sarah": "EXAVITQu4vr4xnSDxMaL", "Charlie (AU)": "IKne3meq5aSn9XLyUdCD",
              "Alice (UK)": "Xb7hH8MSUJpSbSDYk0k2", "Callum": "N2lVS1w4EtoT3dr4eOWO", "Jessica": "cgSgspJ2msm6clMCkdW9",
              "Bill": "pqHfZKP75CvOlQylNhV4", "River": "SAz9YHcvj6GT2YYXdXww"}
FRESH_VOICES = {"Laura": "FGY2WhTYpPnrIDTdsKH5", "George (UK)": "JBFqnCBsd6RMkjVDRZzb", "Liam": "TX3LPaxmHKxFdv7VOQHJ",
                "Matilda": "XrExE9yKIg1WjnnlVkGX", "Will": "bIHbv24MWmeRgasZH58o", "Lily (UK)": "pFZP5JQG7iQjIQuC4Bku",
                "Eric": "cjVigY5qzO86Huf0OWal", "Brian": "nPczCjzI2devNBz1zQrb"}
TAKES = 4       # voices per phrase


def clips(family: str) -> list[dict]:
    phrases, voices = SETS[family]
    names = list(voices)
    out = []
    for i, (said, want) in enumerate(phrases):
        for k in range(TAKES):
            v = names[(i + k * 2 + k // 4) % len(names)] if len(names) % 2 == 0 else names[(i + k) % len(names)]
            out.append({"id": f"{family}-{i:02d}-{v.split()[0].lower()}", "said": said, "want": want, "voice": v, "voice_id": voices[v]})
    return out


# the third set, written after `fresh` had its run and its misses were fixed. same rule: one run, then it's used up
LAST = [
    ("Hit the apply button.", [("click", "Apply")]),
    ("Would you press save draft please?", [("click", "Save draft")]),
    ("Enable notifications.", [("toggle_on", "Enable notifications")]),
    ("Can you turn off auto save?", [("toggle_off", "Auto-save")]),
    ("Pick low.", [("select", "Low")]),
    ("Write back in five minutes in the note field.", [("type", "Note", "back in five minutes")]),
    ("Click the moon icon.", [("click", "moon")]),
    ("Open the file menu and choose new note.", [("menu", "New note", "File")]),
    ("Scroll up a little.", [("scroll", "up")]),
    ("Click cancel and then scroll down.", [("click", "Cancel"), ("scroll", "down")]),
    ("Find the cancel button.", [("show", "Cancel")]),
    ("So, click show dialog.", [("click", "Show dialog")]),
    ("Right click the heart.", [("right_click", "heart")]),
    ("I need you to press finish.", [("click", "Finish")]),
    ("Scroll to the bottom.", [("jump", "bottom")]),
    ("Take me to the top of the page.", [("jump", "top")]),
    ("Go forward.", [("nav", "forward")]),
    ("Reload the page please.", [("nav", "refresh")]),
    ("Search for chocolate cake recipes.", [("search", "", "chocolate cake recipes")]),
    ("Look up the weather in Seattle.", [("search", "", "the weather in seattle")]),
    ("Type good morning everyone in the name field then press enter.", [("type", "Name", "good morning everyone"), ("key", "enter")]),
    ("Click on about Wikipedia.", [("click", "About Wikipedia")]),
    ("Open the help page.", [("click", "Help")]),
    ("Go to current events.", [("click", "Current events")]),
    ("Click contact us.", [("click", "Contact us")]),
    ("Where is the donate button?", [("show", "Donate")]),
    ("Press the escape key.", [("key", "escape")]),
    ("Click on giant panda.", [("click", "Giant panda")]),
    ("Okay, go to the previous page.", [("click", "Previous page")]),
    ("Please scroll down a lot.", [("scroll", "down")]),
    ("Click read.", [("click", "Read")]),
    ("Hmm, open the main page.", [("click", "Main page")]),
]
LAST_VOICES = {"Harry": "SOYHLrjzK2X1ezoPC6cr", "Bella": "hpp4J3VqNfWAUOO0d1Us", "Chris": "iP95p4xoKVk53GoZ742B",
               "Adam": "pNInz6obpgDQGcFmaJgB", "Daniel (UK)": "onwK4e9ZLuTAKqWW03F9"}
SETS = {"dev": (DEV, DEV_VOICES), "fresh": (FRESH, FRESH_VOICES), "last": (LAST, LAST_VOICES)}
