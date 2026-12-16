# SECURITY

## Scope

This package is a local runtime guard. It executes caller-provided callables and writes a journal under a caller-chosen directory. It does not fetch remote content, authenticate users or process untrusted input beyond serializing it.

## Reporting

Do not open a public issue for a vulnerability. Open a private security advisory or contact the maintainer directly.

## Hardening rules for users

- Run the guard with the same privileges as the agent, not more.
- Point the journal at a directory the agent owns; the journal can contain tool output.
- Treat journal contents as potentially sensitive and rotate or delete them when the run ends.
- The step deadline is cooperative. If a step can spawn child processes, use the child-process mode or supervise the process externally to get a hard kill.
- No credential is read, stored or transmitted by this package.