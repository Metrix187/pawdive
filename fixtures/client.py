# SPDX-License-Identifier: Apache-2.0
"""harness side of the fixture: start it, ask it things, shut it down.

test/bench code only. the agent runtime never imports this, it has to earn
its knowledge of the fixture through pixels and UIA like everyone else.
"""
from __future__ import annotations

import ctypes
import json
import msvcrt
import os
import subprocess
import sys
import time
import uuid
from ctypes import wintypes as _wt
from pathlib import Path

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.PeekNamedPipe.argtypes = [_wt.HANDLE, ctypes.c_void_p, _wt.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
_k32.PeekNamedPipe.restype = _wt.BOOL

ROOT = Path(__file__).resolve().parent.parent


class FixtureProc:
    def __init__(self, variant: dict | None = None, log_path: str | Path | None = None, scale: float | None = None,
                 pos: tuple[int, int] = (40, 8)):
        self.pipe_name = f"pawdive-fixture-{uuid.uuid4().hex[:10]}"
        self.log_path = Path(log_path) if log_path else None
        env = dict(os.environ)
        env.pop("QT_SCALE_FACTOR", None)
        if scale:
            # qt multiplies this on top of the OS scale. it's how we fake other DPIs on one laptop
            env["QT_SCALE_FACTOR"] = str(scale)
        args = [sys.executable, "-m", "fixtures.app", "--pipe", self.pipe_name, "--pos", f"{pos[0]},{pos[1]}",
                "--variant", json.dumps(variant or {})]
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            args += ["--log", str(self.log_path)]
        errlog = ROOT / "artifacts" / "tmp" / "fixture_stderr.log"
        errlog.parent.mkdir(parents=True, exist_ok=True)
        self._err = errlog.open("ab")
        self.proc = subprocess.Popen(args, cwd=str(ROOT), env=env, stdout=self._err, stderr=self._err)
        # if whoever started us crashes, errors out mid-setup or just forgets close(), the window still goes away
        # with them. found the hard way: a failed test setup left a fixture sitting on the desktop
        from pawdive.platform.windows import KillOnExitJob
        self._job = KillOnExitJob()
        self._job.add(self.proc)
        self._pipe = None
        self.info = self._connect()

    def _connect(self, timeout: float = 15.0) -> dict:
        deadline = time.monotonic() + timeout
        path = rf"\\.\pipe\{self.pipe_name}"
        last = None
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"fixture exited early with code {self.proc.returncode}")
            try:
                self._pipe = open(path, "r+b", buffering=0)
                # short leash on the first hello: once in a blue moon the server side never sees the first
                # message on a fresh connection. hang up and dial again instead of waiting forever
                return self.call("hello", timeout=1.5)
            except OSError as e:        # includes TimeoutError and ConnectionError
                last = e
                try:
                    if self._pipe:
                        self._pipe.close()
                except OSError:
                    pass
                self._pipe = None
                time.sleep(0.05)
        raise TimeoutError(f"fixture pipe never came up: {last}")

    def call(self, cmd: str, timeout: float = 10.0, **kw) -> dict:
        self._pipe.write(json.dumps({"cmd": cmd, **kw}).encode() + b"\n")
        # never block on the read. a fixture that has gone quiet used to hang the whole test run right here,
        # so peek for bytes and give up after a while instead
        handle = msvcrt.get_osfhandle(self._pipe.fileno())
        avail = ctypes.c_ulong(0)
        deadline = time.monotonic() + timeout
        spins = 0
        buf = b""
        while not buf.endswith(b"\n"):
            if not _k32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None):
                raise ConnectionError("fixture hung up")
            if avail.value:
                buf += self._pipe.read(avail.value)
                continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"fixture didn't answer {cmd!r} within {timeout:g} s")
            spins += 1
            if spins > 200:             # answers normally land in well under a millisecond, so spin first, nap later
                time.sleep(0.0005)
        resp = json.loads(buf)
        if "error" in resp:
            raise RuntimeError(f"fixture said no to {cmd}: {resp['error']}")
        return resp

    # sugar
    @property
    def pid(self) -> int:
        return self.info["pid"]

    @property
    def hwnd(self) -> int:
        return self.info["hwnd"]

    def state(self) -> dict:
        return self.call("state")["state"]

    def reset(self) -> None:
        self.call("reset")

    def layout(self) -> dict:
        return self.call("layout")

    def element_rect(self, eid: str) -> tuple[int, int, int, int]:
        for e in self.layout()["elements"]:
            if e["id"] == eid:
                return tuple(e["rect"])
        raise KeyError(eid)

    def events(self) -> list[dict]:
        if not self.log_path or not self.log_path.exists():
            return []
        return [json.loads(l) for l in self.log_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def close(self) -> None:
        try:
            if self.proc.poll() is None:
                self.call("quit")
        except Exception:
            pass
        try:
            if self._pipe:
                self._pipe.close()
        except Exception:
            pass
        try:
            self.proc.wait(3)
        except Exception:
            self.proc.kill()
        try:
            self._err.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def flatten(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten(v, key + "."))
        else:
            out[key] = v
    return out


def state_delta(before: dict, after: dict) -> dict:
    a, b = flatten(before), flatten(after)
    return {k: b.get(k) for k in set(a) | set(b) if a.get(k) != b.get(k)}


# a tooltip that pops up because the pointer happened to rest on the info icon on its way somewhere isn't
# anybody doing the wrong thing. it only counts when the task was to make it appear. this goes for whoever
# is driving, us or a rival
INCIDENTAL = frozenset({"canvas.tip"})


def judge(delta: dict, expect: dict) -> tuple[bool, dict, dict]:
    """(passed, missing, extra). passed means the state changed in exactly the expected way."""
    seen = {k: v for k, v in delta.items() if k in expect or k not in INCIDENTAL}
    missing = {k: v for k, v in expect.items() if seen.get(k) != v}
    extra = {k: v for k, v in seen.items() if k not in expect}
    return seen == expect, missing, extra
