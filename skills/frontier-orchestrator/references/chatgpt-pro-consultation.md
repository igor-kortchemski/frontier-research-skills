# Manual ChatGPT Pro consultation

For the designated coordinator. Offer a consultation when a bounded,
self-contained question could change a research decision or the confidence in
a major result, and say what it adds beyond current work, its checkable
deliverable and why it is worth the user's attention. A stalled route qualifies
when its bottleneck is self-contained, and so may a dated source map for a new
conjecture-level investigation; stagnation alone, a failure count or a quota
level does not. Repeat an offer only after new evidence or a new formulation.
The current request decides whether to prepare a package or only discuss it.
The user submits the material and returns the answer; nothing is uploaded or
submitted automatically. Count a pending consultation against the agreed task budget.

## Prepare it

State the question, the decision its answer could change and the model and
mode intended, without assuming that "Pro" is better than the other routes.
Adapt a mission to the question: a **source map** (a dated synthesis of the
reference statement, partial results, obstructions and status, citing sources
actually inspected, with web access when updating the corpus; verify the
results relied on against their sources before integration), a **fresh
attack** (the target, definitions, established results and obstructions,
without the current route and without prior verdicts up front), or an
**adversarial review** (the frozen argument, for concrete defects or a scoped
"no defect found"). For arguments that seem to conflict, first compare their
assumptions and scope.

Prepare a copyable prompt and a short core brief, with a compact ZIP of the
statements, proofs, sources and code the question needs: enough to reconstruct
the argument, not the repository or the conversation. A short reading guide
names the essential files, the source revision and any relevant uncommitted
inputs. Say what may be assumed and what must be scrutinized, and check that the
interface reads the formats supplied. Keep the inputs stable so that the answer
can be checked against them. Before handing the package to the user, search the
prompt, the continuation prompts and the ZIP for names, paths and files of
other projects, and remove them. Check for credentials and material outside the authorized scope.

```text
Please address this bounded research question:
<Exact question, definitions, hypotheses, quantifiers and domain.>

Mission, if useful:
<Source map, fresh attack or adversarial review; adapt as needed.>

Purpose and scope:
<Decision this answer would change; what is outside the assignment.>

Read first:
<Core brief and essential files in order; optional supplements.>
<Dependencies you may assume; claims or steps you must scrutinize.>
<Relevant known obstructions and failed approaches.>

Requested result:
<Proof, counterexample to the specified claim, reconciliation, or a mechanism
with a concrete way to assess it. A precise remaining gap is acceptable.>

Return a self-contained answer stating the exact conclusion and its scope,
the supporting reasoning, and any unresolved gap. Distinguish proved,
conditional, conjectural and computationally verified claims. Report the
sources and calculations actually used, and separate completed checks from
checks merely proposed. State any inaccessible inputs or unavailable tools.
For an unresolved argument, identify its weakest unsupported step and the
next informative check. An audit may report no defect found; state what was
independently reconstructed and what remains unchecked.
Do not treat a counterexample to an intermediate lemma as a counterexample to the original target.
Do not initiate additional agents or model calls. Do not begin formalization unless it is part of this assignment.
```

## On return

Keep the prompt and package actually submitted, the answer as received and the
model and mode the user reports, in the project's audit or handoff locations.
Check the returned claims under the relevant mathematical skill before
integrating them. A separate chat or model name is not by itself an independent
audit: judge independence by what was supplied and reconstructed. An incomplete
or negative answer can be useful when its scope and remaining gap are clear.
