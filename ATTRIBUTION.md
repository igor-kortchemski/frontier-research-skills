# Attribution and licenses

Igor Kortchemski adapted these workflows with Claude Code and Codex. The
instructions, agent definitions, templates, example, scripts and tests in
this edition are offered under [CC BY 4.0](LICENSE), subject to the notices
below.

The adaptation extends earlier Lean orchestration work to open mathematical
questions. It adds counterexample search, source transfer, exact certificates,
versioned premises and proof reviews, a dependency checker, task coordination
and optional worker helpers. This edition introduces a standalone local
example, provider-independent guidance, simulated tests and a warning for
superseded route premises.

The clean review packet also adapts an idea from Open Math Model's
`siege-workflow`, which credits Anthropic's math-olympiad plugin. Both use
[Apache-2.0](LICENSES/Apache-2.0.txt). The instructions here are rewritten.

### Upstream work

The workflows build on [LeanAutoformalizationSkills](https://github.com/scottnarmstrong/LeanAutoformalizationSkills)
by Scott Armstrong, copyright © 2026 Scott Armstrong, under
[Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/).
Earlier adaptations reorganized the proof, review and coordination workflows
and added independent reconstruction, task records and computational checks.

The original collection credits [lean4-skills](https://github.com/cameronfreer/lean4-skills)
under the [MIT license](LICENSES/MIT.txt) and
[leanprover/skills](https://github.com/leanprover/skills) under
[Apache-2.0](LICENSES/Apache-2.0.txt). The blind reconstruction and
unused-hypothesis checks draw on ideas from
[AutoformBot](https://github.com/facebookresearch/autoform-bot), © 2026
Meta Platforms, Inc. and affiliates, under the same MIT terms. These ideas
are described in new wording.

The [full CC BY 4.0 text](LICENSE) includes the warranty disclaimer. The
licenses cover the supplied material. Users retain their own rights in their
research, manuscripts and code. No upstream endorsement is implied.
