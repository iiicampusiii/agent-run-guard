# DESCRIPTION.md — release metadata

## About (repo description)

Contain every step of an agent run: per-step deadlines, recoverable tool errors, empty/partial result rejection, checkpoints and resume. Stdlib only, zero runtime cost.

## Topics

`agent-runtime` `tool-calling` `fault-tolerance` `checkpoints` `resilience` `python` `ai-agents`

## The pain this targets

An agent run dies or stalls on one bad step: a malformed tool call ends the run and discards completed work, an empty or truncated observation is passed off as data, and a silent model stall runs for minutes with no signal.

## Who it is for

Developers running their own tool-calling loop who need one place to contain failures, reject bad results and resume without losing completed work. It is not a framework replacement and does not patch vendor internals.

## Install

```bash
pip install -e .
```

Python 3.10+, no dependencies.

## Verify

```bash
python3 -m unittest discover -s tests -v
python3 -m stepguard
```