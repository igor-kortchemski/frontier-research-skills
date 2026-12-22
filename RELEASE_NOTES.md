# Frontier Research Skills

## 1.0.0-rc.2

- The optional Codex launcher keeps a worker's detailed report in `result.md`.
  The client's final message goes to `final_message.md` and supplies the
  report only when the worker left none. The fallback copy is private.
  The launcher flags symlinks and other nonregular report entries.
  Existing records need no migration.
- New and resumed workers disable apps, plugins and goals. Check the
  [CLI requirements](skills/frontier-orchestrator/references/workers.md#codex-cli)
  before upgrading. The coordinator checks outstanding attempts before
  closing a session.
- [Proof audits](skills/frontier-proof-audit/SKILL.md#give-an-actionable-verdict)
  now include a structured verdict for each part. The coordinator can
  compare two independent reviews and refer disputed steps for a third check.
- When using code or data from GitHub, record the exact commit and inspect
  the evidence behind the result.

All 253 offline tests passed on Linux with Python 3.14.4 and an empty
home directory. Codex CLI 0.179.0 reported the requested features disabled
in `features list`. The new flags were checked with `exec` and `exec resume`
in help mode. Worker runs and provider responses were simulated.

## 1.0.0-rc.1

This first public candidate includes three standalone mathematical skills
and an optional coordinator. Start with the [circle problem](examples/cyclic-marks/README.md)
to try proof tracking, exact enumeration, dependency queries and a repair
after a hypothesis changes.

- The checker tracks versioned premises, proof digests, computation hashes
  and integration decisions. It warns when an active or completed route
  still relies on an obsolete premise.
- Campaigns can run with a single investigator. Four optional Claude Code
  roles and separate worker helpers support delegated work.
- The example and tests run offline. The provider tests use simulations.
  Live accounts, remote inference, uploads and hosted projects are outside
  the test coverage.
