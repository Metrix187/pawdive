# SPDX-License-Identifier: Apache-2.0
"""shared fixtures. nothing in this suite is allowed to skip: if the gpu, the model files or the
desktop aren't there, the test that needs them fails loudly. a skipped check is not a passed check.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pawdive.bench.common import ART, stamp, write_json  # noqa: E402
from pawdive.config import load_config  # noqa: E402


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def provider(cfg):
    """the real local model on the real gpu. loaded once for the whole run."""
    from pawdive.runtime import build_provider
    p = build_provider(cfg)
    assert p.is_fake is False
    yield p
    p.close()


@pytest.fixture(scope="module")
def rig(cfg, tmp_path_factory):
    """real controller + real fixture window, no model. accessible-path tests use this."""
    from pawdive.bench.harness import Rig
    r = Rig(cfg, None, log_path=tmp_path_factory.mktemp("log") / "events.jsonl")
    r.use("dev0")
    yield r
    r.close()


@pytest.fixture(scope="module")
def mrig(cfg, provider, tmp_path_factory):
    """same, with the real model plugged in. the provider outlives the rig, so shutdown must not close it."""
    from pawdive.bench.harness import Rig
    r = Rig(cfg, provider, log_path=tmp_path_factory.mktemp("log") / "events.jsonl")
    r.use("dev0")
    yield r
    r.ctl.provider = None
    r.close()
    time.sleep(0.3)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """leave a stamped record of this run next to the junit file, so verify-release can tell a full
    green run on the current code from a partial or stale one."""
    st = terminalreporter.stats
    n = lambda k: len([r for r in st.get(k, []) if getattr(r, "when", "call") in ("call", "setup", "teardown")])  # noqa: E731
    passed = len([r for r in st.get("passed", []) if r.when == "call"])
    args = [a for a in config.invocation_params.args if not str(a).startswith("--junitxml")]
    narrowed = bool(config.getoption("keyword") or config.getoption("markexpr") or len(st.get("deselected", []))
                    or any(not str(a).startswith("-") for a in args))
    write_json(ART / "tests" / "run.json", {
        **stamp("tests", load_config(), "hardware-measured"),
        "exitstatus": int(exitstatus), "passed": passed, "failed": n("failed"), "errors": n("error"),
        "skipped": n("skipped"), "xfailed": n("xfailed"), "xpassed": n("xpassed"), "deselected": len(st.get("deselected", [])),
        "whole_suite": not narrowed, "args": [str(a) for a in args],
        "note": "integration tests here use real SendInput against the fixture window and the real local model on the gpu",
    })
