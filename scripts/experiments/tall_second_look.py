# SPDX-License-Identifier: Apache-2.0
"""does the second look hurt on tall narrow screens, and what crop fixes it? (D44)

ScreenSpot-v2 told us *that* it hurts (D43). it doesn't get to tell us how to fix it, so these are tall screens
we draw ourselves: settings lists, file lists, contact rows, a little shop. half of them ("pick") choose the crop,
the other half ("check", other words, other themes, other sizes, other pages) gets looked at once afterwards.

the rule, written before either half was run: the crop with the most hits on pick wins, ties go to whichever broke
fewer right first answers, then to the smaller change. it only ships if on check it's no worse than one look and
no worse than today's crop.

afterthought, written after pick and check but before "snap" was run: those are phone shapes, and the tall windows
people really have on windows are snapped to half or a third of the screen. so "snap" asks the winner ("wide") the
same question at those shapes. no worse than one look and no worse than today: it's used whenever a window is taller
than it is wide. otherwise only from twice as tall as wide, which is what pick and check covered.

what happened: wide got 235 of 236 on snap and one look got 236, so by that rule wide is out for the half-screen shapes.
"strip" got all 236 there, and it had tied everything on pick and check too. choosing it for winning on snap would be
picking on the test, so it gets "snap2": new words, themes and sizes, looked at once. rule, before the run: strip no
worse than one look and no worse than today on snap2, and it's the crop for every window taller than wide (it already
met the same bar on check). if not, wide from twice as tall as wide and nothing changes below that.

    python scripts/experiments/tall_second_look.py draw             just write the pictures, to eyeball them
    python scripts/experiments/tall_second_look.py pick|check|snap|snap2
    python scripts/experiments/tall_second_look.py real             every 4th item of check and snap2 through the actual controller
"""
from __future__ import annotations

import io
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from pawdive.bench.common import ART, stamp, summarize, write_json
from pawdive.config import load_config
from pawdive.models.base import ModelRequest
from pawdive.runtime import GpuSampler, build_provider

OUT = ART / "tall"
TMP = ART / "tmp" / "tall"
FONTS = Path("C:/Windows/Fonts")
# segoe's icon font. codepoints are from microsoft's public glyph list
ICON = {"trash": 0xE74D, "pencil": 0xE70F, "share": 0xE72D, "star": 0xE734, "download": 0xE896, "phone": 0xE717, "mail": 0xE715,
        "camera": 0xE722, "gear": 0xE713, "search": 0xE721, "home": 0xE80F, "heart": 0xEB51, "bell": 0xEA8F, "plus": 0xE710,
        "person": 0xE77B, "calendar": 0xE787, "back": 0xE72B, "map pin": 0xE707, "lock": 0xE72E, "clock": 0xE823}

SETS = {
    "pick": dict(seed=11, sizes=[(1080, 2400), (720, 1600), (540, 1120), (640, 1400)],
                 themes=[("#ffffff", "#1b1b1f", "#6b6b76", "#3d6fe0", "#ececf1"), ("#15161a", "#f2f2f5", "#9a9aa6", "#7aa2ff", "#2a2c33")],
                 toggles=["Night light", "Auto update", "Location", "Vibration", "Data saver", "Read receipts", "Spell check", "Backups", "Hotspot"],
                 files=["Groceries", "Tax notes", "Holiday plan", "Band setlist", "Garden log", "Recipes", "Workout", "Book list"],
                 people=["Maya Lindt", "Omar Reyes", "Tess Novak", "Jun Park", "Ivy Cole", "Leo Brandt", "Nadia Osei"],
                 goods=["Oat milk", "Rye bread", "Plums", "Green tea", "Olive oil", "Lentils"],
                 file_icons=["pencil", "trash"], people_icons=["phone", "mail"], head=["search", "gear"],
                 nav=[("home", "Home"), ("calendar", "Plan"), ("bell", "Alerts"), ("person", "Me")]),
    "check": dict(seed=29, sizes=[(1170, 2532), (828, 1792), (480, 1040), (900, 1900)],
                  themes=[("#faf6ef", "#2c2419", "#857868", "#b4552d", "#ebe2d3"), ("#0d1f1c", "#e6f4f0", "#8db3aa", "#3fc7a4", "#1b3833")],
                  toggles=["Dark theme", "Airplane mode", "Autoplay", "Haptics", "Roaming", "Typing hints", "Captions", "Sync photos", "Focus time"],
                  files=["Invoices", "Moving list", "Poem drafts", "Car service", "Bird counts", "Lecture two", "Wish list", "Knitting"],
                  people=["Aiko Mori", "Ben Adler", "Carla Ruiz", "Dev Anand", "Elin Berg", "Farid Haddad", "Gus Moran"],
                  goods=["Goat cheese", "Pears", "Black beans", "Soy sauce", "Walnuts", "Couscous"],
                  file_icons=["download", "share"], people_icons=["camera", "clock"], head=["plus", "lock"],
                  nav=[("map pin", "Nearby"), ("heart", "Saved"), ("mail", "Inbox"), ("star", "Top")]),
    "snap": dict(seed=47, sizes=[(960, 1030), (640, 1030), (800, 1100), (700, 840)],
                 themes=[("#f4f7f4", "#1d2b22", "#66786c", "#2c7a4b", "#dbe5dd"), ("#201a26", "#f0eaf5", "#a596b3", "#c48bf0", "#382f42")],
                 toggles=["Quiet hours", "Large text", "Auto lock", "Key sounds", "Metered link"],
                 files=["Budget", "Seating chart", "Song ideas", "Repair log", "Paint colors"],
                 people=["Hana Sato", "Igor Petrov", "Lena Vogt", "Marc Dubois", "Priya Nair"],
                 goods=["Cheddar", "Apples", "Chickpeas", "Honey", "Almonds"],
                 file_icons=["star", "lock"], people_icons=["calendar", "share"], head=["bell", "download"],
                 nav=[("clock", "Recent"), ("search", "Find"), ("camera", "Photos"), ("gear", "Options")]),
    "snap2": dict(seed=83, sizes=[(950, 1010), (620, 1000), (860, 1060), (560, 780)],
                  themes=[("#f3f5fb", "#1a2036", "#667091", "#5a3fc0", "#dadff0"), ("#1c1b16", "#f3efe2", "#aca58d", "#e0a53a", "#37342a")],
                  toggles=["Night shift", "Crash reports", "Tap to wake", "Low power", "Guest access"],
                  files=["Meal prep", "Passwords hint", "Trip photos", "Rent receipts", "Chess games"],
                  people=["Olga Weiss", "Paulo Lima", "Quinn Hart", "Rosa Bianchi", "Sam Okafor"],
                  goods=["Yogurt", "Carrots", "Basil", "Crackers", "Maple syrup"],
                  file_icons=["heart", "clock"], people_icons=["map pin", "star"], head=["calendar", "pencil"],
                  nav=[("person", "Profile"), ("phone", "Calls"), ("lock", "Vault"), ("home", "Start")]),
}


def screens(which: str) -> list[dict]:
    """[{id, image, items: [(instruction, box, group)]}]. all the geometry hangs off one unit, u = width / 100."""
    s, rnd, out = SETS[which], random.Random(SETS[which]["seed"]), []
    for n, size in enumerate(s["sizes"]):
        for page in ("toggles", "files", "people", "shop"):
            bg, ink, dim, accent, line = s["themes"][(n + len(out)) % 2]
            W, H = size
            u = W / 100
            im = Image.new("RGB", size, bg)
            d = ImageDraw.Draw(im)
            text = lambda k, bold=False: ImageFont.truetype(str(FONTS / ("segoeuib.ttf" if bold else "segoeui.ttf")), max(9, int(k * u)))  # noqa: E731
            glyphs = ImageFont.truetype(str(FONTS / "segmdl2.ttf"), max(10, int(5.2 * u)))
            items: list[tuple[str, list[int], str]] = []

            def icon(name, cx, cy, fill=ink, pad=3.6):
                d.text((cx, cy), chr(ICON[name]), font=glyphs, fill=fill, anchor="mm")
                return [int(cx - pad * u), int(cy - pad * u), int(cx + pad * u), int(cy + pad * u)]

            title = {"toggles": "Settings", "files": "Notes", "people": "Contacts", "shop": "Basket"}[page]
            d.text((5 * u, 12 * u), title, font=text(7, True), fill=ink, anchor="lm")
            for k, name in enumerate(s["head"]):
                items.append((f"click the {name} icon", icon(name, (80 + 12 * k) * u, 12 * u), "header"))
            foot = H - 15 * u
            d.line((0, foot, W, foot), fill=line, width=max(1, int(u / 3)))
            for k, (name, word) in enumerate(s["nav"]):
                cx = (12.5 + 25 * k) * u
                icon(name, cx, foot + 5.5 * u, accent if k == 0 else dim)
                d.text((cx, foot + 11.5 * u), word, font=text(2.9), fill=accent if k == 0 else dim, anchor="mm")
                items.append((f"open the {word} tab", [int(cx - 10 * u), int(foot + u), int(cx + 10 * u), int(foot + 14 * u)], "nav"))

            names = s[{"toggles": "toggles", "files": "files", "people": "people", "shop": "goods"}[page]][:]
            rnd.shuffle(names)
            top, step = 24 * u, min(21 * u, (foot - 26 * u) / len(names))
            for name in names:
                cy = top + step / 2
                d.line((5 * u, top + step, 95 * u, top + step), fill=line, width=max(1, int(u / 5)))
                left = 5 * u
                if page == "people":
                    d.ellipse((5 * u, cy - 5 * u, 15 * u, cy + 5 * u), fill=accent)
                    d.text((10 * u, cy), name[0], font=text(4.6, True), fill=bg, anchor="mm")
                    left = 19 * u
                d.text((left, cy - 1.6 * u), name, font=text(4.3), fill=ink, anchor="lm")
                d.text((left, cy + 3.2 * u), rnd.choice(["updated today", "since monday", "last week", "2 days ago"]) if page != "shop"
                       else f"${rnd.randint(2, 9)}.{rnd.randint(10, 99)}", font=text(2.8), fill=dim, anchor="lm")
                if page == "toggles":
                    on = rnd.random() < 0.5
                    box = [int(82 * u), int(cy - 3 * u), int(94 * u), int(cy + 3 * u)]
                    d.rounded_rectangle(box, radius=int(3 * u), fill=accent if on else line, outline=dim)
                    kx = (91 if on else 85) * u
                    d.ellipse((kx - 2.3 * u, cy - 2.3 * u, kx + 2.3 * u, cy + 2.3 * u), fill=bg if on else dim)
                    items.append((f"click the {name} switch", box, "row"))
                elif page == "shop":
                    minus, plus = [int(v) for v in (66 * u, cy - 4 * u, 74 * u, cy + 4 * u)], [int(v) for v in (86 * u, cy - 4 * u, 94 * u, cy + 4 * u)]
                    for box, sign in ((minus, "-"), (plus, "+")):
                        d.rounded_rectangle(box, radius=int(2 * u), outline=accent, width=max(1, int(u / 3)))
                        d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), sign, font=text(5), fill=accent, anchor="mm")
                    d.text((80 * u, cy), str(rnd.randint(1, 5)), font=text(4), fill=ink, anchor="mm")
                    items.append((f"add one more {name}", plus, "row"))
                    items.append((f"one less {name}", minus, "row"))
                else:
                    for k, g in enumerate(s["file_icons" if page == "files" else "people_icons"]):
                        items.append((f"click the {g} icon for {name}", icon(g, (78 + 12 * k) * u, cy), "row"))
                top += step
            out.append({"id": f"{which}-{W}x{H}-{page}", "image": im, "items": items})
    return out


def crops(W: int, H: int, px: float, py: float) -> dict[str, tuple[int, int, int, int]]:
    """the candidates. every one is centred on the first answer and pushed back inside the picture."""
    def at(cw, ch):
        cw, ch = int(min(cw, W)), int(min(ch, H))
        return int(min(max(px - cw / 2, 0), W - cw)), int(min(max(py - ch / 2, 0), H - ch)), cw, ch
    return {
        "today": at(W * 0.5, H * 0.5),               # half by half, what 0.3.0 does
        "wide": at(W, H * 0.5),                      # keep whole rows, half the height
        "square": at(W, W),                          # keep whole rows, as tall as it is wide
        "strip": at(W, W * 0.6),                     # keep whole rows, landscape-ish
    }


def real() -> None:
    """the sets above crop for themselves. this one asks the shipped planning code, same harness as screenspot."""
    import screenspot as ss
    TMP.mkdir(parents=True, exist_ok=True)
    (TMP / "images").mkdir(exist_ok=True)
    todo = []
    for s in screens("check") + screens("snap2"):
        s["image"].save(TMP / "images" / f"{s['id']}.png")
        todo += [{"id": f"{s['id']}#{i}", "img": f"{s['id']}.png", "instruction": w, "bbox": [b[0], b[1], b[2] - b[0], b[3] - b[1]],
                  "part": "tall", "type": g, "source": "drawn"} for i, (w, b, g) in enumerate(s["items"])]
    todo = todo[::4]
    raw = TMP / "real.jsonl"
    raw.unlink(missing_ok=True)
    ss.DATA = TMP
    cfg = load_config()
    ss.run_pawdive(todo, raw)
    rows = [json.loads(x) for x in raw.read_text(encoding="utf-8").splitlines()]
    write_json(OUT / "real.json", {**stamp("tall_second_look", cfg, "hardware-measured"), "set": "real",
                                   "note": "drawn pictures through Controller._plan_pointing, nothing dispatched", "rows": rows})
    print("rows", len(rows), "keys", sorted(rows[0]))
    for k in [k for k in rows[0] if "hit" in k]:
        print(k, sum(bool(r[k]) for r in rows), "of", len(rows))


def main() -> None:
    which = sys.argv[1]
    if which == "real":
        return real()
    if which == "draw":
        TMP.mkdir(parents=True, exist_ok=True)
        for w in SETS:
            for s in screens(w):
                im = s["image"].copy()
                for _, box, _ in s["items"]:
                    ImageDraw.Draw(im).rectangle(box, outline="red", width=2)
                im.save(TMP / f"{s['id']}.png")
                print(s["id"], len(s["items"]))
        return
    cfg = load_config()
    gpu, prov = GpuSampler(0.2), None

    def ask(im: Image.Image, words: str):
        # same sizing as Controller._encode
        t = cfg.model.look_tokens
        if im.width * im.height < t * 1024 * 0.97:
            k = (t * 1024 / (im.width * im.height)) ** 0.5
            im = im.resize((max(32, round(im.width * k / 32) * 32), max(32, round(im.height * k / 32) * 32)), Image.BICUBIC)
        b = io.BytesIO()
        im.save(b, "PNG", compress_level=1)
        r = prov.infer(ModelRequest(words, b.getvalue(), im.size, "ground", (), cfg.model.max_output_tokens, prefill=True))
        return (r.point if r.ok and r.point else None), r.total_ms or 0.0

    rows = []
    with gpu:
        prov = build_provider(cfg)
        try:
            for s in screens(which):
                im = s["image"]
                W, H = im.size
                for words, box, group in s["items"]:
                    inside = lambda p: bool(p) and box[0] <= p[0] < box[2] and box[1] <= p[1] < box[3]  # noqa: E731, B023
                    p, ms = ask(im, words)
                    first = (p[0] * W, p[1] * H) if p else None
                    row = {"screen": s["id"], "words": words, "group": group, "box": box, "first": first, "hit": {"one_look": inside(first)}, "ms": {"one_look": ms}}
                    if first:
                        for name, (x, y, cw, ch) in crops(W, H, *first).items():
                            q, ms = ask(im.crop((x, y, x + cw, y + ch)), words)
                            row["hit"][name] = inside((x + q[0] * cw, y + q[1] * ch) if q else first)
                            row["ms"][name] = ms
                        gpu.breathe()
                    rows.append(row)
                print(s["id"], len(rows), flush=True)
        finally:
            prov.close()
    names = ["one_look", "today", "wide", "square", "strip"]
    res = {}
    for k in names:
        h = [r["hit"].get(k, False) for r in rows]
        res[k] = {"hits": sum(h), "n": len(rows), "fixed": sum(a and not r["hit"]["one_look"] for a, r in zip(h, rows)),
                  "broke": sum(r["hit"]["one_look"] and not a for a, r in zip(h, rows)),
                  "by_group": {g: [sum(a for a, r in zip(h, rows) if r["group"] == g), sum(r["group"] == g for r in rows)] for g in ("row", "header", "nav")},
                  "extra_ms": summarize([r["ms"][k] for r in rows if k in r["ms"]], 1)}
    OUT.mkdir(exist_ok=True)
    write_json(OUT / f"{which}.json", {**stamp("tall_second_look", cfg, "hardware-measured", gpu=gpu.info()), "set": which, "note": "pictures drawn by this script, answers from the real model",
                                       "results": res, "rows": rows})
    for k, v in res.items():
        print(f"{k:9s} {v['hits']}/{v['n']}  fixed {v['fixed']}  broke {v['broke']}  {v['by_group']}  p50 {v['extra_ms'].get('p50')} ms")


if __name__ == "__main__":
    main()
