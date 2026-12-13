# Frontier Research Skills 1.0.0-rc.1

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
