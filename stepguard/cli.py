"""Command line entry point: runs the three deterministic scenarios."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time

from .guard import RunGuard
from .loop import run_agent


def demo_recover() -> dict:
    calls = {"n": 0}

    def model(messages):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "content": "",
                "tool_calls": [{"id": "1", "name": "add", "args": {"a": 1, "b": "x"}}],
            }
        return {"content": "Recovered: the tool rejected the bad argument.", "tool_calls": []}

    def add(a, b):
        return a + b

    work = tempfile.mkdtemp(prefix="sg-recover-")
    try:
        guard = RunGuard(work, step_timeout=3.0, total_timeout=20.0)
        guard.begin("add 1 and x")
        return run_agent("add 1 and x", model, {"add": add}, guard)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def demo_stall() -> dict:
    def model(messages):
        return {"content": "", "tool_calls": [{"id": "1", "name": "slow", "args": {}}]}

    def slow():
        time.sleep(5)

    work = tempfile.mkdtemp(prefix="sg-stall-")
    try:
        guard = RunGuard(work, step_timeout=0.3, total_timeout=20.0)
        guard.begin("wait")
        return run_agent("wait", model, {"slow": slow}, guard)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def demo_resume() -> dict:
    work = tempfile.mkdtemp(prefix="sg-resume-")
    try:
        first = RunGuard(work, step_timeout=3.0, total_timeout=20.0)
        first.begin("build report")
        first.step("fetch", lambda: {"rows": 3})
        first.commit({"stage": "fetched", "rows": 3})

        second = RunGuard(work)
        state = second.resume()
        return {"state": state, "ok": bool(state and state.get("stage") == "fetched")}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(prog="stepguard")
    parser.add_argument("scenario", nargs="?", default="all", choices=["all", "recover", "stall", "resume"])
    args = parser.parse_args()

    failures = []
    if args.scenario in ("all", "recover"):
        result = demo_recover()
        ok = result["ok"] and result["recovered"] == 1
        print(f"recover: ok={result['ok']} recovered={result['recovered']} final={result['final']!r}")
        if not ok:
            failures.append("recover scenario did not recover and complete")

    if args.scenario in ("all", "stall"):
        result = demo_stall()
        ok = (not result["ok"]) and result["stalled"]
        print(f"stall: ok={result['ok']} stalled={result['stalled']} steps={result['steps']}")
        if not ok:
            failures.append("stall scenario did not stop with a stalled marker")

    if args.scenario in ("all", "resume"):
        result = demo_resume()
        ok = result["ok"]
        print(f"resume: state={result['state']}")
        if not ok:
            failures.append("resume scenario did not restore the last checkpoint")

    if failures:
        print("FAILURES: " + " | ".join(failures))
        return 1
    print("ALL SCENARIOS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())