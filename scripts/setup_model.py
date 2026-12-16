# SPDX-License-Identifier: Apache-2.0
"""get the files for one model from config/models.toml onto disk. default: the one the config selects.

for a model that ships as GGUF upstream this is just a pinned, hash-checked download.
for one we convert ourselves (see `converted_locally` in the registry) it also sets up the
separate converter venv and runs the conversion, which needs a few more GB and a few minutes.

    python scripts/setup_model.py                 the selected model
    python scripts/setup_model.py --model NAME    a specific registry entry
    python scripts/setup_model.py --all           every bake-off candidate (about 12 GB)
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def run(*cmd: str) -> None:
    print("  $", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], cwd=str(ROOT))
    if r.returncode != 0:
        raise SystemExit(r.returncode)


def main() -> int:
    from pawdive.config import load_config
    from pawdive.runtime import load_registry
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    _, models = load_registry()
    lock = json.loads((ROOT / "config" / "artifacts.lock.json").read_text(encoding="utf-8"))
    group_of = {x["repo"]: x["group"] for x in lock["artifacts"]}
    names = list(models) if a.all else [a.model or load_config().model.selected]
    py = sys.executable
    seen_groups: set[str] = set()
    for name in names:
        if name not in models:
            print(f"no model called {name!r} in config/models.toml. known: {', '.join(models)}")
            return 2
        spec = models[name]
        if spec.present():
            print(f"{name}: already on disk")
            continue
        group = group_of[spec.source_repo]
        if not spec.converted_locally:
            # qwen's repo has two sizes of everything and one model uses one of each. taking the lot was 2.7 GB of nothing
            want = [p.relative_to(ROOT).as_posix() for p in (spec.gguf, spec.mmproj)]
            run(py, "scripts/fetch_artifacts.py", "--group", group, *(x for w in want for x in ("--dest", w)))
        elif group not in seen_groups:
            run(py, "scripts/fetch_artifacts.py", "--group", group)
            seen_groups.add(group)
        if spec.converted_locally:
            # source first: the converter venv installs gguf-py straight out of that tree
            if "llama.cpp-src" not in seen_groups:
                run(py, "scripts/fetch_artifacts.py", "--group", "llama.cpp-src")
                run(py, "scripts/unpack_runtime.py", "--with-source")
                seen_groups.add("llama.cpp-src")
            tools = ROOT / ".venv-tools" / "Scripts" / "python.exe"
            if not tools.is_file():
                print("setting up the converter venv (.venv-tools: cpu torch + transformers, only used for this)")
                run("uv", "venv", "--python", "3.12", ".venv-tools")
                run("uv", "pip", "install", "--python", str(tools), "-r", "requirements-tools.txt")
            run(py, "scripts/convert_models.py", "--only", spec.source_repo)
        if not spec.present():
            print(f"{name}: files still missing after setup, something upstream changed")
            return 1
        print(f"{name}: ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
