# DESIGN — agent-run-guard

## Problem

Agent loops treat every step as all-or-nothing. A malformed tool call, an empty observation, a truncated JSON result or a silent model stall either aborts the run and discards completed work, or is passed through as if it were valid, or runs until someone notices. The fix belongs at the run boundary: one place that decides what counts as a good step and what the loop should do next.

## What this does

1. **Per-step deadline.** Every model call and every tool call runs under a hard step deadline. A step that does not finish in time is recorded as `stalled` and is not recoverable; the loop stops and reports instead of spinning.
2. **Failure classification.** An exception from a tool becomes `tool_call_error` with a machine-readable kind and `recoverable=True`, so the loop can feed a structured error back to the model and let it correct the call.
3. **Empty-result rejection.** `None` or a blank string is never accepted as data; it becomes `empty_observation` (recoverable).
4. **Truncated-result rejection.** A string that starts with `{` or `[` and does not parse as JSON becomes `partial_json` (recoverable). A complete JSON string is accepted.
5. **Journal and checkpoints.** Every step — including a stalled one — and every explicit checkpoint is appended to a JSONL journal. Terminal failures are tagged, and `resume()` returns the last non-terminal checkpoint, so completed work is not discarded when a process dies or a run fails.
6. **Triage report.** A generated report lists each step, its ok/failed state, its kind, the total recovery count and the last non-terminal checkpoint.

## What it explicitly does NOT do

- It does not patch LangChain, n8n or Claude Code internals. It wraps a step function or a small loop of your own; a framework that swallows exceptions before your step runs is out of scope.
- It cannot forcibly kill a thread in-process. The step deadline stops the loop and marks the step stalled; the underlying worker is a daemon thread and may linger. For a hard kill, run the agent as a child process and terminate it on the same deadline.
- It does not add memory, retrieval, routing or model selection. It is a containment layer, not an agent framework.
- It does not guarantee that a tool's side effect did not happen before it failed. It guarantees the run observes and reports the outcome.

## Why the fix is honest

The reported failures are concrete and reproducible: an invalid tool call ends the run (#37916, #33504), an empty observation is treated as data (#38870), a phased response produces invalid JSON (#36290), and a silent stall runs for minutes with no signal (#26224). The guard addresses each mechanism at the step boundary and the tests demonstrate each property, including the failing-first run and a second review pass after fixes.

The demos use deterministic fake models and tools, so the behavior does not depend on any paid service or live model.

## Zero-cost constraint

Runtime cost is zero. The package is standard library only, makes no network calls, needs no API key and has no paid tier. The scenarios run offline.

## API

```python
from stepguard import RunGuard, run_agent

guard = RunGuard("runs/demo", step_timeout=20, total_timeout=600)
guard.begin("goal")

result = run_agent(
    goal,
    model=messages -> {"content": str, "tool_calls": [...]},
    tools={"name": callable},
    guard=guard,
)
# result: {"ok": bool, "final": str|None, "recovered": int,
#          "stalled": bool, "steps": int}

guard.commit({"stage": "after_fetch", "rows": 3})
state = guard.resume()   # last checkpoint state or None
print(guard.report())    # markdown triage
```

`Observation` exposes `ok`, `value`, `error`, `kind` and `recoverable`, plus `content` for the text handed back to the model.

## Limitations, stated up front

- In-process deadlines are cooperative: the loop stops on time, but a runaway thread cannot be killed from inside the same process.
- JSON detection is heuristic: a free-text answer that happens to start with `{` or `[` must still be valid JSON, otherwise it is rejected as partial. This is intentional for tool outputs.
- Checkpoints are caller-written. The guard does not infer state from tool effects.
- `result["steps"]` counts model turns; the report's `steps` counts guarded steps (model calls plus tool calls). They answer different questions and are not interchangeable.
- The low-level `RunGuard.step(name, fn, *args, **kwargs)` binds keyword arguments to its own parameters. Use `RunGuard.call(name, fn, args)` for tool arguments so keys like `name`, `fn` or `self` cannot collide.

## Files

- `stepguard/guard.py` — deadlines, classification, journal, checkpoints, report.
- `stepguard/loop.py` — minimal tool loop that feeds observations back.
- `stepguard/cli.py` — three deterministic scenarios (recover, stall, resume).
- `tests/test_guard.py` — one or more tests per property; the pre-implementation red run is `evidence/tests-red.txt`.