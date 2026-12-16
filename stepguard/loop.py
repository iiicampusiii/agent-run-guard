"""A minimal tool-calling loop that uses RunGuard.

The loop is deliberately small so the guard, not the framework, owns failure
containment: every model call and every tool call passes through a guarded step,
and every failed tool result comes back as text the model can recover from.
"""

from __future__ import annotations

from typing import Any, Callable

from .guard import Observation, RunGuard

SYSTEM = "You are a tool-calling assistant. Answer with a final message or tool calls."


def run_agent(
    goal: str,
    model: Callable[[list], dict],
    tools: dict[str, Callable[..., Any]],
    guard: RunGuard,
    max_steps: int = 25,
    step_timeout: float | None = None,
) -> dict:
    """Run one agent goal.

    model(messages) -> {"content": str, "tool_calls": [{"id","name","args"}]}
    tools: name -> callable. Returns a summary dict with ok/final/recovered/stalled.
    """
    if step_timeout is not None:
        guard.step_timeout = float(step_timeout)

    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": goal},
    ]
    recovered = 0

    for index in range(max_steps):
        response = guard.step("model", model, messages)
        if not response.ok:
            guard.commit({"error": response.error, "kind": response.kind})
            return {
                "ok": False,
                "final": None,
                "recovered": recovered,
                "stalled": response.kind == "stalled",
                "steps": index,
            }

        data = response.value or {}
        calls = data.get("tool_calls") or []
        if not calls:
            answer = data.get("content") or ""
            guard.commit({"answer": answer})
            return {
                "ok": True,
                "final": answer,
                "recovered": recovered,
                "stalled": False,
                "steps": index + 1,
            }

        for call in calls:
            name = call.get("name")
            fn = tools.get(name)
            if fn is None:
                observation = Observation(
                    ok=False,
                    error=f"unknown tool: {name}",
                    kind="unknown_tool",
                )
            else:
                observation = guard.step(
                    f"tool:{name}",
                    fn,
                    **(call.get("args") or {}),
                )
            if not observation.ok and observation.recoverable:
                recovered += 1
            if not observation.ok and not observation.recoverable:
                guard.commit({"error": observation.error, "kind": observation.kind})
                return {
                    "ok": False,
                    "final": None,
                    "recovered": recovered,
                    "stalled": observation.kind == "stalled",
                    "steps": index + 1,
                }
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "content": observation.content,
                }
            )

        guard.commit({"step": index, "tools": [c.get("name") for c in calls]})

    guard.commit({"error": "max_steps exceeded"})
    return {
        "ok": False,
        "final": None,
        "recovered": recovered,
        "stalled": False,
        "steps": max_steps,
    }