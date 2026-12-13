---
name: frontier-exact-certificate
description: >-
  Construct or verify computational searches, exact identities, rigorous
  certificates, or candidate counterexamples in mathematical and theoretical
  research. Use when an assertion depends on computation or targeted
  computational falsification is requested, not unrelated code maintenance
  or purely conceptual discussion.
license: CC-BY-4.0
---

# Frontier Exact Certificate

Follow the current request and applicable project instructions, including
`CLAUDE.md` or `AGENTS.md` where present. Use existing verification machinery where suitable.
Inspect script side effects, respect read-only limits and file ownership,
and preserve historical inputs, outputs and interrupted-search evidence.

## Fix the assertion and semantics

Specify the original mathematical objects, admissibility conditions, exact
assertion, quantifiers, parameter domain and boundary conventions. Record
the dictionary to every normalized, substituted, relaxed or auxiliary
representation. Check the direction of implications and domains of introduced
factors, inverses or denominators.

Separate discovery searches, exact identities, finite classifications and
universal certificates. State what successful and unsuccessful computations
would establish before an expensive search. A search returning no witness
does not prove an unbounded claim.

## Explore economically and certify decisive claims

Use numerical exploration or modular arithmetic for discovery where useful.
Test implementations on small independently reconstructible controls.
Extend searches when they answer a structural question or complete a
justified finite classification, not merely to increase counts. For a
certificate meant for publication or formalization, prefer the smallest one
that proves the claim, and record its size.

Certify decisive conclusions with exact arithmetic, symbolic derivations,
rigorous interval bounds or another justified rigorous method. Distinguish
an exploratory output from a certificate and explain why the verifier's
acceptance implies the mathematical conclusion.

For polynomial identities, compare the complete expression, including
unexpected coefficients. For interpolation, justify degree bounds, basis,
determining evaluations and denominator clearing. Modular evidence requires
a justified reconstruction or deterministic identity argument to prove an
identity over the claimed characteristic and domain.

When using SOS, Gram or inequality certificates, verify exact reconstruction,
multiplier conditions on the claimed domain, and the required property of
every matrix or factor. Judge the complete certificate, not individual monomial
signs; any coefficient-sign shortcut needs its own domain justification.
Other certificate methods are welcome when their acceptance conditions and
soundness are justified.

For finite exhaustive claims, justify completeness of enumeration and any
symmetry reduction, bounds or pruning rules. For numerical bounds, account
for rounding, coverage and boundary cases; sampled values alone do not
establish a continuum claim.

For a candidate counterexample, reconstruct an admissible original object
and an exact or rigorously bounded violation of the original assertion.
A failed stronger condition or an unrealizable auxiliary witness is
insufficient. Prefer compact, independently checkable data where feasible.

## Check independence and coverage

Where shared implementation error could decide acceptance, reconstruct the
vulnerable step through a different derivation, direct definition or
independent verifier. Importing the disputed formula into another script
does not independently validate it. Record shared code, formulas and
assumptions that limit independence; do not duplicate a checker solely to
claim two implementations.

Finite samples establish only their documented scope. A complete finite
reduction with an exact certificate can prove a universal statement within
its justified domain. State excluded cases, incomplete coverage and every
remaining noncomputational obligation.

Use independent scrutiny proportional to significance and risk. Freeze a
decisive proof or counterexample for independent adversarial review before
claiming a general resolution. If separate review is unavailable, record the
limitation. Request review through the designated coordinator when there is
one; otherwise the main session may use isolated agents, within its
authorization.

## Preserve reproducible evidence

Save inputs, checked revision and relevant uncommitted changes, commands,
dependency versions and output locations. Include seeds, search bounds,
completed cases and interruptions when applicable. Bind each conclusion to
its input and output hashes, verifier and checked coverage, so that a resumed
or partitioned run reconstructs coverage from validated outputs and an
interrupted search never acquires a completeness claim. Preserve source artifacts
and make corrections or supersession explicit. Run checks for changed work
and essential dependencies; no universal test runner or filename is assumed.

Return what was proved, refuted or observed, its precise scope and the
shortest reliable reproduction procedure. A replay script for a paper runs
every computation the paper relies on: check it against the paper's list of
computations. Use project evidence labels where
defined; otherwise distinguish [PROVED] (complete argument in the stated
domain, here a sound reduction and complete certificate, with its review
coverage), [COMPUTATIONALLY VERIFIED] (documented computational scope),
[CONDITIONAL] (unproved obligation), [CONJECTURAL], [DISPROVED] (valid original
counterexample) and [FAILED APPROACH] (failure of a method). Report honestly
when exploration yielded no decisive conclusion.

Adapted from the mathematical research workflows credited in the
distribution’s ATTRIBUTION.md. Distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
without warranty or endorsement.
