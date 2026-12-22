# Optional delegation

For a single investigator, use the [records](research-records.md) directly.
Choose delegation for a distinct approach or an independent check. Confirm the
material, recipient, time, cost, write permissions and stop condition from the
user's authorization. If a route is unavailable, keep its work pending or
continue locally within scope. Changing the recipient requires authorization
covering the new recipient.

## Native roles

The [agent definitions](../assets/agents/) are optional Claude Code roles.
They inherit model choices from the host setup. A brief should work even if the
recipient has no access to the conversation.

| Role | Input | Return |
| --- | --- | --- |
| `frontier-researcher` | Question, allowed premises and one proposed mechanism | Argument or obstruction with exact scope |
| `frontier-assistant` | Source location or explicit computation to run | Extract or replay record, with limitations |
| `frontier-readback` | Definitions and proof alone | Strongest justified conclusion, used and unused hypotheses |
| `frontier-auditor` | Complete frozen argument and evidence | Reconstructed steps, concrete defects and remaining gaps |

Keep task ownership disjoint. Only the coordinator delegates, updates shared
records or decides on a retry. Write the brief and reserve any required slots
before a launch. The template's `operations.toml` contains example local
limits. Adjust them for the resources available. Count uncertain runs against
the limit until termination is confirmed. A native task's result goes in
`tasks/T-NNNN/attempt-N/result.md` when the task finishes.

## External workers

These optional programs contact external services and can consume quota.
They are unnecessary for the local example and tests. The launchers support
Unix systems with Python 3.11 or later. They operate on trusted local task
directories. Check service availability and terms for the intended use before
running them. Model names, effort levels and budgets come from the project.
The online paths are tested here with simulated services only.

Prepare a separate working directory containing only authorized files. Inspect
the brief, attachments, inherited environment, shell startup files, available
tools and repository metadata. Exclude unrelated projects, logins, raw
transcripts and credentials. A read-only filesystem may still expose readable
files. For confidential material use an appropriately isolated environment or
keep the work with the current investigator. Keep task folders, identity data,
quota output and runtime files private.

### Codex CLI

Run `python3 -B scripts/codex_worker.py launch --help` from this skill directory
for the full interface. The launcher needs Unix `ps` and a compatible Codex
CLI. It disables web search and passes `--disable` for `apps`, `plugins`,
`goals`, `multi_agent` and `multi_agent_v2` on new and resumed runs.
Check `codex features list` for those names before use. If a flag is
unsupported, use a compatible client or continue locally. The launcher
does not retry with fewer restrictions.

For a bounded read-only review, the following shell example assumes `scripts`,
`task` and `packet` are absolute paths to the installed scripts, a private
task directory with `brief.md`, and a reviewed working copy. Set `model`,
`effort` and `minutes` to approved values before use. For an isolated
review packet, initialize an empty Git repository in its directory with
`git init` if needed. Avoid copying any project history into the packet.

```sh
python3 -B "$scripts/codex_worker.py" launch \
  --task-dir "$task" --cd "$packet" --model "$model" --effort "$effort" \
  --account inherit --sandbox read-only --max-minutes "$minutes"
```

Keep the launcher supervised until it exits. Use `status --attempt-dir PATH`
to inspect a specific attempt. For an authorized stop use `cancel --attempt-dir PATH`.
Confirm cleanup, inspect the return and verify the mathematics. Exit 124
indicates a time limit. Do not retry a task that may still be running.
Local process termination cannot establish that remote inference stopped.

The launcher creates `attempt-N` under `--task-dir`. The client saves its last
message there in `final_message.md`. For read-only work, return the full report
in that message. Use a separate `result.md` in the attempt directory only
when the worker knows its exact path and can write it from the `--cd` workspace.
The launcher preserves a regular report file even if empty and reports an
error for a symlink or other nonregular entry. When the report is absent,
the launcher uses a hard link to a private temporary copy of a nonblank
final message. Check the launcher's JSON and `settings.json` for
`result_source` (`worker`, `final message` or `null`). On a copy error,
inspect the reported error and the original message. A file can appear
while the worker is still running. Check `exit-status` before integration.

`--account inherit` uses the current login without a quota check. To check
the current login separately use `codex_quota.py --json`. Only opt into
automatic account selection with an authorized account list. See
`codex_quota.py --help` for the JSON format, the reserve calculation and
`--choose`. The optional default file is
`~/.config/frontier-orchestrator/codex-accounts.json`. With no file the
launcher inherits the current account. A named or automatic selection
can refuse a launch when no eligible account has capacity (75) or usage
cannot be read (2). Keep a resumed task on the account that owns its session.

### Open Math OS

Two distinct channels are supported. Each requires explicit permission for
that service and team. Credentials come from the calling environment or an
explicitly selected macOS Keychain entry. Never put key values on a command
line, in a brief or in project files.

- **Inference through Codex** uses `codex_worker.py launch --provider openmathos`
  with `--openmathos-team`, the model credential `OPENMATHOS_API_KEY` and
  the separate usage credential `OPENMATHOS_PLATFORM_KEY`. The latter is also
  used by `openmathos_quota.py --team TEAM_ID --json`. Review the CLI help for
  reserve, stop and polling settings.
- **Hosted VM** uses `vm_worker.py` and the Platform credential. A launch
  creates a remote project and a chat. Use the Platform API route. Inspect
  `launch --help` and `wait --help` first. Set a task directory, team,
  unique display name and session, approved model and effort, brief and
  input cap. Add each approved file explicitly with `--upload`. Ask for
  deliverables under `handoff/` with SHA-256 digests. The launcher's output
  identifies the run directory.

Immediately supervise a hosted run with `wait --run-dir PATH --max-minutes N`.
The monitoring process enforces limits while it is running. On a lost
connection, confirm status before resuming monitoring. Use `stop` for an
authorized interruption. A new message, a retry, an upload and a remote
deletion are separate actions. Follow-up messages require a fresh budget
check. Use `fetch --run-dir PATH --out DEST` for an authorized handoff into
a fresh local directory. Check digests and treat all returned files as
untrusted. Independently validate decisive calculations. Keep any local
transcript or remote project archive outside shared history. Never delete
a hosted project as an automatic cleanup step.

## Manual consultation

When the user wants a copyable, bounded question, see the
[manual consultation guide](chatgpt-pro-consultation.md). Leave submission
to the user. Apply the same review and evidence requirements on return.
