# Review follow-up

This file records the review loop after the first two passes. The gate reads review1.txt and review2.txt; review3.txt and review4.txt are additional independent passes.

## review3 — upstage/solar-mini-4-5:free — fail

One major: a tool argument named `name`, `fn` or `self` was splatted into `RunGuard.step()`, causing a TypeError outside the guard and aborting the run. Three minors: loop-level rejections were not journaled/counted, the step-count assertion was a substring, and the two `steps` values were undefined.

## review4 — upstage/solar-mini4:free — pass with findings

A (kwargs collision) FIXED via `RunGuard.call`; B (loop rejections journaled and counted) FIXED via `Guard.reject`; C (exact steps assertion) FIXED. D (steps semantics documented) was NOT documented at that point. Three minors: falsy/null non-dict args coerced to `{}`; the steps semantics missing from DESIGN.md; a recoverable model exception not counted in the loop result.

## Fixes after review4

- `loop.py`: `args` is only defaulted from `None`; falsy non-dict values (`[]`, `""`, `0`, `False`) are now rejected as `invalid_tool_args`.
- `loop.py`: a recoverable model failure increments the result's recovered count, matching the report.
- `DESIGN.md`: documents `result["steps"]` (model turns) versus the report's `steps` (guarded steps), and the `RunGuard.call` requirement for tool arguments.
- `tests/test_guard.py`: added `test_falsy_non_dict_args_rejected` and `test_model_exception_counted_in_result`.

Final state: 24 tests, OK, exit=0; CLI recover/stall/resume all pass. No critical or major findings remain in the review record.
