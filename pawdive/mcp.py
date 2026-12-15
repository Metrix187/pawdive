# SPDX-License-Identifier: Apache-2.0
"""PawDive as an MCP server, so another agent can hand it a job.

the deal is lopsided on purpose. a client can say "do this", "show me that",
"stop" and "how are you". it gets back what happened. it does not get the
screen, the names of controls, or anything the model read: a client is very
often a cloud model, and "nothing leaves this machine" has to survive being
plugged into one.

what a client can't do matters as much:
  - start, rearm or end a session. that's the person at the overlay, always
  - approve a confirmation. the one approval token lives in the overlay
  - skip the gate. a task from here goes down the same road as a typed one
  - talk over the human. if a task is running, the answer is "busy"

json-rpc 2.0, one message per line, on whatever pair of streams it's given
(stdin/stdout when run as `python -m pawdive mcp`). no sdk, it's four methods.
"""
from __future__ import annotations

import json
import threading
from typing import BinaryIO, Callable

from pawdive import __version__
from pawdive.core.controller import Controller, TaskResult
from pawdive.core.state import ACTIVE, S

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_TEXT = 400
MAX_LINE = 64 * 1024

TOOLS = [
    {"name": "pawdive_status",
     "description": "Is PawDive ready? Returns its state (DISARMED, READY, PAUSED, ...), whether a session is armed, whether a "
                    "vision model is loaded and whether dry-run is on. Only the person at the PawDive overlay can start or rearm a session.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "pawdive_do",
     "description": "Ask PawDive to do something in the window its user pinned, in plain words: 'click Apply', 'turn on Auto-save', "
                    "'type hello into the Note field', 'drag the Memo card onto the Inbox tray', steps chained with 'then'. It runs "
                    "through PawDive's own policy gate; risky or unlabelled targets are refused or put to the user. Returns what "
                    "happened, not what is on screen. Set dry_run to plan it and show the user where it would act without sending anything.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "maxLength": MAX_TEXT},
                                                      "dry_run": {"type": "boolean"}},
                     "required": ["text"], "additionalProperties": False}},
    {"name": "pawdive_show",
     "description": "Point something out to the user on their screen without touching it: PawDive finds it and draws a ring around it.",
     "inputSchema": {"type": "object", "properties": {"what": {"type": "string", "maxLength": MAX_TEXT}},
                     "required": ["what"], "additionalProperties": False}},
    {"name": "pawdive_stop",
     "description": "Stop whatever PawDive is doing, now. It stays paused until its user rearms it at the overlay.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
]


class _BadCall(Exception):
    pass


def _clean_text(v: object, what: str) -> str:
    if not isinstance(v, str):
        raise _BadCall(f"{what} must be a string")
    t = v.strip()
    if not t or len(t) > MAX_TEXT:
        raise _BadCall(f"{what} must be 1 to {MAX_TEXT} characters")
    if any(not ch.isprintable() for ch in t):
        raise _BadCall(f"{what} has control characters in it")
    return t


class McpServer:
    def __init__(self, ctl: Controller, reader: BinaryIO, writer: BinaryIO, on_close: Callable[[], None] | None = None,
                 task_timeout_s: float | None = None):
        self.ctl, self._in, self._out, self._on_close = ctl, reader, writer, on_close
        self._timeout = task_timeout_s or (ctl.cfg.limits.task_wall_time_s + 5.0)
        self._wlock = threading.Lock()
        self._busy = threading.Lock()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ wire
    def start(self) -> None:
        self._thread = threading.Thread(target=self.serve, name="pawdive-mcp", daemon=True)
        self._thread.start()

    def serve(self) -> None:
        self.ctl.log.emit("mcp", what="serving")
        try:
            while True:
                line = self._in.readline(MAX_LINE + 1)
                if not line:
                    break
                if len(line) > MAX_LINE:
                    # too long to be anything we'd act on. skip to the end of it and say so
                    while line and not line.endswith(b"\n"):
                        line = self._in.readline(MAX_LINE)
                    self._send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "message too long"}})
                    continue
                if not line.strip():
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    self._send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not json"}})
                    continue
                self._handle(msg)
        finally:
            self.ctl.log.emit("mcp", what="client went away")
            if self._on_close:
                self._on_close()

    def _send(self, obj: dict) -> None:
        data = (json.dumps(obj, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
        with self._wlock:
            try:
                self._out.write(data)
                self._out.flush()
            except (OSError, ValueError):
                pass

    def _reply(self, mid, result: dict) -> None:
        self._send({"jsonrpc": "2.0", "id": mid, "result": result})

    def _error(self, mid, code: int, message: str) -> None:
        self._send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})

    def _handle(self, msg: object) -> None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            if isinstance(msg, dict) and "method" not in msg:
                return                      # a response to something we never asked. ignore
            self._error(msg.get("id") if isinstance(msg, dict) else None, -32600, "not a json-rpc 2.0 request")
            return
        method, mid, params = msg["method"], msg.get("id"), msg.get("params") or {}
        if "id" not in msg:
            return                          # notifications (initialized, cancelled, ...) need no answer
        if not isinstance(params, dict):
            self._error(mid, -32602, "params must be an object")
            return
        if method == "initialize":
            want = params.get("protocolVersion")
            self._reply(mid, {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                              "capabilities": {"tools": {}},
                              "serverInfo": {"name": "pawdive", "version": __version__},
                              "instructions": "PawDive acts in one window its user pinned, on their own machine, and only its user "
                                              "can start a session. Ask with pawdive_do; nothing about the screen is returned."})
        elif method == "ping":
            self._reply(mid, {})
        elif method == "tools/list":
            self._reply(mid, {"tools": TOOLS})
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            if not isinstance(args, dict):
                self._error(mid, -32602, "arguments must be an object")
                return
            if name in ("pawdive_do", "pawdive_show"):
                # these wait for the task, and a stop has to be able to get in while they do
                threading.Thread(target=self._call, args=(mid, name, args), name="pawdive-mcp-call", daemon=True).start()
            else:
                self._call(mid, name, args)
        else:
            self._error(mid, -32601, f"no such method: {method[:60]}")

    # ------------------------------------------------------------ tools
    def _call(self, mid, name: object, args: dict) -> None:
        try:
            if name == "pawdive_status":
                out, bad = self._status(), False
            elif name == "pawdive_stop":
                rec = self.ctl.stop("mcp")
                out, bad = {"stopped": True, "ms": round(rec.receipt_to_done_ms, 2), "state": self.ctl.sm.state.value,
                            "note": "paused until the user rearms it at the overlay"}, False
            elif name == "pawdive_do":
                extra = set(args) - {"text", "dry_run"}
                if extra or not isinstance(args.get("dry_run", False), bool):
                    raise _BadCall("pawdive_do takes text and an optional boolean dry_run")
                out, bad = self._run(_clean_text(args.get("text"), "text"), bool(args.get("dry_run", False)))
            elif name == "pawdive_show":
                if set(args) - {"what"}:
                    raise _BadCall("pawdive_show takes what")
                out, bad = self._run("show me " + _clean_text(args.get("what"), "what"), False)
            else:
                self._error(mid, -32602, "no such tool")
                return
        except _BadCall as e:
            out, bad = {"status": "rejected", "detail": str(e)}, True
        except Exception as e:      # whatever went wrong in here is ours, and the client only needs to know it didn't happen
            self.ctl.log.emit("mcp", what="tool error", error=type(e).__name__)
            out, bad = {"status": "error", "detail": "internal error"}, True
        self._reply(mid, {"content": [{"type": "text", "text": json.dumps(out)}], "isError": bad})

    def _status(self) -> dict:
        ctl = self.ctl
        st = ctl.sm.state
        return {"pawdive": __version__, "state": st.value, "armed": st not in (S.DISARMED,), "accepting_tasks": st in (S.READY, S.LISTENING),
                "target": ctl.pin.mode if ctl.pin else None, "model_loaded": ctl.provider is not None, "dry_run": ctl.dry_run}

    def _run(self, text: str, dry_run: bool) -> tuple[dict, bool]:
        ctl = self.ctl
        if not self._busy.acquire(blocking=False):
            return {"status": "rejected", "detail": "busy with an earlier request from this client"}, True
        try:
            st = ctl.sm.state
            if st in ACTIVE:
                # a typed or spoken command from the person outranks us. we don't get to supersede it
                return {"status": "rejected", "detail": "busy: the user has a task running"}, True
            if st not in (S.READY, S.LISTENING):
                return {"status": "rejected", "detail": f"not accepting tasks while {st.value}. the user starts and rearms sessions at the overlay"}, True
            self.ctl.log.emit("mcp", what="task", dry_run=dry_run, text=text)
            res: TaskResult = ctl.submit(text, "mcp", dry_run=dry_run).wait(self._timeout)
            return self._describe(res), res.status in ("rejected", "error", "timeout", "pending")
        finally:
            self._busy.release()

    @staticmethod
    def _describe(res: TaskResult) -> dict:
        detail = res.detail
        if res.status == "asked":
            # the question can quote the screen (which two controls matched, what the model saw). the user gets to
            # read that in the overlay. a client gets told to go and ask them
            detail = "PawDive needs its user to say which thing they meant. the question is on their overlay"
        return {"status": res.status, "detail": detail, "actions_sent": res.dispatches,
                "ms_total": round(res.ms_total, 1) if res.ms_total else None,
                "steps": [{"kind": s.kind, "found_by": s.route, "gate": s.gate, "gate_reason": s.gate_reason, "result": s.verify}
                          for s in res.steps]}
