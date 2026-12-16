# SPDX-License-Identifier: Apache-2.0
"""explicit setup-time downloader. nothing in the app calls this on launch.

reads config/artifacts.lock.json, pulls each file anonymously over https
(no hf token, no account), resumes partials and checks sha256 where upstream
gives us one. stdlib only so it runs before the venv has anything in it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "config" / "artifacts.lock.json"
CHUNK = 1 << 20


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(CHUNK * 4)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def fetch(url: str, dest: Path, size: int | None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, 6):
        have = part.stat().st_size if part.exists() else 0
        if size and have == size:
            break
        req = urllib.request.Request(url, headers={"User-Agent": "pawdive-setup"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                # server ignored the range, start over rather than append garbage
                mode = "ab" if (have and r.status == 206) else "wb"
                if mode == "wb":
                    have = 0
                last = time.monotonic()
                with part.open(mode) as f:
                    while True:
                        b = r.read(CHUNK)
                        if not b:
                            break
                        f.write(b)
                        have += len(b)
                        if time.monotonic() - last > 15:
                            last = time.monotonic()
                            pct = f"{100 * have / size:.0f}%" if size else "?"
                            print(f"    {dest.name}: {have / 1e6:.0f} MB ({pct})", flush=True)
            if not size or have == size:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            print(f"    attempt {attempt} hiccup: {e}", flush=True)
            time.sleep(3 * attempt)
    else:
        raise RuntimeError(f"gave up on {url}")
    part.replace(dest)


def main() -> int:
    ap = argparse.ArgumentParser(description="download pinned PawDive artifacts (explicit setup step)")
    ap.add_argument("--group", action="append", help="only these groups (repeatable). default: list and exit")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--match", help="only files whose name contains this")
    ap.add_argument("--dest", action="append", help="only the file that lands at this path (repeatable)")
    ap.add_argument("--verify-only", action="store_true", help="hash what's on disk, download nothing")
    args = ap.parse_args()

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    arts = lock["artifacts"]
    groups: dict[str, list[dict]] = {}
    for a in arts:
        groups.setdefault(a["group"], []).append(a)

    if not (args.all or args.group or args.verify_only):
        print("groups you can fetch (nothing downloaded yet):\n")
        for g, items in groups.items():
            tot = sum(i["size"] or 0 for i in items)
            print(f"  {g:16s} {tot / 1e9:6.2f} GB  license: {items[0]['license']}  ({items[0]['repo']}@{items[0]['revision'][:12]})")
        print("\nrun with --group <name> (repeatable) or --all")
        return 0

    todo = arts if (args.all or args.verify_only and not args.group) else [a for a in arts if a["group"] in (args.group or [])]
    if args.match:
        todo = [a for a in todo if args.match in a["file"]]
    if args.dest:
        todo = [a for a in todo if a["dest"] in args.dest]
        if len(todo) != len(set(args.dest)):
            print("some of those paths aren't in the lock file")
            return 1
    bad = 0
    for a in todo:
        dest = ROOT / a["dest"]
        ok_size = dest.exists() and (a["size"] is None or dest.stat().st_size == a["size"])
        if not ok_size:
            if args.verify_only:
                print(f"MISSING  {a['dest']}")
                bad += 1
                continue
            sz = f"{a['size'] / 1e6:.0f} MB" if a["size"] else "size unknown"
            print(f"fetching {a['dest']} ({sz}, {a['license']})", flush=True)
            fetch(a["url"], dest, a["size"])
        if a.get("sha256"):
            got = sha256_of(dest)
            if got != a["sha256"]:
                print(f"HASH MISMATCH {a['dest']}: got {got}, wanted {a['sha256']}")
                bad += 1
                continue
        print(f"ok       {a['dest']}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
