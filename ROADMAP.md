# ROADMAP

## Shipped (0.1.0)

- Per-step deadline with a stalled outcome that stops the loop.
- Failure classification for tool errors, empty observations and partial JSON.
- JSONL journal, explicit checkpoints and `resume()`.
- Markdown triage report.
- Three deterministic CLI scenarios and a nine-test suite.

## Next

- Child-process mode with a hard kill on deadline (closes the in-process thread limitation).
- Optional structured checkpoint schema for common agent state shapes.
- A pluggable sink for the triage report (JSON, SIEM, webhook) with no network calls by default.
- More loop adapters documented for existing frameworks, without patching their internals.

## Explicitly not planned

- A model router, memory store or agent framework.
- Automatic retry with side-effect rollback; the package observes and reports, it does not pretend to undo effects.
- Any paid service or telemetry.