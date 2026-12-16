# CONTRIBUTING

## Rules

- Keep the package standard-library only. No new runtime dependencies.
- Every behavior needs a test that fails before the fix and passes after.
- Do not add network calls, telemetry or paid services at runtime.
- Keep errors machine-readable: a stable `kind` string and a human-readable `error`.
- Update `evidence/PAIN.md` and `evidence/DESIGN.md` when changing the problem statement or the limits.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m stepguard
```

Both must pass before a pull request.

## Pull requests

- One logical change per pull request.
- Include the failing-first output when fixing a bug.
- Do not commit credentials, tokens or local paths.
- English only in code, docs, tests and commit messages.