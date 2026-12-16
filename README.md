# agent-run-guard

Contain every step of an agent run: per-step deadlines, recoverable tool errors, empty and partial result rejection, checkpoints and resume.

One malformed tool call or one empty/partial result should not destroy the run, and a silent step should not run forever. This package puts a boundary around every step and decides what the loop does next.

![agent-run-guard architecture](docs/architecture.svg)

## Problem

Agent loops treat steps as all-or-nothing. In the wild this shows up as:

- a single schema-invalid tool call destroying the whole run, including completed work ([n8n #37916](https://github.com/n8n-io/n8n/issues/37916));
- an agent exiting after one call because `invalid_tool_calls` was never routed to a `ToolMessage` ([langchain #33504](https://github.com/langchain-ai/langchain/issues/33504));
- a phased model response being concatenated and rejected as invalid JSON ([langchain #36290](https://github.com/langchain-ai/langchain/issues/36290));
- an empty observation being passed to the model even though the tool succeeded ([n8n #38870](https://github.com/n8n-io/n8n/issues/38870));
- a run stuck for 5-20 minutes with zero progress and no signal ([claude-code #26224](https://github.com/anthropics/claude-code/issues/26224)).

The details are in [`evidence/PAIN.md`](evidence/PAIN.md) with URLs, comment counts and dates.

## What it does

- **Per-step deadline** — every model call and tool call gets a hard deadline. A step that misses it is marked `stalled`, is not recoverable, and stops the loop with a report.
- **Failure classification** — a tool exception becomes `tool_call_error`, `recoverable=True`, so the loop can feed a structured error back and let the model correct the call.
- **Empty-result rejection** — `None` or a blank string becomes `empty_observation` instead of being passed as data.
- **Partial-result rejection** — a string starting with `{` or `[` that does not parse as JSON becomes `partial_json`.
- **Journal and checkpoints** — every step and explicit checkpoint is appended to a JSONL journal; `resume()` returns the last committed state.
- **Triage report** — a markdown report of every step, its kind, recovery count and last checkpoint.

## What it does NOT do

- It does not patch LangChain, n8n or Claude Code internals. It wraps a step function or a small loop of your own.
- It cannot forcibly kill a thread in-process. The loop stops on time and marks the step stalled; the worker is a daemon thread and may linger. For a hard kill, run the agent as a child process and terminate it on the same deadline.
- It is not an agent framework: no memory, retrieval, routing or model selection.
- It does not undo a tool side effect that already happened before the failure. It observes and reports the outcome.

## Install

Python 3.10+. Standard library only; no dependencies.

```bash
pip install -e .
# or run from a checkout
python3 -m stepguard
```

## Quickstart

```python
from stepguard import RunGuard, run_agent

calls = {"n": 0}

def model(messages):
    calls["n"] += 1
    if calls["n"] == 1:
        return {"content": "", "tool_calls": [
            {"id": "1", "name": "add", "args": {"a": 1, "b": "x"}}
        ]}
    return {"content": "Recovered: the tool rejected the bad argument.", "tool_calls": []}

def add(a, b):
    return a + b

guard = RunGuard("runs/demo", step_timeout=20, total_timeout=600)
guard.begin("add 1 and x")
result = run_agent("add 1 and x", model, {"add": add}, guard)

print(result)
# {'ok': True, 'final': 'Recovered: the tool rejected the bad argument.',
#  'recovered': 1, 'stalled': False, 'steps': 2}
print(guard.report())
```

The first call sends a bad argument; the tool raises; the guard turns it into a recoverable observation; the loop calls the model again and completes. Without the guard, that first tool error would end the run.

Run the three deterministic scenarios (recover, stall, resume):

```bash
python3 -m stepguard
```

## How it works

```
model call --+
             +--> RunGuard.step --> deadline? -- yes --> stalled (stop + report)
tool call --+          |
                          +--> runs step in a daemon thread with a join timeout
                                        |
                          +-------------+--------------+
                          |                            |                      
                    ok/returned                    exception or timeout
                          |                            |
                  empty/partial?                 classify kind
                          |                            |
                     accept                    recoverable observation
                                                        |
                                                    feed back to model
```

Every step is appended to `journal.jsonl`. Call `guard.commit(state)` after meaningful work and `guard.resume()` to restore the last checkpoint after a restart.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The suite covers eleven properties: successful pass-through, recoverable tool error (including a message that mentions JSON), empty rejection, partial JSON rejection, step deadline, stalled model call, loop recovery, loop stall stop, checkpoint resume (including after a terminal failure), max-steps, and the report. The recorded run is in [`evidence/tests.txt`](evidence/tests.txt); the pre-implementation red run is in [`evidence/tests-red.txt`](evidence/tests-red.txt).

## License

MIT. See [LICENSE](LICENSE).

iiicamposiii