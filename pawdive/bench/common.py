# SPDX-License-Identifier: Apache-2.0
"""shared bits for everything that produces evidence: stats, stamps, file writers."""
from __future__ import annotations

import datetime as dt
import json
import math
import platform
import sys
from pathlib import Path

from pawdive import __version__
from pawdive.config import ROOT, Config
from pawdive.runtime import git_state, source_digest

ART = ROOT / "artifacts"


def pct(xs: list[float], p: float) -> float | None:
    """nearest-rank percentile. no interpolation, so a p95 is always a value that really happened."""
    if not xs:
        return None
    s = sorted(xs)
    k = max(0, min(len(s) - 1, math.ceil(p / 100.0 * len(s)) - 1))
    return s[k]


def summarize(xs: list[float], digits: int = 2) -> dict:
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    r = lambda v: round(v, digits)  # noqa: E731
    return {"n": len(xs), "min": r(min(xs)), "p50": r(pct(xs, 50)), "p90": r(pct(xs, 90)), "p95": r(pct(xs, 95)),
            "max": r(max(xs)), "mean": r(sum(xs) / len(xs))}


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp(kind: str, cfg: Config | None, evidence_class: str, **extra) -> dict:
    """the header every evidence file starts with. verify-release reads source_digest and created_utc
    off this to decide whether the file still describes the code that's on disk.

    evidence_class is one of: hardware-measured, synthetic, simulated, mocked, manual.
    """
    assert evidence_class in ("hardware-measured", "synthetic", "simulated", "mocked", "manual")
    return {"schema": 1, "kind": kind, "pawdive": __version__, "created_utc": now_utc(), "git": git_state(),
            "source_digest": source_digest(), "config_digest": cfg.digest() if cfg else None,
            "evidence_class": evidence_class, "python": sys.version.split()[0],
            "os": f"{platform.system()} {platform.release()} build {platform.version()}", **extra}


def write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8")
    return path


class Jsonl:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._f = path.open("w", encoding="utf-8", buffering=1)

    def write(self, **row) -> None:
        self._f.write(json.dumps(row, default=str) + "\n")

    def close(self) -> None:
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def md_table(headers: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join("" if c is None else str(c) for c in r) + " |")
    return "\n".join(out)


def kill_stray_fixtures() -> None:
    """a crashed run can leave a fixture window behind, and the next run would click on the wrong one."""
    import psutil
    for p in psutil.process_iter(["pid", "cmdline"]):
        try:
            cl = " ".join(p.info["cmdline"] or [])
            if "fixtures.app" in cl and "--pipe" in cl:
                p.kill()
        except (psutil.Error, TypeError):
            pass
