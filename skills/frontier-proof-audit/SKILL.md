---
name: frontier-proof-audit
description: >-
  Audit a specified mathematical or theoretical claim, proof, reduction,
  or theorem application for correctness and exact scope. Use for requested
  proof reviews and substantive candidate-result audits, not routine
  summaries, general research planning, or standalone certificate execution.
license: CC-BY-4.0
---

# Frontier Proof Audit

Follow the current request and applicable project instructions, including
`CLAUDE.md` or `AGENTS.md` where present. Respect review scope, read-only limits and file
ownership. Audit the argument, not its acceptance label.

## Recover the statement and dependencies

Write down the exact statement, quantifiers, mathematical objects, parameter
domain, normalization, boundary conventions and claimed consequence. Identify
the decisive implications and the dependencies they use.

Compare the claimed statement with the original question and say which reading
it answers: whether it concerns one object or all of them, whether it shows
that something can happen or that it must, and in which order its quantifiers
come. A result the project lists as not counting does not settle the target.
For a claim tied to a sourced conjecture, compare the working statement with
the reference version; do not silently approve a proof of a changed target.

Reuse recorded audits when the relevant argument, certificate, assumptions
and domain match. Reopen missing evidence, a changed dependency or a concrete
objection; review affected steps and downstream conclusions. An unrelated
repository change alone does not invalidate an audit.

An author invoking this skill performs self-review. Independent audit needs
a separate reviewer: identify the version reviewed, what was independently
reconstructed, and which prior arguments or verdicts the reviewer had seen.
When feasible, examine the statement and likely failure modes before reading
favorable verdicts. Do not imply independence when no separate reviewer was
available. Request review through the designated coordinator when there is
one; otherwise the main session may use isolated agents, within its
authorization.

## Check the decisive implications

Reconstruct vulnerable steps from definitions where useful. Check that
operations preserve admissibility and that every intermediate theorem gives
the direction and strength actually needed. Look for circular reasoning,
including hidden use of an unproved equivalent of the original target.

Compare what the argument establishes with what is claimed. State the
conclusion the steps actually reach, with the hypotheses they actually use,
before rereading the claimed statement; when a blind read-back of the argument
is available, compare it as well. Locate where each hypothesis of the claim
enters. An unused hypothesis means either that the result holds more generally,
to be tested against known counterexamples and barriers since an unexpectedly
strong conclusion often signals an error, or that the argument has a gap where
the hypothesis should have entered. Check also for content hidden in the
hypotheses: an assumption that already implies the conclusion or most of it, a
definition that makes the claim trivial or empty, or a domain restricted until
the statement says little.

For a claimed resolution of a long-standing problem, first ask what new
ingredient the argument contributes, and whether the same steps would also
prove a known false strengthening or a statement excluded by a known barrier.
Such a test often locates the error faster than line-by-line reading.

Check changes of variables, normalization factors, divisions, singular and
boundary cases, limiting arguments and exchanges of operations when used.
Check that each constant or choice is made in the order the quantifiers allow,
that each identity's standing assumptions hold where it is used, that each
cited theorem has the form needed (pointwise or uniform, on average or for
every instance, almost surely or in probability), and that constants hidden in
O-terms are as uniform as claimed. Test a general lemma beyond the first
nontrivial case, where special structure no longer helps. For matrix arguments, inspect inverse domains, range compatibility and kernel
terms. For iterative arguments, ensure hypotheses remain valid after each
update. Focus on hazards present in the proof rather than imposing an
irrelevant checklist.

For a theorem transfer, verify the source version, precise theorem or proof
location, hypotheses and conventions. Separate direct application from an
adaptation requiring a new lemma. Inspect the proof steps on which that
adaptation relies; citation alone does not justify changed assumptions.

Compare universal claims with applicable recorded obstructions. Restricted
results need only cover their hypotheses, with exclusions stated. A relaxation
may admit objects outside the original class; a failed stronger condition or
auxiliary quantity does not by itself disprove the original assertion.

For a proposed counterexample, check original admissibility and reconstruct
the original target violation. For a computational proof, check the reduction,
certificate semantics and coverage as well as the computed output. Arrange
targeted exact reconstruction when it addresses a material risk; do not
automatically rerun unchanged historical suites.

## Give an actionable verdict

Identify material defects and unsupported implications with precise locations,
derivations or counterexamples. Prioritize decisive defects over presentation.
When feasible, state the correct restricted conclusion or smallest remaining
lemma. Do not silently repair a claim and approve its original wording.

Use project classifications where defined. Otherwise distinguish [PROVED],
[CONDITIONAL], [COMPUTATIONALLY VERIFIED], [CONJECTURAL], [DISPROVED] and
[FAILED APPROACH], always with exact scope and evidence. A failed proof does
not make its theorem [DISPROVED]; “no gap found” is a review outcome, not a
stronger guarantee than the actual work supports. [PROVED] means a complete
argument in the stated domain, possibly through a sound reduction and complete
certificate; state the review coverage with it.

Report the audited version and inputs, findings, inherited dependencies,
computations actually checked and unresolved obligations. Bind the verdict to
the exact statement version, proof and premise versions audited. When the
project records dependencies, list the uses affected by a defect you found. Keep disagreements
and superseding corrections visible. For a general resolution, freeze the
complete proof or counterexample and seek independent adversarial review;
report any unavailable review as a limitation. Several favorable verdicts or
repeated calculations do not replace a mathematical argument.

Unless the brief requires another format, end with one `VERDICT` line per
audited part. Use the part name from the brief and a JSON object on one
line. An audit that depends on a missing lemma might end as follows.

```text
VERDICT {"part":"Lemma 2","verdict":"CONDITIONAL","worst_defect":"repairable"}
```

Use the classification above or the project's classification for the
argument as received. Set `worst_defect` to `none`, `presentation`,
`repairable` or `fatal`. A value of `none` means you found no defect in
the steps you actually checked. Preserve the scope, evidence and limitations
in the report. If the summary and report disagree, resolve the discrepancy
before relying on the verdict.

Adapted from the mathematical research workflows credited in the
distribution’s ATTRIBUTION.md. Distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
without warranty or endorsement.
