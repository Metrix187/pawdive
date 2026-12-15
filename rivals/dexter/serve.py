# SPDX-License-Identifier: Apache-2.0
"""starts steelman's own server on loopback, from the weights already sitting in models/.

their cli always goes through snapshot_download. this skips that so a bench run needs no network
at all and can't quietly pick up a different revision than the one that was hashed.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from dexter_server.config import LOG_FORMAT  # noqa: E402
from dexter_server.runner import require_model_dir  # noqa: E402
from dexter_server.server import load_runner, serve_until_stopped  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--device", default="cuda:0")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format=LOG_FORMAT, force=True)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    runner = load_runner(require_model_dir(Path(a.model_dir)), a.device)
    logging.getLogger("dexter_server").info("loaded the model on %s", a.device)
    asyncio.run(serve_until_stopped(runner, None, "127.0.0.1", a.port))


if __name__ == "__main__":
    main()
