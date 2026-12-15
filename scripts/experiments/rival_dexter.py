# SPDX-License-Identifier: Apache-2.0
"""runs Dexter-1 over the same fixture tasks PawDive gets, scored by the same side channel.

what dexter gets that PawDive doesn't: a planner. dexter is a mouse, it wants one short
instruction per gesture in its own house style (`Click the "Apply" button`) and it can't type.
so this file plays the planner the way steelman's own guide says to: split the task into
gestures, quote visible text, name the kind of control, do the typing itself. that's generous
on purpose. losing to a handicapped rival proves nothing.

what it doesn't get: retries, or a look at the answer key. targets come from the task text,
control kinds from the labels that are on screen.

  python scripts/experiments/rival_dexter.py --family dev
"""
from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import time
import zlib
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fixtures.app import DEFAULT_LABELS  # noqa: E402
from fixtures.client import FixtureProc, judge, state_delta  # noqa: E402
from fixtures.variants import VARIANTS, fixture_variant_arg, scale_of  # noqa: E402
from pawdive.bench.common import ART, kill_stray_fixtures, stamp, summarize, write_json  # noqa: E402
from pawdive.core.intents import parse_intent  # noqa: E402
from pawdive.platform import windows as W  # noqa: E402
from pawdive.runtime import GpuSampler  # noqa: E402

DEXTER = ROOT / "runtime" / "dexter"
PY = DEXTER / "venv" / "Scripts" / "python.exe"
MODEL_DIR = ROOT / "models" / "dexter-1-0.8b"
KIND = {"btn": "button", "tb": "button", "dlg": "button", "chk": "checkbox", "tog": "toggle", "rad": "option",
        "chip": "chip", "txt": "field", "sl": "slider", "card": "card", "tray": "tray"}
_LEAD = r"^(?:click|press|tap|hit|push|double[- ]click|right[- ]click|hover)\s+(?:on\s+|over\s+)?(?:the\s+)?"
_EDGE = {"@right": "all the way to the right", "@left": "all the way to the left", "@top": "all the way to the top",
         "@bottom": "all the way to the bottom"}


def _quoted(words: str, labels: dict[str, str]) -> str:
    """their guide wants visible text in double quotes and the kind after it: `the "Memo" card`"""
    words = re.sub(r"^(?:the|a|an)\s+", "", words.strip(), flags=re.I)
    for text in sorted(labels.values(), key=len, reverse=True):
        m = re.match(re.escape(text) + r"\b\s*(.*)$", words, flags=re.I)
        if m:
            return f'"{text}" {m.group(1)}'.strip()
    return words


def labels_of(variant: str) -> dict[str, str]:
    return {**DEFAULT_LABELS, **VARIANTS[variant].get("labels", {})}


def kind_of(name: str, labels: dict[str, str], fallback: str) -> str:
    """what a planner looking at the window would call this control"""
    for eid, text in labels.items():
        if text.lower() == name.lower():
            return KIND.get(eid.split("_")[0], fallback)
    return fallback


def plan(instruction: str, variant: str) -> list[dict]:
    labels = labels_of(variant)
    steps = parse_intent(instruction)
    # PawDive's parser trims kind words off names ("Bottom option" -> "Bottom"). dexter gets the label as written on screen
    steps = [replace(s, target=next((t for t in labels.values() if t.lower().startswith(s.target.lower() + " ")
                                     and t.lower() in s.raw.lower()), s.target)) if s.target else s for s in steps]
    out: list[dict] = []
    for i, s in enumerate(steps):
        tail = s.raw.rsplit(" ", 1)[-1].lower()
        what = re.sub(_LEAD, "", s.raw, flags=re.I)
        if s.kind == "click" and tail in ("icon", "circle"):
            # nothing written on these, so describe them the way the task does
            out.append({"do": "pointer", "instruction": f"Click the {what}"})
        elif s.kind == "right_click":
            out.append({"do": "pointer", "instruction": f"Right-click the {_quoted(what, labels)}"})
        elif s.kind == "double_click":
            # two releases in this one, so it can't end on the first. their guide says to wait for "complete" then
            out.append({"do": "pointer", "instruction": f"Double-click the {_quoted(what, labels)}", "end": "status", "timeout": 8.0})
        elif s.kind == "hover":
            out.append({"do": "pointer", "instruction": f"Hover over the {_quoted(what, labels)}", "end": "status", "timeout": 8.0})
        elif s.kind == "drag" and s.dest.startswith("@"):
            out.append({"do": "pointer", "instruction": f"Drag the {_quoted(s.text, labels)} {_EDGE[s.dest]}"})
        elif s.kind == "drag":
            out.append({"do": "pointer", "instruction": f"Drag the {_quoted(s.text, labels)} onto the {_quoted(s.dest, labels)}"})
        elif s.kind == "click":
            out.append({"do": "pointer", "instruction": f'Click the "{s.target}" {kind_of(s.target, labels, "button")}'})
        elif s.kind in ("toggle_on", "toggle_off", "toggle"):
            out.append({"do": "pointer", "instruction": f'Click the "{s.target}" {kind_of(s.target, labels, "checkbox")}'})
        elif s.kind == "select":
            out.append({"do": "pointer", "instruction": f'Click the "{s.target}" {kind_of(s.target, labels, "option")}'})
        elif s.kind == "type":
            out.append({"do": "pointer", "instruction": f'Click the "{s.target}" field'})
            out.append({"do": "type", "text": s.text})
        elif s.kind == "menu":
            out.append({"do": "pointer", "instruction": f'Click the "{s.menu}" menu'})
            out.append({"do": "pointer", "instruction": f'Click "{s.target}" in the menu'})
        elif s.kind == "scroll":
            way = "up" if s.amount > 0 else "down"
            nxt = steps[i + 1].target if i + 1 < len(steps) else ""
            # their guide: name the text that should come into view when there is one, a bare scroll otherwise
            text = f'Scroll the list {way} until "{nxt}" is visible' if nxt else f"Scroll {way} in the list"
            out.append({"do": "pointer", "instruction": text, "end": "status", "timeout": 12.0})
        else:
            out.append({"do": "pointer", "instruction": s.raw[:1].upper() + s.raw[1:]})
    return out


class Dexter:
    """the server and the worker, both in dexter's own venv, both tied to our lifetime"""

    WORKER = "worker.py"

    def __init__(self, port: int = 8765, log_dir: Path = ART / "tmp"):
        log_dir.mkdir(parents=True, exist_ok=True)
        self.job = W.KillOnExitJob()
        self.server_log = (log_dir / "dexter_server.log").open("wb")
        self.worker_log = (log_dir / "dexter_worker.log").open("wb")
        t0 = time.monotonic()
        self.server = subprocess.Popen([str(PY), str(ROOT / "rivals" / "dexter" / "serve.py"), "--model-dir", str(MODEL_DIR),
                                        "--port", str(port)], cwd=str(DEXTER), stdout=self.server_log, stderr=self.server_log)
        self.job.add(self.server)
        path = log_dir / "dexter_server.log"
        while "serving on" not in path.read_text(encoding="utf-8", errors="replace"):
            if self.server.poll() is not None:
                raise RuntimeError(f"dexter server died, see {path}")
            if time.monotonic() - t0 > 600:
                raise TimeoutError("dexter server never came up")
            time.sleep(0.5)
        self.load_s = round(time.monotonic() - t0, 1)
        self.worker = subprocess.Popen([str(PY), str(ROOT / "rivals" / "dexter" / self.WORKER), "--url", f"ws://127.0.0.1:{port}/ws"],
                                       cwd=str(DEXTER), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.worker_log,
                                       text=True, encoding="utf-8", bufsize=1)
        self.job.add(self.worker)
        self.hello = self._read(900)
        if not self.hello.get("ready"):
            raise RuntimeError(f"dexter session didn't open: {self.hello}")
        self.ready_s = round(time.monotonic() - t0, 1)

    def _read(self, timeout: float) -> dict:
        # readline on a pipe can't time out on windows, so a thread does the waiting and we do the giving up
        import threading
        box: list[str] = []
        t = threading.Thread(target=lambda: box.append(self.worker.stdout.readline()), daemon=True)
        t.start()
        t.join(timeout)
        if not box or not box[0]:
            raise TimeoutError("dexter worker went quiet")
        return json.loads(box[0])

    def call(self, timeout: float = 30.0, **req) -> dict:
        self.worker.stdin.write(json.dumps(req) + "\n")
        self.worker.stdin.flush()
        return self._read(timeout)

    def close(self) -> None:
        for proc, polite in ((self.worker, True), (self.server, False)):
            try:
                if polite and proc.poll() is None:
                    proc.stdin.write('{"cmd": "quit"}\n')
                    proc.stdin.flush()
                    proc.wait(8)
            except Exception:
                pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(8)
                except Exception:
                    proc.kill()
        self.server_log.close()
        self.worker_log.close()


def run_task(dx: Dexter, fx: FixtureProc, task: dict, gpu: GpuSampler) -> dict:
    fx.reset()
    for c in task.get("setup") or []:
        fx.call(c["cmd"], **{k: v for k, v in c.items() if k != "cmd"})
    time.sleep(0.25)
    before = fx.state()
    wi = W.window_info(fx.hwnd)
    screen = W.Rect(0, 0, *W.primary_screen_size())
    win = wi.rect.intersect(screen)
    view = [win.left, win.top, win.width, win.height]
    # the hand starts somewhere arbitrary inside the window, same spot every run for a given task
    rnd = random.Random(zlib.crc32(task["id"].encode()))
    cl = wi.client
    try:
        tip = fx.element_rect("tip_info")
    except Exception:
        tip = None
    while True:
        px, py = rnd.randint(cl.left + 20, cl.right - 20), rnd.randint(cl.top + 20, cl.bottom - 20)
        # not on the hover target though. starting there would hand dexter the hover task for free
        if tip is None or not (tip[0] - 4 <= px <= tip[2] + 4 and tip[1] - 4 <= py <= tip[3] + 4):
            break
    dx.call(cmd="park", x=px, y=py)
    steps = plan(task["instruction"], task["variant"])
    played, first_action_ms = [], None
    t0 = time.perf_counter()
    for st in steps:
        if st["do"] == "type":
            dx.call(cmd="type", text=st["text"])
            played.append({"do": "type", "chars": len(st["text"])})
            time.sleep(0.15)
            continue
        offset = (time.perf_counter() - t0) * 1000
        timeout = st.get("timeout", 12.0)
        r = dx.call(timeout=timeout + 20, cmd="pointer", instruction=st["instruction"], view=view, allow=view,
                    timeout_s=timeout, end=st.get("end", "release"))
        tr = r.get("trace", {})
        acted = [v for v in (tr.get("first_press_ms"), tr.get("first_scroll_ms")) if v is not None]
        if not acted and st["instruction"].startswith("Hover") and r.get("how") == "complete":
            acted = [r.get("wall_ms")]      # a hover has no press. it's done when dexter says it's done
        if first_action_ms is None and acted:
            first_action_ms = round(offset + min(acted), 1)
        played.append({"do": "pointer", "instruction": st["instruction"], **{k: r.get(k) for k in (
            "how", "seconds", "error", "wall_ms", "capture", "frames", "grab_ms_mean", "model_calls", "model_ms_p50",
            "model_ms_max", "last_status")}, "trace": tr})
        time.sleep(0.3)         # let a menu open or a dialog close before the next gesture
    total_ms = round((time.perf_counter() - t0) * 1000, 1)
    time.sleep(0.25)
    delta = state_delta(before, fx.state())
    ok, missing, extra = judge(delta, task["expect"])
    gpu.breathe()
    return {
        "task": task["id"], "variant": task["variant"], "category": task["category"], "visual_only": task["visual_only"],
        "instruction": task["instruction"], "success": ok,
        "missing": missing, "extra": extra,
        "ms_to_first_action": first_action_ms, "ms_total": total_ms,
        "blocked_presses": sum(p.get("trace", {}).get("blocked_presses", 0) for p in played),
        "timed_out": any(p.get("how") == "timed_out" for p in played),
        "steps": played,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", default="dev")
    ap.add_argument("--tasks", default=None, help="a task manifest other than the family default")
    ap.add_argument("--only", default="", help="comma separated task ids")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    W.enable_dpi_awareness()
    kill_stray_fixtures()
    manifest = json.loads(Path(a.tasks or ROOT / "fixtures" / "tasks" / f"{a.family}_tasks.json").read_text(encoding="utf-8"))
    tasks = manifest["tasks"]
    if a.only:
        keep = set(a.only.split(","))
        tasks = [t for t in tasks if t["id"] in keep]
    out = Path(a.out) if a.out else ART / "rival" / f"dexter_{a.family}.json"
    rows: list[dict] = []
    with GpuSampler() as gpu:
        idle_mib, _ = gpu.read()
        dx = Dexter()
        fx, variant = None, None
        try:
            for t in tasks:
                if t["variant"] != variant:
                    if fx is not None:
                        fx.close()
                    variant = t["variant"]
                    fx = FixtureProc(fixture_variant_arg(variant), scale=scale_of(variant))
                    fx.call("activate")
                    W.bring_to_foreground(fx.hwnd)
                    time.sleep(0.6)
                row = run_task(dx, fx, t, gpu)
                rows.append(row)
                print(f"{row['task']:10s} {'ok ' if row['success'] else 'MISS'} first={row['ms_to_first_action']} total={row['ms_total']} "
                      f"{[(s.get('how'), s.get('model_ms_p50')) for s in row['steps'] if s['do'] == 'pointer']}", flush=True)
        finally:
            if fx is not None:
                fx.close()
            dx.close()
        used = [m for _, m, _ in gpu.samples]
        temps = [c for _, _, c in gpu.samples]

    def group(sel) -> dict:
        rs = [r for r in rows if sel(r)]
        return {"n": len(rs), "success": sum(r["success"] for r in rs),
                "first_action_ms": summarize([r["ms_to_first_action"] for r in rs if r["success"]], 1),
                "total_ms": summarize([r["ms_total"] for r in rs if r["success"]], 1)}

    calls = [s["model_ms_p50"] for r in rows for s in r["steps"] if s["do"] == "pointer" and s.get("model_ms_p50")]
    summary = {
        "all": group(lambda r: True), "accessible": group(lambda r: r["category"] == "fast"),
        "visual_only": group(lambda r: r["category"] == "visual"), "gesture": group(lambda r: r["category"] == "gesture"),
        "multi_step": group(lambda r: r["category"] == "multi"),
        "blocked_presses": sum(r["blocked_presses"] for r in rows), "timed_out_tasks": sum(r["timed_out"] for r in rows),
        "model_call_ms_p50_per_action": summarize(calls, 1),
        "gpu": {"idle_before_mib": round(idle_mib), "peak_used_mib": round(max(used)) if used else None,
                "peak_temp_c": max(temps) if temps else None, "thermal_pauses": gpu.cool_waits,
                "thermal_pause_s": round(gpu.cool_wait_s, 1)},
        "load_s": dx.load_s, "ready_s": dx.ready_s,
    }
    doc = stamp("rival_dexter_eval", None, "hardware-measured", family=a.family, manifest=manifest.get("family"),
                rival={"model": "SteelmanLabs/Dexter-1-0.8B", "revision": "145b45ae6225c1623f0da38c93705b7cb0a6a4c6",
                       "code": "Steelman-Labs/dexter@959f53a", "client": "rivals/dexter/worker.py (their session code, our capture and SendInput)",
                       "planner": "scripted, see plan() in this file"},
                summary=summary, rows=rows)
    write_json(out, doc)
    print(json.dumps(summary, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    main()
