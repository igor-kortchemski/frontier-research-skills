#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Launch, follow, stop, collect and clean up one Open Math OS VM worker without the browser.

A VM worker is one chat of the hosted agent of an Open Math OS team, working with a shell on the team's VM.
Everything goes through the documented Platform API (https://os.openmathmodel.org/v1/doc). `launch` checks that
the chat offers the model and the effort (`model_catalog`), wakes the VM (`wake`), creates a new project with
model training off (and checks it), creates the chat (`chat_create`, titled `--session`; the platform names it),
uploads the given files (`files_upload`, each read back with `files_download` and compared by SHA-256), then
sends the brief with the model and effort (`chat_say`). `--route runtime` launches through the web app's own
undocumented runtime protocol for compatibility with older runs. `stop` and `fetch` then use it too.
It launches nothing when the team's quota cannot be read, when either the 5h or the week window has less than
`--reserve-percent` (5, the profile's Open Math reserve) remaining, or when `--max-vm-workers` (4) runs
launched by this script or by the Lean orchestrator's `vm_worker.py`, from any campaign of this user, are
still running: each run holds a slot file in `--slots-dir` until it ends. A slot whose slot file or
run.json cannot be read still counts, with a warning naming it: check in the web app that its chat has
stopped, then delete that file.
`launch --task-dir` on a research-records task creates the task's next `attempt-N/` as the run directory,
and copies the brief there, under the task's `.launch.lock` and only when no other attempt of the task may
still run (as `codex_worker.py` judges it; `--allow-concurrent` overrides);
`--run-dir` names a run directory directly, for projects without such records.

`wait` follows the run through `session_history` and interrupts it on its own input-token cap (set at launch),
a loop, a time limit (`--max-minutes`, 40, counted from the turn's start, so that running `wait` again does not
extend it), an unreadable quota or history, or any unexpected error. A run that started may finish below the
reserve: `wait` interrupts it only when less than `--stop-percent` (2, set at launch) of the weekly window
remains. `wait` ends with the turn. For a follow-up, run `wait --follow-up --send FILE`: it sends FILE's text
with the launch's model and effort (`--effort` changes the effort: a message that names no model would run the
platform's default model), checks that the chat recorded them (exit 5 otherwise), and counts its caps from its
start; without `--send` it waits for a message sent in the browser. A follow-up is new work: none is sent below
the reserve (exit 7) or on an unreadable quota (exit 4), and its turn takes a VM slot again (exit 9 at the cap,
nothing sent; a message already in the chat is followed above the cap). If that `wait` stops before the turn
ends, run `wait` again, with or without `--follow-up`, and it resumes.
`stop` interrupts the run (`chat_stop`, background Ultramath runs left alone) and cancels a pending
follow-up; a `wait` following the run then ends (exit 11). `fetch` downloads the project's
handoff/ folder, subfolders included (waking the VM if it sleeps, which can take minutes: run it in the
background), compares each file with the SHA-256 the agent printed (through handoff/ or from inside it), and
records in run.json whether it verified the chat's final state; a file without a printed SHA-256 is reported
unverified and makes `fetch` exit with 1. `delete`, once the chat's turn has ended and such a fetch verified it,
saves the chat's transcript to `RUN_DIR/history.json` and the whole project (files and chats) to
`RUN_DIR/project.zip`, then moves the project to the team's trash; `restore` takes it back. Only the team's
owner deletes a project for good, in the web app. `status` prints one line. `wait` and `status` save the run's
own token counts in `RUN_DIR/usage.json`; everything else about a run is kept in `RUN_DIR/run.json`. The
platform adds reminder records (`reminders_paused`, `reminder_*`) to an idle chat after its turn: they are
left out when reading whether a turn has ended.

The Platform key comes from OPENMATHOS_PLATFORM_KEY, which wins even when empty or invalid, or else from the
exact macOS Keychain item named by `--keychain-service` and `--keychain-account` (`--keychain-path` selects
another keychain). There is no implicit Keychain lookup. `launch` records the item's names (never the key) in
run.json, even when the variable won, and later commands on the run reuse them. The key and the runtime ticket
are never printed, and child processes (curl, security) receive no OPENMATHOS_* variable. The team is always
explicit (`--team`).

The operations are documented, but not the fields of the chat's records (`session_history`), which the launch
check, the caps and `usage.json` read. So `launch` reads the chat back after sending the brief: its first
message must be the brief with the model and effort sent, and the first model call must run that model at that
effort; otherwise the run is interrupted (exit 5). When no model call has appeared within `--verify-seconds`,
`wait` finishes the check. The runtime route speaks IPC 6 over the WebSocket subprotocol `agent-vm-runtime-v1`
and was tested on runtime 0.55.0; when the platform runs another release with the same IPC version, it opens the
runtime with that version, says so on stderr and records it in run.json; it stops when the IPC version or the
subprotocol changes. `runtime` prints the platform's runtime version and whether the runtime route can drive
it, and launches nothing.

Exit codes: 0 done (or, for `launch`, started), 2 time limit, 3 token or loop cap (run interrupted), 4 quota or
history unreadable (`launch`: nothing launched; `wait --follow-up`: nothing sent; `wait`: run interrupted), 5 the
launch or follow-up check failed (run interrupted), or, on the runtime route, the runtime changed (another IPC
version or subprotocol: nothing sent); check compatibility before retrying, 6 a limit
was reached but the interruption failed (the run may still be spending: stop it), 7 quota reserve (`launch`: nothing
launched; `wait --follow-up`: nothing sent) or quota stop (`wait`: run interrupted), 8 unexpected error in `wait`
(run interrupted), 9 the cap on running VM workers (nothing launched or sent), or with `--task-dir` another attempt
of the task that may still run (nothing launched), 10 (`wait`) the brief of a launch, or a follow-up, that failed
while sending never reached the chat (nothing to interrupt, slot released), 11 (`wait`) `stop` interrupted the run
meanwhile (slot released, a pending follow-up cancelled), 1 other errors, including a refused `delete` or `restore`.
When `launch` fails after the brief was or may have been sent, it says so and keeps the slot: the agent may be
running; when it is killed after sending the brief, `wait` finishes its launch check. `stop --release` frees the
slot when the interruption fails, after a check in the web app, or when the launch stopped before creating its
project or its chat (a slot of a launch without a project also stops counting after 10 minutes). Error texts from
the platform are stripped of the key. `fetch` skips a listed file whose name is not a plain file name. Unix only
(`fcntl`). Standard library and curl only.
"""
# Adapted from the Lean orchestration workflow. Changes include explicit
# team selection, usage limits, task directories and verified handoffs.
# Attribution: Scott Armstrong, LeanAutoformalizationSkills, copyright 2026,
# and subsequent orchestrator adaptations; CC BY 4.0, without warranty.
# https://github.com/scottnarmstrong/LeanAutoformalizationSkills
# https://creativecommons.org/licenses/by/4.0/
import argparse
import base64
import fcntl
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import quote

HOST = "os.openmathmodel.org"
BASE = f"https://{HOST}/v1"
KEY_NAME = "OPENMATHOS_PLATFORM_KEY"
# IPC and PROTOCOL are the contract this client implements; TESTED_RUNTIME is the last web-app release it was
# tested on (0.52.0 to 0.55.0 changed no payload).
TESTED_RUNTIME, IPC, PROTOCOL = "0.55.0", 6, "agent-vm-runtime-v1"
RUNTIME_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]{0,31}$")
DEFAULT_VERIFY_SECONDS = 120
SESSION_NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
DEFAULT_MAX_INPUT_TOKENS = 20_000_000
DEFAULT_RESERVE_PERCENT = 5  # the profile's Open Math reserve, on each window
DEFAULT_STOP_PERCENT = 2  # `wait` interrupts a run below this share of the weekly window
# Shared with the Lean orchestrator's vm_worker.py, so that every VM run of this user counts against one cap.
DEFAULT_SLOTS_DIR = "~/.cache/lean-orchestrator/vm-slots"
VM_LAUNCHER = "frontier-orchestrator vm_worker.py"  # run.json's "launcher"; codex_worker.py matches it
DEFAULT_UNDELIVERED_SECONDS = 600  # a brief that may not have been sent and is still absent from the chat
NO_PROJECT_SLOT_SECONDS = 600  # a slot whose launch stopped before creating its project counts no longer
HANDOFF_DEPTH = 8  # `fetch` follows subfolders of handoff/ this deep


class Exit(RuntimeError):
    """An error with its own exit code (see above)."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------------------------------------
# Credentials


def child_environment():
    """Do not pass any Open Math credential variables to child processes."""
    return {name: value for name, value in os.environ.items()
            if not name.casefold().startswith("openmathos_")}


def normalize_key(value):
    # Preserve spaces; remove one terminal line ending, not extra blank lines.
    key = value[:-2] if value.endswith("\r\n") else value.removesuffix("\n").removesuffix("\r")
    if not key or "\n" in key or "\r" in key:
        raise RuntimeError("the Platform key is empty or multiline")
    return key


def keychain_secret(service, account, path=None):
    """Read only the designated item; never expose security's diagnostics."""
    try:
        found = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", service, "-a", account, "-w",
             str(path if path is not None else Path.home() / "Library/Keychains/login.keychain-db")],
            capture_output=True, text=True, timeout=180, env=child_environment())
    except subprocess.TimeoutExpired:
        raise RuntimeError("Keychain access timed out; check the macOS access prompt") from None
    except (OSError, UnicodeError):
        return None
    return found.stdout if found.returncode == 0 else None


LOCATOR = None  # {"keychain_service", "keychain_account", "keychain_path"} or None
_KEY = None


def set_locator(args, record=None):
    """Take the Keychain item's names from the options, or else from the run's record."""
    global LOCATOR, _KEY
    service, account = getattr(args, "keychain_service", None), getattr(args, "keychain_account", None)
    path = getattr(args, "keychain_path", None)
    if (service is None) != (account is None) or (path is not None and service is None):
        raise RuntimeError("Keychain lookup requires both --keychain-service and --keychain-account")
    if any(value is not None and not value.strip() for value in (service, account, path)):
        raise RuntimeError("Keychain options must not be empty")
    _KEY = None
    if service is not None:
        LOCATOR = {"keychain_service": service, "keychain_account": account, "keychain_path": path}
        return
    saved = (record or {}).get("credential")
    if isinstance(saved, dict) and isinstance(saved.get("keychain_service"), str) \
            and isinstance(saved.get("keychain_account"), str):
        LOCATOR = {"keychain_service": saved["keychain_service"], "keychain_account": saved["keychain_account"],
                   "keychain_path": saved.get("keychain_path") if isinstance(saved.get("keychain_path"), str)
                   else None}
    else:
        LOCATOR = None


def credential_record():
    """What run.json keeps about the key: where it came from and the Keychain item's names, never the key.

    The names are kept even when the environment won, so that a later command without the variable can still
    read the key."""
    names = dict(LOCATOR) if LOCATOR else {}
    if KEY_NAME in os.environ:
        return {"source": "environment", "variable": KEY_NAME, **names}
    return {"source": "keychain", **names} if names else {"source": "none"}


def redact(text):
    """Text from the platform, the runtime or curl, without the key should it ever appear there."""
    text = str(text)
    return text.replace(_KEY, "[redacted]") if _KEY else text


def platform_key():
    """The Platform key, read once per process."""
    global _KEY
    if _KEY is None:
        if KEY_NAME in os.environ:
            raw = os.environ[KEY_NAME]
        elif LOCATOR:
            raw = keychain_secret(LOCATOR["keychain_service"], LOCATOR["keychain_account"],
                                  LOCATOR.get("keychain_path"))
            if raw is None:
                raise RuntimeError("the named Keychain item could not be read")
        else:
            raise RuntimeError(f"no Platform key: set {KEY_NAME} or name its Keychain item with "
                               f"--keychain-service and --keychain-account")
        _KEY = normalize_key(raw)
    return _KEY


# ---------------------------------------------------------------------------------------------------------
# Platform API


def post(operation, body, timeout=60):
    """POST BODY to a Platform operation with curl and return the HTTP status and the answer's text; the
    authorization header goes through stdin."""
    key = platform_key()
    try:
        found = subprocess.run(
            ["/usr/bin/curl", "--disable", "-sS", "-m", str(timeout), "-X", "POST", "-H", "@-",
             "-H", "Content-Type: application/json", "--data-binary", json.dumps(body),
             "-w", "\n%{http_code}", f"{BASE}/{operation}"],
            input=f"Authorization: Bearer {key}\n", capture_output=True, text=True,
            timeout=timeout + 15, env=child_environment())
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{operation}: curl did not return") from None
    if found.returncode != 0:
        raise RuntimeError(f"{operation}: curl failed: {redact(found.stderr.strip())[:200]}")
    text, _, status = found.stdout.rpartition("\n")
    return status, text


def call(operation, body, timeout=60):
    """POST BODY to a Platform operation and return its JSON answer; any status but 200 is an error."""
    status, text = post(operation, body, timeout)
    if status != "200":
        raise RuntimeError(f"{operation} answered {redact(status)[:8]}: {redact(text)[:300]}")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        raise RuntimeError(f"{operation} answered with invalid JSON") from None


def finite_number(value, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and (value > 0 if positive else value >= 0)
    except OverflowError:
        return False


def quota(team):
    """Percent remaining in the team's 5h and week windows, unrounded; raise on any other shape."""
    usage = call("org_model_usage", {"team": team}, timeout=30)
    windows = usage.get("windows") if isinstance(usage, dict) else None
    if not isinstance(windows, list):
        raise RuntimeError("the quota answer has no windows list")
    names = [w.get("window") if isinstance(w, dict) else None for w in windows]
    if len(names) != 2 or any(not isinstance(n, str) for n in names) or set(names) != {"5h", "week"}:
        raise RuntimeError("the quota answer must contain exactly the 5h and week windows")
    remaining = {}
    for w in windows:
        limit, spent = w.get("limit_usd"), w.get("spent_usd")
        if not finite_number(limit, positive=True) or not finite_number(spent):
            raise RuntimeError(f"the {w['window']} quota window is unreadable")
        remaining[w["window"]] = 100 * (limit - spent) / limit  # as openmathos_quota.py: exact at 10%
    return remaining


def projects(team):
    rows, after = [], None
    while True:
        page = call("org_projects", {"team": team, "limit": 100, **({"after": after} if after else {})})
        rows += page.get("projects", [])
        after = page.get("next")
        if not after or not page.get("projects"):
            return rows


def history(team, project, session):
    records, after = [], None
    while True:
        body = {"team": team, "project": project, "session": session, "limit": 200}
        if after is not None:
            body["after"] = after
        page = call("session_history", body)
        records += page.get("records", [])
        after = page.get("next")
        if after is None or not page.get("records"):
            return records


# Platform API operations.

def transfer(path, fields=None, upload=None, method="POST", timeout=300):
    """A Platform request whose body or answer is a file's bytes: `files_upload` and `files_download`, their fields
    in the `x-nucleus-arg` header, and the project zip (GET). UPLOAD, a local path, is the body. Returns the
    answer's bytes; any status but 200 is an error. The authorization header goes through stdin."""
    key, name = platform_key(), path.split("?")[0]  # never print a zip ticket
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "answer"
        cmd = ["/usr/bin/curl", "--disable", "-sS", "-m", str(timeout), "-X", method, "-H", "@-",
               "-o", str(out), "-w", "%{http_code}"]
        if fields is not None:
            cmd += ["-H", f"x-nucleus-arg: {json.dumps(fields)}"]
        if upload is not None:
            cmd += ["-H", "Content-Type: application/octet-stream", "--data-binary", f"@{upload}"]
        try:
            found = subprocess.run(cmd + [f"{BASE}/{path}"], input=f"Authorization: Bearer {key}\n",
                                   capture_output=True, text=True, timeout=timeout + 15, env=child_environment())
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{name}: curl did not return") from None
        if found.returncode != 0:
            raise RuntimeError(f"{name}: curl failed: {redact(found.stderr.strip())[:200]}")
        data = out.read_bytes() if out.exists() else b""
    if found.stdout.strip() != "200":
        raise RuntimeError(f"{name} answered {redact(found.stdout.strip())[:8]}: "
                           f"{redact(data[:300].decode(errors='replace'))}")
    return data


def wake_api(team, tries=100, pause=3):
    """`wake` until the VM is ready: it answers 202 `preparing` meanwhile (about five minutes at most)."""
    answer = {}
    for _ in range(tries):
        status, text = post("wake", {"team": team}, timeout=120)
        if status not in ("200", "202"):
            raise RuntimeError(f"wake answered {redact(status)[:8]}: {redact(text)[:300]}")
        try:
            answer = json.loads(text) if text.strip() else {}
        except ValueError:
            answer = {}
        if not isinstance(answer, dict):
            answer = {}
        if status == "200" and answer.get("state") == "ready":
            return answer
        time.sleep(pause)
    raise RuntimeError(f"the VM did not wake: state {answer.get('state')}, stage {answer.get('stage')}")


def list_files(team, project, path):
    """Every entry of a folder of the project (`files_list`, page by page): {name, path, type, …}, type `file` or
    `directory`."""
    entries, after = [], None
    while True:
        page = call("files_list", {"team": team, "project": project, "path": path,
                                   **({"after": after} if after else {})})
        entries += page.get("entries", [])
        after = page.get("next")
        if not after or not page.get("entries"):
            return entries


def upload_api(team, project, local):
    """Upload a file to the project's folder, then download it and compare SHA-256."""
    data, name = Path(local).read_bytes(), Path(local).name
    transfer("files_upload", {"team": team, "project": project, "path": name}, upload=local)
    digest = hashlib.sha256(data).hexdigest()
    back = transfer("files_download", {"team": team, "project": project, "path": name})
    if hashlib.sha256(back).hexdigest() != digest:
        raise RuntimeError(f"upload of {name} did not round-trip: nothing was sent to the agent")
    return {"name": name, "bytes": len(data), "sha256": digest}


def check_effort(model, effort):
    """Refuse a model the chat does not offer, or an effort that model does not offer (`model_catalog`).

    An unreadable catalog only warns: the launch and follow-up checks still compare what the chat recorded with
    what was asked."""
    try:
        catalog = call("model_catalog", {})
    except RuntimeError as error:
        print(f"vm_worker: model catalog unreadable ({redact(error)[:120]}): only the launch check will verify the "
              f"model and effort", file=sys.stderr)
        return
    entry = next((m for m in catalog.get("models", []) if isinstance(m, dict) and m.get("id") == model), None)
    if entry is None or entry.get("enabled") is False:
        raise RuntimeError(f"model {model!r} is not offered to chats (`model_catalog`): nothing was sent")
    levels = entry.get("reasoning") or []
    if levels and effort not in levels:
        raise RuntimeError(f"{model} offers the efforts {levels}, not {effort!r}: nothing was sent")


def say(record, text, effort):
    """Send TEXT to the run's chat with its model and EFFORT (`chat_say`); return the message id.

    Explicit settings prevent fallback to the platform default on follow-ups."""
    said = call("chat_say", {"team": record["team"], "project": record["project"], "session": record["session"],
                             "text": text, "model": record["model"], "reasoning_effort": effort})
    if not isinstance(said, dict) or not isinstance(said.get("message_id"), str) or not said["message_id"]:
        raise RuntimeError(f"chat_say answered no message id: {redact(said)[:200]}")
    return said["message_id"]


def sent_message(record, text):
    """The id of a message with TEXT in the run's chat, or None: whether a send that failed went out after all."""
    try:
        recs = history(record["team"], record["project"], record["session"])
    except Exception:
        return None
    return next((r.get("id") for r in reversed(recs) if r.get("kind") == "user"
                 and isinstance(r.get("text"), str) and r["text"].strip() == text.strip()), None)


class VersionRequired(RuntimeError):
    """`open` refused the requested runtime version (HTTP 426) and named the release the VM runs."""

    def __init__(self, version, text):
        super().__init__(f"open answered 426: {redact(text)[:300]}")
        self.version = version


def open_vm(team, version, wake, ticket=True, tries=150):
    """POST /v1/open as the web app does, waiting while the VM is preparing.

    A VM that is waking answers 202 until it is ready, or 200 with the state
    "preparing": poll every 2 s, about five minutes at most, and return the last answer."""
    body = {"team": team, "version": version, "ipc_version": IPC, "wake": wake, "ticket": ticket}
    for attempt in range(tries):
        status, text = post("open", body, timeout=120)
        if status == "202":
            opened = {"state": "preparing"}
        elif status == "200":
            try:
                opened = json.loads(text)
            except ValueError:
                raise RuntimeError("open answered with invalid JSON") from None
        elif status == "426":
            named = re.search(r"\b(\d+\.\d+\.\d+)\b", text)
            raise VersionRequired(named and named.group(1), text)
        else:
            raise RuntimeError(f"open answered {redact(status)[:8]}: {redact(text)[:300]}")
        if opened.get("state") != "preparing" or attempt == tries - 1:
            return opened
        time.sleep(2)


def open_current(team, wake, ticket=True):
    """Open at the tested release; when the VM runs another one and says so (426), open at that one.

    Since runtime 0.56.0 `open` at an older release answers 426 "This VM runs Open Math OS
    0.56.0; update the app." instead of answering with its version: the IPC version is checked by the caller.
    Use the server version only with compatible IPC."""
    try:
        return open_vm(team, TESTED_RUNTIME, wake, ticket)
    except VersionRequired as refused:
        if not refused.version or not RUNTIME_VERSION.fullmatch(refused.version) \
                or refused.version == TESTED_RUNTIME:
            raise Exit(f"runtime changed: {refused}: nothing was sent", 5)
        return open_vm(team, refused.version, wake, ticket)


def wake_vm(team):
    """Wake the team's VM and wait until it is ready: `project_create` answers 409 "asleep" while it sleeps."""
    opened = open_current(team, True, ticket=False)
    if opened.get("state") != "ready":
        raise RuntimeError(f"the VM did not wake: state {opened.get('state')}; nothing was launched")


WARNED = set()


def negotiate(team, wake):
    """Open the runtime at the version the platform runs, provided it speaks our IPC version.

    Returns the answer of `open` and the runtime version used."""
    opened = open_current(team, wake)
    version, ipc = opened.get("version"), opened.get("ipc_version")
    if ipc is None:
        # No IPC version is what an asleep or not yet ready VM answers (see `runtime`), not a protocol change.
        raise RuntimeError(f"the VM is not ready (state {opened.get('state')}, no IPC version reported): "
                           f"it may be asleep: run `runtime --wake` first; nothing was sent")
    if ipc != IPC:
        raise Exit(f"runtime changed: the platform runs runtime {version} / IPC {ipc}; this script speaks "
                   f"IPC {IPC} (tested on runtime {TESTED_RUNTIME}): nothing was sent", 5)
    if version == TESTED_RUNTIME:
        return opened, version
    if not isinstance(version, str) or not RUNTIME_VERSION.fullmatch(version):
        raise Exit(f"runtime changed: the platform reports no usable runtime version ({str(version)[:40]!r}): "
                   f"nothing was sent", 5)
    # Another release with the same IPC version: ask for the version the platform runs, as its web app does.
    opened = open_vm(team, version, wake)
    if opened.get("version") != version or opened.get("ipc_version") != IPC:
        raise Exit(f"runtime changed: asked for runtime {version} / IPC {IPC}, the platform answered "
                   f"{opened.get('version')} / IPC {opened.get('ipc_version')}: nothing was sent", 5)
    if version not in WARNED:
        WARNED.add(version)
        print(f"vm_worker: the platform runs runtime {version}, not the tested {TESTED_RUNTIME} (IPC {IPC} "
              f"unchanged): continuing; `launch` checks the chat against what it sent", file=sys.stderr)
    return opened, version


# A minimal client for the runtime WebSocket: binary frames of newline-delimited JSON.
class Runtime:
    def __init__(self, team, wake=True):
        opened, self.version = negotiate(team, wake)
        if opened.get("state") != "ready" or not opened.get("ticket"):
            raise RuntimeError(f"the VM is not ready: state {opened.get('state')}")
        path = f"/v1/runtime/{quote(opened['environment'])}?ticket={quote(opened['ticket'], safe='')}"
        cafile = "/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None
        raw = socket.create_connection((HOST, 443), timeout=60)
        self.sock = ssl.create_default_context(cafile=cafile).wrap_socket(raw, server_hostname=HOST)
        nonce = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {nonce}\r\nSec-WebSocket-Version: 13\r\n"
                           f"Sec-WebSocket-Protocol: {PROTOCOL}\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self._exact(1)
        lines = head.decode(errors="replace").split("\r\n")
        if " 101 " not in lines[0] or not any(l.lower() == f"sec-websocket-protocol: {PROTOCOL}"
                                              for l in lines):
            self.sock.close()
            raise Exit(f"runtime changed: runtime {self.version} refused the subprotocol {PROTOCOL}: "
                       f"{lines[0]}", 5)
        self.buffer, self.next_id = b"", 1
        self.write((json.dumps({"nucleus_key": platform_key()}) + "\n").encode())

    def _exact(self, n):
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise RuntimeError("runtime connection closed")
            data += chunk
        return data

    def _send(self, payload, opcode=0x2):
        mask, n = os.urandom(4), len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _frame(self):
        b1, b2 = self._exact(2)
        opcode, n = b1 & 0x0F, b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._exact(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._exact(8))[0]
        mask = self._exact(4) if b2 & 0x80 else None
        data = self._exact(n)
        return opcode, bytes(b ^ mask[i % 4] for i, b in enumerate(data)) if mask else data

    def write(self, line):
        # Like the web app: a long line goes out as several binary messages of at most 64 KiB.
        for start in range(0, len(line), 65536):
            self._send(line[start:start + 65536])

    def request(self, op, **fields):
        rid, self.next_id = self.next_id, self.next_id + 1
        self.write((json.dumps({"op": op, "id": rid, **fields}) + "\n").encode())
        while True:
            while b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict) and msg.get("id") == rid:
                    if "ok" in msg:
                        return msg["ok"]
                    error = msg.get("error") if isinstance(msg.get("error"), dict) else {}
                    raise RuntimeError(redact(f"{op}: {error.get('code')}: {error.get('message')}")[:300])
            opcode, data = self._frame()
            if opcode == 0x8:
                raise RuntimeError(f"runtime closed the connection during {op}")
            if opcode == 0x1:
                raise RuntimeError(f"runtime session ended during {op}: "
                                   f"{redact(data.decode(errors='replace'))[:200]}")
            if opcode == 0x9:
                self._send(data, opcode=0xA)
            elif opcode in (0x0, 0x2):
                self.buffer += data

    def close(self):
        try:
            self._send(struct.pack(">H", 1000), opcode=0x8)
            self.sock.close()
        except OSError:
            pass


CHUNK = 262144  # the web app's upload and download chunk size


def download(rt, project, path):
    data, offset = b"", 0
    while True:
        reply = rt.request("files.download", dir=project, path=path, offset=offset)
        data += base64.b64decode(reply.get("data_base64", ""))
        if reply.get("next_offset") is None or reply["next_offset"] <= offset:
            return data
        offset = reply["next_offset"]


def upload(rt, project, local):
    """Upload a file to the project's folder in chunks, then download it and compare SHA-256."""
    data = Path(local).read_bytes()
    name, offset = Path(local).name, 0
    while True:
        chunk = data[offset:offset + CHUNK]
        rt.request("files.upload", dir=project, path=name, offset=offset,
                   data_base64=base64.b64encode(chunk).decode(), last=offset + len(chunk) >= len(data))
        offset += len(chunk)
        if offset >= len(data):
            break
    digest = hashlib.sha256(data).hexdigest()
    if hashlib.sha256(download(rt, project, name)).hexdigest() != digest:
        raise RuntimeError(f"upload of {name} did not round-trip: nothing was sent to the agent")
    return {"name": name, "bytes": len(data), "sha256": digest}


# ---------------------------------------------------------------------------------------------------------
# Run records


def load(run_dir):
    return json.loads((Path(run_dir) / "run.json").read_text())


def write_json(path, data):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    os.replace(tmp, path)


def save(run_dir, record):
    """Write run.json, keeping alerts another command (such as `stop`) added meanwhile, and a `stop` made
    meanwhile: its `stopped_at` stays, and the follow-up it cancelled is not written back."""
    path = Path(run_dir) / "run.json"
    try:
        disk = json.loads(path.read_text())
    except (OSError, ValueError):
        disk = {}
    if not isinstance(disk, dict):
        disk = {}
    if isinstance(disk.get("stopped_at"), str) and disk["stopped_at"] > (record.get("stopped_at") or ""):
        record["stopped_at"] = disk["stopped_at"]
        cancelled = disk.get("cancelled_follow_up")
        if isinstance(cancelled, dict):
            record["cancelled_follow_up"] = cancelled
            if (record.get("awaiting_follow_up") or {}).get("since") == cancelled.get("since"):
                del record["awaiting_follow_up"]
    on_disk = disk.get("alerts", [])
    alerts = record.setdefault("alerts", [])
    alerts.extend(a for a in on_disk if a not in alerts)
    alerts.sort(key=lambda a: a.get("at", ""))
    write_json(path, record)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def next_attempt(task_dir):
    """Create the task's next attempt-N directory, as codex_worker.py does."""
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


def task_attempts_busy(task_dir):
    """The task's attempts that may still run or have an unconfirmed cleanup, judged by codex_worker.py's own
    `live_attempts` (Codex, Claude and VM attempts alike), loaded from this directory by its path."""
    path = Path(__file__).resolve().with_name("codex_worker.py")
    spec = importlib.util.spec_from_file_location("frontier_codex_worker", path) if path.is_file() else None
    if spec is None or spec.loader is None:
        raise RuntimeError("codex_worker.py not found beside vm_worker.py: cannot check the task's attempts")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.live_attempts(task_dir)


def release_slot(record):
    if record.get("slot"):
        try:
            Path(record["slot"]).unlink()
        except OSError:
            pass


def live_slots(slots_dir):
    """Slot files of runs still going; those of finished runs are removed.

    A slot whose slot file or run record cannot be read is counted, with a warning: losing the local record
    does not show that the remote run stopped. It is released by hand, once the web app shows the chat stopped.
    """
    live = []
    for slot in sorted(Path(slots_dir).expanduser().glob("*.json")):
        try:
            run_dir = json.loads(slot.read_text())["run_dir"]
        except FileNotFoundError:
            continue  # released meanwhile
        except (OSError, ValueError, KeyError, TypeError):
            run_dir, record = None, None
        else:
            try:
                record = load(run_dir)
            except (OSError, ValueError, TypeError):
                record = None
        if not isinstance(record, dict):
            where = f"run record {run_dir}/run.json" if run_dir is not None else "slot file"
            print(f"WARNING: VM slot {slot} counted as running: its {where} is missing or unreadable. Check in "
                  f"the web app that its chat has stopped, then delete {slot}", file=sys.stderr)
            live.append(slot.name)
            continue
        if not record.get("project"):
            # A launch stopped before creating its project sent nothing and runs nothing. A live launch holds
            # the slot lock while it creates the project, so it is never seen here; the age covers the rest.
            try:
                finished = time.time() - slot.stat().st_mtime > NO_PROJECT_SLOT_SECONDS
            except OSError:
                finished = True  # the slot file itself is gone
        elif not record.get("session"):
            finished = False  # the launch is creating its chat, or stopped before: `stop --release` frees it
        else:
            try:
                recs = history(record["team"], record["project"], record["session"])
                # A pending follow-up keeps its slot. Ignore idle reminders.
                finished = not record.get("awaiting_follow_up") and turn_ended(recs) is not None
            except Exception:
                finished = False  # unknown: count it
        if finished:
            slot.unlink(missing_ok=True)
        else:
            live.append(slot.name)
    return live


# ---------------------------------------------------------------------------------------------------------
# Commands


def launch(args):
    if (args.task_dir is None) == (args.run_dir is None):
        raise RuntimeError("give exactly one of --task-dir and --run-dir")
    if args.run_dir is not None and (Path(args.run_dir) / "run.json").exists():
        raise RuntimeError(f"{args.run_dir}/run.json exists: use a new run directory")
    task_dir = Path(args.task_dir) if args.task_dir is not None else None
    if task_dir is not None and not task_dir.is_dir():
        raise RuntimeError(f"no task directory {task_dir}")
    if not SESSION_NAME.fullmatch(args.session):
        raise RuntimeError("chat names use a-z, 0-9, dot, dash and underscore, 64 characters at most")
    if args.max_input_tokens <= 0:
        raise RuntimeError("--max-input-tokens must be positive")
    if not args.team.strip():
        raise RuntimeError("--team must not be empty")
    if not 0 <= args.reserve_percent < 100:
        raise RuntimeError("--reserve-percent must lie in [0, 100)")
    if not 0 <= args.stop_percent <= args.reserve_percent:
        raise RuntimeError(f"--stop-percent ({args.stop_percent}) must lie between 0 and --reserve-percent "
                           f"({args.reserve_percent})")
    if not (math.isfinite(args.verify_seconds) and args.verify_seconds >= 0):
        raise RuntimeError("--verify-seconds must be finite and nonnegative")
    if args.max_vm_workers < 1:
        raise RuntimeError("--max-vm-workers must be at least 1")
    brief = Path(args.brief).read_text()
    missing = [f for f in args.upload if not Path(f).is_file()]
    if missing:
        raise RuntimeError(f"files to upload not found: {missing}")
    names = [Path(f).name for f in args.upload]
    if len(set(names)) != len(names):
        raise RuntimeError("two files to upload share a name: the project's folder would keep only one")
    set_locator(args)
    team = args.team
    check_effort(args.model, args.effort)  # before creating anything
    if any(p.get("display_name") == args.display_name for p in projects(team)):
        raise RuntimeError(f"a project named {args.display_name!r} exists: choose a new name")
    for attempt in range(3):  # no launch without a quota reading
        try:
            left = quota(team)
            break
        except RuntimeError as error:
            if attempt == 2:
                raise Exit(f"quota unreadable: {error}; nothing was launched", 4)
            time.sleep(15)
    low = {w: round(v, 2) for w, v in left.items() if v < args.reserve_percent}
    if low:
        raise Exit(f"below the {args.reserve_percent}% reserve, remaining {low}: nothing was launched", 7)
    # Before taking the slot lock: waking can take minutes. `project_create` answers 409 "asleep" meanwhile.
    wake_vm(team) if args.route == "runtime" else wake_api(team)
    slots = Path(args.slots_dir).expanduser().resolve()
    slots.mkdir(parents=True, exist_ok=True)
    with open(slots / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # two launches never count the same free slot
        live = live_slots(slots)
        if len(live) >= args.max_vm_workers:
            raise Exit(f"{len(live)} VM workers launched by vm_worker.py are still running "
                       f"(cap {args.max_vm_workers}): nothing was launched", 9)
        # The slot is named before the project exists, so that it is held from the first run.json on.
        slot = slots / f"vm-{uuid.uuid4().hex}.json"
        task_lock = open(task_dir / ".launch.lock", "a") if task_dir is not None else None
        try:
            if task_lock is not None:
                # As codex_worker.py does: one launch of a task at a time, and none while an attempt may run.
                fcntl.flock(task_lock, fcntl.LOCK_EX)
                if not args.allow_concurrent:
                    busy = task_attempts_busy(task_dir)
                    if busy:
                        raise Exit("another attempt of this task may still be running or has an unconfirmed "
                                   f"cleanup ({', '.join(Path(b['attempt_dir']).name for b in busy)}): nothing "
                                   "was launched; check it, or pass --allow-concurrent for an intentional "
                                   "parallel trial with disjoint outputs", 9)
                run_dir = next_attempt(task_dir)
                (run_dir / "brief.md").write_text(brief)
                brief_path = run_dir / "brief.md"
            else:
                run_dir, brief_path = Path(args.run_dir), Path(args.brief)
                run_dir.mkdir(parents=True, exist_ok=True)
            # On the documented route the platform names the chat: "session" is recorded once it exists.
            record = {"launcher": VM_LAUNCHER, "team": args.team, "display_name": args.display_name,
                      "route": args.route, "title": args.session,
                      **({"session": args.session} if args.route == "runtime" else {}),
                      "model": args.model, "effort": args.effort,
                      "brief": str(brief_path.resolve()), "credential": credential_record(),
                      "quota_remaining_before": left, "reserve_percent": args.reserve_percent,
                      "stop_percent": args.stop_percent, "max_input_tokens": args.max_input_tokens,
                      "max_vm_workers": args.max_vm_workers, "slot": str(slot)}
            # run.json marks the attempt as started for check_records.py; it is written before the slot file,
            # which counts as finished without it.
            save(run_dir, record)
            write_json(slot, {"run_dir": str(run_dir.resolve()), "at": stamp()})
        finally:
            if task_lock is not None:
                task_lock.close()
        try:
            call("project_create", {"team": team, "display_name": args.display_name}, timeout=90)
            found = [p for p in projects(team) if p.get("display_name") == args.display_name]
            if len(found) != 1:
                raise RuntimeError(f"project {args.display_name!r} not found once after creation")
        except Exception as error:
            record.setdefault("alerts", []).append({"at": stamp(), "alert": f"project creation failed, nothing "
                                                                            f"was sent: {redact(error)[:200]}"})
            release_slot(record)
            save(run_dir, record)
            raise
        record["project"] = found[0]["name"]
        save(run_dir, record)
    try:
        call("project_training", {"team": team, "project": record["project"], "training": False})
        check = [p for p in projects(team) if p.get("name") == record["project"]]
        if not check or check[0].get("training") is not False:
            raise RuntimeError("model training is not off for the new project: nothing was sent")
        record["training"] = False
        # The agent sees the project's folder at this path; a brief can name it as {PROJECT_REPO}.
        brief = brief.replace("{PROJECT_REPO}", f"/workspace/nucleus/work/projects/{record['project']}/repo")
        # The app trims the text it sends: the launch check compares the brief without surrounding space.
        record["brief_sha256"] = hashlib.sha256(brief.strip().encode()).hexdigest()
        if args.route == "runtime":
            send_by_runtime(run_dir, record, args, brief)
        else:
            send_by_api(run_dir, record, args, brief)
    except Exception as error:
        if "say_attempted_at" in record:
            # The brief went out, or may have: the agent may be running. Keep the slot; `wait` or `stop` frees it.
            sent = "WAS SENT" if "sent_at" in record else "MAY HAVE BEEN SENT"
            record.setdefault("alerts", []).append({"at": stamp(), "alert": f"launch failed after the brief "
                                                                            f"{sent.lower()}: {redact(error)[:200]}"})
            # `wait` finishes the launch check, and releases the slot if the brief never reaches the chat.
            record["launch_check"] = {"result": "pending", "detail": "launch failed after sending", "at": stamp()}
            save(run_dir, record)
            raise RuntimeError(f"{error}; THE BRIEF {sent}: the agent may be running, follow it with "
                               f"`wait --run-dir {run_dir}` or interrupt it with `stop --run-dir {run_dir}`")
        record.setdefault("alerts", []).append({"at": stamp(), "alert": f"launch failed before the brief was "
                                                                        f"sent: {redact(error)[:200]}"})
        release_slot(record)
        save(run_dir, record)
        raise
    code = verify_launch(run_dir, record, args.verify_seconds)
    if code:
        return code
    print(json.dumps({"run_dir": str(run_dir), **{k: record.get(k) for k in (
        "project", "session", "model", "effort", "sent_at", "max_input_tokens", "route", "runtime")},
        "launch_check": record["launch_check"]["result"]}))
    if record["launch_check"]["result"] == "pending":
        print(f"vm_worker: launch check pending ({record['launch_check']['detail']}): `wait` finishes it",
              file=sys.stderr)
    return 0


def send_by_api(run_dir, record, args, brief):
    """The launch's chat through the documented Platform API: `chat_create`, the uploads, then `chat_say`."""
    team = record["team"]
    made = call("chat_create", {"team": team, "project": record["project"], "title": args.session})
    if not isinstance(made, dict) or not isinstance(made.get("session"), str) or not made["session"]:
        raise RuntimeError(f"chat_create answered no session: {redact(made)[:200]}")
    record["session"] = made["session"]
    save(run_dir, record)
    record["uploads"] = [upload_api(team, record["project"], f) for f in args.upload]
    save(run_dir, record)
    # From here a failure may leave the brief delivered: keep the slot and say so.
    record["say_attempted_at"] = stamp()
    save(run_dir, record)
    try:
        record["message_id"] = say(record, brief, args.effort)
    except Exception as error:
        if refused(error, "chat_say"):  # the platform's refusal: nothing was sent, the slot is released
            del record["say_attempted_at"]
            raise
        found = sent_message(record, brief)  # an answer lost on the way: the brief may be in the chat
        if found is None:
            raise  # the launch keeps the slot: `wait` finds the brief, or releases the slot (exit 10)
        record["message_id"] = found
    record.update(sent_at=stamp(), started_at=stamp())
    save(run_dir, record)


def send_by_runtime(run_dir, record, args, brief):
    """The launch's chat through the web app's runtime protocol (`--route runtime`), for compatibility with older runs."""
    scope = {"project": record["project"], "session": args.session}
    message_id = f"u-{uuid.uuid4()}"
    rt = Runtime(record["team"])
    record["runtime"] = rt.version
    try:
        record["uploads"] = [upload(rt, record["project"], f) for f in args.upload]
        save(run_dir, record)
        past = rt.request("conversation.history", **scope, after_seq=None)
        if any(r.get("kind") == "user" for r in past.get("records", [])):
            raise RuntimeError("the chat already has a message: nothing was sent")
        # From here a failure may leave the brief delivered: keep the slot and say so.
        record.update(message_id=message_id, say_attempted_at=stamp())
        save(run_dir, record)
        rt.request("conversation.say", **scope, message_id=message_id, text=brief,
                   settings={"model": args.model, "reasoning_effort": args.effort})
        record["sent_at"] = stamp()
        save(run_dir, record)
        rt.request("conversation.ensure", **scope)
        rt.request("sessions.create", **scope, model=args.model, reasoning_effort=args.effort)
        record["started_at"] = stamp()
        save(run_dir, record)
    finally:
        rt.close()


def interrupt(record):
    """Interrupt the chat's turn: `chat_stop`, background Ultramath runs left alone, or the runtime's
    `sessions.interrupt` for a run launched with `--route runtime`. Runs launched by older clients named
    their chat themselves and are stopped through `chat_stop` too."""
    if record.get("route") != "runtime":
        call("chat_stop", {"team": record["team"], "project": record["project"], "session": record["session"],
                           "stop_ultramath": False})
        return
    rt = Runtime(record["team"], wake=False)
    try:
        rt.request("sessions.interrupt", project=record["project"], session=record["session"])
    finally:
        rt.close()


def command(arguments):
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return arguments
    if isinstance(arguments, dict):
        return str(arguments.get("command") or json.dumps(arguments))
    return json.dumps(arguments)


def reminder(r):
    """A record the platform adds to an idle chat (`reminders_paused`, `reminder_*`), not part of a turn: on runtime
    0.61.0 one follows the end of most finished turns."""
    return str(r.get("kind") or "").startswith("reminder")


def turn_records(recs):
    """The records of the chat's turns, its reminder records left out."""
    return [r for r in recs if not reminder(r)]


def turn_ended(recs):
    """The kind of the record that ended the chat's latest turn (`turn_complete` or `interrupted`), or None while
    it runs or before any message: the last record after the last user message, reminder records left out."""
    last_user = max((i for i, r in enumerate(recs) if r.get("kind") == "user"), default=None)
    after = turn_records(recs[last_user:]) if last_user is not None else []
    kind = after[-1].get("kind") if after else None
    return kind if kind in ("turn_complete", "interrupted") else None


def state(record, loop, run_dir=None, recs=None):
    if recs is None:
        recs = history(record["team"], record["project"], record["session"])
    if run_dir is not None:
        save_usage(run_dir, record, recs)
    # Indices are those of the whole history, reminder records included, as `turns` keeps them in run.json.
    last_user = max((i for i, r in enumerate(recs) if r.get("kind") == "user"), default=None)
    after = recs[last_user:] if last_user is not None else []
    ended = turn_ended(recs)
    cmds = [command(r.get("arguments")) for r in after if r.get("kind") == "tool_call"]
    looping = len(cmds) >= loop and len(set(cmds[-loop:])) == 1
    # The run's own model use: the team quota also counts the team's other activity.
    calls = [r for r in recs if r.get("kind") == "model_call"]
    return {"records": len(recs), "done": ended is not None, "last_user": last_user,
            "interrupted": ended == "interrupted", "tool_calls": len(cmds),
            "model_calls": len(calls), "input_tokens": sum(r.get("input_tokens") or 0 for r in calls),
            "output_tokens": sum(r.get("output_tokens") or 0 for r in calls),
            "loop": cmds[-1][:80] if looping else None}


def save_usage(run_dir, record, recs):
    """Write the run's own model use, by effort, to RUN_DIR/usage.json.

    The VM records input tokens (cached or not, without a split) and output tokens per model call."""
    by_effort = {}
    for r in recs:
        if r.get("kind") == "model_call":
            row = by_effort.setdefault(r.get("reasoning_effort") or record.get("effort") or "unknown",
                                       {"model_calls": 0, "input_tokens": 0, "output_tokens": 0})
            row["model_calls"] += 1
            row["input_tokens"] += r.get("input_tokens") or 0
            row["output_tokens"] += r.get("output_tokens") or 0
    usage = {"model": record.get("model"), "by_effort": by_effort, "observed_at": stamp(),
             "complete": turn_ended(recs) is not None}
    write_json(Path(run_dir) / "usage.json", usage)


def retry(read, attempts=3, pause=15):
    for attempt in range(attempts):
        try:
            return read()
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(pause)


def end_with_alert(run_dir, record, alert, code, st, finished=False):
    """Interrupt the run (unless it has finished), record the alert and return the exit code."""
    failure = None
    if not finished:
        try:
            interrupt(record)
        except Exception as error:
            failure, code = redact(error)[:200], 6
    record.setdefault("alerts", []).append({"at": stamp(), "alert": alert, "interrupted": failure is None
                                            and not finished, **({"interrupt_error": failure} if failure else {})})
    awaiting = record.get("awaiting_follow_up")
    if awaiting is not None and not awaiting.get("say_attempted_at"):
        del record["awaiting_follow_up"]  # nothing was sent: no follow-up is awaited any more
    if failure is None:
        release_slot(record)
    save(run_dir, record)
    if failure:
        print(f"{stamp()} ALERT {alert}; INTERRUPTION FAILED ({failure}): the run may still be "
              f"spending, stop it with `stop` or in the web app {json.dumps(st)}")
    elif finished:
        print(f"{stamp()} ALERT {alert}; the run's latest turn has finished, nothing to interrupt "
              f"{json.dumps(st)}")
    else:
        print(f"{stamp()} ALERT {alert}; run interrupted {json.dumps(st)}")
    return code


def launch_verdict(record, recs):
    """Compare the launch with what the VM recorded: ("ok" | "pending" | "mismatch", detail).

    The chat's first message must carry the id, the brief (up to surrounding space) and the model settings that
    were sent, and the first model call after it must run that model at that effort. Treat missing or
    changed fields as a protocol change."""
    first = next((i for i, r in enumerate(recs) if r.get("kind") == "user"), None)
    if first is None:
        return "pending", "no message in the chat yet"
    user, asked = recs[first], {"model": record["model"], "reasoning_effort": record["effort"]}
    # The id is unknown only when `chat_say`'s answer was lost and the brief was not yet in the chat: the brief's
    # text and settings are then what identify it.
    if record.get("message_id") and user.get("id") != record["message_id"]:
        return "mismatch", f"the chat's first message has id {str(user.get('id'))[:60]!r}, not the one sent"
    text = user.get("text")
    if not isinstance(text, str) or hashlib.sha256(text.strip().encode()).hexdigest() != record["brief_sha256"]:
        return "mismatch", "the chat's first message is not the brief that was sent"
    settings = user.get("settings") if isinstance(user.get("settings"), dict) else {}
    recorded = {k: settings.get(k) for k in asked}
    if recorded != asked:
        return "mismatch", f"the chat's first message records the settings {recorded}, not {asked}"
    model_call = next((r for r in recs[first + 1:] if r.get("kind") == "model_call"), None)
    if model_call is None:
        return "pending", "no model call yet"
    served = {"model": model_call.get("served_by"), "reasoning_effort": model_call.get("reasoning_effort")}
    if served != asked:
        return "mismatch", f"the first model call ran {served}, not {asked}"
    return "ok", ("brief, model and effort as sent" + (f" (runtime {record.get('runtime')})"
                                                       if record.get("route") == "runtime" else ""))


def launch_alert(record, detail):
    where = (f"on runtime {record.get('runtime')}" if record.get("route") == "runtime"
             else "on the documented route")
    return (f"launch check failed {where}: {detail}; the chat's records may have changed: use the browser route "
            f"until vm_worker.py is updated")


def verify_launch(run_dir, record, seconds, pause=5):
    """Check the launch against the chat for up to SECONDS; interrupt the run on a difference (exit 5)."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            verdict, detail = launch_verdict(record, history(record["team"], record["project"], record["session"]))
        except Exception as error:  # the history may lag the launch: `wait` retries
            verdict, detail = "pending", f"session history unreadable: {str(error)[:120]}"
        if verdict != "pending" or time.monotonic() >= deadline:
            break
        time.sleep(pause)
    record["launch_check"] = {"result": verdict, "detail": detail, "at": stamp()}
    if verdict == "mismatch":
        return end_with_alert(run_dir, record, launch_alert(record, detail), 5, {})
    save(run_dir, record)
    return 0


def started(record):
    """Refuse a run that created no chat: there is nothing to follow, stop or fetch."""
    if not record.get("project"):
        raise RuntimeError("this run created no project: nothing to follow, stop or fetch")
    if not record.get("session"):
        raise RuntimeError("this run created no chat: nothing to follow, stop or fetch")


def wait(args):
    record = load(args.run_dir)
    set_locator(args, record)
    started(record)
    if args.follow_up and not record.get("turns") and not record.get("awaiting_follow_up"):
        print("vm_worker: no earlier turn was followed by `wait`: run it without --follow-up", file=sys.stderr)
        return 1
    reserve = record.get("reserve_percent", DEFAULT_RESERVE_PERCENT)
    if args.stop_percent is not None and args.stop_percent > reserve:
        print(f"vm_worker: --stop-percent ({args.stop_percent}) above the run's {reserve}% reserve", file=sys.stderr)
        return 1
    if args.send is not None:
        if not args.follow_up or not Path(args.send).is_file():
            print("vm_worker: --send needs --follow-up and an existing file: nothing sent", file=sys.stderr)
            return 1
        try:
            check_effort(record["model"], args.effort or record["effort"])
        except RuntimeError as error:
            print(f"vm_worker: {redact(error)}", file=sys.stderr)
            return 1
    elif args.effort is not None:
        print("vm_worker: --effort goes with --send: nothing sent", file=sys.stderr)
        return 1
    try:
        return follow(args, record)
    except Exception as error:  # never leave a run unwatched and running
        return end_with_alert(args.run_dir, record, f"unexpected error in wait: {type(error).__name__}: "
                              f"{redact(error)[:200]}", 8, {})


def seconds_since(moment):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(moment)).total_seconds()
    except (TypeError, ValueError):
        return 0.0


def refused(error, operation):
    """Whether OPERATION's failure was the platform's answer (HTTP 4xx): then nothing was done, unlike a timeout
    or a lost answer, after which the message may have gone out."""
    return re.match(rf"{operation} answered 4\d\d\b", str(error)) is not None


def hold_slot(run_dir, record, arrived):
    """Make sure the run holds a VM slot for a follow-up's turn; return 9 at the cap, None otherwise.

    A follow-up is new work and counts against `--max-vm-workers` (recorded at launch) as a launch does. A message
    already in the chat, or already sent, runs anyway: its turn takes a slot above the cap, with a warning. The run
    must record its awaited follow-up before calling this: `live_slots` counts such a run as running."""
    held = Path(record["slot"]) if record.get("slot") else None
    if held is not None and held.exists():
        return None
    slots = held.parent if held is not None else Path(DEFAULT_SLOTS_DIR).expanduser().resolve()
    cap = record.get("max_vm_workers", 4)
    slots.mkdir(parents=True, exist_ok=True)
    with open(slots / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        live = live_slots(slots)
        if len(live) >= cap:
            if not arrived:
                print(f"vm_worker: {len(live)} VM workers launched by vm_worker.py are still running (cap {cap}): "
                      f"no follow-up; send nothing", file=sys.stderr)
                return 9
            print(f"vm_worker: the follow-up was already in the chat or sent, with {len(live)} other VM workers "
                  f"running (cap {cap}): its turn runs above the cap", file=sys.stderr)
        slot = slots / f"vm-{uuid.uuid4().hex}.json"
        record["slot"] = str(slot)
        save(run_dir, record)
        write_json(slot, {"run_dir": str(Path(run_dir).resolve()), "at": stamp()})
    return None


def start_follow_up(args, record, reserve):
    """Register the follow-up that `wait --follow-up` follows, take a VM slot for its turn and, with --send, send it.

    Returns an exit code when there is nothing to follow, else None. A follow-up is new work: none is sent below
    the reserve, on an unreadable quota or at the cap. A message already in the chat runs anyway and is followed."""
    turns = record["turns"]
    awaiting = record.get("awaiting_follow_up")
    now = retry(lambda: state(record, args.loop), pause=args.poll)
    last = turns[-1]
    if awaiting is None and last.get("follow_up") and "done_at" not in last \
            and now["last_user"] == last["user_index"]:
        # An earlier `wait --follow-up` registered this follow-up and stopped before its end: resume that turn.
        if args.send is not None:
            print("vm_worker: the follow-up's turn is already running: nothing sent; run `wait --follow-up` "
                  "without --send", file=sys.stderr)
            return 1
        return hold_slot(args.run_dir, record, arrived=True)
    after = awaiting["after_user_index"] if awaiting else last["user_index"]
    arrived = now["last_user"] is not None and now["last_user"] > after
    sent = awaiting is not None and bool(awaiting.get("say_attempted_at"))
    if args.send is not None and (arrived or sent):
        print("vm_worker: a follow-up message is already in the chat, or was sent: nothing sent; follow it with "
              "`wait --follow-up` without --send", file=sys.stderr)
        return 1
    if not (arrived or sent):  # new work: none below the reserve, as for a launch
        try:
            left = retry(lambda: quota(record["team"]), pause=args.poll)
        except Exception as error:
            print(f"vm_worker: quota unreadable ({redact(error)[:120]}): no follow-up; send nothing", file=sys.stderr)
            return 4
        low = {w: round(v, 2) for w, v in left.items() if v < reserve}
        if low:
            print(f"vm_worker: below the {reserve}% reserve, remaining {low}: no follow-up; send nothing",
                  file=sys.stderr)
            return 7
    if awaiting is None:
        # The caps of a follow-up count from now: the earlier turns already spent their own.
        awaiting = record["awaiting_follow_up"] = {"after_user_index": last["user_index"], "since": stamp(),
                                                   "input_tokens": now["input_tokens"]}
        save(args.run_dir, record)  # before the slot: a run awaiting its follow-up counts as live
    code = hold_slot(args.run_dir, record, arrived or sent)
    if code is not None:
        del record["awaiting_follow_up"]  # nothing was sent: no follow-up is awaited
        save(args.run_dir, record)
        return code
    if args.send is None:
        return None
    text, effort = Path(args.send).read_text(), args.effort or record["effort"]
    awaiting.update(say_attempted_at=stamp(), text_sha256=hashlib.sha256(text.strip().encode()).hexdigest(),
                    model=record["model"], effort=effort)
    save(args.run_dir, record)
    try:
        awaiting["message_id"] = say(record, text, effort)
    except Exception as error:
        if refused(error, "chat_say"):
            del record["awaiting_follow_up"]
            release_slot(record)
            save(args.run_dir, record)
            print(f"vm_worker: the follow-up was refused ({redact(error)[:200]}): nothing sent", file=sys.stderr)
            return 1
        found = sent_message(record, text)  # an answer lost on the way: the message may be in the chat
        if found is None:
            print(f"vm_worker: the follow-up MAY HAVE BEEN SENT ({redact(error)[:160]}): following it; the slot is "
                  f"released if it never reaches the chat (exit 10)", file=sys.stderr)
        else:
            awaiting["message_id"] = found
    if awaiting.get("message_id"):
        awaiting["sent_at"] = stamp()
    save(args.run_dir, record)
    return None


def follow_up_check(awaiting, got):
    """None when the chat's message GOT is the follow-up `--send` sent, with its model and effort; else the
    difference. A message that named no model would have run the platform's default model."""
    asked = {"model": awaiting["model"], "reasoning_effort": awaiting["effort"]}
    settings = got.get("settings") if isinstance(got.get("settings"), dict) else {}
    recorded = {k: settings.get(k) for k in asked}
    text = got.get("text")
    if awaiting.get("message_id") and got.get("id") != awaiting["message_id"]:
        return f"the chat's message has id {str(got.get('id'))[:40]!r}, not the one sent"
    if not isinstance(text, str) or hashlib.sha256(text.strip().encode()).hexdigest() != awaiting["text_sha256"]:
        return "the chat's message is not the follow-up that was sent"
    if recorded != asked:
        return f"the chat's message records the settings {recorded}, not {asked}"
    return None


def follow(args, record):
    max_tokens = args.max_input_tokens or record.get("max_input_tokens", DEFAULT_MAX_INPUT_TOKENS)
    reserve = record.get("reserve_percent", DEFAULT_RESERVE_PERCENT)
    # A run launched by older clients recorded a floor of 5% and no stop: it now stops at 2% like the others.
    stop = args.stop_percent if args.stop_percent is not None else \
        min(record.get("stop_percent", DEFAULT_STOP_PERCENT), reserve)
    began = time.monotonic()
    turns = record.setdefault("turns", [])
    if args.follow_up:
        code = start_follow_up(args, record, reserve)
        if code is not None:
            return code
    stopped = record.get("stopped_at")  # a `stop` made while this `wait` follows the run changes it
    awaiting = record.get("awaiting_follow_up")
    base = {"input_tokens": awaiting["input_tokens"] if awaiting else 0}
    turn, quota_misses, history_misses = None, 0, 0
    while True:
        recs = None
        try:
            recs = history(record["team"], record["project"], record["session"])
            st = state(record, args.loop, args.run_dir, recs)
            history_misses = 0
        except Exception as error:
            st, history_misses = {"error": redact(error)[:120]}, history_misses + 1
        if load(args.run_dir).get("stopped_at") != stopped:
            # `stop` interrupted the run and released its slot meanwhile: its record stands.
            print(f"{stamp()} STOPPED by `stop` meanwhile {json.dumps(st)}")
            return 11
        if (recs is not None and st.get("last_user") is None and "sent_at" not in record and not turns
                and awaiting is None and record.get("say_attempted_at")
                and seconds_since(record["say_attempted_at"]) > args.undelivered_seconds):
            # The launch failed while sending, and the brief never reached the chat: no agent runs.
            record.setdefault("alerts", []).append({"at": stamp(), "alert": "the brief never reached the chat "
                                                    "after a failed launch: nothing to interrupt, slot released"})
            release_slot(record)
            save(args.run_dir, record)
            print(f"{stamp()} UNDELIVERED the brief never reached the chat; slot released {json.dumps(st)}")
            return 10
        if (recs is not None and awaiting is not None and awaiting.get("say_attempted_at")
                and not awaiting.get("message_id") and turn is None
                and not (st.get("last_user") is not None and st["last_user"] > awaiting["after_user_index"])
                and seconds_since(awaiting["say_attempted_at"]) > args.undelivered_seconds):
            # The follow-up's sending failed, and the message never reached the chat: no new turn runs.
            del record["awaiting_follow_up"]
            record.setdefault("alerts", []).append({"at": stamp(), "alert": "the follow-up never reached the chat "
                                                    "after a failed send: nothing to interrupt, slot released"})
            release_slot(record)
            save(args.run_dir, record)
            print(f"{stamp()} UNDELIVERED the follow-up never reached the chat; slot released {json.dumps(st)}")
            return 10
        # A launch stopped after sending the brief, before its check, left no launch_check: finish it here.
        check = record.get("launch_check") or ({"result": "pending"} if record.get("say_attempted_at") else {})
        if recs is not None and check.get("result") == "pending":
            verdict, detail = launch_verdict(record, recs)  # the launch's check, left pending
            if verdict != "pending":
                record["launch_check"] = {"result": verdict, "detail": detail, "at": stamp()}
                save(args.run_dir, record)
            if verdict == "mismatch":
                return end_with_alert(args.run_dir, record, launch_alert(record, detail), 5, st,
                                      finished=bool(st.get("done")))
        user = st.get("last_user")
        if turn is None and user is not None:
            if awaiting is not None:
                if user > awaiting["after_user_index"]:  # the follow-up message has arrived
                    turn = {"user_index": user, "followed_from": awaiting["since"], "follow_up": True, **base}
                    if awaiting.get("message_id"):
                        turn["message_id"] = awaiting["message_id"]
                    turns.append(turn)
                    del record["awaiting_follow_up"]
                    save(args.run_dir, record)
                    difference = follow_up_check(awaiting, recs[user]) if awaiting.get("say_attempted_at") else None
                    if difference:  # sent by --send: the chat must record it with the model and effort asked
                        return end_with_alert(args.run_dir, record, f"follow-up check failed: {difference}", 5, st,
                                              finished=bool(st.get("done")))
                    awaiting = None
            elif turns and turns[-1]["user_index"] == user:
                turn = turns[-1]  # `wait` started again on the same turn
            else:
                # The first turn's time counts from the brief; a later message's, from now.
                start = (record.get("sent_at") or record.get("say_attempted_at")) if not turns else None
                turn = {"user_index": user, "followed_from": start or stamp(), **base}
                turns.append(turn)
            if turn is not None:
                save(args.run_dir, record)
        if turn is not None and st.get("done"):
            turn["done_at"] = stamp()
            release_slot(record)
            save(args.run_dir, record)
            print(f"{stamp()} DONE {json.dumps(st)}")
            return 0
        try:
            windows, quota_misses = quota(record["team"]), 0
            left = windows["week"]
        except Exception:
            windows, left, quota_misses = None, None, quota_misses + 1
        tokens = st.get("input_tokens", 0) - (turn or base)["input_tokens"]
        since = "since the follow-up" if turn is not None and turn.get("followed_from") and \
            len(turns) > 1 else "since launch"
        # The time limit counts from the turn's start (the brief, or the follow-up), not from this `wait`'s:
        # running `wait` again does not extend it.
        if turn is not None:
            start = turn.get("followed_from")
        else:
            start = awaiting.get("since") if awaiting is not None else \
                record.get("sent_at") or record.get("say_attempted_at")
        elapsed = max(seconds_since(start), time.monotonic() - began)
        alert = None
        if history_misses >= 3:
            alert, code = "session history unreadable 3 times: the run cannot be followed", 4
        elif quota_misses >= 3:
            alert, code = "quota unreadable 3 times: budget unknown", 4
        elif left is not None and left < stop:
            alert, code = (f"quota stop: {left:.2f}% of the team's weekly quota remains (stop {stop}%); launch "
                           f"nothing more on Open Math until it is back above the {reserve}% reserve"), 7
        elif tokens > max_tokens:
            alert, code = f"budget: {tokens} input tokens {since} (cap {max_tokens})", 3
        elif turn is not None and st.get("loop"):
            alert, code = f"loop: last {args.loop} tool calls are all {st['loop']!r}", 3
        elif elapsed > 60 * args.max_minutes:
            alert, code = (f"time limit of {args.max_minutes} minutes"
                           + ("; no follow-up message appeared" if awaiting is not None else "")), 2
        if alert:
            return end_with_alert(args.run_dir, record, alert, code, st,
                                  finished=turn is None and bool(st.get("done")))
        below = windows is not None and min(windows.values()) < reserve
        print(f"{stamp()} running {json.dumps(st)} tokens={tokens}/{max_tokens} "
              f"weekly_remaining={'?' if left is None else f'{left:.1f}%'}"
              + (f" (below the {reserve}% reserve: finishing, stopped below {stop}%)" if below else "")
              + ("" if turn is not None else " (waiting for the follow-up message)"), flush=True)
        time.sleep(args.poll)


def cancel_follow_up(record):
    """For `stop`: the run awaits no follow-up any more, so that `delete` and a later `wait --follow-up` see no
    stale one (`delete` still refuses while the chat runs). `stopped_at` makes a `wait` following the run end
    (exit 11), and `save` keeps it, without the cancelled follow-up, over that `wait`'s copy of the record."""
    pending = record.pop("awaiting_follow_up", None)
    record["stopped_at"] = datetime.now(timezone.utc).isoformat()  # to the microsecond: each stop differs
    if pending is not None:
        record["cancelled_follow_up"] = pending
    return pending is not None


def stop(args):
    record = load(args.run_dir)
    set_locator(args, record)
    if not record.get("project") or not record.get("session"):
        # The launch stopped before creating its project or its chat: nothing was sent, so nothing runs.
        what = "project" if not record.get("project") else "chat"
        if not args.release:
            raise RuntimeError(f"this run created no {what}, so nothing runs: once its launch has ended, free "
                               f"its slot with `stop --release`")
        record.setdefault("alerts", []).append({"at": stamp(), "alert": f"slot released by hand: the launch "
                                                f"created no {what}, so nothing ran"})
        release_slot(record)
        save(args.run_dir, record)
        print(f"slot released: the launch created no {what}, so nothing ran")
        return 0
    try:
        interrupt(record)
    except Exception as error:
        if not args.release:
            raise
        # The chat may have no session to interrupt (a launch that failed while sending): the user has
        # checked in the web app that nothing runs, and frees the slot by hand.
        cancelled = cancel_follow_up(record)
        record.setdefault("alerts", []).append({"at": stamp(), "alert": "slot released by hand; interruption "
                                                f"failed: {redact(error)[:200]}"
                                                + ("; pending follow-up cancelled" if cancelled else "")})
        release_slot(record)
        save(args.run_dir, record)
        print(f"slot released; INTERRUPTION FAILED ({redact(error)[:200]}): check in the web app that the "
              f"chat is not running")
        return 6
    cancelled = cancel_follow_up(record)
    record.setdefault("alerts", []).append({"at": stamp(), "alert": "stopped by hand"
                                            + ("; pending follow-up cancelled" if cancelled else "")})
    release_slot(record)
    save(args.run_dir, record)
    print("interrupted" + ("; pending follow-up cancelled" if cancelled else ""))
    return 0


def status(args):
    record = load(args.run_dir)
    set_locator(args, record)
    started(record)
    st = state(record, args.loop, args.run_dir)
    try:
        left = {w: round(v, 2) for w, v in quota(record["team"]).items()}
    except Exception:
        left = None
    print(json.dumps({**st, "max_input_tokens": record.get("max_input_tokens", DEFAULT_MAX_INPUT_TOKENS),
                      "quota_remaining_percent": left,
                      "awaiting_follow_up": "awaiting_follow_up" in record}))
    return 0


def tool_output(result):
    s = result.get("summary")
    if isinstance(s, str):
        try:
            s = json.loads(s)
        except ValueError:
            return s, False
    if isinstance(s, dict):
        output = s.get("output")
        return (output if isinstance(output, str) else ""), bool(s.get("truncated"))
    return ("" if s is None else str(s)), False


def fetch(args):
    """Download the files of the project's handoff/ folder and compare them with the SHA-256 the agent printed;
    exit 1 unless every file matches one."""
    record = load(args.run_dir)
    set_locator(args, record)
    started(record)
    recs = history(record["team"], record["project"], record["session"])
    # The agent's `sha256sum` lines, by path under handoff/: printed through handoff/ (`handoff/scripts/x`)
    # or from inside it (`scripts/x`); the first kind wins, and the last line printed. Top-level files also
    # fall back on their base name.
    in_handoff, relative, printed = {}, {}, {}
    for r in recs:
        if r.get("kind") == "tool_result":
            for m in re.finditer(r"^([0-9a-f]{64})\s+\*?(\S+)$", tool_output(r)[0], re.M):
                digest, path = m.group(1), m.group(2)
                while path.startswith("./"):
                    path = path[2:]
                if "handoff/" in path:
                    in_handoff[path.split("handoff/", 1)[1]] = digest
                elif not path.startswith("/"):
                    relative[path] = digest
                name = os.path.basename(path)
                if name not in printed or "handoff/" in path:
                    printed[name] = digest
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    team, project, rt = record["team"], record["project"], None
    try:
        # The VM often sleeps again before the handoff is fetched: wake it first.
        if record.get("route") == "runtime":
            rt = Runtime(team, wake=True)
            listing = lambda path: [{"name": e.get("name"), "kind": e.get("kind")} for e in
                                    rt.request("files.list", dir=project, path=path).get("entries", [])
                                    if isinstance(e, dict)]
            get = lambda rel: download(rt, project, f"handoff/{rel}")
        else:
            wake_api(team)
            kinds = {"file": "file", "directory": "dir"}  # files_list's types, as the runtime named them
            listing = lambda path: [{"name": e.get("name"), "kind": kinds.get(e.get("type"), e.get("type"))}
                                    for e in list_files(team, project, path) if isinstance(e, dict)]
            get = lambda rel: transfer("files_download", {"team": team, "project": project,
                                                          "path": f"handoff/{rel}"})
        report, folders = {}, [""]  # subfolders of handoff/ still to list, relative to it
        while folders:
            folder = folders.pop(0)
            try:
                entries = listing("handoff" + (f"/{folder}" if folder else ""))
            except RuntimeError as error:
                if folder or "no such file" not in str(error).lower():
                    raise
                print(json.dumps({"error": "the run left no handoff/ folder: it stopped before its first copy "
                                           "(for instance at a cap); inspect the run before asking, in a "
                                           "follow-up, for its files and log to be copied into handoff/"}))
                return 1
            for entry in entries:
                name, kind = entry.get("name"), entry.get("kind")
                rel = f"{folder}/{name}" if folder else str(name)
                if (not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\\" in name
                        or any((out_dir / Path(*rel.split("/")[:i + 1])).is_symlink()
                               for i in range(rel.count("/") + 1))):
                    report[rel] = {"error": "unsafe file name, not downloaded", "match": False}
                elif kind == "dir":
                    if rel.count("/") + 1 > HANDOFF_DEPTH:
                        report[rel + "/"] = {"error": f"folder deeper than {HANDOFF_DEPTH} levels, not "
                                                      "downloaded", "match": False}
                    else:
                        (out_dir / rel).mkdir(parents=True, exist_ok=True)
                        folders.append(rel)
                elif kind == "file":
                    data = get(rel)
                    target = out_dir / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    digest = hashlib.sha256(data).hexdigest()
                    want = in_handoff.get(rel) or relative.get(rel) or (printed.get(name) if not folder else None)
                    report[rel] = {"bytes": len(data), "sha256": digest, "printed_sha256": want,
                                   "match": None if want is None else want == digest}
                else:
                    report[rel] = {"error": f"a {kind} entry, not downloaded", "match": False}
    finally:
        if rt is not None:
            rt.close()
    verified = bool(report) and all(r["match"] is True for r in report.values())
    # What `delete` checks: a verified fetch of the chat's final state (its turn ended, no turn record since). The
    # platform's reminder records, added to an idle chat, are not counted.
    record["fetch"] = {"at": stamp(), "out": str(out_dir.resolve()), "files": len(report), "verified": verified,
                       "turn_records": len(turn_records(recs)), "chat_done": turn_ended(recs) is not None}
    save(args.run_dir, record)
    print(json.dumps(report, indent=1))
    unverified = [rel for rel, r in report.items() if r["match"] is None]
    if unverified:
        print(f"vm_worker: no printed SHA-256 for {', '.join(unverified)}: downloaded but unverified",
              file=sys.stderr)
    return 0 if verified else 1


def delete(args):
    """Move the run's project to the team's trash (`project_delete`), after saving the chat's transcript to
    RUN_DIR/history.json and the whole project (files and chats) to RUN_DIR/project.zip (`project_download`,
    every member read back with its CRC): nothing is deleted when either cannot be saved.

    Refused while the chat runs or a follow-up sent by `--send` has not reached it, and, unless --unfetched,
    without a verified `fetch` made after the chat's last turn ended (no turn record since). A follow-up awaited
    from the browser that never came is dropped. A chat that never received a message counts as finished. Only the
    project this run created, by its name and display name, is ever named. The team's owner can take it back with
    `restore`, or delete it for good in the web app 14 days later at the earliest; this script never does."""
    record = load(args.run_dir)
    set_locator(args, record)
    if not record.get("project"):
        raise RuntimeError("this run created no project: nothing to delete")
    if record.get("project_state") == "trash":
        print(json.dumps({"project": record.get("display_name"), "state": "trash", "note": "already in the trash"}))
        return 0
    team, project = record["team"], record["project"]
    recs = history(team, project, record["session"]) if record.get("session") else []
    last_user = max((i for i, r in enumerate(recs) if r.get("kind") == "user"), default=None)
    if last_user is not None and turn_ended(recs) is None:
        raise RuntimeError("the chat is still running: wait for its turn to end, or `stop` it, first")
    awaiting = record.get("awaiting_follow_up")
    if awaiting is not None:
        arrived = last_user is not None and last_user > awaiting.get("after_user_index", -1)
        if awaiting.get("say_attempted_at") and not arrived:
            raise RuntimeError("a follow-up was sent and has not reached the chat yet: follow it with "
                               "`wait --follow-up` first")
    done = record.get("fetch") or {}
    if not args.unfetched and not (done.get("verified") and done.get("chat_done")
                                   and done.get("turn_records") == len(turn_records(recs))):
        raise RuntimeError("no verified `fetch` of the chat's final state: run `fetch` again (or pass --unfetched "
                           "for a run abandoned without a handoff)")
    found = [p for p in projects(team) if p.get("name") == project]
    if len(found) != 1 or found[0].get("display_name") != record.get("display_name"):
        raise RuntimeError(f"project {project} ({record.get('display_name')!r}) is not among the team's projects "
                           f"as this run created it: nothing deleted")
    saved = Path(args.run_dir) / "history.json"  # the trash, then a purge, take the transcript off the platform
    write_json(saved, recs)
    archive = Path(args.run_dir) / "project.zip"
    ticket = call("project_download", {"team": team, "project": project}).get("ticket")
    if not isinstance(ticket, str) or not ticket:
        raise RuntimeError("project_download answered no ticket: nothing deleted")
    data = transfer(f"project_zip?ticket={quote(ticket, safe='')}", method="GET")  # once, within 30 s
    tmp = archive.with_name(f".{archive.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    try:  # every member read back with its CRC: an intact directory can hide a damaged file
        with zipfile.ZipFile(tmp) as z:
            damaged = z.testzip()
    except Exception as error:
        damaged = f"unreadable archive ({type(error).__name__})"
    if damaged is not None:
        tmp.unlink()
        raise RuntimeError(f"the project's zip could not be read back ({damaged}): nothing deleted")
    os.replace(tmp, archive)
    answer = call("project_delete", {"team": team, "project": project})
    record.update(project_state=answer.get("state"), trashed_at=stamp())
    if awaiting is not None:
        del record["awaiting_follow_up"]
    release_slot(record)
    save(args.run_dir, record)
    print(json.dumps({"project": record.get("display_name"), "state": answer.get("state"),
                      "transcript": str(saved), "records": len(recs), "zip": str(archive), "zip_bytes": len(data)}))
    return 0 if answer.get("state") in ("trash", "deleting", "deleted") else 1


def restore(args):
    """Take the run's project back out of the trash (`project_restore`)."""
    record = load(args.run_dir)
    set_locator(args, record)
    if not record.get("project"):
        raise RuntimeError("this run created no project: nothing to restore")
    answer = call("project_restore", {"team": record["team"], "project": record["project"]})
    record.update(project_state=answer.get("state"), restored_at=stamp())
    save(args.run_dir, record)
    print(json.dumps({"project": record.get("display_name"), "state": answer.get("state")}))
    return 0 if answer.get("state") == "active" else 1


def runtime(args):
    """Print the runtime version the platform runs and whether this script can drive it; launch nothing."""
    set_locator(args)
    opened = open_current(args.team, args.wake)
    version, ipc = opened.get("version"), opened.get("ipc_version")
    usable = None if ipc is None else ipc == IPC
    print(json.dumps({"state": opened.get("state"), "version": version, "ipc_version": ipc,
                      "tested_runtime": TESTED_RUNTIME, "ipc_spoken": IPC, "tested": version == TESTED_RUNTIME,
                      "usable": usable}))
    if usable is None:
        print("vm_worker: the platform reported no IPC version"
              + ("" if args.wake else ": the VM may be asleep, try again with --wake"), file=sys.stderr)
        return 1
    return 0 if usable else 5


def main(argv=None):
    keys = argparse.ArgumentParser(add_help=False)
    keys.add_argument("--keychain-service", help="exact Keychain service of the Platform key; "
                                                 "requires --keychain-account")
    keys.add_argument("--keychain-account", help="exact Keychain account; requires --keychain-service")
    keys.add_argument("--keychain-path", help="Keychain file (default for explicit lookup: login Keychain)")
    # The whole docstring, exit codes included, is the help: the guides point here.
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("launch", parents=[keys], help="create a project with training off and start one chat")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--task-dir", help="research-records task: the run goes in its next attempt-N/")
    where.add_argument("--run-dir", help="a new run directory, for a project without research records")
    p.add_argument("--team", required=True, help="explicit team id (o-…)")
    p.add_argument("--display-name", required=True, help="new project name, unique in the team")
    p.add_argument("--session", required=True,
                   help="the chat's title (its name on --route runtime): a-z, 0-9, dot, dash, underscore")
    p.add_argument("--brief", required=True,
                   help="brief file; {PROJECT_REPO} becomes the agent's path to the new project's folder")
    p.add_argument("--upload", action="append", default=[], metavar="FILE",
                   help="file to upload to the project's folder before sending the brief (checked by SHA-256)")
    p.add_argument("--model", required=True, help="model identifier from the team catalog")
    p.add_argument("--effort", required=True, help="effort supported by the selected model")
    p.add_argument("--max-input-tokens", type=int, default=DEFAULT_MAX_INPUT_TOKENS,
                   help="the run's own input-token cap, kept for `wait` (default 20 million)")
    p.add_argument("--reserve-percent", type=float, default=DEFAULT_RESERVE_PERCENT,
                   help=f"launch nothing when either quota window has less than this share left (default {DEFAULT_RESERVE_PERCENT}, "
                        "the profile's reserve; lower it only on the user's instruction)")
    p.add_argument("--stop-percent", type=float, default=DEFAULT_STOP_PERCENT,
                   help="`wait` interrupts the run below this share of the weekly window (default 2, at most "
                        "--reserve-percent; lower it only on the user's instruction)")
    p.add_argument("--max-vm-workers", type=int, default=4,
                   help="cap on running VM workers launched by vm_worker.py, across campaigns")
    p.add_argument("--slots-dir", default=DEFAULT_SLOTS_DIR,
                   help="where each running run holds its slot file (shared by all campaigns and by the Lean "
                        "orchestrator's launcher)")
    p.add_argument("--verify-seconds", type=float, default=DEFAULT_VERIFY_SECONDS,
                   help="how long `launch` waits for the first model call to check the model and effort "
                        "(default 120); `wait` finishes the check after that")
    p.add_argument("--allow-concurrent", action="store_true",
                   help="with --task-dir, launch although another attempt of the task may still run "
                        "(an intentional parallel trial with disjoint outputs)")
    p.add_argument("--route", choices=("api", "runtime"), default="api",
                   help="api (default): the documented Platform API; runtime: the web app's own runtime protocol, "
                        "for compatibility with older runs (`stop` and `fetch` then use it too)")
    w = sub.add_parser("wait", parents=[keys], help="follow the run; interrupt it on a limit")
    w.add_argument("--run-dir", required=True)
    w.add_argument("--max-minutes", type=float, default=40,
                   help="the turn's time limit, counted from the turn's start (the brief or the follow-up), not "
                        "from this `wait` (default 40)")
    w.add_argument("--max-input-tokens", type=int, default=0,
                   help="the run's own input-token cap (default: the launch's)")
    w.add_argument("--stop-percent", type=float,
                   help="interrupt when less than this share of the team's weekly quota remains "
                        "(default: the launch's stop, 2%%; lower it only on the user's instruction)")
    w.add_argument("--loop", type=int, default=15, help="identical tool calls that count as a loop")
    w.add_argument("--poll", type=float, default=60)
    w.add_argument("--follow-up", action="store_true",
                   help="follow a follow-up's turn, with the caps counted from now: send it with --send, or wait "
                        "for a message sent in the browser; none below the reserve or at the cap")
    w.add_argument("--send", metavar="FILE",
                   help="with --follow-up: send FILE's text to the chat, with the launch's model and effort, once the "
                        "reserve and the cap allow it")
    w.add_argument("--effort", help="with --send: the follow-up's effort (default: the launch's)")
    w.add_argument("--undelivered-seconds", type=float, default=DEFAULT_UNDELIVERED_SECONDS,
                   help="after a launch or a follow-up that failed while sending, release the slot when the message "
                        "is still absent from the chat after this long (default 600)")
    s = sub.add_parser("stop", parents=[keys], help="interrupt the run")
    s.add_argument("--run-dir", required=True)
    s.add_argument("--release", action="store_true",
                   help="release the run's VM slot even if the interruption fails; only after checking in "
                        "the web app that the chat is not running")
    t = sub.add_parser("status", parents=[keys], help="one line about the run")
    t.add_argument("--run-dir", required=True)
    t.add_argument("--loop", type=int, default=15)
    f = sub.add_parser("fetch", parents=[keys], help="download the handoff/ folder and check the printed SHA-256")
    f.add_argument("--run-dir", required=True)
    f.add_argument("--out", required=True)
    d = sub.add_parser("delete", parents=[keys], help="move the run's project to the team's trash, after saving its "
                                                      "transcript and zip; refused before a verified fetch")
    d.add_argument("--run-dir", required=True)
    d.add_argument("--unfetched", action="store_true",
                   help="allow it without a verified fetch (a run abandoned without a handoff)")
    b = sub.add_parser("restore", parents=[keys], help="take the run's project back out of the trash")
    b.add_argument("--run-dir", required=True)
    r = sub.add_parser("runtime", parents=[keys], help="print the platform's runtime version and whether the "
                                                       "runtime route can drive it; launch nothing")
    r.add_argument("--team", required=True, help="explicit team id (o-…)")
    r.add_argument("--wake", action="store_true", help="wake the VM if it is asleep")
    args = parser.parse_args(argv)
    if args.action == "wait":
        if not (math.isfinite(args.max_minutes) and args.max_minutes > 0):
            parser.error("--max-minutes must be finite and positive")
        if not (math.isfinite(args.poll) and args.poll >= 0) or args.loop < 2 or args.max_input_tokens < 0:
            parser.error("--poll must be finite and nonnegative, --loop at least 2, --max-input-tokens nonnegative")
        if args.stop_percent is not None and not 0 <= args.stop_percent < 100:
            parser.error("--stop-percent must lie in [0, 100)")
        if not (math.isfinite(args.undelivered_seconds) and args.undelivered_seconds >= 0):
            parser.error("--undelivered-seconds must be finite and nonnegative")
    try:
        return {"launch": launch, "wait": wait, "stop": stop, "status": status, "fetch": fetch,
                "delete": delete, "restore": restore, "runtime": runtime}[args.action](args)
    except Exit as error:
        print(f"vm_worker: {error}" + ("; use the browser route until vm_worker.py is updated"
                                       if error.code == 5 else ""), file=sys.stderr)
        return error.code
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        print(f"vm_worker: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
