# SPDX-License-Identifier: Apache-2.0
"""hear exactly one program, even with the speakers muted. test tooling, the app itself only ever opens the microphone.

windows calls this process loopback (2004 and up). it taps the sound on its way out of that one process tree, so nothing
else playing on the machine gets in, and it doesn't care what the volume knob says.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import POINTER, byref, c_float, c_int64, c_ubyte, c_uint32, c_uint64, c_void_p, c_wchar_p, cast
from ctypes.wintypes import DWORD, WORD

import comtypes
import numpy as np
from comtypes import COMMETHOD, GUID, HRESULT, COMObject, IUnknown

from pawdive.voice.audio import CHUNK, SAMPLE_RATE, AudioError, _Source


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", WORD), ("ch", WORD), ("rate", DWORD), ("bps", DWORD), ("align", WORD), ("bits", WORD), ("extra", WORD)]


class Params(ctypes.Structure):
    _fields_ = [("kind", c_uint32), ("pid", DWORD), ("mode", c_uint32)]


class PROPVARIANT(ctypes.Structure):      # only ever holds a blob here
    _fields_ = [("vt", WORD), ("r1", WORD), ("r2", WORD), ("r3", WORD), ("size", c_uint32), ("data", c_void_p)]


class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
    _methods_ = [COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(POINTER(c_ubyte)), "d"), (["out"], POINTER(c_uint32), "n"), (["out"], POINTER(DWORD), "flags"),
                           (["out"], POINTER(c_uint64), "pos"), (["out"], POINTER(c_uint64), "qpc")),
                 COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "n")),
                 COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "n"))]


class IAudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
    _methods_ = [COMMETHOD([], HRESULT, "Initialize", (["in"], c_uint32, "mode"), (["in"], DWORD, "flags"), (["in"], c_int64, "dur"), (["in"], c_int64, "per"),
                           (["in"], POINTER(WAVEFORMATEX), "fmt"), (["in"], c_void_p, "session")),
                 COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "n")),
                 COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(c_int64), "n")),
                 COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "n")),
                 COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], c_uint32, "m"), (["in"], POINTER(WAVEFORMATEX), "f"), (["in"], c_void_p, "c")),
                 COMMETHOD([], HRESULT, "GetMixFormat", (["in"], c_void_p, "f")),
                 COMMETHOD([], HRESULT, "GetDevicePeriod", (["in"], c_void_p, "a"), (["in"], c_void_p, "b")),
                 COMMETHOD([], HRESULT, "Start"), COMMETHOD([], HRESULT, "Stop"), COMMETHOD([], HRESULT, "Reset"),
                 COMMETHOD([], HRESULT, "SetEventHandle", (["in"], c_void_p, "h")),
                 COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"), (["out"], POINTER(POINTER(IUnknown)), "p"))]


class IAsyncOp(IUnknown):
    _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
    _methods_ = [COMMETHOD([], HRESULT, "GetActivateResult", (["out"], POINTER(ctypes.c_long), "hr"), (["out"], POINTER(POINTER(IUnknown)), "p"))]


class IAgile(IUnknown):
    _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
    _methods_ = []


class IDone(IUnknown):
    _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
    _methods_ = [COMMETHOD([], HRESULT, "ActivateCompleted", (["in"], POINTER(IAsyncOp), "op"))]


class _Done(COMObject):
    _com_interfaces_ = [IDone, IAgile]

    def __init__(self):
        super().__init__()
        self.ev = threading.Event()

    def ActivateCompleted(self, op):
        self.ev.set()
        return 0


class ProcessTap(_Source):
    def __init__(self, pid: int, max_chunks: int = 200):
        super().__init__(max_chunks)
        self.pid, self._t, self._up = pid, None, threading.Event()

    def start(self) -> None:
        self.active = True
        self._t = threading.Thread(target=self._run, name="tap", daemon=True)
        self._t.start()
        if not self._up.wait(5) or self.error:
            self.active = False
            raise AudioError(self.error or "the tap never opened")

    def _open(self):
        par = Params(1, self.pid, 0)      # process loopback, this process and its children
        pv = PROPVARIANT(65, 0, 0, 0, ctypes.sizeof(par), cast(byref(par), c_void_p))
        done, op = _Done(), POINTER(IAsyncOp)()
        fn = ctypes.windll.mmdevapi.ActivateAudioInterfaceAsync
        fn.argtypes, fn.restype = [c_wchar_p, POINTER(GUID), c_void_p, c_void_p, POINTER(POINTER(IAsyncOp))], HRESULT
        fn("VAD\\Process_Loopback", byref(IAudioClient._iid_), byref(pv), cast(done.QueryInterface(IDone), c_void_p), byref(op))
        if not done.ev.wait(4):
            raise AudioError("windows never answered")
        hr, unk = op.GetActivateResult()
        if hr < 0:
            raise AudioError(f"tap refused {hr & 0xffffffff:#x}")
        cl = unk.QueryInterface(IAudioClient)
        fmt = WAVEFORMATEX(1, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16, 0)
        cl.Initialize(0, 0x00020000 | 0x80000000 | 0x08000000, 2_000_000, 0, byref(fmt), None)
        return cl, cl.GetService(byref(IAudioCaptureClient._iid_)).QueryInterface(IAudioCaptureClient)

    def _run(self) -> None:
        comtypes.CoInitializeEx(0)
        try:
            cl, cap = self._open()
            cl.Start()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            self._up.set()
            return
        self._up.set()
        buf, sent, t0 = np.zeros(0, np.float32), 0, time.perf_counter()
        while self.active:
            while cap.GetNextPacketSize():
                d, n, flags, _, _ = cap.GetBuffer()
                x = np.zeros(n, np.float32) if flags & 2 else np.ctypeslib.as_array(cast(d, POINTER(ctypes.c_int16)), (n,)).astype(np.float32) / 32768
                cap.ReleaseBuffer(n)
                buf = np.concatenate([buf, x])
            # a silent program sends nothing at all, and a microphone never does that. fill in the quiet
            due = int((time.perf_counter() - t0) * SAMPLE_RATE) - sent - len(buf) - SAMPLE_RATE // 10
            if due > 0:
                buf = np.concatenate([buf, np.zeros(due, np.float32)])
            while len(buf) >= CHUNK:
                self._push(buf[:CHUNK].copy())
                buf, sent = buf[CHUNK:], sent + CHUNK
            time.sleep(0.01)
        cl.Stop()

    def stop(self) -> None:
        self.active = False
        if self._t and self._t is not threading.current_thread():
            self._t.join(1)
