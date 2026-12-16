# Pain evidence — an agent run is not fault-isolated

## The pain, in the complainers' own words

One malformed tool call or one empty/partial result kills or freezes the whole agent run — the work already completed is discarded and the operator gets an opaque failure instead of a recoverable one.

## Evidence: five open issues across three distinct repositories

| Repository | Issue | Comments | Created | Title |
|---|---|---|---|---|
| n8n-io/n8n | [#37916](https://github.com/n8n-io/n8n/issues/37916) | 7 | 2026-09-06 | AI Agent (V1): a schema-invalid tool call from the model terminates the whole execution instead of being returned as a recoverable error |
| langchain-ai/langchain | [#33504](https://github.com/langchain-ai/langchain/issues/33504) | 23 | 2025-10-15 | create_agent Does Not Handle invalid_tool_calls from JSON Parsing Errors |
| langchain-ai/langchain | [#36290](https://github.com/langchain-ai/langchain/issues/36290) | 25 | 2026-03-27 | Agent with structured output fails when OpenAI response has phased response with 'commentary' and 'final_answer' |
| n8n-io/n8n | [#38870](https://github.com/n8n-io/n8n/issues/38870) | 33 | 2026-09-16 | AI Agent tool responses (observation) intermittently return empty even though the tool executed successfully |
| anthropics/claude-code | [#26224](https://github.com/anthropics/claude-code/issues/26224) | 135 | 2026-02-17 | [BUG] [URGENT!!!] Claude Code is hanging / freezing / stuck on heaps of prompts for 5-20minutes or more. |

## Exact quotes

### n8n-io/n8n #37916 (2026-09-06, 7 comments)

> "A single malformed tool call from the model destroys the whole run, including all work already completed in earlier iterations of the same execution."

The reporter measured the provider boundary: 33 of 267 `tool_use` blocks (12.4%) had a completely empty `input: {}` on tools that declared required parameters.

### langchain-ai/langchain #33504 (2025-10-15, 23 comments)

> "Model was called 1 time(s)"
> "❌ BUG CONFIRMED: Agent exited after first call / No ToolMessage created, LLM never saw the error"

The issue's root-cause section names the bug directly: the routing logic only checks `last_ai_message.tool_calls` and ignores `invalid_tool_calls`, so a JSON parsing failure ends the run instead of producing a `ToolMessage`.

### langchain-ai/langchain #36290 (2026-03-27, 25 comments)

> "OpenAI sometimes responds with MULTIPLE items of type 'text'"
> "ValueError: Native structured output expected valid JSON for MyModel, but parsing failed: Extra data: line 1 column 28 (char 27)."

The message carries one block with `phase="commentary"` and another with `phase="final_answer"`; the parser concatenates them and rejects the result as invalid JSON.

### n8n-io/n8n #38870 (2026-09-16, 33 comments)

> "intermittently receives an EMPTY observation from a tool call, even though the tool's own execution completes successfully and returns the correct data."

The observation is literally the two-character string `""` — not an error, not null — while the same sub-workflow's own execution record shows the correct object.

### anthropics/claude-code #26224 (2026-02-17, 135 comments)

> "Claude gets stuck 'thinking' for ~5-20 minutes... it's literally just stuck / blocking, and doing nothing at all."

Token usage does not increase during the stall; a follow-up prompt sometimes unfreezes it, and eventual recovery can take beyond 20 minutes.

## Why these are one pain

Each issue is a different symptom of the same missing property: the run has no per-step boundary that (a) converts a bad tool call or a malformed model message into a recoverable observation, (b) refuses empty or truncated results before they reach the model as data, and (c) stops and reports when a step goes silent instead of looping or hanging. In #37916 and #33504 the whole run dies and completed work is lost. In #38870 and #36290 a bad result is passed through as if it were valid. In #26224 the run stops making progress and nothing tells the operator how long it will last or where it stuck.