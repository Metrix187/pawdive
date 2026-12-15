# SPDX-License-Identifier: Apache-2.0
"""glue: model registry -> running provider, plus the bits several commands share."""
from __future__ import annotations

import hashlib
import json
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

from pawdive.config import ROOT, Config, resolve


@dataclass(frozen=True)
class ModelSpec:
    name: str
    family: str
    gguf: Path
    mmproj: Path
    source_repo: str
    revision: str
    quant: str
    license: str
    converted_locally: bool
    role: str = ""
    source_dir: Path | None = None

    def present(self) -> bool:
        return self.gguf.is_file() and self.mmproj.is_file()


def load_registry() -> tuple[dict, dict[str, ModelSpec]]:
    raw = tomllib.loads((ROOT / "config" / "models.toml").read_text(encoding="utf-8"))
    models = {}
    for name, m in raw["models"].items():
        models[name] = ModelSpec(name, m["family"], resolve(m["gguf"]), resolve(m["mmproj"]), m["source_repo"], m["revision"],
                                 m["quant"], m["license"], bool(m["converted_locally"]), m.get("role", ""),
                                 resolve(m["source_dir"]) if m.get("source_dir") else None)
    return raw["runtime"], models


def sha256_file(path: Path, chunk: int = 1 << 22) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


_HASH_CACHE = ROOT / "artifacts" / "models.provenance.json"


def provenance(names: list[str] | None = None, refresh: bool = False) -> dict:
    """sizes + sha256 for model files. hashing 2 GB takes a few seconds, so results are cached by (size, mtime)."""
    rt, models = load_registry()
    cache = {}
    if _HASH_CACHE.is_file() and not refresh:
        try:
            cache = json.loads(_HASH_CACHE.read_text(encoding="utf-8")).get("files", {})
        except ValueError:
            cache = {}
    out = {"runtime": rt, "models": {}, "files": cache}
    for name, spec in models.items():
        if names and name not in names:
            continue
        entry = {"family": spec.family, "source_repo": spec.source_repo, "revision": spec.revision, "quant": spec.quant,
                 "license": spec.license, "converted_locally": spec.converted_locally, "present": spec.present(), "files": {}}
        for role, p in (("gguf", spec.gguf), ("mmproj", spec.mmproj)):
            rel = p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else str(p)
            if not p.is_file():
                entry["files"][role] = {"path": rel, "present": False}
                continue
            st = p.stat()
            c = cache.get(rel)
            if not c or c.get("size") != st.st_size or c.get("mtime_ns") != st.st_mtime_ns:
                c = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": sha256_file(p)}
                cache[rel] = c
            entry["files"][role] = {"path": rel, "present": True, "size": c["size"], "sha256": c["sha256"]}
        out["models"][name] = entry
    exe = resolve(rt["exe"])
    if exe.is_file():
        out["runtime"] = {**rt, "exe_sha256": sha256_file(exe)}
    _HASH_CACHE.parent.mkdir(parents=True, exist_ok=True)
    _HASH_CACHE.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def build_provider(cfg: Config, name: str | None = None):
    """start the local server for one registry entry and wrap it. raises if files are missing:
    we never download at launch and never fall back to anything remote."""
    from pawdive.models.llama import LlamaServer, LlamaVisionProvider, ModelServerError
    rt, models = load_registry()
    name = name or cfg.model.selected
    if name not in models:
        raise ModelServerError(f"model {name!r} is not in config/models.toml")
    spec = models[name]
    if not spec.present():
        raise ModelServerError(f"model files for {name} are missing. run scripts/setup.ps1 (or fetch_artifacts.py) first")
    srv = LlamaServer(resolve(rt["exe"]), spec.gguf, spec.mmproj, ctx=cfg.model.ctx, gpu_layers=cfg.model.gpu_layers,
                      image_max_tokens=cfg.model.image_max_tokens, image_min_tokens=cfg.model.image_min_tokens,
                      kv_cache_type=cfg.model.kv_cache_type)
    srv.start()
    return LlamaVisionProvider(srv, spec.family, name, cfg.model.request_timeout_s)


# ---------------------------------------------------------------- gpu sampling

class GpuSampler:
    """polls nvml for total used memory + temperature on a side thread. 'peak' here is whole-gpu,
    desktop included, because that's the number that decides whether the laptop stays usable."""

    def __init__(self, period_s: float = 0.1):
        import pynvml
        self._nv = pynvml
        pynvml.nvmlInit()
        self._h = pynvml.nvmlDeviceGetHandleByIndex(0)
        self.period_s = period_s
        self.samples: list[tuple[float, float, int]] = []
        self.cool_waits, self.cool_wait_s = 0, 0.0
        self._run = threading.Event()
        self._t: threading.Thread | None = None

    def read(self) -> tuple[float, int]:
        mem = self._nv.nvmlDeviceGetMemoryInfo(self._h)
        try:
            temp = int(self._nv.nvmlDeviceGetTemperature(self._h, 0))
        except Exception:
            temp = -1
        return mem.used / 2**20, temp

    def breathe(self, hot_c: int = 78, cool_c: int = 72, max_s: float = 120.0) -> float:
        """if the gpu is at or over hot_c, sit still until it's back to cool_c. returns seconds waited.
        measured runs call this between requests so a long bench can't park the laptop at its thermal limit."""
        _, temp = self.read()
        # the temperature drops several degrees in the half second after a request ends, so "right now" misses
        # the peaks. go by the hottest reading of the last couple of seconds as well
        n = max(1, int(2.0 / max(self.period_s, 0.01)))
        recent = max([t for _, _, t in self.samples[-n:]] + [temp])
        if recent < hot_c:
            return 0.0
        t0 = time.monotonic()
        while time.monotonic() - t0 < max_s:
            time.sleep(2.0)
            _, temp = self.read()
            if temp <= cool_c:
                break
        self.cool_waits += 1
        self.cool_wait_s += time.monotonic() - t0
        return time.monotonic() - t0

    def info(self) -> dict:
        nv = self._nv
        name = nv.nvmlDeviceGetName(self._h)
        drv = nv.nvmlSystemGetDriverVersion()
        mem = nv.nvmlDeviceGetMemoryInfo(self._h)
        s = lambda v: v.decode() if isinstance(v, bytes) else str(v)  # noqa: E731
        return {"name": s(name), "driver": s(drv), "total_mib": round(mem.total / 2**20)}

    def __enter__(self):
        self._run.set()
        self._t = threading.Thread(target=self._loop, name="pawdive-nvml", daemon=True)
        self._t.start()
        return self

    def _loop(self):
        while self._run.is_set():
            used, temp = self.read()
            self.samples.append((time.perf_counter(), used, temp))
            time.sleep(self.period_s)

    def __exit__(self, *exc):
        self._run.clear()
        if self._t:
            self._t.join(1.0)

    def peak_mib(self) -> float:
        return max((s[1] for s in self.samples), default=self.read()[0])

    def max_temp(self) -> int:
        return max((s[2] for s in self.samples), default=self.read()[1])


def git_state() -> dict:
    """commit + tree hash + whether the tree is dirty. evidence files carry this so stale ones can be spotted."""
    git = "C:/Program Files/Git/cmd/git.exe" if Path("C:/Program Files/Git/cmd/git.exe").is_file() else "git"

    def run(*a):
        try:
            return subprocess.run([git, "-C", str(ROOT), *a], capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:
            return ""
    return {"commit": run("rev-parse", "HEAD"), "tree": run("rev-parse", "HEAD^{tree}"),
            "dirty": bool(run("status", "--porcelain", "--untracked-files=no"))}


def source_digest() -> str:
    """hash of every tracked-looking source file that affects behaviour. this, not the commit id, is what
    verify-release compares, so evidence made before a code change can't pass after it."""
    h = hashlib.sha256()
    files = sorted([*ROOT.glob("pawdive/**/*.py"), *ROOT.glob("fixtures/*.py"), ROOT / "config" / "default.toml",
                    ROOT / "config" / "models.toml"])
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:20]
