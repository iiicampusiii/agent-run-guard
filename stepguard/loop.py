"""A minimal tool-calling loop that uses RunGuard.

The loop is deliberately small so the guard, not the framework, owns failure
containment: every model call and every tool call passes through a guarded step,
every malformed model payload is classified instead of crashing, and every failed
tool result comes back as text the model can recover from.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from .guard import Observation, RunGuard

SYSTEM = "You are a tool-calling assistant. Answer with a final message or tool calls."


def _finish(
    guard: RunGuard,
    recovered: int,
    index: int,
    ok: bool,
    final: str | None,
    kind: str | None,
    stalled: bool = False,
) -> dict:
    kind = kind or "unknown"
    if not ok:
        guard.commit({"error": final or kind, "kind": kind}, terminal=True)
    return {
        "ok": ok,
        "final": final,
        "recovered": recovered,
        "stalled": stalled,
        "steps": index,
        "kind": None if ok else kind,
    }


def run_agent(
    goal: str,
    model: Callable[[list], dict],
    tools: dict[str, Callable[..., Any]],
    guard: RunGuard,
    max_steps: int | None = None,
    step_timeout: float | None = None,
) -> dict:
    """Run one agent goal.

    model(messages) -> {"content": str, "tool_calls": [{"id","name","args"}]}
    or a plain string final answer. tools: name -> callable. Returns a summary
    dict with ok/final/recovered/stalled/steps/kind.
    """
    if step_timeout is not None:
        guard.step_timeout = float(step_timeout)
    limit = int(max_steps or guard.max_steps)

    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": goal},
    ]
    recovered = 0
    empty_retries = 1

    for index in range(limit):
        response = guard.step("model", model, messages)
        if not response.ok:
            if response.recoverable:
                recovered += 1
            return _finish(guard, recovered, index, False, response.error, response.kind, response.kind == "stalled")

        data = response.value
        if isinstance(data, str):
            stripped = data.strip()
            if stripped[:1] in "{[":
                try:
                    data = json.loads(stripped)
                except json.JSONDecodeError:
                    return _finish(
                        guard, recovered, index, False, None, "invalid_model_response"
                    )
            else:
                data = {"content": data, "tool_calls": []}
        if not isinstance(data, dict):
            return _finish(guard, recovered, index, False, None, "invalid_model_response")

        content = data.get("content")
        calls = data.get("tool_calls")
        if not isinstance(calls, list):
            calls = []

        if not calls:
            if not isinstance(content, str) or not content.strip():
                if empty_retries > 0:
                    empty_retries -= 1
                    empty = Observation(
                        ok=False,
                        error="model answer was empty",
                        kind="empty_observation",
                    )
                    messages.append(
                        {"role": "tool", "tool_call_id": "", "content": empty.content}
                    )
                    continue
                return _finish(
                    guard, recovered, index, False, None, "empty_observation"
                )
            guard.commit({"answer": content})
            return {
                "ok": True,
                "final": content,
                "recovered": recovered,
                "stalled": False,
                "steps": index + 1,
                "kind": None,
            }

        for raw in calls:
            if not isinstance(raw, dict):
                observation = guard.reject(
                    "tool:<invalid>",
                    "invalid_tool_call",
                    "tool call must be an object",
                )
            else:
                name = raw.get("name")
                args = raw.get("args")
                if args is None:
                    args = {}
                if not isinstance(name, str) or not name:
                    observation = guard.reject(
                        "tool:<invalid>",
                        "invalid_tool_call",
                        "tool call name must be a non-empty string",
                    )
                elif not isinstance(args, dict) or not all(isinstance(k, str) for k in args):
                    observation = guard.reject(
                        f"tool:{name}",
                        "invalid_tool_args",
                        "tool arguments must be an object with string keys",
                    )
                else:
                    fn = tools.get(name)
                    if fn is None:
                        observation = guard.reject(
                            f"tool:{name}",
                            "unknown_tool",
                            f"unknown tool: {name}",
                        )
                    else:
                        observation = guard.call(f"tool:{name}", fn, args)
            if not observation.ok and observation.recoverable:
                recovered += 1
            if not observation.ok and not observation.recoverable:
                return _finish(
                    guard,
                    recovered,
                    index + 1,
                    False,
                    observation.error,
                    observation.kind,
                    stalled=observation.kind == "stalled",
                )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": raw.get("id", "") if isinstance(raw, dict) else "",
                    "content": observation.content,
                }
            )

        guard.commit({"step": index, "tools": [c.get("name") if isinstance(c, dict) else None for c in calls]})

    return _finish(guard, recovered, limit, False, None, "max_steps_exceeded")