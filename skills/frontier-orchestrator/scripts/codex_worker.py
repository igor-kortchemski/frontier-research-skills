#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Launch, inspect and cancel one attempt of a Codex worker.

`launch` runs `codex exec` (or `codex exec resume`) in a fresh attempt
directory, in its own process session, with stdout as the JSONL event stream,
stderr in its own file, and the final message in `final_message.md`. It keeps
any `result.md` written by the worker. If none exists, the launcher copies
a nonblank final message there when the worker ends. It records the
intended launch in `launch.json` before spawning and the process identity in
`process.json` after, writes `exit-status` atomically when the worker ends,
records in `settings.json` the requested settings, the settings reported by
the local Codex harness and whether cleanup was confirmed, incomplete or
unknown, and exits with the worker's own code. Any failure after the spawn
stops the worker and still records its exit status; an exit status is missing
only when the worker could not be reaped. It refuses to launch while another
attempt of the same task is running or unverified, unless `--allow-concurrent`
is given for an intentional parallel trial. `--cd` sets
the worker's working directory, such as its Git worktree; the attempt directory
can live elsewhere. `--provider openmathos` sends the model calls to Open Math
OS with the key in `OPENMATHOS_API_KEY`, or an explicitly configured exact
Keychain item. The environment takes priority, including an invalid empty value;
there is no implicit Keychain lookup. The default provider needs no such key.
The trusted client receives the key; model-executed shell tools exclude
OPENMATHOS_* variables. Because zsh startup files may export such a key again
(for example from the Keychain), every attempt also gets its own `zdotdir/`:
zsh startup files that run the user's own and then unset OPENMATHOS_*. This
stops a key from entering the shell automatically, in any sandbox; it does not
stop a worker with full access from reading the Keychain on purpose, and it
does not cover other shells' startup files. No global provider configuration is
changed. The command disables web search, apps, plugins, goals and further
delegation through Codex's multi-agent features. On Linux, the read-only and
workspace-write sandboxes also forbid reading the keys and logins in
`DENY_READ`, its globs expanded at launch into the files they match (the paths
passed are recorded as `deny_read` in `settings.json`).
With `--provider openmathos` the model calls are billed to the quota of the
Open Math OS team named by `--openmathos-team` (an explicit id `o-…`, required
with that provider). The launcher reads that quota with `openmathos_quota.py`
before starting and every `--quota-poll` minutes (5) while the worker runs,
with the Platform key in OPENMATHOS_PLATFORM_KEY or in the exact Keychain item
named by `--platform-keychain-service`, `--platform-keychain-account` and
`--platform-keychain-path` (the `--keychain-*` options name the Model API key
only); the worker never receives the Platform key. It launches nothing and
exits with 75 when the 5h or the week window has less than `--reserve-percent`
(5, the profile's Open Math reserve) remaining, and launches nothing and exits
with 2 when the quota cannot be read, since a failed reading is not a quota
floor. A running worker may finish below the reserve: at the first reading
below it, the launcher says so once on stderr and records the time. It stops
the worker and its attributable processes, as at the time limit, only when the
week window falls below `--stop-percent` (2, between 0 and the reserve) or when
three readings in a row fail, and then exits with 75; a worker that ends on its
own during that reading keeps its own code, and the stop is recorded as
`stop_after_exit`. `launch.json` records the reading at launch, and
`settings.json` the readings and any stop in `openmathos_quota`, with the team
and never a key. Lower the reserve or the stop only on the user's instruction.
Without a provider, when an accounts file lists several Codex accounts (see
`codex_quota.py`), `--account auto` (the default) runs the worker under the
`CODEX_HOME` of the eligible account that `codex_quota.py --choose` picks under
the profile's tapered reserves, and `--account NAME` under that account if it is
eligible; a resumed session stays on the account that holds it (a session of
an unregistered `CODEX_HOME` needs `--account inherit`). When no readable
account qualifies, it launches nothing and exits with 75; when no account can
be read (or the account named cannot), with 2 and each account's error, since a
failed reading is not a quota floor. An unknown account name, an unusable
accounts file or a failure of the quota reader also exits with 2. `--account inherit`, or the absence of an accounts file, keeps the
inherited `CODEX_HOME` without a quota check. `--max-minutes` stops the worker and its
attributable processes at that wall-clock limit and exits with 124, recording
`time_limit_reached` in `settings.json`.
Run it in the foreground of a background command so the
coordinator is notified when it exits.

An attempt blocks an ordinary replacement while its worker runs or cannot be
verified, while a finished worker's cleanup is incomplete or unknown, and
while an interrupted attempt has left processes; a failed spawn does not.

`status` reports whether an attempt is finished (with its cleanup: confirmed,
incomplete, unknown, or not-applicable for a failed spawn), running,
interrupted (no exit status and the recorded process gone) or unverified (it
cannot be tied to a live process: no process record, or a live process that is
not provably the recorded one). `cancel` on a finished attempt stops what it
left, including the survivors the launcher recorded, and records the confirmed
cleanup in `cleanup.json`.
`cancel` checks the process identity, then stops the worker's process group
and attributable descendants before returning; it
signals nothing it cannot attribute to the attempt. All three print JSON.
Detached processes already reparented before observation cannot be traced.
Local termination never proves cancellation of remote inference.
Exit codes: `launch` returns the worker's code, 2 when it refuses to launch
(an unreadable Open Math OS quota included), 75 when no readable Codex account
meets the reserves, when the Open Math OS team is below its reserve at launch
or when the worker is stopped at the Open Math OS stop, 124 at the time limit,
126/127 when the CLI cannot be started, and 1 (or the worker's nonzero code)
when the worker's outcome could not be recorded. `cancel` returns 0 when no
attributable process remains, 2 when processes survive, 3 when it cannot
verify the attempt. Unix only (`fcntl`, `ps`). Standard library only.
"""
# Adapted for mathematical research from the Lean orchestration workflow.
# Attribution: Scott Armstrong, LeanAutoformalizationSkills, copyright 2026,
# and subsequent orchestrator adaptations; CC BY 4.0, without warranty.
# https://github.com/scottnarmstrong/LeanAutoformalizationSkills
# https://creativecommons.org/licenses/by/4.0/
import argparse
from datetime import datetime, timezone
import fcntl
import glob
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time

SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
# What a worker's commands may not read, whatever they are asked: SSH keys, the logins of the Codex, Claude and
# Gemini accounts, and the keys and tokens of the other routes. Codex itself reads its login outside the sandbox.
# Expand globs once to avoid a filesystem walk for every sandboxed command.
# New login directories created during a run are outside this list. A missing
# path is allowed. Enforced on Linux only.
DENY_READ = ("~/.ssh", "~/.config/frontier-orchestrator", "~/.config/lean-orchestrator",
             "~/.config/claude-*", "~/.config/gh", "~/.gemini",
             "~/.codex*/auth.json", "~/.claude*/.credentials.json")
ACCOUNTS_FILE = "~/.config/frontier-orchestrator/codex-accounts.json"
QUOTA_READER = Path(__file__).resolve().with_name("codex_quota.py")
NO_ACCOUNT_EXIT = 75
TIME_LIMIT_EXIT = 124
FINAL_MESSAGE = "final_message.md"
# Open Math OS team quota, read with the Platform key; the worker never gets it.
OPENMATHOS_QUOTA_READER = Path(__file__).resolve().with_name("openmathos_quota.py")
OPENMATHOS_RESERVE_EXIT = 75  # below the reserve at launch, or stopped below the stop
OPENMATHOS_RESERVE_PERCENT = 5  # the profile's Open Math reserve, on each window
OPENMATHOS_STOP_PERCENT = 2  # on the week window, while the worker runs
QUOTA_POLL_MINUTES = 5
QUOTA_FAILURES_TO_STOP = 3
# zsh reads these from $ZDOTDIR; the attempt's copies run the user's own files
# (from USER_ZDOTDIR) and then drop OPENMATHOS_* variables they may have set.
SHELL_GUARD_DIR = "zdotdir"
SHELL_GUARD_FILES = (".zshenv", ".zprofile", ".zshrc", ".zlogin", ".zlogout")
USER_ZDOTDIR = "CODEX_WORKER_USER_ZDOTDIR"

# Other inference providers, defined on the command line so that the user's
# config.toml stays unchanged and --ignore-user-config still applies. The key
# is read by Codex from the named environment variable, never from a file.
PROVIDERS = {
    "openmathos": {
        "name": "Open Math OS",
        "base_url": "https://os.openmathmodel.org/v1",
        "env_key": "OPENMATHOS_API_KEY",
        "wire_api": "responses",
        "requires_openai_auth": False,
        "supports_websockets": False,
        "model_catalog_url": "https://os.openmathmodel.org/v1/models",
        # Keep the client defaults for transient request and stream retries.
    },
}


def write_atomic(path, text):
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(text)
    os.replace(tmp, path)


def regular_file_present(path):
    """Distinguish a missing output from an invalid one, including a dangling symlink."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise ValueError(f"{path.name} must be a regular file")
    return True


def publish_result(attempt):
    """Keep the worker's own report, including an empty one, or copy its final message."""
    result = attempt / "result.md"
    if regular_file_present(result):
        return "worker"
    message = attempt / FINAL_MESSAGE
    if not regular_file_present(message):
        return None
    data = message.read_bytes()
    if not data.decode("utf-8").strip():
        return None
    # Publish a complete, independent copy. A racing report wins even if
    # it appears after the initial check. Never replace an existing file.
    with tempfile.NamedTemporaryFile(dir=attempt) as copy:
        copy.write(data)
        copy.flush()
        try:
            os.link(copy.name, result)
        except FileExistsError:
            if regular_file_present(result):
                return "worker"
            raise
    return "final message"


PS_ENV = {"PATH": os.defpath, "LC_ALL": "C", "TZ": "UTC"}
LSTART = "%a %b %d %H:%M:%S %Y"


def ps(*args):
    # A fixed locale and time zone make start times comparable across runs.
    result = subprocess.run(["ps", *args], capture_output=True, text=True, env=PS_ENV)
    # ps returns 1 for a vanished selected PID; this is distinct from failure
    # to execute ps or a denied whole-table inspection.
    if result.returncode and ("-A" in args or result.stderr.strip()):
        raise OSError("process inspection with ps failed")
    return result.stdout


def start_time(pid):
    return " ".join(ps("-o", "lstart=", "-p", str(pid)).split()) or None


def parse_start(text):
    try:
        return datetime.strptime(text, LSTART).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def command_line(pid):
    return ps("-ww", "-o", "command=", "-p", str(pid)).strip() or None


def process_table():
    """Live processes: pid -> (ppid, pgid, start time, command name); zombies omitted."""
    table = {}
    for line in ps("-A", "-o", "pid=,ppid=,pgid=,stat=,lstart=,comm=").splitlines():
        parts = line.split(None, 9)
        if len(parts) < 10 or "Z" in parts[3]:
            continue
        table[int(parts[0])] = (int(parts[1]), int(parts[2]),
                                parse_start(" ".join(parts[4:9])), parts[9])
    return table


def tree(root, pgid, follow_root=True, window=None, table=None):
    """Processes in the worker's group, plus every descendant of the root.

    With a (not_before, not_after) window, keep only processes started inside it,
    as an additional restriction when the original worker is gone.
    """
    table = process_table() if table is None else table

    def allowed(pid):
        if window is None:
            return True
        started = table[pid][2]
        return started is not None and window[0] <= started <= window[1]

    members = {pid for pid, row in table.items() if row[1] == pgid and allowed(pid)}
    frontier = ([root] if follow_root else []) + list(members)
    while frontier:
        parent = frontier.pop()
        for pid, row in table.items():
            if row[0] == parent and pid not in members and allowed(pid):
                members.add(pid)
                frontier.append(pid)
    members.discard(os.getpid())
    return {pid: table[pid][3] for pid in members if pid in table}


def remember_tree(root, pgid, known, follow_root=True, window=None):
    """Retain discovered identities even after a child detaches or is reparented."""
    table = process_table()
    original = known.get(root)
    # A reused leader PID cannot authorize discovery in its new tree/group.
    reused = original and root in table and table[root][2] != original[0]
    if not reused:
        for pid in tree(root, pgid, follow_root, window, table):
            known.setdefault(pid, (table[pid][2], table[pid][3]))
    # Tracked detached children may themselves start children after the worker
    # exits. Their verified identities still authorize following those links.
    for pid, identity in list(known.items()):
        if identity[0] is not None and pid in table and table[pid][2] == identity[0]:
            for child in tree(pid, -1, True, window, table):
                known.setdefault(child, (table[child][2], table[child][3]))
    return {pid: identity for pid, identity in known.items()
            if pid in table and table[pid][2] == identity[0]}


def signal_tree(identities, sig):
    # Check each identity again immediately before signalling; no broad killpg
    # after a snapshot that could have become stale. ps identity is best effort.
    for pid, (started, _command) in identities.items():
        if started is None or parse_start(start_time(pid)) != started:
            continue
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass


def stop_tree(root, pgid, grace, follow_root=True, window=None, known=None):
    """TERM, then KILL attributable processes; return observed survivors.

    Descendants detached before any scan cannot be reconstructed from ps.
    """
    known = {} if known is None else known
    live = remember_tree(root, pgid, known, follow_root, window)
    deadline = time.monotonic() + grace
    while live and time.monotonic() < deadline:
        signal_tree(live, signal.SIGTERM)
        time.sleep(0.5)
        live = remember_tree(root, pgid, known, follow_root, window)
    if live:
        signal_tree(live, signal.SIGKILL)
        time.sleep(1)
        live = remember_tree(root, pgid, known, follow_root, window)
    return {pid: identity[1] for pid, identity in live.items()}


def next_attempt(task_dir):
    for _ in range(20):
        numbers = [int(m.group(1)) for p in task_dir.glob("attempt-*")
                   if (m := re.fullmatch(r"attempt-(\d+)", p.name))]
        attempt = task_dir / f"attempt-{max(numbers, default=0) + 1}"
        try:
            attempt.mkdir()
            return attempt
        except FileExistsError:
            continue  # another launch for the same task took this number
    raise RuntimeError(f"could not create a new attempt in {task_dir}")


def keychain_secret(service, account, path=None):
    """Read only the explicitly selected Model API item, without displaying it."""
    try:
        found = subprocess.run(["/usr/bin/security", "find-generic-password", "-a",
                                account, "-s", service, "-w",
                                str(path if path is not None else Path.home() / "Library/Keychains/login.keychain-db")],
                               capture_output=True, text=True, timeout=180,
                               env={k: v for k, v in os.environ.items()
                                    if not k.upper().startswith("OPENMATHOS_")})
    except subprocess.TimeoutExpired:
        raise RuntimeError("Keychain access timed out; check the macOS access prompt") from None
    except (OSError, UnicodeError):
        return None
    return found.stdout.rstrip("\r\n") if found.returncode == 0 else None


def fail(message, code=2):
    print(json.dumps({"error": message}))
    return code


def session_log(thread, home):
    """The newest local log of a Codex session under `home`, or None."""
    if not (isinstance(thread, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", thread)):
        return None
    logs = sorted(Path(home).expanduser().glob(f"sessions/*/*/*/rollout-*{thread}.jsonl"))
    return logs[-1] if logs else None


def codex_accounts(path, codex, env, timeout=30):
    """The readings of every registered account and the chosen one; None without an accounts file."""
    file = Path(path).expanduser()
    if not file.is_file():
        return None
    result = subprocess.run([sys.executable, "-I", str(QUOTA_READER), "--choose", "--json",
                             "--accounts", str(file), "--codex", codex, "--timeout", str(timeout)],
                            capture_output=True, text=True, env=env, timeout=timeout * 10 + 30)
    if result.returncode not in (0, 3):
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"codex_quota.py exited with {result.returncode}")
    return json.loads(result.stdout)


def pick_account(args, env):
    """(account, refusal, readings): the Codex account to run on, or (code, reason) to refuse."""
    if args.provider or args.account == "inherit":
        return None, None, None
    file = Path(args.accounts).expanduser()
    if args.account != "auto" and file.is_file():
        try:
            names = [a["name"] for a in json.loads(file.read_text())["accounts"]]
        except (OSError, ValueError, KeyError, TypeError) as error:
            return None, (2, f"accounts file unusable: {error}"), None
        if args.account not in names:
            return None, (2, f"unknown account: {args.account}"), None
    try:
        data = codex_accounts(args.accounts, args.codex, env)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        return None, (2, f"Codex accounts unreadable: {error}"), None
    if data is None:
        if args.account == "auto":
            return None, None, None
        return None, (2, f"accounts file not found: {args.accounts}"), None
    accounts = data.get("accounts") or []
    by_name = {a["name"]: a for a in accounts}
    if args.resume:
        holders = [a for a in accounts if session_log(args.resume, a["codex_home"])]
        if not holders:
            return None, (2, f"session {args.resume} is in no registered account; "
                             "resume it with --account inherit and its CODEX_HOME"), data
        if args.account not in ("auto", holders[0]["name"]):
            return None, (2, f"session {args.resume} belongs to account {holders[0]['name']}"), data
        name = holders[0]["name"]
    else:
        name = data.get("chosen") if args.account == "auto" else args.account
    unreadable = [f"{a.get('name')}: {a['error']}" for a in accounts if a.get("error")]
    if name is None:
        if accounts and len(unreadable) == len(accounts):
            # Not a quota floor: the readings failed (Codex CLI missing or changed, a login lost).
            return None, (2, "no Codex account could be read: " + "; ".join(unreadable)[:400]), data
        return None, (NO_ACCOUNT_EXIT, "no Codex account is at or above the profile's reserves"
                      + (f" (unreadable: {'; '.join(unreadable)[:300]})" if unreadable else "")), data
    account = by_name.get(name)
    if account is None:
        return None, (2, f"unknown account: {name}"), data
    if not account.get("eligible"):
        if account.get("error"):
            return None, (2, f"account {name} could not be read: {account['error']}"[:400]), data
        return None, (NO_ACCOUNT_EXIT, f"account {name} is below a reserve or blocked"), data
    return account, None, data


def account_summary(account):
    return {key: account.get(key) for key in
            ("name", "codex_home", "weight", "headroom", "weekly_margin", "eligible", "error")}


def openmathos_remaining(team, keychain=(None, None, None), timeout=20):
    """Percent remaining in the team's 5h and week windows, unrounded, and the time of the reading.

    Read by the bundled `openmathos_quota.py` in this launcher's environment, where
    it finds OPENMATHOS_PLATFORM_KEY; `keychain` is its exact Keychain item
    (service, account, path). It prints no key. Raise RuntimeError when the quota
    cannot be read.
    """
    cmd = [sys.executable, "-I", str(OPENMATHOS_QUOTA_READER), f"--team={team}", "--json",
           "--timeout", str(timeout)]
    cmd += [f"--keychain-{name}={value}" for name, value in zip(("service", "account", "path"), keychain)
            if value is not None]
    try:
        # Room for a Keychain access prompt (180 s at most), then the request.
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 200)
    except subprocess.TimeoutExpired:
        raise RuntimeError("openmathos_quota.py did not answer in time") from None
    except OSError as error:
        raise RuntimeError(f"openmathos_quota.py could not run: {error}") from None
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        raise RuntimeError((detail[-1] if detail else
                            f"openmathos_quota.py exited with {result.returncode}")[:300])
    try:
        report = json.loads(result.stdout)
        left = {w["window_id"]: w["remaining_percent"] for w in report["windows"]}
        if set(left) != {"5h", "week"} or any(isinstance(v, bool) or not isinstance(v, (int, float))
                                              for v in left.values()):
            raise ValueError
        left = {name: float(left[name]) for name in ("5h", "week")}
        if not all(math.isfinite(v) for v in left.values()):
            raise ValueError
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise RuntimeError("openmathos_quota.py gave a reading of an unexpected shape") from None
    return {**left, "observed_at": report.get("observed_at")}


def platform_keychain(args):
    """The exact Keychain item of the Platform key, for the quota reader (not the Model API key)."""
    return tuple(getattr(args, f"platform_keychain_{name}", None) for name in ("service", "account", "path"))


def below_reserve(left, reserve):
    """The windows with less than the reserve remaining, rounded for messages."""
    return {name: round(left[name], 2) for name in ("5h", "week") if left[name] < reserve}


def quota_check(args, quota):
    """Read the team's quota while the worker runs; return the reason to stop it, or None.

    Below the reserve the worker goes on and may finish: the launcher says so once
    on stderr and records the time. Only the week window below the stop, or
    QUOTA_FAILURES_TO_STOP unreadable readings in a row, stop it.
    """
    try:
        left = openmathos_remaining(quota["team"], platform_keychain(args))
    except RuntimeError as error:
        quota["failed_readings_in_a_row"] += 1
        quota["last_error"] = str(error)
        if quota["failed_readings_in_a_row"] >= QUOTA_FAILURES_TO_STOP:
            return f"the quota could not be read {quota['failed_readings_in_a_row']} times in a row: {error}"
        return None
    quota["failed_readings_in_a_row"] = 0
    quota["last"] = left
    low = below_reserve(left, quota["reserve_percent"])
    if low and quota["below_reserve_at"] is None:
        quota["below_reserve_at"] = datetime.now(timezone.utc).isoformat()
        print(f"codex_worker: Open Math OS team {quota['team']} is below the {quota['reserve_percent']:g}% "
              f"reserve (remaining {low}): the worker finishes, and is stopped only when the week window "
              f"falls below {quota['stop_percent']:g}% or {QUOTA_FAILURES_TO_STOP} readings in a row fail",
              file=sys.stderr, flush=True)
    if left["week"] < quota["stop_percent"]:
        return (f"{round(left['week'], 2)}% of the team's week window remains, below the "
                f"{quota['stop_percent']:g}% stop")
    return None


def user_zdotdir():
    """The directory holding the user's own zsh startup files."""
    return os.environ.get(USER_ZDOTDIR) or os.environ.get("ZDOTDIR") or str(Path.home())


def write_shell_guard(attempt):
    """Write the attempt's zsh startup files, which run the user's own and then
    unset OPENMATHOS_* (any case), and return their directory. A user file that
    moves ZDOTDIR is followed: the next file is read from the new place."""
    guard = attempt / SHELL_GUARD_DIR
    guard.mkdir()
    for name in SHELL_GUARD_FILES:
        (guard / name).write_text(
            "# Written by codex_worker.py: run the user's own startup file, then remove\n"
            "# the OPENMATHOS_* variables that it may have exported again.\n"
            f'ZDOTDIR="${{{USER_ZDOTDIR}:-$HOME}}"\n'
            f'[[ -r "$ZDOTDIR/{name}" ]] && source "$ZDOTDIR/{name}"\n'
            f'export {USER_ZDOTDIR}="${{ZDOTDIR:-$HOME}}"\n'
            f"export ZDOTDIR={shlex.quote(str(guard))}\n"
            "() { setopt localoptions extendedglob; unset -m '(#i)OPENMATHOS_*' }\n")
    return guard


def deny_read_enforced():
    return sys.platform.startswith("linux")


def deny_read_paths():
    """DENY_READ with `~` expanded and each glob replaced by the files it matches now, sorted, without duplicates."""
    paths = []
    for entry in DENY_READ:
        path = os.path.expanduser(entry)
        paths += sorted(glob.glob(path)) if glob.has_magic(path) else [path]
    return list(dict.fromkeys(paths))


def sandbox_options(args):
    """The sandbox part of the command. `--sandbox` (or `sandbox_mode` on a resume) replaces a permission profile
    entirely, so on Linux read-only and workspace-write go through a profile extending Codex's built-in one with
    DENY_READ unreadable (as plain paths, kept in `args.deny_read_paths`); danger-full-access, and every sandbox
    elsewhere, keep the plain mode."""
    if args.dangerously_bypass_approvals_and_sandbox:
        return ["--dangerously-bypass-approvals-and-sandbox"]
    if args.sandbox != "danger-full-access" and deny_read_enforced():
        base = ":read-only" if args.sandbox == "read-only" else ":workspace"
        args.deny_read_paths = deny_read_paths()
        denied = ", ".join(f'{json.dumps(p)}="none"' for p in args.deny_read_paths)
        return ["-c", 'default_permissions="worker"', "-c", f'permissions.worker.extends="{base}"',
                "-c", f"permissions.worker.filesystem={{{denied}}}"]
    return ["-c", f'sandbox_mode="{args.sandbox}"'] if args.resume else ["--sandbox", args.sandbox]


def build_command(args, attempt):
    shell_env = {"ZDOTDIR": str(attempt / SHELL_GUARD_DIR), USER_ZDOTDIR: user_zdotdir()}
    cmd = [args.codex, "exec"]
    if args.resume:
        cmd.append("resume")
    cmd += ["--model", args.model, "-c", f'model_reasoning_effort={json.dumps(args.effort)}',
            "--disable", "multi_agent", "--disable", "multi_agent_v2",
            "--disable", "apps", "--disable", "plugins", "--disable", "goals", "--json",
            "--ignore-user-config", "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
            "-c", 'shell_environment_policy.inherit="core"',
            "-c", "shell_environment_policy.ignore_default_excludes=false",
            "-c", 'shell_environment_policy.filters={"OPENMATHOS_*"="exclude"}',
            "-c", "shell_environment_policy.set={" + ", ".join(
                f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in shell_env.items()) + "}",
            "--output-last-message", str(attempt / FINAL_MESSAGE)]
    if args.provider:
        cmd += ["-c", f'model_provider="{args.provider}"']
        for key, value in PROVIDERS[args.provider].items():
            cmd += ["-c", f"model_providers.{args.provider}.{key}={json.dumps(value)}"]
    cmd += sandbox_options(args)
    if args.skip_git_repo_check:
        cmd.append("--skip-git-repo-check")
    if args.resume:
        cmd.append(args.resume)
    cmd.append("-")
    return cmd


def session_settings(attempt, model, effort, home=None):
    """Read harness metadata, never model-generated claims of identity/effort.

    These settings describe the local client; the provider's effective reasoning
    budget is not exposed by this evidence. Missing metadata stays unknown.
    """
    info = {"requested": {"model": model, "effort": effort},
            "observed": {"model": [], "effort": []},
            "observation_scope": "local Codex turn_context, not provider confirmation",
            "provider_effective_effort": None,
            "usage": None, "usage_scope": None, "session_log": None}
    thread = None
    try:
        for line in (attempt / "events.jsonl").read_text().splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "thread.started" and thread is None:
                thread = event.get("thread_id")
            elif event.get("type") == "turn.completed":
                info["usage"] = event.get("usage")
                info["usage_scope"] = "Codex session total from turn.completed (cumulative when resumed)"
    except OSError:
        pass
    home = home or os.environ.get("CODEX_HOME", Path.home() / ".codex")
    log = session_log(thread, home)
    logs = [log] if log else []
    if logs:
        info["session_log"] = str(logs[-1])
        record = json.loads((attempt / "process.json").read_text())
        launched = datetime.fromisoformat(record["launched_at"])
        for line in logs[-1].read_text().splitlines():
            try:
                event = json.loads(line)
                if event.get("type") != "turn_context":
                    continue
                if datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")) < launched:
                    continue
                payload = event["payload"]
                for key in ("model", "effort"):
                    value = payload.get(key)
                    if isinstance(value, str) and value not in info["observed"][key]:
                        info["observed"][key].append(value)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    observed = info["observed"]
    info["harness_settings_match"] = observed["model"] == [model] and observed["effort"] == [effort]
    info["mismatch"] = any(value != requested for key, requested in
                           (("model", model), ("effort", effort)) for value in observed[key])
    return info


def launch(args):
    task_dir = Path(args.task_dir).resolve()
    brief = Path(args.brief).resolve() if args.brief else task_dir / "brief.md"
    workdir = Path(args.cd).resolve() if args.cd else Path.cwd()
    if not task_dir.is_dir():
        return fail(f"task directory not found: {task_dir}")
    if not workdir.is_dir():
        return fail(f"working directory not found: {workdir}")
    if not brief.is_file():
        return fail(f"brief not found: {brief}")
    try:
        if parse_start(start_time(os.getpid())) is None or os.getpid() not in process_table():
            return fail("process identity inspection unavailable; worker was not launched")
    except OSError:
        return fail("process identity inspection unavailable; worker was not launched")
    # Only the trusted client receives the Model key. Never pass a Platform key.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OPENMATHOS_")}
    if args.provider:
        name = PROVIDERS[args.provider]["env_key"]
        try:
            key = (os.environ[name] if name in os.environ else
                   keychain_secret(args.keychain_service, args.keychain_account, args.keychain_path)
                   if args.keychain_service is not None else None)
        except RuntimeError as error:
            return fail(str(error))
        if not key or "\n" in key or "\r" in key:
            return fail("Open Math Model API credential unavailable or invalid; "
                        "set OPENMATHOS_API_KEY or explicitly configure a Keychain item")
        env[name] = key
    account, refusal, readings = pick_account(args, env)
    if refusal:
        code, reason = refusal
        accounts = [account_summary(a) for a in (readings or {}).get("accounts", [])]
        print(json.dumps({"error": f"nothing launched: {reason}", "accounts": accounts}))
        return code
    if account:
        env["CODEX_HOME"] = account["codex_home"]
    args.codex_account = account
    quota = None
    team = getattr(args, "openmathos_team", None)
    if args.provider == "openmathos" and not team:
        return fail("nothing launched: --provider openmathos requires --openmathos-team, the explicit Open Math "
                    "OS team whose quota pays for the worker")
    if args.provider == "openmathos":
        try:
            left = openmathos_remaining(team, platform_keychain(args))
        except RuntimeError as error:
            # Not a quota floor: the reading failed (Platform key, network, a changed answer).
            return fail(f"nothing launched: the Open Math OS quota of team {team} could not be read: {error}")
        low = below_reserve(left, args.reserve_percent)
        if low:
            print(json.dumps({"error": f"nothing launched: Open Math OS team {team} is below the "
                                       f"{args.reserve_percent:g}% reserve (remaining {low})",
                              "openmathos_quota": {"team": team, "reserve_percent": args.reserve_percent,
                                                   "at_launch": left}}))
            return OPENMATHOS_RESERVE_EXIT
        quota = {"team": team, "reserve_percent": args.reserve_percent,
                 "stop_percent": args.stop_percent, "poll_minutes": args.quota_poll,
                 "at_launch": left, "last": left, "below_reserve_at": None, "stopped": None,
                 "failed_readings_in_a_row": 0}
    args.openmathos_quota = quota
    # The lock serializes launches of one task from the concurrency check until
    # the new attempt's process record exists, so two launchers cannot both
    # pass the check. The kernel releases it if the launcher dies.
    lock = open(task_dir / ".launch.lock", "a")
    handed_over = False
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not getattr(args, "allow_concurrent", False):
            busy = live_attempts(task_dir)
            if busy:
                print(json.dumps({"error": "another attempt of this task may still be running or "
                                           "have left processes whose end is unconfirmed; check it "
                                           "with status and resolve it with cancel, or pass "
                                           "--allow-concurrent for an intentional parallel trial "
                                           "with disjoint outputs",
                                  "attempts": busy}))
                return 2
        try:
            attempt = next_attempt(task_dir)
        except RuntimeError as error:
            return fail(str(error))
        (attempt / "brief.md").write_text(brief.read_text())
        try:
            guard = write_shell_guard(attempt)
        except OSError as error:
            # Recorded like a failed spawn: nothing started, so it blocks nothing.
            write_atomic(attempt / "exit-status", "2\n")
            print(json.dumps({"attempt_dir": str(attempt), "exit_code": 2,
                              "error": f"shell startup guard not written; nothing launched: {error}"}))
            return 2
        # Also for shells the client starts itself, such as a shell snapshot.
        env[USER_ZDOTDIR] = user_zdotdir()
        env["ZDOTDIR"] = str(guard)
        cmd = build_command(args, attempt)
        launched_at = datetime.now(timezone.utc).isoformat()
        # Intention recorded before spawning: if the launcher dies before the
        # process record exists, status still shows what was being launched.
        write_atomic(attempt / "launch.json", json.dumps({
            "attempt_dir": str(attempt), "launcher_pid": os.getpid(), "launched_at": launched_at,
            "workdir": str(workdir), "command": cmd,
            "codex_account": account and account_summary(account),
            "max_minutes": args.max_minutes, **({"openmathos_quota": quota} if quota else {}),
            "brief_sha256": hashlib.sha256((attempt / "brief.md").read_bytes()).hexdigest()},
            indent=2) + "\n")
        try:
            with open(attempt / "brief.md") as stdin, open(attempt / "events.jsonl", "w") as out, \
                    open(attempt / "stderr.log", "w") as err:
                proc = subprocess.Popen(cmd, stdin=stdin, stdout=out, stderr=err, cwd=workdir,
                                        env=env, start_new_session=True)
        except OSError as error:
            code = 126 if isinstance(error, PermissionError) else 127
            write_atomic(attempt / "exit-status", f"{code}\n")
            print(json.dumps({"attempt_dir": str(attempt), "exit_code": code,
                              "error": str(error)}))
            return code
        handed_over = True
    finally:
        if not handed_over:
            lock.close()
    return supervise(args, attempt, proc, cmd, workdir, launched_at, lock)


def supervise(args, attempt, proc, cmd, workdir, launched_at, lock):
    """Follow a spawned worker; always attempt cleanup and the outcome records.

    Everything after a successful spawn runs inside one guarded region. A failure
    there (process inspection, the process record, the wait loop) stops the
    worker, because an unrecorded worker could not be verified or cancelled.
    Cleanup failure does not prevent recording the worker's exit status.
    """
    known = {}
    cancelling = False
    errors = []

    def forward(signum, _frame):
        nonlocal cancelling
        if cancelling:
            return  # another signal must not recursively restart cleanup
        cancelling = True
        stop_tree(proc.pid, proc.pid, args.grace, known=known)

    code = None
    timed_out = False
    quota_stopped = False
    account = getattr(args, "codex_account", None)
    quota = getattr(args, "openmathos_quota", None)
    try:
        try:
            started = start_time(proc.pid)
            known[proc.pid] = (parse_start(started), cmd[0])
            record = {"attempt_dir": str(attempt), "pid": proc.pid, "pgid": proc.pid,
                      "started": started, "launcher_pid": os.getpid(),
                      "launched_at": launched_at, "workdir": str(workdir), "command": cmd}
            write_atomic(attempt / "process.json", json.dumps(record, indent=2) + "\n")
        finally:
            lock.close()
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, forward)
        deadline = time.monotonic() + 60 * args.max_minutes if args.max_minutes else None
        poll = 60 * args.quota_poll if quota else None
        next_check = time.monotonic() + poll if quota else None
        while True:
            remember_tree(proc.pid, proc.pid, known)
            try:
                code = proc.wait(timeout=0.5)
                break
            except (InterruptedError, subprocess.TimeoutExpired):
                if cancelling:
                    continue
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    cancelling = True
                    stop_tree(proc.pid, proc.pid, args.grace, known=known)
                    break
                if next_check is not None and time.monotonic() >= next_check:
                    reason = quota_check(args, quota)
                    next_check = time.monotonic() + poll
                    if reason and not cancelling:
                        if proc.poll() is not None:
                            # It ended on its own during the reading: it keeps its own code.
                            quota["stop_after_exit"] = reason
                        else:
                            # Stopped as at the time limit, with the same cleanup and records.
                            quota["stopped"] = reason
                            quota_stopped = True
                            cancelling = True
                            stop_tree(proc.pid, proc.pid, args.grace, known=known)
                            break
                continue
        code = (TIME_LIMIT_EXIT if timed_out else OPENMATHOS_RESERVE_EXIT if quota_stopped
                else (128 - code if code < 0 else code))
    except Exception as error:
        errors.append(f"supervision: {type(error).__name__}: {error}")
    finally:
        cancelling = True
        survivors = None
        try:
            survivors = stop_tree(proc.pid, proc.pid, args.grace, known=known)
            cleanup = "confirmed" if not survivors else "incomplete"
        except Exception as error:
            cleanup = "unknown"
            errors.append(f"cleanup: {type(error).__name__}: {error}")
        try:
            if proc.poll() is None:
                # Cleanup did not stop the worker: signal the child we still hold
                # (its PID cannot be reused before it is reaped), then reap it.
                try:
                    proc.wait(timeout=max(args.grace, 1))
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
            if code is None:
                code = 128 - proc.returncode if proc.returncode < 0 else proc.returncode
        except Exception as error:
            errors.append(f"reaping: {type(error).__name__}: {error}")
        if (timed_out or quota_stopped) and proc.returncode is None:
            code = None  # not reaped: the attempt stays unresolved, not finished
        try:
            settings = session_settings(attempt, args.model, args.effort,
                                        home=account and account["codex_home"])
            settings["requested"]["provider"] = args.provider or "default"
        except Exception as error:
            settings = {"requested": {"model": args.model, "effort": args.effort,
                                       "provider": args.provider or "default"},
                        "observed": {}, "harness_settings_match": False,
                        "mismatch": False, "error": str(error)}
        settings["deny_read"] = (getattr(args, "deny_read_paths", None)
                                 if 'default_permissions="worker"' in cmd else None)
        settings["requested"]["max_minutes"] = args.max_minutes
        settings["time_limit_reached"] = timed_out
        if account:
            settings["codex_account"] = account_summary(account)
        if quota:
            settings["openmathos_quota"] = quota
        settings["surviving_processes"] = survivors
        if survivors or cleanup == "unknown":
            # Start times let a later `cancel` stop exactly these processes; when
            # cleanup could not be checked, that is every process tracked during the run.
            tracked = survivors or {pid: ident[1] for pid, ident in known.items()}
            settings["surviving_identities"] = {
                str(pid): {"command": known[pid][1] if pid in known else command,
                           "started": known[pid][0].isoformat() if pid in known and known[pid][0] else None}
                for pid, command in tracked.items()}
        settings["cleanup"] = cleanup
        result_source = None
        if code is not None:
            try:
                result_source = publish_result(attempt)
            except (OSError, ValueError) as error:
                errors.append(f"result: {type(error).__name__}: {error}")
        settings["result_source"] = result_source
        if errors:
            settings["launcher_errors"] = errors
        try:
            write_atomic(attempt / "settings.json", json.dumps(settings, indent=2) + "\n")
        except Exception as error:
            errors.append(f"settings record: {type(error).__name__}: {error}")
        # The worker's outcome is recorded whenever it is known, independently of
        # metadata and cleanup. Unknown means the worker could not be reaped:
        # no exit status is written, so status keeps the attempt unresolved.
        exit_recorded = False
        if code is not None:
            try:
                write_atomic(attempt / "exit-status", f"{code}\n")
                exit_recorded = True
            except Exception as error:
                errors.append(f"exit record: {type(error).__name__}: {error}")
    report = {"attempt_dir": str(attempt), "exit_code": code, "exit_recorded": exit_recorded,
              "result": str(attempt / "result.md"), "result_source": result_source,
              "final_message": str(attempt / FINAL_MESSAGE), "cleanup": cleanup,
              "time_limit_reached": timed_out, "codex_account": account and account["name"],
              "surviving_processes": survivors,
              "settings": {k: settings.get(k) for k in ("observed", "harness_settings_match", "mismatch")}}
    if quota:
        report["openmathos_quota"] = quota
    if errors:
        report["errors"] = errors
    print(json.dumps(report))
    if code is None or not exit_recorded:
        return 1 if code in (None, 0) else code
    return code


def live_attempts(task_dir):
    """Attempts of a task that may still have processes: a replacement must wait for them.

    That is a running or unverified worker, a finished worker whose cleanup was
    not confirmed (survivors, or inspection failed), and an interrupted attempt
    (launcher and worker gone without an exit status) that left processes behind.
    A failed spawn, which started nothing, does not block.
    """
    busy = []
    for path in sorted(task_dir.glob("attempt-*")):
        if not (path.is_dir() and re.fullmatch(r"attempt-\d+", path.name)):
            continue
        try:
            record, state = inspect(path)
            if state["state"] == "interrupted" and record is not None:
                left = leftovers(path, record)
                if left:
                    state = {**state, "leftover_processes": left}
        except (OSError, ValueError, KeyError) as error:
            record, state = None, {"state": "unverified", "note": f"cannot inspect the attempt: {error}"}
        if (state["state"] in ("running", "unverified")
                or (state["state"] == "finished" and state.get("cleanup") in ("incomplete", "unknown"))
                or (state["state"] == "other-launcher" and state.get("cleanup") != "confirmed")
                or state.get("leftover_processes")):
            busy.append({"attempt_dir": str(path), **state})
    return busy


def cleanup_state(attempt, record):
    """Whether a finished attempt's processes are confirmed stopped."""
    try:
        if json.loads((attempt / "cleanup.json").read_text()).get("cleanup") == "confirmed":
            return "confirmed"  # a later `cancel` confirmed it
    except (OSError, ValueError):
        pass
    try:
        cleanup = json.loads((attempt / "settings.json").read_text()).get("cleanup")
    except FileNotFoundError:
        # Supervision never ran: with no process record either, the spawn failed.
        return "not-applicable" if record is None else "unknown"
    except (OSError, ValueError):
        return "unknown"
    return cleanup if cleanup in ("confirmed", "incomplete") else "unknown"


def attempt_dir(args):
    if args.attempt_dir:
        return Path(args.attempt_dir).resolve()
    task_dir = Path(args.task_dir).resolve()
    attempts = [p for p in task_dir.glob("attempt-*") if re.fullmatch(r"attempt-\d+", p.name)]
    if not attempts:
        return None
    return max(attempts, key=lambda p: int(p.name.split("-")[1]))


def foreign_state(attempt, record):
    """State of an attempt this launcher did not start, or None for its own.

    Its own attempts have `launch.json`, written before any spawn (older ones at
    least a process record without a reservation). A directory with no
    launcher record is a native subagent's attempt or one prepared by hand: it
    started nothing here. A different launcher's attempt is read from its own records
    and never signalled from here.
    """
    if (attempt / "launch.json").exists():
        return None
    if (attempt / "run.json").exists():
        # An Open Math VM worker's attempt (vm_worker.py, which names itself in run.json): it may run while it
        # holds its VM slot. An unreadable run.json counts as such an attempt.
        try:
            run = json.loads((attempt / "run.json").read_text())
        except (OSError, ValueError):
            run = None
        if run is None or (isinstance(run, dict) and run.get("launcher") == "frontier-orchestrator vm_worker.py"):
            slot = run.get("slot") if isinstance(run, dict) else None
            holding = not isinstance(slot, str) or Path(slot).exists()
            return {"state": "other-launcher", "cleanup": "pending" if holding else "confirmed",
                    "note": "an Open Math VM worker's attempt: follow and stop it with vm_worker.py wait, "
                            "status and stop" + ("; it still holds its VM slot" if holding else "")}
    finished = (attempt / "exit-status").exists()
    if record is None and not finished:
        return {"state": "not-launched",
                "note": "no launcher record: a native subagent's attempt or one prepared by hand; "
                        "codex_worker.py started nothing here (stop a subagent with TaskStop)"}
    if not ((record is not None and "reservation" in record) or (attempt / "outcome.json").exists()):
        return None
    cleanup = "pending" if not finished else "unknown"
    for name in ("cleanup.json", "outcome.json"):
        try:
            value = json.loads((attempt / name).read_text()).get("cleanup")
        except (OSError, ValueError):
            continue
        if finished and value in ("confirmed", "incomplete"):
            cleanup = value
            break
    return {"state": "other-launcher", "cleanup": cleanup,
            "note": "another launcher owns this attempt. Use the original launcher to check or stop it."}


def inspect(attempt):
    """Return (record, state); record is None when process.json was never written."""
    status_file = attempt / "exit-status"
    record_file = attempt / "process.json"
    record = json.loads(record_file.read_text()) if record_file.exists() else None
    foreign = foreign_state(attempt, record)
    if foreign is not None:
        return record, foreign
    if status_file.exists():
        # The worker's exit and the cleanup of what it started are separate facts.
        return record, {"state": "finished", "exit_code": int(status_file.read_text().strip()),
                        "cleanup": cleanup_state(attempt, record)}
    if record is None:
        recorded = (attempt / "launch.json").exists()
        return None, {"state": "unverified", "launch_recorded": recorded,
                      "note": "no process record: the launch failed or was cut short; "
                              + ("launch.json shows what was being launched; " if recorded else "")
                              + "check for a codex process of this attempt by hand"}
    pid = record["pid"]
    live_cmd = command_line(pid)
    ours = live_cmd is not None and "exec" in live_cmd and str(attempt) in live_cmd
    if ours and start_time(pid) == record["started"]:
        return record, {"state": "running"}
    if ours:
        return record, {"state": "unverified",
                        "note": "a process with this attempt's command is alive but its start "
                                "time differs from the record; nothing is signalled"}
    return record, {"state": "interrupted",
                    "note": "no exit-status and the recorded process is gone or reused"}


def leftover_window(attempt, record):
    """Start-time window of processes that may belong to a finished attempt."""
    began = parse_start(record.get("started"))
    if began is None:
        return None
    status_file = attempt / "exit-status"
    ended = (datetime.fromtimestamp(status_file.stat().st_mtime, timezone.utc)
             if status_file.exists() else datetime.now(timezone.utc))
    return (began, ended)


def leftovers(attempt, record, grace=None):
    """Find, or with a grace period stop, processes left by an attempt whose worker is gone."""
    if command_line(record["pgid"]) is not None:
        return {}  # the group id now belongs to a live leader: never touch it
    window = leftover_window(attempt, record)
    if window is None:
        return {}
    if grace is None:
        return tree(record["pid"], record["pgid"], follow_root=False, window=window)
    return stop_tree(record["pid"], record["pgid"], grace, follow_root=False, window=window)


def recorded_identities(attempt):
    """The processes the launcher recorded for a later `cancel`, with verifiable start times."""
    try:
        recorded = json.loads((attempt / "settings.json").read_text()).get("surviving_identities") or {}
    except (OSError, ValueError):
        recorded = {}
    identities = {}
    for pid, info in recorded.items():
        try:
            began = datetime.fromisoformat(info.get("started"))
        except (TypeError, ValueError):
            continue
        identities[int(pid)] = (began, info.get("command"))
    return identities


def stop_recorded(attempt, grace):
    """Stop the survivors the launcher recorded (by start time); return those still alive."""
    identities = recorded_identities(attempt)

    def current():
        table = process_table()
        return {pid: ident for pid, ident in identities.items() if pid in table and table[pid][2] == ident[0]}

    live = current()
    deadline = time.monotonic() + grace
    while live and time.monotonic() < deadline:
        signal_tree(live, signal.SIGTERM)
        time.sleep(0.5)
        live = current()
    if live:
        signal_tree(live, signal.SIGKILL)
        time.sleep(1)
        live = current()
    return {pid: ident[1] for pid, ident in live.items()}


def status(args):
    attempt = attempt_dir(args)
    if attempt is None:
        return fail("no attempt found")
    record, state = inspect(attempt)
    left = leftovers(attempt, record) if record and state["state"] in ("finished", "interrupted") else {}
    print(json.dumps({"attempt_dir": str(attempt), **state, "leftover_processes": left}))
    return 0


def cancel(args):
    attempt = attempt_dir(args)
    if attempt is None:
        return fail("no attempt found")
    record, state = inspect(attempt)
    if state["state"] in ("not-launched", "other-launcher"):
        print(json.dumps({"attempt_dir": str(attempt), "before": state["state"], **state,
                          "surviving_processes": None,
                          "note": state["note"] + "; nothing was signalled"}))
        return 3
    unchecked = state["state"] == "finished" and state.get("cleanup") in ("incomplete", "unknown")
    if state["state"] == "unverified" or (record is None and not unchecked) \
            or (unchecked and not recorded_identities(attempt)):
        print(json.dumps({"attempt_dir": str(attempt), "before": state["state"], **state,
                          "surviving_processes": None,
                          "note": "process identity unavailable; nothing was signalled"
                                  + ("; check by hand that nothing of this attempt runs, then launch "
                                     "the replacement with --allow-concurrent" if unchecked else "")}))
        return 3
    if state["state"] == "running":
        survivors = stop_tree(record["pid"], record["pgid"], args.grace)
        deadline = time.monotonic() + args.grace
        while not (attempt / "exit-status").exists() and time.monotonic() < deadline:
            if command_line(record["launcher_pid"]) is None:
                break
            time.sleep(0.5)
    else:
        # The worker is gone: only processes of its group started during the
        # attempt can be traced, with the survivors the launcher recorded;
        # other descendants that left the group cannot.
        try:
            survivors = leftovers(attempt, record, args.grace) if record else {}
            if unchecked:
                survivors.update(stop_recorded(attempt, args.grace))
        except OSError as error:
            print(json.dumps({"attempt_dir": str(attempt), "before": state["state"], **state,
                              "surviving_processes": None,
                              "note": f"process inspection unavailable: {error}"}))
            return 3
        if not survivors and unchecked:
            # Confirmation that lets an ordinary replacement launch again.
            write_atomic(attempt / "cleanup.json", json.dumps(
                {"cleanup": "confirmed", "by": "cancel",
                 "confirmed_at": datetime.now(timezone.utc).isoformat()}, indent=2) + "\n")
    _, final = inspect(attempt)
    print(json.dumps({"attempt_dir": str(attempt), "before": state["state"], **final,
                      "surviving_processes": survivors}))
    return 0 if not survivors else 2


def main(argv=None):
    # The whole docstring, exit codes included, is the help: the guides point here.
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="action", required=True)

    run = sub.add_parser("launch", help="start one worker attempt and wait for it")
    run.add_argument("--task-dir", required=True)
    run.add_argument("--brief", help="brief file (default: TASK_DIR/brief.md)")
    run.add_argument("--cd", metavar="DIR",
                     help="worker's working directory, e.g. its worktree (default: current)")
    run.add_argument("--model", required=True)
    run.add_argument("--effort", required=True, choices=("low", "medium", "high", "xhigh", "max", "ultra"))
    run.add_argument("--sandbox", choices=SANDBOXES, default="workspace-write")
    run.add_argument("--provider", choices=sorted(PROVIDERS),
                     help="inference provider other than the logged-in OpenAI account")
    run.add_argument("--keychain-service", help="exact Keychain service; requires --keychain-account")
    run.add_argument("--keychain-account", help="exact Keychain account; requires --keychain-service")
    run.add_argument("--keychain-path", help="Keychain file (default for explicit lookup: login Keychain)")
    run.add_argument("--openmathos-team", metavar="TEAM",
                     help="with --provider openmathos, required: the explicit Open Math OS team id (o-…) "
                          "whose quota pays for the worker")
    run.add_argument("--platform-keychain-service",
                     help="exact Keychain service of the Platform key for the quota readings; "
                          "requires --platform-keychain-account")
    run.add_argument("--platform-keychain-account",
                     help="exact Keychain account of the Platform key; requires --platform-keychain-service")
    run.add_argument("--platform-keychain-path",
                     help="Keychain file of the Platform key (default for explicit lookup: login Keychain)")
    run.add_argument("--reserve-percent", type=float, default=OPENMATHOS_RESERVE_PERCENT,
                     help="with --provider openmathos: launch nothing when the team's 5h or week window "
                          f"has less than this percentage remaining (default {OPENMATHOS_RESERVE_PERCENT}, "
                          "the profile's Open Math reserve; lower it only on the user's instruction)")
    run.add_argument("--stop-percent", type=float, default=OPENMATHOS_STOP_PERCENT,
                     help="with --provider openmathos: stop the running worker when the team's week window "
                          f"has less than this percentage remaining (default {OPENMATHOS_STOP_PERCENT}, "
                          "between 0 and --reserve-percent; lower it only on the user's instruction)")
    run.add_argument("--quota-poll", type=float, default=QUOTA_POLL_MINUTES, metavar="MINUTES",
                     help="with --provider openmathos: minutes between quota readings while the worker "
                          f"runs (default {QUOTA_POLL_MINUTES})")
    run.add_argument("--resume", metavar="SESSION_ID", help="continue an earlier session")
    run.add_argument("--skip-git-repo-check", action="store_true",
                     help="only for a non-Git project the user explicitly approved")
    run.add_argument("--ignore-user-config", action="store_true",
                     help="compatibility flag; user config is always ignored for isolated workers")
    run.add_argument("--dangerously-bypass-approvals-and-sandbox", action="store_true",
                     help="'yolo' mode: only on the user's explicit choice")
    run.add_argument("--allow-concurrent", action="store_true",
                     help="launch even if another attempt of this task may be running "
                          "(an intentional parallel trial with disjoint outputs)")
    run.add_argument("--account", default="auto",
                     help="auto (default), inherit (keep CODEX_HOME, no quota check), "
                          "or an account of the accounts file")
    run.add_argument("--accounts", default=ACCOUNTS_FILE,
                     help=f"Codex accounts file (default {ACCOUNTS_FILE})")
    run.add_argument("--max-minutes", type=float,
                     help="stop the worker at this wall-clock limit and exit with 124")
    run.add_argument("--codex", default="codex", help="Codex CLI executable")
    run.add_argument("--grace", type=float, default=20)

    for name, helptext in (("status", "report the state of an attempt"),
                           ("cancel", "stop an attempt and its attributable child processes")):
        p = sub.add_parser(name, help=helptext)
        where = p.add_mutually_exclusive_group(required=True)
        where.add_argument("--attempt-dir")
        where.add_argument("--task-dir", help="use its latest attempt")
        p.add_argument("--grace", type=float, default=20)

    args = parser.parse_args(argv)
    if args.action == "launch":
        if ((args.keychain_service is None) != (args.keychain_account is None)
                or (args.keychain_path is not None and args.keychain_service is None)):
            parser.error("Keychain lookup requires both --keychain-service and --keychain-account")
        if any(value is not None and not value.strip() for value in
               (args.keychain_service, args.keychain_account, args.keychain_path)):
            parser.error("Keychain options must not be empty")
        if ((args.platform_keychain_service is None) != (args.platform_keychain_account is None)
                or (args.platform_keychain_path is not None and args.platform_keychain_service is None)):
            parser.error("Platform Keychain lookup requires both --platform-keychain-service and "
                         "--platform-keychain-account")
        if any(value is not None and not value.strip() for value in
               (args.platform_keychain_service, args.platform_keychain_account,
                args.platform_keychain_path, args.openmathos_team)):
            parser.error("--openmathos-team and the Platform Keychain options must not be empty")
        if args.provider == "openmathos":
            if args.openmathos_team is None:
                parser.error("--provider openmathos requires --openmathos-team, the explicit Open Math OS "
                             "team id (o-…) whose quota pays for the worker")
            if not (math.isfinite(args.reserve_percent) and 0 <= args.reserve_percent < 100):
                parser.error("--reserve-percent must lie in [0, 100)")
            if not (math.isfinite(args.stop_percent) and 0 <= args.stop_percent <= args.reserve_percent):
                parser.error(f"--stop-percent ({args.stop_percent:g}) must lie between 0 and "
                             f"--reserve-percent ({args.reserve_percent:g})")
            if not (math.isfinite(args.quota_poll) and args.quota_poll > 0):
                parser.error("--quota-poll must be a positive number of minutes")
        if args.max_minutes is not None and not (math.isfinite(args.max_minutes)
                                                 and args.max_minutes > 0):
            parser.error("--max-minutes must be a positive number")
        if args.provider and args.account not in ("auto", "inherit"):
            parser.error("--account selects a logged-in OpenAI account; it does not apply to --provider")
    return {"launch": launch, "status": status, "cancel": cancel}[args.action](args)


if __name__ == "__main__":
    sys.exit(main())
