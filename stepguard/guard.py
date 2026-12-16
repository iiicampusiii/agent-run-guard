"""Contain every step of an agent run.

The guard wraps a single step (a model call or a tool call) with:
  * a hard deadline, so a silent stall cannot run forever;
  * classification of failures, so a malformed tool call becomes a recoverable
    observation instead of an exception that aborts the loop;
  * rejection of empty and truncated/partial results, so they never reach the
    model as if they were data;
  * a JSONL journal and checkpoints, so completed work survives a restart and
    resume() returns the last non-terminal checkpoint.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

__all__ = [
    "Observation",
    "RunGuard",
    "StepError",
    "ToolCallError",
    "EmptyObservation",
    "PartialJSON",
    "Stalled",
]


class StepError(Exception):
    """Base class for step-level failures."""

    kind = "step_error"


class ToolCallError(StepError):
    kind = "tool_call_error"


class EmptyObservation(StepError):
    kind = "empty_observation"


class PartialJSON(StepError):
    kind = "partial_json"


class Stalled(StepError):
    kind = "stalled"


@dataclass
class Observation:
    """Result of one guarded step.

    ok=True carries a value. ok=False carries a machine-readable kind and an
    error; recoverable=True means the loop can feed this back and try again.
    """

    ok: bool
    value: Any = None
    error: str | None = None
    kind: str | None = None
    recoverable: bool = True

    @property
    def content(self) -> str:
        """Text to hand back to the model."""
        if self.ok:
            if isinstance(self.value, str):
                return self.value
            return json.dumps(self.value, ensure_ascii=False, default=str)
        return (
            f"ERROR [{self.kind}]: {self.error}\n"
            "This step is recoverable. Retry with a valid call."
        )


class RunGuard:
    def __init__(
        self,
        workdir: str,
        step_timeout: float = 20.0,
        total_timeout: float = 600.0,
        max_steps: int = 50,
    ) -> None:
        self.workdir = os.path.abspath(workdir)
        os.makedirs(self.workdir, exist_ok=True)
        self.journal = os.path.join(self.workdir, "journal.jsonl")
        self.step_timeout = float(step_timeout)
        self.total_timeout = float(total_timeout)
        self.max_steps = int(max_steps)
        self.run_id = uuid.uuid4().hex[:12]
        self.started = time.time()
        self._lock = threading.Lock()
        self.step_count = 0
        self.recovered = 0
        self.stalled = False
        self.log: list[dict] = []

    # ---------------------------------------------------------------- journal
    def _append(self, entry: dict) -> None:
        entry = dict(entry)
        entry.setdefault("ts", time.time())
        with self._lock:
            with open(self.journal, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def _journal_step(self, name: str, ok: bool, kind: str, error: str | None = None) -> None:
        self.step_count += 1
        self._append({"type": "step", "name": name, "ok": ok, "kind": kind, "error": error})
        self.log.append({"name": name, "ok": ok, "kind": kind, "error": error})

    def begin(self, goal: str) -> None:
        self._append({"type": "start", "goal": goal})

    def commit(self, state: dict, terminal: bool = False) -> None:
        self._append(
            {"type": "checkpoint", "state": dict(state), "steps": self.step_count, "terminal": bool(terminal)}
        )

    def resume(self) -> dict | None:
        """Return the last NON-terminal checkpoint state, or None."""
        last = None
        if not os.path.exists(self.journal):
            return None
        with open(self.journal, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("type") == "checkpoint" and not entry.get("terminal"):
                    last = entry.get("state")
        return last

    # ------------------------------------------------------------------- steps
    def _expired(self) -> bool:
        return (time.time() - self.started) > self.total_timeout

    def step(
        self,
        name: str,
        fn: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> Observation:
        if self._expired():
            self.stalled = True
            self._journal_step(name, False, "stalled", "total deadline exceeded")
            return Observation(
                ok=False,
                error="total deadline exceeded",
                kind="stalled",
                recoverable=False,
            )

        box: dict = {}

        def runner() -> None:
            try:
                box["value"] = fn(*args, **kwargs)
                box["ok"] = True
            except Exception as exc:  # noqa: BLE001 - classified and returned
                box["ok"] = False
                box["error"] = f"{type(exc).__name__}: {exc}"

        worker = threading.Thread(target=runner, daemon=True)
        worker.start()
        worker.join(max(0.0, self.step_timeout))

        if worker.is_alive():
            self.stalled = True
            obs = Observation(
                ok=False,
                error=f"step exceeded {self.step_timeout:g}s",
                kind="stalled",
                recoverable=False,
            )
            self._journal_step(name, False, "stalled", obs.error)
            return obs

        if box.get("ok"):
            value = box.get("value")
            if value is None or (isinstance(value, str) and not value.strip()):
                obs = Observation(ok=False, error="observation was empty", kind="empty_observation")
            elif isinstance(value, str) and value.lstrip()[:1] in "{[":
                try:
                    json.loads(value)
                except json.JSONDecodeError as exc:
                    obs = Observation(
                        ok=False,
                        error=f"truncated or invalid JSON: {exc}",
                        kind="partial_json",
                    )
                else:
                    obs = Observation(ok=True, value=value)
            else:
                obs = Observation(ok=True, value=value)
        else:
            obs = Observation(
                ok=False,
                error=box.get("error") or "unknown error",
                kind="tool_call_error",
                recoverable=True,
            )

        self.step_count += 1
        self._append(
            {
                "type": "step",
                "name": name,
                "ok": obs.ok,
                "kind": obs.kind,
                "error": obs.error,
            }
        )
        self.log.append({"name": name, "ok": obs.ok, "kind": obs.kind, "error": obs.error})
        if not obs.ok and obs.recoverable:
            self.recovered += 1
        return obs

    def call(self, name: str, fn: Callable[..., Any], args: dict | None = None) -> Observation:
        """Run a tool with arbitrary argument keys.

        Args are captured in a closure, not splatted into step()'s parameters, so a
        tool argument named "name", "fn" or "self" cannot collide with the guard API.
        """
        boxed = dict(args or {})
        return self.step(name, lambda: fn(**boxed))

    def reject(
        self,
        name: str,
        kind: str,
        error: str,
    ) -> Observation:
        """Record a loop-level rejection as a journaled, counted step."""
        self.step_count += 1
        self.recovered += 1
        self._append({"type": "step", "name": name, "ok": False, "kind": kind, "error": error})
        self.log.append({"name": name, "ok": False, "kind": kind, "error": error})
        return Observation(ok=False, error=error, kind=kind, recoverable=True)

    # ------------------------------------------------------------------ report
    def report(self) -> str:
        lines = [
            "# Run report",
            "",
            f"- run: `{self.run_id}`",
            f"- steps: {self.step_count}",
            f"- recovered: {self.recovered}",
            f"- stalled: {'yes' if self.stalled else 'no'}",
            f"- elapsed: {time.time() - self.started:.2f}s",
            "",
            "| step | ok | kind |",
            "| --- | --- | --- |",
        ]
        for row in self.log:
            lines.append(
                f"| {row['name']} | {'yes' if row['ok'] else 'no'} | {row.get('kind') or 'ok'} |"
            )
        lines.append("")
        state = self.resume()
        if state is not None:
            lines.append(f"- last checkpoint: `{json.dumps(state, ensure_ascii=False, default=str)[:200]}`")
        else:
            lines.append("- last checkpoint: none")
        return "\n".join(lines) + "\n"