# Frontier Research Skills

**1.0.0-rc.2** · Four skills for mathematical research across one session or many.

A proof depends on a lemma for all `n ≥ 3`. You now trust the lemma only for
`n ≥ 4`. Which claims need another look? Which computations still stand?
The [worked example](examples/cyclic-marks/README.md) shows how to follow the
dependencies and close the missing case.

| Skill | When to use it |
| --- | --- |
| [Frontier Research](skills/frontier-research/SKILL.md) | Compare a conjecture with the literature, develop a proof or search for a counterexample. |
| [Frontier Proof Audit](skills/frontier-proof-audit/SKILL.md) | Reconstruct the conclusion and test the hypotheses of a proof or reduction. |
| [Frontier Exact Certificate](skills/frontier-exact-certificate/SKILL.md) | Turn numerical evidence into a reproducible check and state exactly what it proves. |
| [Frontier Orchestrator](skills/frontier-orchestrator/SKILL.md) | Coordinate several approaches, track evidence and resume a project. |

Each mathematical skill works alone. Install all four for coordinated work.
The records checker needs only Python 3.11 or later. No account, API key,
network or agent runtime is needed to try the example.

## Try it locally

Run these commands from the package root.

```sh
checker=skills/frontier-orchestrator/scripts/check_records.py
campaign=examples/cyclic-marks/research
python3 -B "$checker" --root "$campaign" check
python3 -B "$checker" --root "$campaign" affected C-0002
python3 -B -m unittest discover -s tests -p test_example.py
```

Expect eight records without errors or warnings. The dependency query finds
the main claim and two routes. The tests replay all 8,184 words of lengths
3 through 12, change a premise on a temporary copy and repair the proof.
The [general proof](examples/cyclic-marks/research/claims/C-0001.md) and
the [finite calculation](examples/cyclic-marks/research/claims/C-0003.md)
have different scopes. A successful record check verifies consistency and
evidence hashes. Mathematical validity still needs review.

## Use in a project

From the package root, choose a project and copy whole skill folders to one
location. For Claude Code use `.claude/skills`. For Codex use `.agents/skills`.
The following shell example stops if a destination already exists. Review
existing installations separately before upgrading.

```sh
(
  set -eu
  project=/path/to/project
  test -d "$project"
  dest="$project/.claude/skills"
  mkdir -p "$dest"
  for skill in skills/frontier-*; do
    test ! -e "$dest/${skill##*/}"
    cp -R "$skill" "$dest/"
  done
)
```

Optional Claude Code roles live in
[assets/agents](skills/frontier-orchestrator/assets/agents/). Copy their four
Markdown files into the project's `.claude/agents/` if desired. Reload the
host session. Try asking it to use `frontier-proof-audit` to reconstruct a
proof from supplied notes, or `frontier-orchestrator` to resume an investigation
and list the claims affected by a changed hypothesis.

For a new campaign, copy the [research skeleton](skills/frontier-orchestrator/assets/research-template/)
into the project only if it has no existing research directory. From a project
with the Claude Code layout, run the following. Substitute `.agents` for
`.claude` with the Codex layout.

```sh
test ! -e research && cp -R .claude/skills/frontier-orchestrator/assets/research-template/research research
```

Fill the target, source and initial route. Follow the
[records guide](skills/frontier-orchestrator/references/research-records.md)
to keep operational state and raw attempts private before committing anything.
The optional [worker guide](skills/frontier-orchestrator/references/workers.md)
covers native agents, Codex CLI, Open Math OS and manual consultation. Use
an external service only with authorization for the material and cost.
When upgrading the Codex launcher, check the
[CLI feature requirements](skills/frontier-orchestrator/references/workers.md#codex-cli).
The launcher now preserves detailed reports in `result.md` and stores the
client's last message separately in `final_message.md`.

The optional `tool_probe.py` inventory locates programs
and reports local paths. Keep its output private. The `--versions` option
runs commands that can trigger toolchain downloads. Use it only with trusted
tools where downloads are permitted.

## Verification and credits

On Linux with Python 3.11+, `ps` and `/bin/zsh`, run
`python3 -B -m unittest discover -s tests -v`. Tests use synthetic histories,
fake processes and simulated provider responses. Missing process inspection
or zsh can lead to skips. Check the test summary.

See the [release notes](RELEASE_NOTES.md) and [attribution](ATTRIBUTION.md).
The package is distributed under [CC BY 4.0](LICENSE) with the third-party
notices listed there.
