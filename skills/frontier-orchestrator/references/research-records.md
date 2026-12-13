# Research records for a long campaign

The records of the orchestrator skill's campaign mode, for when lemmas are
reused across routes, several workers return results, versions of a statement
diverge, or a resumption would need substantial reconstruction. Keep one
register per project: when the project already has a canonical ledger of
results, the claims go there and the campaign keeps only `STATUS.md`,
`ideas.md`, `tasks/` and `operations.toml`. Register a result when it enters
the target's argument or is reused by another task; a test result can stay in
its task folder until then.

- The prose argument is the basis of acceptance; metadata is navigation. A
  passing check never establishes mathematics.
- One canonical writer: the coordinator edits records. Workers own drafts, code
  or attempt folders and return proposed record changes.
- Each fact has one authoritative location. `STATUS.md` links; it does not
  restate.
- When authorized to commit, group related changes and name the decision.
  Keep raw attempts, operational state and sensitive materials out of public history.

## Layout

```text
research/
  STATUS.md             entry point; the six restart questions below
  ideas.md              one line per idea, its status and origin; never deleted
  claims/C-0001.md      statement, proofs, history
  routes/R-0001.md      mechanism, bottleneck, status, witness, reopening condition
  sources/S-0001.md     version, location, inspection date, transfer type
  examples/X-0001.md    extremal case, counterexample or exact calculation
  artifacts/E-0001.md   computation: command, scope, coverage, output hashes
  tasks/T-0001/         task.toml, and one attempt-N/ folder per attempt
  log/YYYY-MM-DD-*.md   decisions and handoffs, append-only
  operations.toml       untracked (.gitignore): coordinator, limits, reservations
```

A copyable skeleton that passes the checker is in
[`assets/research-template/`](../assets/research-template/). Markdown records
start with TOML front matter between `+++` lines. Keep
`research/operations.toml`, `.launch.lock` and `research/tasks/*/attempt-*/`
in the project’s local ignore rules. After sharing curated records with another
checkout, transfer any required operational state separately and privately.
A checkout without the raw attempt folders cannot audit their integration.

## Claims

```toml
id = "C-0020"
version = 2          # increase on any change of statement, domain or assumptions
title = "..."
role = "lemma"       # target | lemma | reduction | equivalence | obstruction | counterexample | other
status = "candidate" # open | candidate | conditional | established | refuted | disputed | withdrawn
evidence = "proof"   # none | proof | certificate | rigorous-bound | finite-check | heuristic
review = "self"      # none | self | independent
fresh = "current"    # current | needs-reassessment

[[proofs]]           # each justification separately; one broken proof leaves the others
id = "P-A"
uses = ["C-0003@2", "S-0004", "E-0002"]   # claims always with their version
status = "complete"  # complete | gap | broken

[[reviews]]          # the review that makes the claim independent
version = 2
independent = true
proof = "P-A"
proof_sha256 = "..." # check_records.py digest C-0020 P-A, on the text sent to the reviewer
coverage = "complete" # complete | partial
reconstructed = "which steps were rebuilt without the author's verdicts"
outcome = "no defect found"
```

The body holds the exact statement, each proof under its own `## Proof P-A`
heading (or in the file named by the proof's `file`), and a history of the
versions and why each changed. `refuted` requires `refuted_by`.

`review = "independent"` needs a complete independent review bound to the
current text of a complete proof: its proof id and the digest of the text sent
to the reviewer. A repaired proof, or one moved to a new premise version, needs
its own review; a partial review never makes a claim independent. Other reviews
may be recorded without a digest, as history.

`established` means a complete proof whose premises are themselves established
and current, applicable published results, complete computations or verified
examples. The labels of the mathematical skills map so: `[PROVED]` is
`established`, `[CONDITIONAL]` is `conditional`, `[COMPUTATIONALLY VERIFIED]` is
evidence `finite-check` with its scope, `[CONJECTURAL]` is `open` or
`candidate`, `[DISPROVED]` is `refuted`; a `[FAILED APPROACH]` belongs to a
route. Report `review` and `fresh` with the result wherever it is used.

## Routes, sources, examples, computations

- **Route:** `target`, `mechanism`, `status` (`active` needs `next`; `deferred`
  needs `reopen_if`; `excluded` needs `witness` and `reopen_if`).
- **Source:** `citation`, `version`, `location`, `inspected`, `transfer`
  (`direct`, `conditional` with `missing`, `mechanism`, `excluded`,
  `background`). Only direct and conditional transfers support a proof; a
  conditional one supports an established conclusion only when `missing` lists
  versioned claims, all established and current.
- **Example:** `verified` (true only after an exact or rigorous check) and
  `separates`.
- **Computation:** `status` (`complete`, `partial`, `interrupted`, `failed`),
  `command`, `scope`; a partial or interrupted one records its checked
  `coverage`. One that supports an established claim records an `outputs` table
  of path = sha256 (and `inputs` when useful); a file kept outside the checkout
  goes in an `[archive]` table, path = locator. A claim whose every complete
  proof rests on missing evidence is set `fresh = "needs-reassessment"`: not
  reproducible, not refuted.

## Tasks and attempts

`task.toml` records `question`, `status` (`planned`, `running`, `returned`,
`closed`, `cancelled`), `route`, `owns` (paths, disjoint among live tasks) and
`[inputs] claims`, the versioned claims it relies on. Its attempts are its
`attempt-N/` folders. For a local task, create the
folder, save the brief there and write `result.md` only when finished.
Launchers using `--task-dir` create their own attempt folders. A quick
check whose result enters no claim can stay in the log. Keep account
metadata and transcripts private. Record the evidence needed for replay
in the research records.

Record one decision per finished attempt:

```toml
[integration."attempt-1"]
decision = "accepted-restricted"  # pending | accepted | accepted-restricted | rejected | superseded | duplicate
results = ["C-0020@2"]
restriction = "only for d >= 3"
```

Before integrating, read the existing decision: a repeated return reuses it.
Keep the raw return in its folder; a correction is a new claim version. A
stopped worker may have produced a valuable partial proof, and a clean exit
nothing usable. Keep raw attempts local.

## When a claim changes

1. Keep the old statement in the history; increase `version` for any change of
   statement, domain or assumptions, and say why.
2. Run `check_records.py affected C-NNNN` to list every dependent claim, source,
   route, task and example.
3. For each dependent proof, check the actual impact: update the reference when
   the new version still suffices, otherwise set `fresh =
   "needs-reassessment"`. Affected claims become pending, not false.
4. Revisit the affected routes, including deferred or excluded ones. The
   checker warns on stale versioned premises in the `uses` lists of active
   and completed routes. Consider unversioned references manually.
5. Record the repair or open obligation, notify active tasks, and update the log.

## Resumption

`STATUS.md` answers, with links:

1. What exact problem, and what counts as completion or as a useful partial result?
2. Which claims are usable now, under which assumptions and review?
3. Which mechanisms are active, what is the shared bottleneck, and what comes
   next for each route?
4. Which tasks, reviews, objections and reservations are outstanding?
5. What changed since the last checkpoint, and where is the evidence?
6. What do we currently believe (is the target true, what are the extremal
   cases and constants), and on what evidence?

A fresh coordinator, or one after a compaction, reads `STATUS.md`, `ideas.md`,
`operations.toml` and `check_records.py summary`, whose `pending_integrations`
lists every finished attempt without a decision and `to_reconcile` every
attempt whose end or cleanup is unknown. `operations.toml` is written before
each launch and keeps a reservation whose termination is unconfirmed
(`state = "uncertain"`) until it is resolved.

## The checker

```sh
python3 -B .claude/skills/frontier-orchestrator/scripts/check_records.py --root research check
python3 -B .claude/skills/frontier-orchestrator/scripts/check_records.py --root research affected C-0002
python3 -B .claude/skills/frontier-orchestrator/scripts/check_records.py --root research summary
python3 -B .claude/skills/frontier-orchestrator/scripts/check_records.py --root research digest C-0002 P-A
```

Run `check` at resumption and before a checkpoint commit; fix errors, read
warnings. It checks identifiers and versioned references, promotions (circular
support never counts), unflagged stale support, independent reviews against the
current proof text, the hashes and availability of computations behind
established claims, every attempt's decision and end, ownership, and
reservations against limits. It is read-only and needs Python 3.11 or later.
Fields that older records carry (`attempts`, `[inputs] files`, frozen
`inputs.toml`, `baseline`) are ignored.
