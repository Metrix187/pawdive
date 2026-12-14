# SPDX-License-Identifier: Apache-2.0
"""turn the safetensors checkpoints into GGUF with the pinned llama.cpp tooling.

two of the candidates don't ship official GGUFs, so we make our own: f16 language model,
f16 vision projector from the same checkpoint, then Q4_K_M and Q8_0 quants. every command
and every output hash lands in artifacts/conversion.json so the result can be reproduced.

run with the project venv; the converter itself runs under .venv-tools (torch + transformers
live there so the app venv stays small).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pawdive.runtime import load_registry, sha256_file  # noqa: E402

TOOLS_PY = ROOT / ".venv-tools" / "Scripts" / "python.exe"


def run(cmd: list[str], log: Path) -> float:
    env = dict(os.environ)
    # the converter must not go looking for anything online. the checkpoint is already on disk.
    env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                "NO_LOCAL_GGUF": "", "PYTHONUTF8": "1"})
    t0 = time.perf_counter()
    with log.open("ab") as f:
        f.write(("\n$ " + " ".join(cmd) + "\n").encode())
        f.flush()
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, env=env, cwd=str(ROOT))
    if r.returncode != 0:
        raise SystemExit(f"command failed ({r.returncode}), see {log}: {' '.join(cmd)}")
    return time.perf_counter() - t0


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", action="append", help="source_repo substring, repeatable")
    ap.add_argument("--keep-f16", action="store_true", help="keep the 4 GB f16 intermediate")
    args = ap.parse_args()

    rt, models = load_registry()
    convert = ROOT / rt["convert_script"]
    quantize = ROOT / rt["quantize_exe"]
    if not TOOLS_PY.is_file():
        raise SystemExit("no .venv-tools yet. scripts/setup.ps1 -Convert builds it")

    log = ROOT / "artifacts" / "tmp" / "convert.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    report_path = ROOT / "artifacts" / "conversion.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
    report.setdefault("tooling", {"llama_cpp_build": rt["build"], "convert_script": rt["convert_script"],
                                  "quantize_exe": rt["quantize_exe"]})
    report.setdefault("sources", {})

    # group registry entries by checkpoint: one f16 + one mmproj feeds every quant of it
    groups: dict[str, list] = {}
    for spec in models.values():
        if spec.converted_locally:
            groups.setdefault(spec.source_repo, []).append(spec)

    for repo, specs in groups.items():
        if args.only and not any(s in repo for s in args.only):
            continue
        src = specs[0].source_dir
        out_dir = specs[0].gguf.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = specs[0].mmproj.name.removeprefix("mmproj-").removesuffix("-F16.gguf")
        f16 = out_dir / f"{stem}-F16.gguf"
        mmproj = specs[0].mmproj
        entry = report["sources"].setdefault(repo, {"revision": specs[0].revision, "license": specs[0].license,
                                                    "source_dir": rel(src), "commands": [], "outputs": {}})
        st = src / "model.safetensors"
        entry["source_sha256"] = entry.get("source_sha256") or sha256_file(st)

        need_quants = [s for s in specs if not s.gguf.is_file()]
        if need_quants and not f16.is_file():
            cmd = [str(TOOLS_PY), str(convert), str(src), "--outtype", "f16", "--outfile", str(f16)]
            secs = run(cmd, log)
            entry["commands"].append({"cmd": [rel(Path(c)) if Path(c).is_absolute() else c for c in cmd], "seconds": round(secs, 1)})
            print(f"{repo}: f16 language model in {secs:.0f}s")
        if not mmproj.is_file():
            cmd = [str(TOOLS_PY), str(convert), str(src), "--mmproj", "--outtype", "f16", "--outfile", str(mmproj)]
            secs = run(cmd, log)
            entry["commands"].append({"cmd": [rel(Path(c)) if Path(c).is_absolute() else c for c in cmd], "seconds": round(secs, 1)})
            print(f"{repo}: f16 projector in {secs:.0f}s")
            # the converter likes to put its own prefix on mmproj files. find whatever it wrote.
            if not mmproj.is_file():
                made = sorted(out_dir.glob("mmproj-*.gguf"), key=lambda p: p.stat().st_mtime)
                if not made:
                    raise SystemExit(f"converter reported success but no mmproj in {out_dir}")
                made[-1].rename(mmproj)
        for spec in need_quants:
            cmd = [str(quantize), str(f16), str(spec.gguf), spec.quant]
            secs = run(cmd, log)
            entry["commands"].append({"cmd": [rel(Path(c)) if Path(c).is_absolute() else c for c in cmd], "seconds": round(secs, 1)})
            print(f"{repo}: {spec.quant} in {secs:.0f}s")

        for p in [mmproj, *[s.gguf for s in specs]]:
            entry["outputs"][rel(p)] = {"size": p.stat().st_size, "sha256": sha256_file(p)}
        if f16.is_file() and not args.keep_f16:
            entry["f16_intermediate"] = {"size": f16.stat().st_size, "sha256": sha256_file(f16), "kept": False}
            f16.unlink()
        report_path.write_text(json.dumps(report, indent=1), encoding="utf-8")
        print(f"{repo}: done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
