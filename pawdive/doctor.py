# SPDX-License-Identifier: Apache-2.0
"""`python -m pawdive doctor`: look at this machine and say plainly what works.

every check is something we actually ran just now. nothing in here is assumed from the
spec sheet. the result goes to artifacts/environment.json (no user names, no absolute paths).
"""
from __future__ import annotations

import ctypes
import io
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from pawdive.bench.common import ART, stamp, write_json
from pawdive.config import ROOT, Config, resolve
from pawdive.platform import windows as W


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte), ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte), ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


def _check(out: list, name: str, ok: bool, detail="", required: bool = True) -> bool:
    out.append({"check": name, "ok": bool(ok), "required": required, "detail": detail})
    mark = "ok  " if ok else ("FAIL" if required else "warn")
    print(f"  [{mark}] {name}: {detail}")
    return bool(ok)


def _test_image() -> tuple[bytes, tuple[int, int]]:
    """a generated picture with one obvious button on it. no screen capture involved."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (640, 400), (32, 28, 40))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((420, 250, 560, 310), 10, fill=(255, 126, 182))
    d.text((462, 272), "CONTINUE", fill=(20, 20, 20))
    d.rounded_rectangle((60, 60, 200, 120), 10, fill=(70, 70, 90))
    d.text((105, 82), "BACK", fill=(230, 230, 230))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue(), im.size


def run_doctor(cfg: Config, skip_model: bool = False) -> int:
    W.enable_dpi_awareness()
    checks: list[dict] = []
    env: dict = {}
    print("PawDive doctor")

    # --- os / session
    ver = sys.getwindowsversion()
    env["os"] = {"system": platform.system(), "release": platform.release(), "build": ver.build, "version": platform.version()}
    _check(checks, "windows 11", platform.system() == "Windows" and ver.build >= 22000, f"build {ver.build}")
    env["python"] = {"version": platform.python_version(), "in_project_venv": Path(sys.prefix).resolve().is_relative_to(ROOT)}
    _check(checks, "python in project venv", env["python"]["in_project_venv"], platform.python_version())
    sid = ctypes.c_ulong(0)
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
    env["session"] = {"session_id": sid.value, "input_desktop_ok": W.input_desktop_ok(), "elevated": bool(ctypes.windll.shell32.IsUserAnAdmin())}
    _check(checks, "interactive desktop session", sid.value != 0 and env["session"]["input_desktop_ok"], f"session {sid.value}")
    _check(checks, "not running elevated", not env["session"]["elevated"], "standard user token" if not env["session"]["elevated"] else "admin token")

    # --- display
    sw, sh = W.primary_screen_size()
    dpi = ctypes.windll.user32.GetDpiForSystem()
    env["display"] = {"primary_px": [sw, sh], "monitors": W.monitor_count(), "system_dpi": dpi, "scale_pct": round(dpi / 96 * 100)}
    _check(checks, "display", sw >= 1280 and sh >= 720, f"{sw}x{sh} at {env['display']['scale_pct']}%, {env['display']['monitors']} monitor(s)")

    # --- power
    ps = _SYSTEM_POWER_STATUS()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(ps))
    env["power"] = {"on_ac": ps.ACLineStatus == 1, "battery_pct": int(ps.BatteryLifePercent) if ps.BatteryLifePercent != -1 else None}
    _check(checks, "on AC power", ps.ACLineStatus == 1, "plugged in" if ps.ACLineStatus == 1 else "on battery: benchmarks would be throttled", required=False)

    # --- hardware
    import psutil
    env["cpu"] = {"name": platform.processor(), "cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count()}
    env["ram_gib"] = round(psutil.virtual_memory().total / 2**30, 1)
    env["disk_free_gib"] = round(shutil.disk_usage(ROOT).free / 2**30, 1)
    _check(checks, "memory", env["ram_gib"] >= 12, f"{env['ram_gib']} GiB RAM, {env['disk_free_gib']} GiB free disk")
    gpu = None
    try:
        from pawdive.runtime import GpuSampler
        gpu = GpuSampler()
        gi = gpu.info()
        used, temp = gpu.read()
        env["gpu"] = {**gi, "used_mib_at_start": round(used), "temp_c": temp}
        _check(checks, "nvidia gpu", gi["total_mib"] >= 6000, f"{gi['name']}, {gi['total_mib']} MiB, driver {gi['driver']}, {round(used)} MiB in use")
    except Exception as e:
        env["gpu"] = {"error": type(e).__name__}
        _check(checks, "nvidia gpu", False, f"nvml not available ({type(e).__name__})")

    # --- capture / input plumbing
    try:
        from pawdive.perception.capture import grab_region
        t0 = time.perf_counter()
        fr = grab_region(W.Rect(0, 0, 64, 64))      # a tiny corner. proves the api works without looking at the desktop
        _check(checks, "screen capture api", fr.bgra.shape[:2] == (64, 64), f"64x64 probe in {(time.perf_counter() - t0) * 1000:.1f} ms")
    except Exception as e:
        _check(checks, "screen capture api", False, type(e).__name__)
    hk = W.GlobalHotkey(cfg.session.stop_hotkey, lambda t: None)
    hk_ok = hk.start()
    fired = hk.post_test_event() if hk_ok else False
    hk.stop()
    env["stop_hotkey"] = {"spec": cfg.session.stop_hotkey, "registered": hk_ok, "error": hk.error}
    _check(checks, "global stop hotkey registers", hk_ok, cfg.session.stop_hotkey if hk_ok else f"{cfg.session.stop_hotkey}: {hk.error}")
    try:
        from pawdive.perception.uia import Uia
        u = Uia(50, 1.5)
        u.close()
        _check(checks, "ui automation", True, "IUIAutomation client created")
    except Exception as e:
        _check(checks, "ui automation", False, type(e).__name__)

    # --- audio (names stay out of the report: device names can be personal)
    try:
        from pawdive.voice.audio import list_input_devices
        n = len(list_input_devices())
        env["audio"] = {"input_devices": n}
        _check(checks, "microphone present", n > 0, f"{n} input device(s)", required=False)
    except Exception as e:
        env["audio"] = {"error": type(e).__name__}
        _check(checks, "microphone present", False, type(e).__name__, required=False)
    try:
        from pawdive.voice.asr import ASR_NAME, StreamingAsr
        t0 = time.perf_counter()
        StreamingAsr()
        env["asr"] = {"name": ASR_NAME, "load_ms": round((time.perf_counter() - t0) * 1000)}
        _check(checks, "speech model loads", True, f"{ASR_NAME}, {env['asr']['load_ms']} ms")
    except Exception as e:
        env["asr"] = {"error": str(e)[:120]}
        _check(checks, "speech model loads", False, str(e)[:120])

    # --- runtime + model files
    from pawdive.runtime import load_registry, provenance
    rt, models = load_registry()
    exe = resolve(rt["exe"])
    env["runtime"] = {"name": rt["name"], "build": rt["build"], "present": exe.is_file()}
    if _check(checks, "llama.cpp runtime present", exe.is_file(), f"{rt['name']} {rt['build']}"):
        try:
            dev = subprocess.run([str(exe), "--list-devices"], capture_output=True, text=True, timeout=30,
                                 creationflags=subprocess.CREATE_NO_WINDOW).stdout
            cuda = [l.strip() for l in dev.splitlines() if "CUDA" in l]
            env["runtime"]["devices"] = cuda
            _check(checks, "runtime sees a CUDA device", bool(cuda), cuda[0] if cuda else "no CUDA device listed")
        except Exception as e:
            _check(checks, "runtime sees a CUDA device", False, type(e).__name__)
    sel = cfg.model.selected
    spec = models.get(sel)
    present = bool(spec and spec.present())
    env["model"] = {"selected": sel, "present": present, "available": [n for n, s in models.items() if s.present()]}
    _check(checks, "selected model files present", present, sel)
    if present:
        prov = provenance([sel])
        env["model"]["files"] = prov["models"][sel]["files"]
        env["model"].update({k: prov["models"][sel][k] for k in ("source_repo", "revision", "quant", "license", "converted_locally")})

    # --- the real thing: load on the gpu and look at a picture
    if present and not skip_model and gpu is not None:
        try:
            from pawdive.models.base import ModelRequest
            from pawdive.runtime import build_provider
            before, _ = gpu.read()
            p = build_provider(cfg, sel)
            try:
                png, size = _test_image()
                r1 = p.infer(ModelRequest("click the CONTINUE button", png, size, "ground", (), cfg.model.max_output_tokens))
                r2 = p.infer(ModelRequest("click the BACK button", png, size, "ground", (), cfg.model.max_output_tokens))
                after, _ = gpu.read()
                off = p.server.gpu_offload()
                pt = [round(r1.point[0] * size[0]), round(r1.point[1] * size[1])] if r1.ok and r1.point else None
                hit = bool(pt and 420 <= pt[0] <= 560 and 250 <= pt[1] <= 310)
                env["inference_probe"] = {
                    "provider": p.name, "is_fake": p.is_fake, "load_ms": round(p.server.load_ms or 0), "gpu_offload": off,
                    "gpu_mib_before": round(before), "gpu_mib_loaded": round(after), "gpu_delta_mib": round(after - before),
                    "first_request_ms": round(r1.total_ms or 0), "second_request_ms": round(r2.total_ms or 0),
                    "prompt_tokens": r1.prompt_tokens, "completion_tokens": r1.completion_tokens,
                    "reply_kind": r1.kind, "predicted_px": pt, "expected_box": [420, 250, 560, 310], "hit": hit,
                    "image": "generated 640x400 test card, not a screen capture"}
                layers = off.get("layers") or [0, 1]
                on_gpu = off.get("cuda_device_seen") and layers[0] == layers[1] and (after - before) > 500
                _check(checks, "real CUDA image inference", bool(on_gpu and r1.ok and hit),
                       f"{layers[0]}/{layers[1]} layers on CUDA, +{round(after - before)} MiB VRAM, "
                       f"answer {pt} {'inside' if hit else 'outside'} the target, {round(r1.total_ms or 0)} ms")
            finally:
                p.close()
        except Exception as e:
            env["inference_probe"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
            _check(checks, "real CUDA image inference", False, env["inference_probe"]["error"])
    elif skip_model:
        _check(checks, "real CUDA image inference", False, "skipped by flag (this does not count as a pass)")

    failed = [c for c in checks if c["required"] and not c["ok"]]
    report = {**stamp("environment", cfg, "hardware-measured"), "environment": env, "checks": checks,
              "ok": not failed, "failed": [c["check"] for c in failed]}
    write_json(ART / "environment.json", report)
    print(f"\n{'all required checks passed' if not failed else 'FAILED: ' + ', '.join(c['check'] for c in failed)}"
          f"  ->  artifacts/environment.json")
    return 0 if not failed else 1
