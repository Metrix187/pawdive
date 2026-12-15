# SPDX-License-Identifier: Apache-2.0
"""llama.cpp server as a child process, plus the provider that talks to it.

the server only ever listens on 127.0.0.1, needs a random per-run api key,
has its web ui / tools / mcp bits switched off, runs with --offline, and sits
in a kill-on-close job so it can't outlive us. there is no cloud fallback
anywhere in here: if the local server is down, the answer is an error.
"""
from __future__ import annotations

import collections
import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path

from pawdive.models.base import ModelReply, ModelRequest
from pawdive.models.templates import build_messages, complete_prefilled, parse_reply, prefill_for
from pawdive.platform.windows import KillOnExitJob


_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_LOAD_NEEDLES = ("offloaded", "offloading", "CUDA", "using device", "total VRAM", "build:", "system_info")


class ModelServerError(RuntimeError):
    pass


class LlamaServer:
    def __init__(self, exe: Path, model: Path, mmproj: Path, ctx: int = 4096, gpu_layers: str = "all",
                 image_max_tokens: int | None = None, image_min_tokens: int | None = None, threads: int | None = None,
                 kv_cache_type: str = ""):
        self.exe, self.model, self.mmproj = Path(exe), Path(model), Path(mmproj)
        self.ctx, self.gpu_layers, self.kv_cache_type = ctx, gpu_layers, kv_cache_type
        self.image_max_tokens, self.image_min_tokens, self.threads = image_max_tokens, image_min_tokens, threads
        self.host = "127.0.0.1"
        self.port = 0
        self.api_key = secrets.token_urlsafe(24)
        self.proc: subprocess.Popen | None = None
        self.load_ms: float | None = None
        self._job = KillOnExitJob()
        self._tail: collections.deque[str] = collections.deque(maxlen=60)  # ram only, for "why didn't it load"
        self.load_notes: list[str] = []   # the handful of startup lines that say where the layers went
        self._reader: threading.Thread | None = None

    @staticmethod
    def _free_port() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def start(self, timeout_s: float = 120.0) -> None:
        for p in (self.exe, self.model, self.mmproj):
            if not p.is_file():
                raise ModelServerError(f"missing file: {p}")
        self.port = self._free_port()
        args = [str(self.exe), "--host", self.host, "--port", str(self.port), "-m", str(self.model), "-mm", str(self.mmproj),
                "-c", str(self.ctx), "-np", "1", "-ngl", str(self.gpu_layers), "--no-webui", "--no-ui-mcp-proxy",
                "--offline", "--no-slots", "--temp", "0", "--no-context-shift",
                # no host-ram prompt cache: it would keep kv state for every screenshot it has ever been shown.
                # the live slot still reuses the previous prompt, which is all a follow-up question needs
                "--cache-ram", "0",
                # level 4 is where it says which device took which layers. stays in ram, never on disk
                "-lv", "4"]
        if self.image_max_tokens:
            args += ["--image-max-tokens", str(self.image_max_tokens)]
        if self.image_min_tokens:
            args += ["--image-min-tokens", str(self.image_min_tokens)]
        if self.threads:
            args += ["-t", str(self.threads)]
        if self.kv_cache_type and self.kv_cache_type != "f16":
            # a quantised kv cache only exists on the flash-attention path, so ask for that out loud
            args += ["-fa", "on", "-ctk", self.kv_cache_type, "-ctv", self.kv_cache_type]
        env = dict(os.environ)
        env["LLAMA_API_KEY"] = self.api_key          # env, not argv, so it isn't sitting in the process list
        for k in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "LLAMA_ARG_HF_REPO", "LLAMA_ARG_MODEL_URL"):
            env.pop(k, None)
        t0 = time.perf_counter()
        self.args = list(args)      # kept so checks can see how the server was really started. the api key isn't in here, it goes by env
        self.proc = subprocess.Popen(args, cwd=str(self.exe.parent), env=env, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, text=True, errors="replace",
                                     creationflags=subprocess.CREATE_NO_WINDOW)
        self._job.add(self.proc)
        self._reader = threading.Thread(target=self._drain, name="pawdive-llama-log", daemon=True)
        self._reader.start()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise ModelServerError(f"llama-server quit while loading (code {self.proc.returncode}): {self.tail()}")
            if self._health() == 200:
                self.load_ms = (time.perf_counter() - t0) * 1000
                return
            time.sleep(0.1)
        self.stop()
        raise ModelServerError("llama-server never became healthy: " + self.tail())

    def _drain(self) -> None:
        try:
            for line in self.proc.stderr:
                line = _ANSI.sub("", line.rstrip())[:300]
                self._tail.append(line)
                if len(self.load_notes) < 40 and any(n in line for n in _LOAD_NEEDLES):
                    self.load_notes.append(line)
        except Exception:
            pass

    def tail(self, n: int = 8) -> str:
        return " | ".join(list(self._tail)[-n:])

    def log_contains(self, needle: str) -> bool:
        return any(needle in l for l in self._tail) or any(needle in l for l in self.load_notes)

    def gpu_offload(self) -> dict:
        """what the server itself said about the gpu while loading. doctor uses this as the
        'it really ran on cuda' evidence, next to the nvml memory jump."""
        out = {"cuda_device_seen": any("CUDA" in l for l in self.load_notes), "layers": None}
        for l in self.load_notes:
            m = re.search(r"offloaded (\d+)/(\d+) layers to GPU", l)
            if m:
                out["layers"] = [int(m.group(1)), int(m.group(2))]
        return out

    def _health(self) -> int:
        try:
            c = http.client.HTTPConnection(self.host, self.port, timeout=1.0)
            c.request("GET", "/health")
            r = c.getresponse()
            r.read()
            c.close()
            return r.status
        except OSError:
            return 0

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def healthy(self) -> bool:
        return self.alive() and self._health() == 200

    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    def stop(self) -> None:
        p = self.proc
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(5)
        self.proc = None


class LlamaVisionProvider:
    """one request at a time against one local server. cancel closes the socket,
    which makes llama-server drop the generation."""

    is_fake = False

    def __init__(self, server: LlamaServer, family: str, name: str, request_timeout_s: float = 30.0):
        self.server, self.family, self.name = server, family, name
        self.request_timeout_s = request_timeout_s
        self._lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None

    def healthy(self) -> bool:
        return self.server.healthy()

    def close(self) -> None:
        self.server.stop()

    def cancel_inflight(self) -> None:
        c = self._conn
        if c is not None:
            try:
                if c.sock:
                    c.sock.close()
            except OSError:
                pass

    def forget_last_screen(self) -> bool:
        """push the previous prompt out of the server's one live slot with a few throwaway text tokens.
        benches call this between tasks: the fixture resets to pixel-identical screens, and without this the model
        answers the "new" task from the kv state of the last one in a third of the time. no real screen does that."""
        body = json.dumps({"messages": [{"role": "user", "content": "ok"}], "max_tokens": 1, "temperature": 0.0,
                           "cache_prompt": True}).encode()
        with self._lock:
            conn = http.client.HTTPConnection(self.server.host, self.server.port, timeout=15)
            try:
                conn.request("POST", "/v1/chat/completions", body=body, headers={
                    "Content-Type": "application/json", "Authorization": f"Bearer {self.server.api_key}"})
                resp = conn.getresponse()
                resp.read()
                return resp.status == 200
            except (OSError, http.client.HTTPException):
                return False
            finally:
                conn.close()

    def infer(self, req: ModelRequest, cancel: threading.Event | None = None) -> ModelReply:
        if not self.server.alive():
            return ModelReply(ok=False, error="model server is not running")
        payload = {
            "messages": build_messages(self.family, req), "stream": True, "temperature": 0.0, "top_p": 1.0,
            "max_tokens": req.max_tokens, "seed": 42, "cache_prompt": True,
            "stream_options": {"include_usage": True},
        }
        pre = prefill_for(self.family, req)
        if pre:
            payload["messages"].append({"role": "assistant", "content": pre[0]})
            payload.update(max_tokens=16, stop=["]"])
        body = json.dumps(payload).encode()
        t0 = time.perf_counter()
        first = None
        parts: list[str] = []
        usage: dict = {}
        watcher = None
        with self._lock:
            conn = http.client.HTTPConnection(self.server.host, self.server.port, timeout=self.request_timeout_s)
            self._conn = conn
            done = threading.Event()
            if cancel is not None:
                def watch():
                    while not done.is_set():
                        if cancel.wait(0.02):
                            self.cancel_inflight()
                            return
                watcher = threading.Thread(target=watch, name="pawdive-cancel", daemon=True)
                watcher.start()
            try:
                conn.request("POST", "/v1/chat/completions", body=body, headers={
                    "Content-Type": "application/json", "Authorization": f"Bearer {self.server.api_key}"})
                resp = conn.getresponse()
                if resp.status != 200:
                    err = resp.read(600).decode("utf-8", "replace")
                    return ModelReply(ok=False, error=f"http {resp.status}: {err[:200]}",
                                      total_ms=(time.perf_counter() - t0) * 1000)
                for raw in resp:
                    if cancel is not None and cancel.is_set():
                        break
                    line = raw.strip()
                    if not line.startswith(b"data:"):
                        continue
                    data = line[5:].strip()
                    if data == b"[DONE]":
                        break
                    try:
                        ev = json.loads(data)
                    except ValueError:
                        continue
                    if ev.get("usage"):
                        usage = ev["usage"]
                    for ch in ev.get("choices") or []:
                        piece = (ch.get("delta") or {}).get("content")
                        if piece:
                            if first is None:
                                first = time.perf_counter()
                            parts.append(piece)
            except (OSError, http.client.HTTPException, ValueError) as e:
                if cancel is not None and cancel.is_set():
                    return ModelReply(ok=False, cancelled=True, error="cancelled", total_ms=(time.perf_counter() - t0) * 1000)
                kind = "model server went away" if not self.server.alive() else f"request failed: {type(e).__name__}"
                return ModelReply(ok=False, error=kind, total_ms=(time.perf_counter() - t0) * 1000)
            finally:
                done.set()
                self._conn = None
                try:
                    conn.close()
                except OSError:
                    pass
        total = (time.perf_counter() - t0) * 1000
        if cancel is not None and cancel.is_set():
            return ModelReply(ok=False, cancelled=True, error="cancelled", total_ms=total)
        text = "".join(parts)
        if pre:
            text = complete_prefilled(self.family, text)
        rep = parse_reply(self.family, req.mode, text)
        return ModelReply(**{**rep.__dict__, "first_token_ms": (first - t0) * 1000 if first else None, "total_ms": total,
                             "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens")})
