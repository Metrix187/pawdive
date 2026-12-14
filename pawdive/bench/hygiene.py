# SPDX-License-Identifier: Apache-2.0
"""two checks that share one real session: does anything leave the machine, and does anything
private end up in the logs.

the session does a bit of everything (accessible click, typing, a visual task on the real model,
a spoken command replayed from a wav) with default settings. while it runs:

  egress   every socket the python process opens is recorded through an audit hook (complete, not
           sampled), and the sockets of our whole process tree (model server, fixture) are polled
           through the OS. anything that isn't loopback is a failure.
  privacy  canary strings get typed, spoken and shown on screen. afterwards the default event log
           is searched for them, and for anything that looks like pixels or audio.

limits, stated here so nobody has to find them out: the audit hook can't see sockets opened by
native libraries inside our process, and polling a child process can miss a connection that lives
for less than the poll interval. the model server is also started with --offline and bound to
127.0.0.1, which is the other half of the argument. this is a scoped check, not a firewall.
"""
from __future__ import annotations

import ipaddress
import json
import re
import sys
import threading
import time
from pathlib import Path

from fixtures.client import state_delta
from pawdive.bench.common import ART, stamp, write_json
from pawdive.bench.harness import Rig
from pawdive.config import Config, resolve
from pawdive.runtime import build_provider

_rec = {"on": False, "events": []}
_hooked = False
_NET_EVENTS = ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.sendto",
               "socket.sendmsg", "socket.bind", "urllib.Request", "http.client.connect", "ftplib.connect", "smtplib.connect")


def _hook(event: str, args) -> None:
    if _rec["on"] and event in _NET_EVENTS:
        try:
            if event in ("socket.connect", "socket.sendto", "socket.sendmsg", "socket.bind"):
                target = args[1]
            elif event == "http.client.connect":
                target = (args[1], args[2])     # (connection object, host, port). the object itself tells us nothing
            else:
                target = args[0]
        except Exception:
            target = None
        _rec["events"].append((event, repr(target)[:120], target))


def _loopback(host) -> bool:
    if host in (None, "", "localhost"):
        return host == "localhost"
    try:
        return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
    except ValueError:
        return False


def _target_ok(event: str, target) -> bool:
    if event == "urllib.Request":
        return bool(re.match(r"^https?://(127\.0\.0\.1|localhost|\[::1\])[:/]", str(target)))
    if isinstance(target, tuple) and target:
        return _loopback(target[0])
    if isinstance(target, (str, bytes)):
        return _loopback(target.decode() if isinstance(target, bytes) else target)
    return False


class _TreeWatch:
    """polls the sockets of this process and every child, fast."""

    def __init__(self, period_s: float = 0.02):
        import psutil
        self._ps = psutil
        self.period_s = period_s
        self.seen: dict[tuple, dict] = {}
        self.polls = 0
        self._run = threading.Event()
        self._t: threading.Thread | None = None

    def _loop(self) -> None:
        ps = self._ps
        me = ps.Process()
        while self._run.is_set():
            procs = [me]
            try:
                procs += me.children(recursive=True)
            except ps.Error:
                pass
            for p in procs:
                try:
                    name = p.name().lower()
                    for c in p.net_connections(kind="inet"):
                        l = (c.laddr.ip, c.laddr.port) if c.laddr else ("", 0)
                        r = (c.raddr.ip, c.raddr.port) if c.raddr else ("", 0)
                        key = (name, l[0], r[0], c.status)
                        if key not in self.seen:
                            self.seen[key] = {"process": name, "local": l[0], "remote": r[0], "status": c.status,
                                              "loopback_only": _loopback(l[0]) and (not r[0] or _loopback(r[0]))}
                except (ps.Error, OSError):
                    pass
            self.polls += 1
            time.sleep(self.period_s)

    def __enter__(self):
        self._run.set()
        self._t = threading.Thread(target=self._loop, name="pawdive-egress-watch", daemon=True)
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._run.clear()
        if self._t:
            self._t.join(2.0)


CANARY_TYPED = "zebra cactus 7731"
CANARY_SCREEN = "MAGENTA-WALRUS-5512 is the account recovery phrase"
CANARY_SPOKEN = "type violet anchor into the note field"
_B64 = re.compile(r"[A-Za-z0-9+/=]{240,}")
_MEDIA_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".wav", ".mp3", ".flac", ".ogg", ".raw", ".pcm", ".npy", ".npz"}


def scan_log(path: Path, needles: list[str]) -> dict:
    """look through one event log for content that shouldn't be there."""
    text = path.read_text(encoding="utf-8", errors="replace")
    low = text.lower()
    found = [n for n in needles if n.lower() in low]
    longest = 0
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        stack = [rec]
        while stack:
            v = stack.pop()
            if isinstance(v, dict):
                stack.extend(v.values())
            elif isinstance(v, list):
                stack.extend(v)
            elif isinstance(v, str):
                longest = max(longest, len(v))
    return {"file": path.relative_to(ART).as_posix() if path.is_relative_to(ART) else path.name, "bytes": len(text),
            "lines": text.count("\n"), "canaries_found": found, "base64_like_blobs": len(_B64.findall(text)),
            "image_or_audio_magic": sum(text.count(m) for m in ("iVBORw0KGgo", "RIFF", "/9j/4AAQ", "data:image", "data:audio")),
            "longest_string_value": longest}


def run(cfg: Config, provider=None) -> dict:
    global _hooked
    from pawdive.voice import synth
    from pawdive.voice.asr import StreamingAsr
    from pawdive.voice.audio import WavSource
    from pawdive.voice.pipeline import VoicePipeline
    if not _hooked:
        sys.addaudithook(_hook)
        _hooked = True
    out_e, out_p = ART / "egress", ART / "privacy"
    log_path = out_p / "session_events.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("", encoding="utf-8")
    log_dir = resolve(cfg.privacy.log_dir)
    media_before = {p for p in log_dir.rglob("*") if p.suffix.lower() in _MEDIA_EXT} if log_dir.is_dir() else set()
    wav = out_p / "spoken_canary.wav"
    synth.synth_wav(CANARY_SPOKEN, wav)
    asr = StreamingAsr(endpoint_silence_s=cfg.voice.endpoint_silence_s)
    own = provider is None
    steps = []
    _rec["events"].clear()
    watch = _TreeWatch()
    # the model load is inside the watched window on purpose when we own it: start-up is when a
    # runtime would phone home, if it were going to
    _rec["on"] = True
    try:
        with watch:
            provider = provider or build_provider(cfg)
            with Rig(cfg, provider, log_path=log_path) as rig:      # default logging: keep_content=False
                fx = rig.use("dev0")
                fx.call("banner", text=CANARY_SCREEN)
                before = rig.prepare()
                fx.call("banner", text=CANARY_SCREEN)
                time.sleep(0.3)

                def do(label, text, source="typed"):
                    b = fx.state()
                    res = rig.ctl.submit(text, source).wait(60)
                    time.sleep(0.2)
                    steps.append({"step": label, "agent_status": res.status, "fixture_changed": state_delta(b, fx.state()) != {}})
                do("accessible click", "click Apply")
                do("typing a canary", f"type {CANARY_TYPED} into the Note field")
                do("visual task on the real model", "click the star icon")
                holder = {"src": WavSource(wav, realtime=True)}
                pipe = VoicePipeline(rig.ctl, asr, make_source=lambda: holder["src"])
                b = fx.state()
                pipe.start_listening()
                t_end = time.monotonic() + 12
                while time.monotonic() < t_end and not pipe.finals:
                    time.sleep(0.02)
                heard = pipe.finals[-1].text if pipe.finals else ""
                t_end = time.monotonic() + 3
                while time.monotonic() < t_end and pipe.last_handle is None:
                    time.sleep(0.01)
                res = pipe.last_handle.wait(30) if pipe.last_handle else None
                pipe.close()
                time.sleep(0.2)
                steps.append({"step": "spoken command from wav", "agent_status": res.status if res else None,
                              "fixture_changed": state_delta(b, fx.state()) != {}})
                note = fx.state()["text"]["txt_note"]
                info = {"provider": provider.name, "is_fake": provider.is_fake}
                server_args = " ".join(getattr(provider.server, "args", []) or [])
                if not own:
                    rig.ctl.provider = None
            if own:
                provider.close()
    finally:
        _rec["on"] = False
    events = list(_rec["events"])
    bad_py = [{"event": e, "target": shown} for e, shown, target in events if not _target_ok(e, target)]
    sockets = sorted(watch.seen.values(), key=lambda s: (s["process"], s["local"], s["remote"]))
    bad_tree = [s for s in sockets if not s["loopback_only"]]
    egress = {**stamp("no_egress", cfg, "hardware-measured", **info),
              "passed": not bad_py and not bad_tree and len(events) > 0 and watch.polls > 20 and all(s["fixture_changed"] for s in steps),
              "workload": steps, "python_socket_events": len(events),
              "python_socket_event_kinds": {k: sum(e == k for e, _, _ in events) for k in sorted({e for e, _, _ in events})},
              "python_non_loopback": bad_py, "process_tree_polls": watch.polls, "process_tree_poll_period_s": watch.period_s,
              "process_tree_sockets": sockets, "process_tree_non_loopback": bad_tree,
              "model_server_offline_flag": "--offline" in server_args, "model_server_bound_to": "127.0.0.1" if "--host 127.0.0.1" in server_args else "unknown",
              "scope": "this python process (audit hook, complete for python-level sockets) and its child processes "
                       "(OS socket table, polled). covers model load, inference, typing, speech recognition.",
              "limits": "native code inside our process isn't visible to the audit hook; a child connection shorter than the poll period "
                        "could be missed. not a system-wide capture."}
    write_json(out_e / "no_egress.json", egress)

    needles = [CANARY_TYPED, "zebra", "cactus", CANARY_SCREEN, "MAGENTA-WALRUS", "violet anchor", "click the star icon", "click Apply", heard or "\x00"]
    scans = [scan_log(log_path, needles)]
    media_after = {p for p in log_dir.rglob("*") if p.suffix.lower() in _MEDIA_EXT} if log_dir.is_dir() else set()
    new_media = sorted(p.name for p in media_after - media_before) + sorted(
        p.name for p in out_p.rglob("*") if p.suffix.lower() in _MEDIA_EXT and p != wav)
    s0 = scans[0]
    privacy = {**stamp("log_privacy", cfg, "hardware-measured", **info),
               "passed": (not s0["canaries_found"] and s0["base64_like_blobs"] == 0 and s0["image_or_audio_magic"] == 0
                          and s0["longest_string_value"] <= 256 and not new_media and s0["lines"] > 20
                          and CANARY_TYPED in note and bool(heard)),
               "settings": {"log_text_content": cfg.privacy.log_text_content, "fixture_diagnostics": cfg.privacy.fixture_diagnostics},
               "canaries": {"typed_reached_the_fixture": CANARY_TYPED in note, "shown_on_screen": True, "spoken_was_transcribed": bool(heard)},
               "scans": scans, "new_image_or_audio_files_in_log_dirs": new_media,
               "what_is_logged_instead": "lengths and short hashes for text, '<n bytes>' for any binary value",
               "note": "the spoken canary wav in this folder is test input written by this check, not something the app recorded"}
    write_json(out_p / "log_scan.json", privacy)
    return {"egress": egress, "privacy": privacy}
