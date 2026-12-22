---
name: frontier-orchestrator
description: >-
  Coordinate a continuing mathematical research project with multiple proof
  strategies, versioned claims, independent reviews or computational evidence.
  Use to set up or resume a campaign, plan parallel investigations, reconcile
  results or check which arguments a changed premise affects. For one bounded
  question use the appropriate mathematical skill directly.
license: CC-BY-4.0
---

# Frontier Orchestrator

Follow the current request and the project's instructions. Respect planning,
read-only and file ownership limits. A designated coordinator maintains the
records and integrates results. If you are assigned one task, return your
findings to that coordinator.

Start with the current session and local files. No worker, network search,
account, upload, spend, commit or publication follows from loading this skill.
Use the [worker guide](references/workers.md) only for delegation within the
agreed scope. A single investigator can run every stage locally and record
where independent review is missing.

## Fix the target

1. Recover the exact source statement, quantifiers, domain, problem revision
   and any local changes. If two readings lead to different problems, identify
   which one the source supports. Ask the user about a consequential ambiguity
   that remains. Continue work common to both readings.
2. Record what would settle the problem, which partial outcomes would be
   useful, and what would leave the target untouched. For a universal claim,
   show how subcases would cover the whole domain. Identify boundaries where
   two estimates must meet with explicit constants and margins.
3. Establish what is known as of a stated date, including unverified source
   claims and barriers. Reuse an adequate survey. Follow
   [Frontier Research](../frontier-research/SKILL.md) for investigation and
   [route selection](../frontier-research/references/frontier-and-routes.md)
   for a new question, a stall or a synthesis. When restricted to supplied
   sources, state that limit. Check the inherited lemmas on the critical path
   before building on them.
4. Choose the lightest record that makes the work resumable. A working note
   can hold the target, evidence, remaining gap and next experiment. Switch to
   the [research records](references/research-records.md) when multiple
   arguments share lemmas, competing versions arise or a restart is costly.
   Use an existing ledger where available. The checker expects the bundled
   schema and can only trace dependencies recorded in it.

## Plan a round of work

Name the precise missing implication. Ask what observation could distinguish
two proposed approaches. For example, try an equality case where a bound
loses information, a counterexample to a stronger lemma, or a representation
that preserves the obstruction. Keep the central decision with the coordinator.

For each task, specify the question, source locations, domain, versions of
usable premises, proposed mechanism, owned files, permitted checks, budget
and what to return. Name the result that would justify continuing. Separate
proof search, counterexample search and reconstruction when each could change
the decision. For a bounded task, agree on a stopping condition such as two
genuinely different failed attempts. Give sustained investigations an objective,
a budget and a review point of their own.

Record why a route was deferred and what evidence would reopen it. A useful
negative result identifies the first unsupported implication and a witness
or an experiment that could change the analysis.

## Collect and evaluate

Read the argument itself and verify the checks actually run. Preserve useful
partial work even if a process failed. Distinguish an operational interruption
from evidence against a mathematical approach. Resolve objections or leave the
claim unsettled. Integrate each returned attempt once and record the reason.

Use [Frontier Proof Audit](../frontier-proof-audit/SKILL.md) for the decisive
implications and [Frontier Exact Certificate](../frontier-exact-certificate/SKILL.md)
for computations. Keep a versioned statement, proof, premise list and review
coverage together. For a target, a claimed partial outcome or a heavily reused
lemma, apply the following checks.

1. Give a fresh reader the definitions and proof without the intended
   conclusion. Compare the conclusion they reconstruct, including unused
   assumptions, with the original target. Record discrepancies for the auditor.
2. Give a separate reviewer the frozen statement and argument, all necessary
   lemmas, sources, computations and domain conventions. Leave earlier verdicts
   and exploratory notes out of the packet. Ask what they reconstructed and
   what remains unchecked. Replay decisive computations and verify coverage.
3. Bind a complete independent review to the reviewed text with the checker's
   `digest` command. Recheck affected steps after a repair. Obtain fresh
   reconstruction after a material change or for the final resolution.
   If a separate reviewer is unavailable, label the work self-reviewed and
   keep a proposed resolution provisional.

A short internal lemma can remain self-reviewed until it becomes consequential.
Another model's agreement alone gives no independent reconstruction.

For a pivotal lemma, consider two independent reviews when authorized and
within budget. Choose reviewers who neither wrote nor repaired the argument.
Give them the same frozen material and named parts. Keep each report from
the other reviewer until both have returned. Compare the specific objections
and their evidence. If only one reviewer flags a gap, reconstruct the step or
ask a separate referee to check it. Keep the claim open until the objection
is resolved. Read the report for any missing, duplicate, malformed or
contradictory `VERDICT` line. Never infer approval from a missing verdict.

## Checkpoint and resume

Run the checker from the project root using the installed script path. With
a project-local Claude Code installation these commands apply.

```sh
checker=.claude/skills/frontier-orchestrator/scripts/check_records.py
python3 -B "$checker" --root research check
python3 -B "$checker" --root research summary
```

When a statement, domain or assumption changes, increase its version. Run
`affected` on its ID, reassess dependent proofs and mark any stale support.
Preserve the previous version and reason. A changed premise can leave
an independent proof usable.

At a milestone, review each route against the central obstacle. Record the
new evidence, useful failures, beliefs, uncovered region and best next
question in `STATUS.md` and `ideas.md` or in the working note. Reconcile
pending attempts and reservations before starting another round. Keep
operational records private. Give the user a short digest of what changed,
what remains open and where their input could change a decision.

To resume, reread the target, status, ideas, open questions, checker output
and local reservations. Reconcile changes since the previous checkpoint.
Treat unconfirmed work as still running. Reserve time to stop at the budget
limit. A background worker may end with the session that launched it. Before
closing that session, wait for workers to finish or cancel them within your
authorization. Check cleanup and record the last confirmed state of each
unfinished attempt in the handoff. Mark uncertain attempts for reconciliation.

Before presenting a resolution, look for a simpler proof, a smaller
certificate or an analytic replacement for a computation. Review material
simplifications as new arguments. If the problem remains open, give the
strongest supported conclusion, its scope and review status, the first
remaining gap and the next discriminating test.

Adapted from the orchestration workflows credited in ATTRIBUTION.md,
including [LeanAutoformalizationSkills](https://github.com/scottnarmstrong/LeanAutoformalizationSkills)
by Scott Armstrong, © 2026. Distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
without warranty or endorsement.
