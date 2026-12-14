# SPDX-License-Identifier: Apache-2.0
"""unpack the llama.cpp release zips that fetch_artifacts.py put in runtime/dl.

stdlib only, and it refuses any archive member that tries to land outside the target folder.
pass --with-source to also unpack the bits of the source tarball the model converter needs
(only wanted if you plan to rerun the bake-off with locally converted candidates).
"""
from __future__ import annotations

import argparse
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DL = ROOT / "runtime" / "dl"
BUILD = "b13269"
ZIPS = [f"llama-{BUILD}-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"]
SRC_KEEP = ("convert_hf_to_gguf.py", "gguf-py/", "requirements/", "tools/mtmd/", "conversion/", "licenses/", "LICENSE")


def unzip(src: Path, dest: Path) -> int:
    n = 0
    with zipfile.ZipFile(src) as z:
        for m in z.infolist():
            if m.is_dir():
                continue
            # release zips are flat or have one top folder. either way everything lands directly in dest
            target = (dest / Path(m.filename).name).resolve()
            if dest.resolve() not in target.parents:
                raise SystemExit(f"refusing odd path in {src.name}: {m.filename}")
            target.write_bytes(z.read(m))
            n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-source", action="store_true")
    a = ap.parse_args()
    dest = ROOT / "runtime" / f"llama.cpp-{BUILD}"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ZIPS:
        z = DL / name
        if not z.is_file():
            print(f"missing {z}. run: python scripts/fetch_artifacts.py --group llama.cpp")
            return 1
        print(f"unpacked {unzip(z, dest)} files from {name}")
    if not (dest / "llama-server.exe").is_file():
        print("llama-server.exe isn't where it should be after unpacking")
        return 1
    if a.with_source:
        tgz = DL / f"llama.cpp-{BUILD}-src.tar.gz"
        if not tgz.is_file():
            print(f"missing {tgz}. run: python scripts/fetch_artifacts.py --group llama.cpp-src")
            return 1
        out = ROOT / "runtime" / f"llama.cpp-{BUILD}-src"
        out.mkdir(exist_ok=True)
        n = 0
        with tarfile.open(tgz) as t:
            for m in t:
                rel = m.name.split("/", 1)[1] if "/" in m.name else ""
                if m.isfile() and rel and rel.startswith(SRC_KEEP):
                    m.name = rel
                    t.extract(m, out, filter="data")
                    n += 1
        print(f"unpacked {n} source files for the converter")
    return 0


if __name__ == "__main__":
    sys.exit(main())
