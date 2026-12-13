---
name: frontier-research
description: >-
  Develop proofs, seek counterexamples, or reassess stalled approaches in
  open-ended mathematical and theoretical research. Use for substantive
  investigations and research continuation, not routine summaries,
  configuration reviews, or standalone proof audits.
license: CC-BY-4.0
---

# Frontier Research

Follow the current request and applicable project instructions, including
`CLAUDE.md` or `AGENTS.md` where present. This skill does not authorize research execution
or edits during a planning-only or read-only task.

## Establish the question

On resumption, establish the actual revision, relevant uncommitted work and
file ownership. Read the current project summary, relevant arguments,
handoffs and known obstructions where available. Preserve newer work;
historical checkpoints are evidence, not reset targets. Reconcile subsequent
corrections and reuse applicable audits rather than restarting the history.

State the precise missing implication, its quantifiers, hypotheses, domain,
normalizations and relationship to the original target. Distinguish an
equivalent reformulation, a stronger sufficient condition and a proved
result. Check known reductions before treating a restricted-looking lemma
as an easier problem: it may already contain the whole target.

At a new conjecture-level investigation, or when its statement or status is
uncertain, establish a dated frontier from inspected primary sources: reference
statement, relevant partial results, known obstructions and remaining gap.
Distinguish a published result, an unverified claim and an unknown status;
search coverage cannot guarantee absence of a solution. Reuse an adequate
recent record. For this entry step, a stalled investigation or a synthesis
after a material result, read
[frontier and route selection](references/frontier-and-routes.md); a focused
lemma or routine resumption need not repeat the survey.

Pursue an assigned direction unless a concrete objection or more informative
alternative justifies changing course. Choose work with a plausible mechanism
and a next step whose outcome could change the decision.

## Generate attacks

Before committing to a route, and at every stall, generate attacks from moves
such as these:

- solve the smallest open case completely, and see what the solution uses;
- find the enemy: the configuration where every known estimate is tight, and
  test each idea on it first;
- try to prove the negation, and derive what a counterexample would have to
  look like;
- take each known method and show, on a specific example, where its proof
  loses;
- strengthen the statement until an induction or iteration closes;
- check scaling and homogeneity: a proposed inequality that is inconsistent
  under dilation, or under tensor powers where they apply, cannot hold;
- predict the truth and the sharp constant with a heuristic model, for example
  a random one;
- work from a solved neighbouring problem, and ask what the statement would
  imply if true; if it implies something known to be hard, find the feature
  that escapes that barrier;
- change representation: dual, probabilistic, spectral or algebraic, or a toy
  family that keeps the obstacle.

At a stall, write three attacks from different moves, test each on the enemy
or the smallest open case, then choose one and say why. Keep the others in the
project's list of ideas, with the reason they were not chosen.

## Develop and challenge the argument

Work on the missing implication: derive identities, expose structural
constraints, construct examples or transfer an applicable theorem. Continue
useful authorized work beyond a plan or the first failed attempt.

Before investing heavily in a stronger intermediate claim, challenge its
vulnerable assumptions through equality cases, degenerations, small examples
or known obstructions within its domain. Identify the new ingredient before
revisiting an excluded approach. Do not extend an obstruction beyond what
its witness proves or make a complete audit a prerequisite for exploration.

Use computation for discovery as much as for checking: compute the extremal
objects for small parameters and look at them; guess formulas (OEIS, rational
reconstruction, PSLQ or LLL); search for extremal configurations with SAT, ILP
or SMT solvers; estimate sharp constants numerically; test a guess on the next
case before trying to prove it. A search is progress when its outcome can
change a decision: it falsifies a lemma, exposes a missing term, reveals
structure or yields a certificate. Exact finite classification can be a theorem
when completeness and its connection to the target are justified.

Keep alternatives available. Failure of a convenient representation or
stronger sufficient condition does not refute the target. When an approach
stalls, identify the first false assumption or missing implication and the
next discriminating question. Revise, defer or replace the route if no useful
next step exists; do not rename the same unresolved gap.

When a new route is needed, compare mechanisms by the obstacle each could
bypass, the new ingredient it requires and a check that could change the
decision. Vary assumptions or representations, not just workers or notation.
Allocate effort between proof and counterexample search as evidence changes;
a construction search can itself supply the research strategy.

Some mechanisms need sustained development before they become testable. Give
such a deep investigation an objective, a budget in sessions or tasks and a
review date; an incubation phase gets its own objective and review point. At
the review, renew it against its objective and the information its next
budget can produce: compare with the previous frontier and say what changed in
the central obstruction. A newly usable representation or an enabling
construction can justify renewal before any finished theorem; another
peripheral lemma or example does not by itself. Otherwise defer it with the
reason. Do not abandon a mechanism at its first stall.

## Transfer literature precisely

Search when a specific question could change the argument or direction, or
when a novelty claim needs comparison. Honor explicit bibliography requests.
For a relevant source, record the version and precise theorem or proof
location; inspect actual hypotheses, conventions and needed proof steps. A
reference recalled by a model supports nothing until the source itself has been
inspected; when it cannot be read, say so and let no proof rest on it.

State whether the source gives a direct application, a conditional adaptation
with a missing lemma, a mechanism to test, or an explained exclusion. A list
of related titles does not establish transfer. Stop when the intended scope
is covered or no concrete next search is justified. Record coverage and
uncertainty; an unsuccessful search establishes neither absence nor novelty.

## Consolidate the result and the gap

State quantifiers, parameter domains, boundary cases and dependencies in
every substantive result. When a result must join others into a cover of the
target, give explicit constants and margins: an existential threshold cannot
be assembled. Numerical observations prove only their documented
scope; certify decisive computations exactly or with rigorous bounds. A
counterexample must satisfy the original hypotheses and contradict the
original assertion, not merely an auxiliary claim or unrealizable relaxation.

Use project evidence labels where defined. Otherwise distinguish [PROVED]
(complete argument in the stated domain, possibly through a sound reduction
and complete certificate), [CONDITIONAL] (explicit unproved dependency),
[COMPUTATIONALLY VERIFIED] (documented computational scope), [CONJECTURAL],
[DISPROVED] (valid counterexample), and [FAILED APPROACH] (failure of a method,
not necessarily the target). With every [PROVED] or [CONDITIONAL] label, state
its review coverage: self-review, or independent review of that version with
what was reconstructed.

Scale review to significance and risk. For a decisive resolution, freeze the
complete argument or counterexample and obtain independent adversarial
review before claiming resolution. Self-review and agreement among agents
are not independent proof. If independent review is unavailable, say so and
retain that limitation rather than fabricating a review.

A claimed resolution of a long-standing problem is far more likely to contain
an error than a new idea. Before recording it, identify the decisive new step
and compare it with the closest inspected prior argument; state any uncertainty
about novelty. Check that the same steps do not also prove a
known false strengthening, that the argument does not fall under a known barrier
without identifying the feature that escapes it, and that it uses no unproved
equivalent of the target. Until an independent reconstruction exists, record it
as a candidate under self-review, not as a resolution.

Use parallel work only for distinct substantive questions or independent
scrutiny. With a designated coordinator, request reinforcement from it instead
of delegating; without one, the main session may use isolated agents for review
or distinct investigations, within its authorization.

Record complete arguments, evidence, failures and supersessions in the
project's existing records within authorized file ownership. Preserve prior
artifacts. Context can be compacted at any time: write results, failed attempts
and new ideas down as they arise, not only at the end, and reread the notes
after a compaction. When the project defines a records contract with identifiers and
versioned dependencies, follow it: name the exact versions of the premises a
proof uses, and as a worker return proposed claim, route and source changes
rather than editing canonical records you do not own. Include the checked revision, relevant uncommitted inputs and a
reproduction procedure for computational findings. Run checks affected by
new work; no universal test runner or ledger filename is assumed.

Return what was established, the decisive evidence, the exact remaining gap
and the next useful investigation. Explain what a partial result changes for
the target: coverage, hypotheses, an obstruction or a testable mechanism. If
that connection is unknown, say so. A useful restricted theorem, obstruction,
reduction or informative negative outcome is a legitimate deliverable. Say
plainly when no new theorem or estimate emerged.

Adapted from the mathematical research workflows credited in the
distribution’s ATTRIBUTION.md. Distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
without warranty or endorsement.
