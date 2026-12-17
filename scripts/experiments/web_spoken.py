# SPDX-License-Identifier: Apache-2.0
"""spoken commands on real websites, in a real chrome.

    web_spoken.py make dev|fresh
    web_spoken.py run dev|fresh|last [tag] [--only N,N] [--typed | --bot [--mic]]

--bot has a second chrome window say the commands (see bot.py) instead of feeding the clips in as files.

voice clip -> the app's own speech pipeline -> controller -> real mouse and keyboard on a real page. then chrome itself is
asked what happened, over its debugging port, which pawdive knows nothing about.

chrome runs on a throwaway profile under runtime/webtest: no logins, no history, nobody's tabs. public pages only, and the
tasks read and navigate. nothing gets submitted but searches.
"""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.request

from fixtures.spoken import SETS
from pawdive.config import ROOT, load_config

OUT = ROOT / "artifacts" / "spoken"
WAV = OUT / "wav_web"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9333
WIKI = "https://en.wikipedia.org/wiki/"
BOOKS = "https://books.toscrape.com/"
PRACTICE = "https://the-internet.herokuapp.com/"

# (start page, what's said, javascript that's true once it really happened)
TASKS = {
    "dev": [
        (WIKI + "Red_panda", "Scroll down.", "scrollY > 100"),
        (WIKI + "Red_panda", "Go to the bottom of the page.", "scrollY + innerHeight > document.documentElement.scrollHeight - 300"),
        (WIKI + "Red_panda#Threats", "Scroll back up to the top.", "scrollY < 5"),
        (WIKI + "Red_panda", "Search for giant pandas.", "/giant.panda/i.test(decodeURIComponent(location.href))"),
        (WIKI + "Red_panda", "Click on view history.", "/action=history/.test(location.href)"),
        (WIKI + "Red_panda", "Open the talk page.", "/Talk:Red_panda/.test(location.href)"),
        (WIKI + "Red_panda", "Click privacy policy.", "/Privacy_policy/.test(location.href)"),
        (WIKI + "Red_panda", "Click on Himalayas.", "/Himalayas/.test(location.href)"),
        (WIKI + "Red_panda", "Click talk, then go back.", "/wiki\\/Red_panda/.test(location.href) && navigation.currentEntry.index < navigation.entries().length - 1"),
        (WIKI + "Red_panda", "Type snow leopard into the search box.", "[...document.querySelectorAll('input')].some(i => i.value.toLowerCase() === 'snow leopard')"),
        (BOOKS, "Click on travel.", "/category\\/books\\/travel/.test(location.href)"),
        (BOOKS, "Click next.", "/page-2/.test(location.href)"),
        (BOOKS, "Can you open the mystery section for me?", "/books\\/mystery/.test(location.href)"),
        (PRACTICE + "checkboxes", "Refresh the page.", "performance.getEntriesByType('navigation')[0].type === 'reload'"),
        (PRACTICE, "Click on checkboxes.", "/checkboxes/.test(location.href)"),
        (PRACTICE, "Go to the inputs page, then go back.", "location.pathname === '/' && navigation.currentEntry.index < navigation.entries().length - 1"),
        (PRACTICE + "add_remove_elements/", "Press add element.", "document.querySelectorAll('.added-manually').length === 1"),
        ("https://news.ycombinator.com/", "Click on past.", "/front/.test(location.href)"),
        ("https://news.ycombinator.com/", "Search for rust compilers.", "/hn\\.algolia\\.com.*rust/i.test(location.href)"),
        ("https://news.ycombinator.com/", "Um, can you click on ask?", "/\\/ask/.test(location.href)"),
    ],
    "fresh": [
        ("https://www.python.org/", "Click on downloads.", "/python\\.org\\/downloads/.test(location.href)"),
        ("https://www.python.org/", "Search for asyncio.", "/search.*asyncio/i.test(location.href)"),
        ("https://www.python.org/about/", "Go to the bottom.", "scrollY + innerHeight > document.documentElement.scrollHeight - 300"),
        ("https://docs.python.org/3/", "Open the library reference.", "/3\\/library/.test(location.href)"),
        ("https://docs.python.org/3/library/", "Click on tutorial, please.", "/tutorial/.test(location.href)"),
        ("https://xkcd.com/353/", "Click the previous button.", "/xkcd\\.com\\/352/.test(location.href)"),
        ("https://xkcd.com/353/", "Hit random.", "/xkcd\\.com\\/\\d+/.test(location.href) && !/353/.test(location.href)"),
        ("https://xkcd.com/353/", "Open the archive.", "/archive/.test(location.href)"),
        ("https://quotes.toscrape.com/", "Scroll down a bit.", "scrollY > 50"),
        ("https://quotes.toscrape.com/", "Go to the next page.", "/page\\/2/.test(location.href)"),
        ("https://quotes.toscrape.com/", "Click on the inspirational tag.", "/tag\\/inspirational/.test(location.href)"),
        ("https://simple.wikipedia.org/wiki/Cat", "Look up volcanoes.", "/volcano/i.test(location.href)"),
        ("https://simple.wikipedia.org/wiki/Cat", "Could you click on mammal?", "/Mammal/i.test(location.href)"),
        ("https://simple.wikipedia.org/wiki/Cat", "Click on simple talk, then go back to the top.", "/Simple_talk/i.test(location.href) && scrollY < 5"),
        ("https://www.gutenberg.org/", "Type Frankenstein in the search box and hit enter.", "/Frankenstein/i.test(location.href)"),
        ("https://www.gutenberg.org/", "Click on about.", "/about/i.test(location.href)"),
        (PRACTICE + "dropdown", "Go back home.", "true"),
        ("https://developer.mozilla.org/en-US/docs/Web/HTML", "Scroll all the way down.", "scrollY + innerHeight > document.documentElement.scrollHeight - 400"),
        ("https://crates.io/", "Search for serde.", "/search.*serde/i.test(location.href)"),
        ("https://www.w3.org/TR/", "Uh, go back up to the top please.", "scrollY < 5"),
    ],
}
# written after fresh had its run. no site appears in an earlier set
TASKS["last"] = [
    ("https://www.rust-lang.org/", "Click on learn.", "/rust-lang\\.org\\/learn/.test(location.href)"),
    ("https://www.rust-lang.org/", "Scroll down a bit.", "scrollY > 50"),
    ("https://www.sqlite.org/index.html", "Open the documentation page.", "/docs\\.html/.test(location.href)"),
    ("https://www.sqlite.org/index.html", "Click on download, then go back.", "/index\\.html/.test(location.href) && navigation.currentEntry.index < navigation.entries().length - 1"),
    ("https://www.rfc-editor.org/", "Go to the bottom of the page.", "scrollY + innerHeight > document.documentElement.scrollHeight - 300"),
    ("https://www.kernel.org/", "Click on about.", "/about/i.test(location.href)"),
    ("https://en.wiktionary.org/wiki/dog", "Search for puppy.", "/puppy/i.test(location.href)"),
    ("https://en.wiktionary.org/wiki/dog", "Can you click on main page?", "/Main_Page/i.test(location.href)"),
    ("https://commons.wikimedia.org/wiki/Main_Page", "Look up red pandas.", "/red.pandas?/i.test(decodeURIComponent(location.href))"),
    ("https://www.scrapethissite.com/pages/", "Open countries of the world.", "/pages\\/simple/.test(location.href)"),
    ("https://www.scrapethissite.com/pages/forms/", "Type Boston in the search box and press enter.", "/q=Boston/i.test(location.href)"),
    ("https://toscrape.com/", "Uh, scroll all the way down.", "scrollY + innerHeight > document.documentElement.scrollHeight - 100"),
    ("https://httpbin.org/forms/post", "Type Biscuit into the customer name field.", "[...document.querySelectorAll('input')].some(i => i.value.toLowerCase() === 'biscuit')"),
    ("https://httpbin.org/forms/post", "Select large.", "document.querySelector('input[value=large]').checked"),
    ("https://httpbin.org/forms/post", "Check bacon, then check mushroom.", "document.querySelector('input[value=bacon]').checked && document.querySelector('input[value=mushroom]').checked"),
    ("https://todomvc.com/", "Click on React.", "/react/i.test(location.href)"),
    ("https://www.iana.org/", "Click domains.", "/domains/i.test(location.href)"),
    ("https://www.iana.org/domains/reserved", "Refresh the page please.", "performance.getEntriesByType('navigation')[0].type === 'reload'"),
    ("https://lite.cnn.com/", "Scroll down, then go back to the top.", "scrollY < 5"),
    ("https://www.gnu.org/", "Open the philosophy page.", "/philosophy/i.test(location.href)"),
]
del TASKS["fresh"][16]      # wrote that one before noticing the page has no home link. 19 it is


def tasks(family: str) -> list[dict]:
    voices = SETS[family][1]
    names = list(voices)
    return [{"id": f"web-{family}-{i:02d}", "url": u, "said": s, "check": js, "voice": names[i % len(names)], "voice_id": voices[names[i % len(names)]]}
            for i, (u, s, js) in enumerate(TASKS[family])]


class Devtools:
    """just enough of the debugging protocol to ask a page a question. a raw socket, so nothing new to install."""

    def __init__(self, port: int = PORT):
        for _ in range(60):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2))
                page = next(t for t in tabs if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("chrome's debugging port never came up")
        self.n, path = 0, page["webSocketDebuggerUrl"].split(f":{port}", 1)[1]
        self.s = socket.create_connection(("127.0.0.1", port), timeout=20)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.s.recv(1)

    def _read(self, n: int) -> bytes:
        b = b""
        while len(b) < n:
            got = self.s.recv(n - len(b))
            if not got:
                raise ConnectionError("chrome hung up")
            b += got
        return b

    def call(self, method: str, **params) -> dict:
        self.n += 1
        body, mask = json.dumps({"id": self.n, "method": method, "params": params}).encode(), os.urandom(4)
        size = bytes([0x80 | len(body)]) if len(body) < 126 else bytes([0x80 | 126]) + struct.pack(">H", len(body))
        self.s.sendall(b"\x81" + size + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(body)))
        while True:
            data = b""
            while True:
                b0, b1 = self._read(2)
                ln = b1 & 0x7F
                ln = struct.unpack(">H", self._read(2))[0] if ln == 126 else struct.unpack(">Q", self._read(8))[0] if ln == 127 else ln
                data += self._read(ln)
                if b0 & 0x80:
                    break
            msg = json.loads(data) if data[:1] == b"{" else {}
            if msg.get("id") == self.n:
                return msg.get("result", msg)

    def js(self, code: str):
        try:
            return self.call("Runtime.evaluate", expression=code, returnByValue=True).get("result", {}).get("value")
        except Exception:
            return None

    def goto(self, url: str) -> None:
        self.call("Page.navigate", url="about:blank")
        time.sleep(0.3)
        self.call("Page.navigate", url=url)
        t0 = time.time()
        while time.time() - t0 < 20:
            if self.js("document.readyState") == "complete" and self.js("location.href") != "about:blank":
                break
            time.sleep(0.2)
        time.sleep(1.2)


def start_chrome(size: str = "1150,860") -> subprocess.Popen:
    return subprocess.Popen([CHROME, f"--user-data-dir={ROOT / 'runtime' / 'webtest' / 'profile'}", f"--remote-debugging-port={PORT}",
                             "--no-first-run", "--no-default-browser-check", "--disable-sync", "--window-position=20,20", f"--window-size={size}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def find_window(pid: int) -> int:
    from pawdive.platform import windows as W
    for _ in range(80):
        for h in W.top_level_windows(pid):
            wi = W.window_info(h)
            if wi and wi.visible and wi.class_name == "Chrome_WidgetWin_1" and wi.title and wi.rect.width > 700:     # not the "restore pages?" bubble
                return h
        time.sleep(0.2)
    raise RuntimeError("no chrome window")


def app_cfg():
    cfg = load_config()
    return cfg.model_copy(update={"session": cfg.session.model_copy(update={"fixture_only": False})})


def run(family: str, tag: str, only: set[int] | None, typed: bool, speak: bool = False, mic: bool = False) -> None:
    from pawdive.core.controller import Controller
    from pawdive.core.log import EventLog
    from pawdive.core.state import HALTED
    from pawdive.core.world import WindowPin
    from pawdive.platform import windows as W
    from pawdive.runtime import build_provider
    from pawdive.voice.asr import StreamingAsr
    from pawdive.voice.audio import WavSource
    from pawdive.voice.pipeline import VoicePipeline
    W.enable_dpi_awareness()
    cfg = app_cfg()
    bot = None
    if speak:
        from scripts.experiments.bot import Bot
        bot = Bot()
    chrome = start_chrome()
    dt = Devtools()
    hwnd = find_window(chrome.pid)
    provider = build_provider(cfg)
    log = EventLog(OUT / f"web_{family}_{tag}_events.jsonl", keep_content=True)
    ctl = Controller(cfg, provider, log)
    asr, holder, rows = StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s), {}, []
    pipe = VoicePipeline(ctl, asr, make_source=lambda: holder["src"])
    try:
        W.bring_to_foreground(hwnd)
        ctl.arm(WindowPin.from_hwnd(hwnd, "app"), app_opt_in=True)
        time.sleep(2)
        for i, t in enumerate(tasks(family)):
            if only and i not in only:
                continue
            if ctl.sm.state in HALTED:
                ctl.rearm()
            dt.goto(t["url"])
            before, n = dt.js("location.href"), len(pipe.finals)
            already = dt.js(t["check"]) is True
            seq = log.seq
            if typed:
                res, heard = ctl.submit(t["said"]).wait(60), t["said"]
            else:
                holder["src"] = bot.source(mic, cfg.voice.device or None) if bot else WavSource(WAV / f"{t['id']}.wav")
                pipe.last_handle = None
                pipe.start_listening()
                if bot:
                    bot.say(WAV / f"{t['id']}.wav", t["said"], t["voice"])
                end = time.monotonic() + 15
                while time.monotonic() < end and (len(pipe.finals) == n or pipe.last_handle is None):
                    time.sleep(0.01)
                res = pipe.last_handle.wait(60) if pipe.last_handle else None
                heard = pipe.finals[-1].text if len(pipe.finals) > n else None
            ok, end = False, time.time() + 6        # the page gets a moment to load. pawdive is already done by now
            while time.time() < end and not ok:
                time.sleep(0.25)
                ok = dt.js(t["check"]) is True
            r = {"id": t["id"], "voice": t["voice"], "url": t["url"], "said": t["said"], "heard": heard, "ok": bool(ok and not already),
                 "true_before_starting": already, "status": res.status if res else None, "detail": res.detail if res else None,
                 "ms_to_first_action": round(res.ms_to_first_action) if res and res.ms_to_first_action else None,
                 "ms_total": round(res.ms_total) if res and res.ms_total else None, "model_calls": res.inference_calls if res else 0,
                 "steps": [(s.kind, s.route, s.why, s.gate_reason, s.verify) for s in res.steps] if res else [],
                 "from": before, "to": dt.js("location.href"), "seq": [seq, log.seq]}
            rows.append(r)
            print(f"{'ok  ' if r['ok'] else 'FAIL'} {i:2d} {t['said']!r} heard {heard!r} -> {r['status']} {r['ms_to_first_action']}ms/{r['ms_total']}ms"
                  + ("" if r["ok"] else f"\n        {r['detail']} | {r['steps']} | at {r['to']}{' (was already true)' if already else ''}"), flush=True)
    finally:
        pipe.close()
        ctl.shutdown()
        log.close()
        if bot:
            bot.close()
        try:
            dt.call("Browser.close")
        except Exception:
            chrome.terminate()
    right = sum(r["ok"] for r in rows)
    print(f"\n{family} [{tag}]: {right}/{len(rows)} really happened. said success but wasn't: {sum(r['status'] == 'success' and not r['ok'] for r in rows)}")
    (OUT / f"web_{family}_{tag}.json").write_text(json.dumps({
        "what": "real public sites in a throwaway chrome profile. " + ("typed" if typed else f"synthetic ElevenLabs voices played by a second chrome window, {'through the speakers into the real microphone' if mic else 'tapped digitally, no microphone'}" if bot else "synthetic ElevenLabs voices fed in as wavs, no microphone")
                + ". checked by asking chrome, not pawdive", "day": time.strftime("%Y-%m-%d"), "right": right, "tasks": len(rows), "rows": rows}, indent=1), encoding="utf-8")


def make(family: str) -> None:
    import wave

    from scripts.experiments.spoken import MODEL
    WAV.mkdir(parents=True, exist_ok=True)
    todo = [t for t in tasks(family) if not (WAV / f"{t['id']}.wav").is_file()]
    print(len(todo), "clips,", sum(len(t["said"]) for t in todo), "characters")
    for t in todo:
        rq = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{t['voice_id']}?output_format=pcm_16000",
                                    data=json.dumps({"text": t["said"], "model_id": MODEL}).encode(),
                                    headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"], "Content-Type": "application/json"})
        pcm = urllib.request.urlopen(rq, timeout=60).read()
        with wave.open(str(WAV / f"{t['id']}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm[:len(pcm) // 2 * 2])


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    if a[0] == "make":
        make(a[1])
    else:
        m = re.search(r"--only[ =]([\d,]+)", " ".join(sys.argv))
        if m:
            a = [x for x in a if x != m[1]]
        run(a[1], a[2] if len(a) > 2 else "now", {int(x) for x in m[1].split(",")} if m else None, "--typed" in sys.argv, "--bot" in sys.argv, "--mic" in sys.argv)
