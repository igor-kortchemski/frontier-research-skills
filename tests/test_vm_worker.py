# SPDX-License-Identifier: CC-BY-4.0
"""Offline checks of the Open Math VM launcher; the platform, its runtime and the Keychain are always faked."""
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/frontier-orchestrator/scripts"
TEMPLATE = SCRIPTS.parent / "assets/research-template/research"


def load_module(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vm = load_module("vm_worker")
REAL_CALL = vm.call
codex = load_module("codex_worker")
KEY = "nuc_oc_test-secret-do-not-echo"
TEAM = "o-fixture-team"
MODEL, EFFORT = "fixture/selected", "high"


class FakePlatform:
    """The Platform API and the VM runtime, as far as vm_worker.py uses them; nothing reaches the network."""

    def __init__(self):
        self.projects, self.files, self.ops, self.calls = [], {}, [], []
        self.histories = {}  # project -> its chat's records
        self.other = []  # the history of any project this fixture did not create
        self.spent = {"5h": 10.0, "week": 10.0}
        self.training_sticks = True
        self.quota_error = self.history_error = self.interrupt_error = None
        self.extra_window = False
        self.served_model = MODEL
        self.fail_on = None  # an operation (documented or runtime) that raises
        self.lose_answer = False  # chat_say delivers the message, then its answer is lost
        self.interrupts = 0
        self.listing = []
        self.tree = None  # path -> entries of files_list / files.list, when a test needs subfolders
        self.before_create = None  # called just before a project is created
        self.catalog = [{"id": MODEL, "enabled": True, "reasoning": ["high", "low", "max"]}]
        self.reminders = []  # records the platform adds after each turn of a chat (runtime 0.61.0)
        self.messages = 0

    def say(self, project, message_id, text, settings):
        chat = self.histories.setdefault(project, [])
        chat.append({"kind": "user", "id": message_id, "text": text, "settings": settings})
        chat.append({"kind": "model_call", "served_by": self.served_model if settings.get("model") else
                     "fixture/fallback", "reasoning_effort": settings.get("reasoning_effort"),
                     "input_tokens": 1000, "output_tokens": 10})

    @property
    def records(self):
        """The history of the first project the fixture creates."""
        return self.histories.setdefault("proj-1", [])

    # Platform API (vm.call)
    def call(self, operation, body, timeout=60):
        self.calls.append(operation)
        if operation == "org_model_usage":
            if self.quota_error:
                raise RuntimeError(self.quota_error)
            windows = [{"window": w, "limit_usd": 100, "spent_usd": s, "resets_at": None}
                       for w, s in self.spent.items()]
            if self.extra_window:
                windows.append({"window": "day", "limit_usd": 100, "spent_usd": 0, "resets_at": None})
            return {"windows": windows}
        if operation == "org_projects":
            return {"projects": [dict(p) for p in self.projects], "next": None}
        if operation == "project_create":
            if self.before_create:
                self.before_create()
            self.projects.append({"display_name": body["display_name"], "name": f"proj-{len(self.projects) + 1}",
                                  "training": True})
            return {}
        if operation == "project_training":
            for p in self.projects:
                if p["name"] == body["project"] and self.training_sticks:
                    p["training"] = body["training"]
            return {}
        if operation == "session_history":
            if self.history_error:
                raise RuntimeError(self.history_error)
            return {"records": list(self.histories.get(body["project"], self.other)), "next": None}
        self.ops.append(operation)
        if self.fail_on == operation:
            raise RuntimeError(f"{operation}: curl did not return")
        if operation == "model_catalog":
            return {"models": self.catalog}
        if operation == "chat_create":
            self.histories.setdefault(body["project"], [])
            return {"project": body["project"], "session": f"chat-{body['project']}"}
        if operation == "chat_say":
            assert body["session"] == f"chat-{body['project']}", body["session"]
            self.messages += 1
            message_id = f"m-{self.messages}"
            self.say(body["project"], message_id, body["text"],
                     {"model": body.get("model"), "reasoning_effort": body.get("reasoning_effort")})
            if self.lose_answer:
                raise RuntimeError("chat_say: curl did not return")
            return {"message_id": message_id}
        if operation == "chat_stop":
            assert body["stop_ultramath"] is False
            if self.interrupt_error:
                raise RuntimeError(self.interrupt_error)
            self.interrupts += 1
            self.histories.setdefault(body["project"], []).append({"kind": "interrupted"})
            return {}
        if operation == "files_list":
            if self.tree is not None:
                if body["path"] not in self.tree:
                    raise RuntimeError("files_list answered 400: no such file or directory")
                return {"entries": [{"name": e["name"], "path": f"{body['path']}/{e['name']}",
                                     "type": {"dir": "directory"}.get(e["kind"], e["kind"])}
                                    for e in self.tree[body["path"]]], "next": None}
            return {"entries": [{"name": n, "path": f"handoff/{n}", "type": "file"} for n in self.listing],
                    "next": None}
        if operation == "project_download":
            return {"ticket": f"ticket/{body['project']}"}
        if operation in ("project_delete", "project_restore"):
            state = "trash" if operation == "project_delete" else "active"
            for p in self.projects:
                if p["name"] == body["project"]:
                    p["state"] = state
            return {"state": state}
        raise AssertionError(f"unexpected operation {operation}")

    def transfer(self, path, fields=None, upload=None, method="POST", timeout=300):
        """vm.transfer: files_upload, files_download and the project zip."""
        self.ops.append(path.split("?")[0])
        if path == "files_upload":
            self.files[(fields["project"], fields["path"])] = Path(upload).read_bytes()
            return json.dumps({"path": fields["path"], "size": Path(upload).stat().st_size}).encode()
        if path == "files_download":
            key = (fields["project"], fields["path"])
            if key not in self.files:
                raise RuntimeError("files_download answered 404: not found")
            return self.files[key]
        if path.startswith("project_zip?ticket="):
            assert method == "GET"
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as z:
                z.writestr("files/README", "x")
            return buffer.getvalue()
        raise AssertionError(f"unexpected transfer {path}")

    def curl(self, argv, **kwargs):
        """subprocess.run for /usr/bin/curl: the Platform API behind vm.post, through vm.call unpatched."""
        assert KEY not in " ".join(argv), "the key is on the command line"
        assert kwargs["input"] == f"Authorization: Bearer {KEY}\n"
        assert not [k for k in kwargs["env"] if k.casefold().startswith("openmathos_")]
        operation = argv[-1].rsplit("/", 1)[1]
        body = json.loads(argv[argv.index("--data-binary") + 1])
        try:
            answer, status = json.dumps(self.call(operation, body)), "200"
        except RuntimeError as error:  # a server that echoes the request's credentials in its error page
            answer, status = json.dumps({"error": str(error), "echo": f"Authorization: Bearer {KEY}"}), "500"
        return subprocess.CompletedProcess(argv, 0, stdout=f"{answer}\n{status}", stderr="")

    # Runtime (vm.Runtime)
    def runtime(self, team, wake=True):
        return FakeRuntime(self)


class FakeRuntime:
    version = "0.55.0"

    def __init__(self, platform):
        self.p = platform

    def request(self, op, **f):
        p = self.p
        p.ops.append(op)
        if p.fail_on == op:
            raise RuntimeError(f"{op}: fixture failure")
        if op == "files.upload":
            key = (f["dir"], f["path"])
            data = p.files.get(key, b"") if f["offset"] else b""
            p.files[key] = data + base64.b64decode(f["data_base64"])
            return {}
        if op == "files.download":
            data, offset = p.files.get((f["dir"], f["path"]), b""), f["offset"]
            chunk = data[offset:offset + vm.CHUNK]
            more = offset + len(chunk) < len(data)
            return {"data_base64": base64.b64encode(chunk).decode(),
                    "next_offset": offset + len(chunk) if more else None}
        if op == "files.list":
            if p.tree is not None:
                return {"entries": p.tree.get(f["path"], [])}
            return {"entries": [{"name": n, "kind": "file"} for n in p.listing]}
        if op == "conversation.history":
            return {"records": []}
        if op == "conversation.say":
            p.say(f["project"], f["message_id"], f["text"], f["settings"])
            return {}
        if op in ("conversation.ensure", "sessions.create"):
            return {}
        if op == "sessions.interrupt":
            if p.interrupt_error:
                raise RuntimeError(p.interrupt_error)
            p.interrupts += 1
            p.histories.setdefault(f["project"], []).append({"kind": "interrupted"})
            return {}
        raise AssertionError(f"unexpected runtime op {op}")

    def close(self):
        pass


class VMWorkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.slots = self.tmp / "slots"
        self.p = FakePlatform()
        env = {"HOME": str(self.tmp), "PATH": os.environ["PATH"]}
        env[vm.KEY_NAME] = KEY
        for patcher in (patch.dict(os.environ, env, clear=True), patch.object(vm, "call", self.p.call),
                        patch.object(vm, "Runtime", self.p.runtime), patch.object(vm, "wake_vm", lambda team: None),
                        patch.object(vm, "wake_api", lambda team: {"state": "ready"}),
                        patch.object(vm, "transfer", self.p.transfer),
                        patch.object(vm.time, "sleep", lambda s: None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        vm._KEY, vm.LOCATOR = None, None
        self.brief = self.tmp / "brief.md"
        self.brief.write_text("Work only in a fresh directory. Read {PROJECT_REPO}/package.tar.gz.\n")
        self.package = self.tmp / "package.tar.gz"
        self.package.write_bytes(os.urandom(vm.CHUNK + 1000))  # two upload chunks

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = vm.main(list(argv))
        self.assertNotIn(KEY, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def launch(self, *extra, run_dir=None, name="vm-test"):
        where = ["--run-dir", str(run_dir or self.tmp / "run")] if not any(
            a == "--task-dir" for a in extra) else []
        return self.run_main("launch", *where, "--team", TEAM, "--display-name", name, "--session", "s-1",
                             "--brief", str(self.brief), "--upload", str(self.package), "--model", MODEL,
                             "--effort", EFFORT, "--slots-dir", str(self.slots), "--verify-seconds", "0", *extra)

    def record(self, run_dir=None):
        return json.loads(((run_dir or self.tmp / "run") / "run.json").read_text())


class CredentialTests(VMWorkerTest):
    def test_environment_wins_without_keychain(self):
        with patch.object(vm, "keychain_secret", side_effect=AssertionError("Keychain read")):
            vm.set_locator(type("A", (), {"keychain_service": "svc", "keychain_account": "acct"})())
            self.assertEqual(vm.platform_key(), KEY)

    def test_empty_environment_value_fails_without_fallback(self):
        os.environ[vm.KEY_NAME] = ""
        with patch.object(vm, "keychain_secret", side_effect=AssertionError("Keychain read")):
            vm.set_locator(type("A", (), {"keychain_service": "svc", "keychain_account": "acct"})())
            with self.assertRaises(RuntimeError):
                vm.platform_key()

    def test_no_implicit_keychain_lookup(self):
        del os.environ[vm.KEY_NAME]
        with patch.object(vm, "keychain_secret", side_effect=AssertionError("Keychain read")):
            vm.set_locator(type("A", (), {})())
            with self.assertRaisesRegex(RuntimeError, "--keychain-service"):
                vm.platform_key()

    def test_explicit_keychain_item_is_read_once(self):
        del os.environ[vm.KEY_NAME]
        with patch.object(vm, "keychain_secret", return_value=KEY + "\n") as read:
            vm.set_locator(type("A", (), {"keychain_service": "svc", "keychain_account": "acct"})())
            self.assertEqual(vm.platform_key(), KEY)
            self.assertEqual(vm.platform_key(), KEY)
        read.assert_called_once_with("svc", "acct", None)

    def test_half_a_keychain_pair_is_refused(self):
        (self.tmp / "run.json").write_text(json.dumps({"team": TEAM, "project": "p", "session": "s"}))
        code, _, err = self.run_main("status", "--run-dir", str(self.tmp), "--keychain-service", "svc")
        self.assertEqual(code, 1)
        self.assertIn("requires both", err)

    def test_curl_gets_the_key_on_stdin_and_no_credential_variable(self):
        os.environ["OPENMATHOS_API_KEY"] = "model-key-do-not-pass"
        seen = {}

        def fake_run(argv, **kwargs):
            seen.update(argv=argv, **kwargs)
            return subprocess.CompletedProcess(argv, 0, stdout='{"ok": 1}\n200', stderr="")
        with patch.object(vm.subprocess, "run", fake_run):
            vm.set_locator(type("A", (), {})())
            self.assertEqual(vm.post("org_projects", {"team": TEAM}), ("200", '{"ok": 1}'))
        self.assertNotIn(KEY, " ".join(seen["argv"]))
        self.assertIn(KEY, seen["input"])
        self.assertFalse([k for k in seen["env"] if k.casefold().startswith("openmathos_")])
        self.assertEqual(seen["argv"][:2], ["/usr/bin/curl", "--disable"])

    def test_launch_records_the_item_names_never_the_key(self):
        del os.environ[vm.KEY_NAME]
        with patch.object(vm, "keychain_secret", return_value=KEY):
            code, _, _ = self.launch("--keychain-service", "svc", "--keychain-account", "acct")
        self.assertEqual(code, 0)
        text = (self.tmp / "run/run.json").read_text()
        self.assertNotIn(KEY, text)
        self.assertEqual(self.record()["credential"],
                         {"source": "keychain", "keychain_service": "svc", "keychain_account": "acct",
                          "keychain_path": None})
        # A later command on the run reuses the recorded item without being told again.
        with patch.object(vm, "keychain_secret", return_value=KEY) as read:
            vm.set_locator(type("A", (), {})(), self.record())
            self.assertEqual(vm.platform_key(), KEY)
        read.assert_called_once_with("svc", "acct", None)


class LaunchTests(VMWorkerTest):
    def test_launch_with_run_dir(self):
        code, out, _ = self.launch()
        self.assertEqual(code, 0, out)
        rec = self.record()
        self.assertEqual(json.loads(out)["launch_check"], "ok")
        self.assertEqual(rec["project"], "proj-1")
        self.assertIs(rec["training"], False)
        said = next(r for r in self.p.records if r["kind"] == "user")["text"]
        self.assertIn("/workspace/nucleus/work/projects/proj-1/repo/package.tar.gz", said)
        self.assertNotIn("{PROJECT_REPO}", said)
        self.assertEqual(rec["uploads"][0]["sha256"], hashlib.sha256(self.package.read_bytes()).hexdigest())
        self.assertTrue(Path(rec["slot"]).exists())
        self.assertEqual(rec["quota_remaining_before"], {"5h": 90.0, "week": 90.0})
        # The documented route: the chat, then the uploads, then the brief; no runtime operation.
        self.assertEqual((rec["route"], rec["session"], rec["title"]), ("api", "chat-proj-1", "s-1"))
        self.assertLess(self.p.ops.index("chat_create"), self.p.ops.index("files_upload"))
        self.assertLess(self.p.ops.index("files_upload"), self.p.ops.index("chat_say"))
        self.assertFalse([op for op in self.p.ops if "." in op], self.p.ops)
        self.assertEqual((rec["message_id"], rec["stop_percent"], rec["max_vm_workers"]), ("m-1", 2, 4))

    def test_launch_with_task_dir_creates_the_attempt(self):
        project = self.tmp / "proj"
        shutil.copytree(TEMPLATE, project / "research")
        task = project / "research/tasks/T-0001"
        code, out, _ = self.launch("--task-dir", str(task))
        self.assertEqual(code, 0, out)
        attempt = task / "attempt-1"
        self.assertEqual(json.loads(out)["run_dir"], str(attempt))
        for name in ("brief.md", "run.json"):
            self.assertTrue((attempt / name).exists(), name)
        self.assertFalse((attempt / "inputs.toml").exists())
        self.assertEqual((attempt / "brief.md").read_text(), self.brief.read_text())
        # The records checker reads the run as running while it holds its VM slot.
        checker = subprocess.run([sys.executable, "-B", str(SCRIPTS / "check_records.py"), "--root",
                                  str(project / "research"), "summary"], capture_output=True, text=True)
        self.assertEqual(json.loads(checker.stdout)["pending_integrations"], [], checker.stderr)

    def test_reserve_on_either_window_launches_nothing(self):
        for window in ("5h", "week"):
            with self.subTest(window=window):
                self.p.spent = {"5h": 10.0, "week": 10.0, window: 95.5}
                code, _, err = self.launch(run_dir=self.tmp / f"run-{window}")
                self.assertEqual(code, 7, err)
                self.assertNotIn("project_create", self.p.calls)
                self.assertFalse((self.tmp / f"run-{window}").exists())

    def test_unreadable_or_changed_quota_launches_nothing(self):
        self.p.extra_window = True
        code, _, err = self.launch()
        self.assertEqual(code, 4, err)
        self.p.extra_window, self.p.quota_error = False, "org_model_usage answered 500"
        code, _, err = self.launch()
        self.assertEqual(code, 4, err)
        self.assertNotIn("project_create", self.p.calls)

    def test_cap_on_running_vm_workers(self):
        self.slots.mkdir()
        for i in range(2):
            run = self.tmp / f"other-{i}"
            run.mkdir()
            (run / "run.json").write_text(json.dumps({"team": TEAM, "project": f"x-{i}", "session": "s"}))
            (self.slots / f"x-{i}.json").write_text(json.dumps({"run_dir": str(run)}))
        self.p.other = [{"kind": "user"}, {"kind": "tool_call", "arguments": "ls"}]  # still running
        code, _, err = self.launch("--max-vm-workers", "2")
        self.assertEqual(code, 9, err)
        self.assertNotIn("project_create", self.p.calls)

    def test_a_run_awaiting_its_follow_up_keeps_its_slot(self):
        """The Lean launcher shares the slot folder and keeps the slot of a run awaiting a follow-up."""
        self.slots.mkdir()
        run = self.tmp / "lean-run"
        run.mkdir()
        (run / "run.json").write_text(json.dumps({"team": TEAM, "project": "x", "session": "s",
                                                  "awaiting_follow_up": {"after_user_index": 0}}))
        (self.slots / "x.json").write_text(json.dumps({"run_dir": str(run)}))
        self.p.other = [{"kind": "user"}, {"kind": "turn_complete"}]  # its first turn has ended
        code, _, err = self.launch("--max-vm-workers", "1")
        self.assertEqual(code, 9, err)
        self.assertTrue((self.slots / "x.json").exists())

    def test_slots_of_finished_runs_are_cleared(self):
        self.slots.mkdir()
        run = self.tmp / "other"
        run.mkdir()
        (run / "run.json").write_text(json.dumps({"team": TEAM, "project": "x", "session": "s"}))
        (self.slots / "x.json").write_text(json.dumps({"run_dir": str(run)}))
        self.p.other = [{"kind": "user"}, {"kind": "turn_complete"}]
        code, _, err = self.launch("--max-vm-workers", "1")
        self.assertEqual(code, 0, err)
        self.assertFalse((self.slots / "x.json").exists())

    def test_unreadable_slot_or_run_record_keeps_its_slot(self):
        """Losing the local record does not show that the remote run stopped: the slot counts."""
        self.slots.mkdir()
        run = self.tmp / "broken"
        run.mkdir()
        (run / "run.json").write_text("{not json")
        (self.slots / "bad-run.json").write_text(json.dumps({"run_dir": str(run)}))
        (self.slots / "gone-run.json").write_text(json.dumps({"run_dir": str(self.tmp / "gone")}))
        (self.slots / "bad-slot.json").write_text("{not json")
        code, _, err = self.launch("--max-vm-workers", "3")
        self.assertEqual(code, 9, err)
        self.assertEqual(err.count("counted as running"), 3, err)
        for name in ("bad-run.json", "gone-run.json", "bad-slot.json"):
            self.assertTrue((self.slots / name).exists(), name)
        self.assertNotIn("project_create", self.p.calls)

    def test_exactly_the_reserve_left_launches(self):
        self.p.spent = {"5h": 95.0, "week": 95.0}  # 5% left on both windows, the default reserve
        code, _, err = self.launch()
        self.assertEqual(code, 0, err)

    def test_training_not_off_sends_nothing(self):
        self.p.training_sticks = False
        code, _, err = self.launch()
        self.assertEqual(code, 1)
        self.assertIn("training", err)
        self.assertNotIn("chat_create", self.p.ops)
        self.assertNotIn("chat_say", self.p.ops)
        rec = self.record()
        self.assertFalse(Path(rec["slot"]).exists())
        self.assertTrue(rec["alerts"])

    def test_failure_after_the_brief_keeps_the_slot(self):
        for op, words, route in (("conversation.ensure", "WAS SENT", "runtime"),
                                 ("conversation.say", "MAY HAVE BEEN SENT", "runtime"),
                                 ("chat_say", "MAY HAVE BEEN SENT", "api")):
            with self.subTest(op=op):
                self.p.fail_on = op
                run = self.tmp / f"run-{op}"
                code, _, err = self.launch("--route", route, run_dir=run, name=f"vm-{op}")
                self.assertEqual(code, 1)
                self.assertIn(words, err)
                self.assertTrue(Path(self.record(run)["slot"]).exists())
                self.assertEqual(self.record(run)["launch_check"]["result"], "pending")

    def test_a_lost_answer_to_the_brief_is_found_in_the_chat(self):
        """A `chat_say` whose answer is lost after the brief reached the chat: the launch finds it and goes on."""
        self.p.lose_answer = True
        code, out, err = self.launch()
        self.assertEqual(code, 0, err)
        self.assertEqual((self.record()["message_id"], json.loads(out)["launch_check"]), ("m-1", "ok"))

    def test_a_refused_brief_releases_the_slot(self):
        real = self.p.call

        def call(operation, body, timeout=60):
            if operation == "chat_say":
                raise RuntimeError("chat_say answered 409: at most 32 explorations run in this VM at once")
            return real(operation, body, timeout)
        with patch.object(vm, "call", call):
            code, _, err = self.launch()
        self.assertEqual(code, 1)
        self.assertNotIn("MAY HAVE BEEN SENT", err)
        rec = self.record()
        self.assertFalse(Path(rec["slot"]).exists())
        self.assertIn("before the brief was sent", rec["alerts"][-1]["alert"])

    def test_model_or_effort_not_offered_creates_nothing(self):
        for model, effort in (("unknown/model", EFFORT), (MODEL, "xhigh")):
            with self.subTest(model=model, effort=effort):
                code, _, err = self.run_main(
                    "launch", "--run-dir", str(self.tmp / f"run-{effort}"), "--team", TEAM, "--display-name", "x",
                    "--session", "s-1", "--brief", str(self.brief), "--model", model, "--effort", effort,
                    "--slots-dir", str(self.slots))
                self.assertEqual(code, 1, err)
                self.assertIn("nothing was sent", err)
        self.assertNotIn("project_create", self.p.calls)

    def test_existing_project_name_and_bad_arguments(self):
        self.p.projects.append({"display_name": "vm-test", "name": "old", "training": False})
        self.assertEqual(self.launch()[0], 1)
        self.assertEqual(self.launch("--max-input-tokens", "0", name="other")[0], 1)
        twin = self.tmp / "sub"
        twin.mkdir()
        (twin / self.package.name).write_bytes(b"x")
        self.assertEqual(self.launch("--upload", str(twin / self.package.name), name="other")[0], 1)
        self.assertNotIn("project_create", self.p.calls)

    def test_project_creation_failure_releases_the_slot(self):
        def fail():
            raise RuntimeError("project_create answered 409")
        self.p.before_create = fail
        code, _, err = self.launch()
        self.assertEqual(code, 1)
        rec = self.record()
        self.assertFalse(Path(rec["slot"]).exists())
        self.assertIn("project creation failed", rec["alerts"][0]["alert"])

    def test_slot_paths_are_absolute(self):
        with contextlib.chdir(self.tmp):
            code, _, err = self.launch("--slots-dir", "relative-slots")
        self.assertEqual(code, 0, err)
        self.assertTrue(Path(self.record()["slot"]).is_absolute())

    def test_invalid_numbers_and_empty_names_are_refused(self):
        for extra in (["--verify-seconds", "nan"], ["--verify-seconds", "inf"],
                      ["--reserve-percent", "3", "--stop-percent", "5"], ["--stop-percent", "-1"], ["--team", " "],
                      ["--keychain-service", "", "--keychain-account", "acct"]):
            with self.subTest(extra=extra):
                self.assertEqual(self.launch(*extra)[0], 1)
        self.assertNotIn("project_create", self.p.calls)

    def test_malformed_quota_window_name_exits_4(self):
        self.p.spent = {}
        real = self.p.call

        def call(operation, body, timeout=60):
            if operation == "org_model_usage":
                return {"windows": [{"window": ["5h"], "limit_usd": 1, "spent_usd": 0},
                                    {"window": "week", "limit_usd": 1, "spent_usd": 0}]}
            return real(operation, body, timeout)
        with patch.object(vm, "call", call):
            code, _, err = self.launch()
        self.assertEqual(code, 4, err)

    def test_environment_key_with_keychain_names_records_the_names(self):
        code, _, _ = self.launch("--keychain-service", "svc", "--keychain-account", "acct")
        self.assertEqual(code, 0)
        self.assertEqual(self.record()["credential"]["source"], "environment")
        self.assertEqual(self.record()["credential"]["keychain_service"], "svc")

    def test_launch_through_curl_keeps_the_key_off_argv_and_out_of_errors(self):
        with patch.object(vm, "call", REAL_CALL), patch.object(vm.subprocess, "run", self.p.curl):
            code, out, err = self.launch()
            self.assertEqual(code, 0, err)
            self.p.quota_error = "quota store unavailable"
            code, out, err = self.launch(run_dir=self.tmp / "run-2", name="vm-2")
        self.assertEqual(code, 4)
        self.assertIn("[redacted]", err)
        self.assertNotIn(KEY, err)

    def test_launch_check_mismatch_interrupts(self):
        self.p.served_model = "another/model"
        code, _, _ = self.launch()
        self.assertEqual(code, 5)
        self.assertEqual(self.p.interrupts, 1)
        self.assertEqual(self.record()["launch_check"]["result"], "mismatch")


class FollowTests(VMWorkerTest):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.launch()[0], 0)
        self.run_dir = str(self.tmp / "run")

    def wait(self, *extra):
        return self.run_main("wait", "--run-dir", self.run_dir, "--poll", "0", *extra)

    def test_done(self):
        self.p.records.append({"kind": "turn_complete"})
        code, out, _ = self.wait()
        self.assertEqual(code, 0)
        self.assertIn("DONE", out)
        self.assertFalse(Path(self.record()["slot"]).exists())
        usage = json.loads((self.tmp / "run/usage.json").read_text())
        self.assertEqual(usage["by_effort"][EFFORT]["input_tokens"], 1000)

    def test_token_cap(self):
        self.p.records.append({"kind": "model_call", "input_tokens": 50_000_000})
        code, out, _ = self.wait()
        self.assertEqual(code, 3)
        self.assertEqual(self.p.interrupts, 1)

    def test_loop(self):
        self.p.records.extend([{"kind": "tool_call", "arguments": {"command": "true"}}] * 4)
        code, out, _ = self.wait("--loop", "4")
        self.assertEqual(code, 3)
        self.assertIn("loop", out)

    def test_a_run_finishes_below_the_reserve_and_stops_below_the_stop(self):
        """No launch below the reserve, but a running worker stops only below 2%."""
        self.p.spent["week"] = 96.0  # 4% left: below the 5% reserve, above the 2% stop
        readings = []
        real_quota = vm.quota

        def quota(team):
            readings.append(1)
            if len(readings) == 2:
                self.p.records.append({"kind": "turn_complete"})
            return real_quota(team)
        with patch.object(vm, "quota", quota):
            code, out, _ = self.wait()
        self.assertEqual((code, self.p.interrupts), (0, 0), out)
        self.assertIn("below the 5% reserve: finishing, stopped below 2%", out)
        self.p.records.extend([{"kind": "user", "id": "u-2", "text": "more"}])
        self.p.spent["week"] = 98.5  # 1.5% left: below the stop
        code, out, _ = self.wait()
        self.assertEqual((code, self.p.interrupts), (7, 1), out)
        self.assertIn("quota stop", out)

    def test_a_run_launched_with_a_floor_stops_at_two_percent(self):
        """A run launched before the stop existed recorded a 5% floor: it now finishes down to 2%."""
        rec = self.record()
        del rec["stop_percent"]
        rec["floor_percent"] = 5
        (self.tmp / "run/run.json").write_text(json.dumps(rec))
        self.p.spent["week"] = 96.0
        code, out, _ = self.wait("--max-minutes", "0.000001")
        self.assertEqual(code, 2, out)  # the time limit, not the quota
        self.assertEqual(self.run_main("wait", "--run-dir", self.run_dir, "--stop-percent", "11")[0], 1)

    def test_time_limit_counts_from_the_turn_not_from_each_wait(self):
        rec = self.record()
        rec["sent_at"] = "2026-11-24T08:00:00+00:00"
        (self.tmp / "run/run.json").write_text(json.dumps(rec))
        code, out, _ = self.wait("--max-minutes", "60")
        self.assertEqual(code, 2, out)
        self.assertIn("time limit of 60.0 minutes", out)

    def test_history_unreadable(self):
        self.p.history_error = "session_history answered 502"
        code, _, _ = self.wait()
        self.assertEqual(code, 4)

    def test_time_limit(self):
        code, _, _ = self.wait("--max-minutes", "0.000001")
        self.assertEqual(code, 2)

    def test_failed_interruption_keeps_the_slot(self):
        self.p.interrupt_error = "runtime closed the connection"
        self.p.records.append({"kind": "model_call", "input_tokens": 50_000_000})
        code, out, _ = self.wait()
        self.assertEqual(code, 6)
        self.assertIn("INTERRUPTION FAILED", out)
        self.assertTrue(Path(self.record()["slot"]).exists())

    def test_nonpositive_time_limit_refused(self):
        with self.assertRaises(SystemExit):
            self.wait("--max-minutes", "0")

    def test_status_and_stop(self):
        code, out, _ = self.run_main("status", "--run-dir", self.run_dir)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["quota_remaining_percent"], {"5h": 90.0, "week": 90.0})
        code, out, _ = self.run_main("stop", "--run-dir", self.run_dir)
        self.assertEqual((code, self.p.interrupts), (0, 1))
        self.assertFalse(Path(self.record()["slot"]).exists())

    def test_fetch_checks_printed_hashes_and_unsafe_names(self):
        project = self.record()["project"]
        data = b"certificate\n"
        self.p.files[(project, "handoff/result.md")] = data
        self.p.records.append({"kind": "tool_result", "summary": json.dumps(
            {"output": f"{hashlib.sha256(data).hexdigest()}  handoff/result.md\n"})})
        self.p.listing = ["result.md"]
        out_dir = self.tmp / "out"
        code, out, _ = self.run_main("fetch", "--run-dir", self.run_dir, "--out", str(out_dir))
        self.assertEqual(code, 0, out)
        self.assertEqual((out_dir / "result.md").read_bytes(), data)
        self.p.listing = ["result.md", "../escape"]
        code, out, _ = self.run_main("fetch", "--run-dir", self.run_dir, "--out", str(out_dir))
        self.assertEqual(code, 1)
        self.assertFalse((self.tmp / "escape").exists())

    def test_fetch_downloads_subfolders(self):
        project = self.record()["project"]
        top, nested = b"result\n", b"print(1)\n"
        self.p.files[(project, "handoff/result.md")] = top
        self.p.files[(project, "handoff/scripts/check.py")] = nested
        sha = lambda data: hashlib.sha256(data).hexdigest()
        # Printed from inside handoff/, as `cd handoff && sha256sum ./result.md scripts/check.py` prints them.
        self.p.records.append({"kind": "tool_result", "summary": json.dumps(
            {"output": f"{sha(top)}  ./result.md\n{sha(nested)}  scripts/check.py\n"})})
        self.p.tree = {"handoff": [{"name": "result.md", "kind": "file"}, {"name": "scripts", "kind": "dir"}],
                       "handoff/scripts": [{"name": "check.py", "kind": "file"}]}
        out_dir = self.tmp / "out"
        fetch = lambda: self.run_main("fetch", "--run-dir", self.run_dir, "--out", str(out_dir))
        code, out, _ = fetch()
        self.assertEqual(code, 0, out)
        report = json.loads(out)
        self.assertEqual((report["result.md"]["match"], report["scripts/check.py"]["match"]), (True, True))
        self.assertEqual((out_dir / "scripts/check.py").read_bytes(), nested)
        self.p.files[(project, "handoff/scripts/check.py")] = b"print(2)\n"  # not the bytes printed
        code, out, _ = fetch()
        self.assertEqual(code, 1)
        self.assertIs(json.loads(out)["scripts/check.py"]["match"], False)
        self.p.files[(project, "handoff/scripts/check.py")] = nested
        self.p.tree["handoff/scripts"].append({"name": "..", "kind": "dir"})
        code, out, _ = fetch()
        self.assertEqual(code, 1)
        self.assertIs(json.loads(out)["scripts/.."]["match"], False)

    def test_fetch_wakes_the_vm_and_explains_a_missing_handoff(self):
        woken = []
        self.p.tree = {}  # files_list answers 400 "no such file or directory"
        with patch.object(vm, "wake_api", lambda team: woken.append(team)):
            code, out, _ = self.run_main("fetch", "--run-dir", self.run_dir, "--out", str(self.tmp / "out"))
        self.assertEqual(woken, [TEAM])
        self.assertEqual(code, 1)
        self.assertIn("no handoff/ folder", json.loads(out)["error"])

    def test_fetch_fails_on_a_file_without_a_printed_checksum(self):
        project = self.record()["project"]
        data = b"certificate\n"
        self.p.files[(project, "handoff/result.md")] = data
        self.p.files[(project, "handoff/notes.md")] = b"notes\n"
        # A stale checksum printed for a work copy, then the right one through handoff/: the latter wins.
        self.p.records.append({"kind": "tool_result", "summary": json.dumps(
            {"output": f"{'0' * 64}  result.md\n{hashlib.sha256(data).hexdigest()}  handoff/result.md\n"})})
        self.p.listing = ["result.md", "notes.md"]
        code, out, err = self.run_main("fetch", "--run-dir", self.run_dir, "--out", str(self.tmp / "out"))
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertIs(report["result.md"]["match"], True)
        self.assertIsNone(report["notes.md"]["match"])
        self.assertIn("notes.md", err)
        self.assertEqual((self.tmp / "out/notes.md").read_bytes(), b"notes\n")

    def test_follow_up_wait_started_again_resumes_its_turn(self):
        self.p.records.append({"kind": "turn_complete"})
        self.assertEqual(self.wait()[0], 0)
        self.p.records.extend([{"kind": "user", "id": "u-2", "text": "more"},
                               {"kind": "model_call", "input_tokens": 10}])
        with patch.object(vm.time, "sleep", side_effect=KeyboardInterrupt):  # killed while the turn runs
            with self.assertRaises(KeyboardInterrupt):
                self.wait("--follow-up")
        self.p.records.append({"kind": "turn_complete"})
        code, out, _ = self.wait("--follow-up")
        self.assertEqual(code, 0, out)
        self.assertIn("DONE", out)
        rec = self.record()
        self.assertNotIn("awaiting_follow_up", rec)
        self.assertEqual(len(rec["turns"]), 2)
        self.assertIn("done_at", rec["turns"][-1])

    def test_follow_up_after_a_finished_turn_waits_for_a_new_message(self):
        self.p.records.append({"kind": "turn_complete"})
        self.assertEqual(self.wait()[0], 0)
        code, out, _ = self.wait("--follow-up", "--max-minutes", "0.000001")
        self.assertEqual((code, self.p.interrupts), (2, 0))
        self.assertIn("no follow-up message appeared", out)
        self.p.records.extend([{"kind": "user", "id": "u-2", "text": "more"}, {"kind": "turn_complete"}])
        code, out, _ = self.wait("--follow-up")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.record()["turns"]), 2)


class InterruptedLaunchTests(VMWorkerTest):
    """A launch killed partway, for instance by a shell timeout, leaves a run that can still be finished."""

    def test_launch_killed_after_sending_is_checked_by_wait(self):
        self.p.served_model = "another/model"
        with patch.object(vm, "verify_launch", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.launch()
        self.assertNotIn("launch_check", self.record())
        code, out, _ = self.run_main("wait", "--run-dir", str(self.tmp / "run"), "--poll", "0")
        self.assertEqual(code, 5, out)
        self.assertEqual(self.record()["launch_check"]["result"], "mismatch")

    def kill_before_project(self):
        def killed():
            raise KeyboardInterrupt
        self.p.before_create = killed
        with self.assertRaises(KeyboardInterrupt):
            self.launch()
        self.p.before_create = None
        rec = self.record()
        self.assertNotIn("project", rec)
        self.assertTrue(Path(rec["slot"]).exists())
        return Path(rec["slot"])

    def test_launch_killed_before_its_project_frees_its_slot_with_release(self):
        slot = self.kill_before_project()
        code, _, err = self.run_main("stop", "--run-dir", str(self.tmp / "run"))
        self.assertEqual(code, 1)
        self.assertIn("stop --release", err)
        code, out, _ = self.run_main("stop", "--run-dir", str(self.tmp / "run"), "--release")
        self.assertEqual(code, 0, out)
        self.assertFalse(slot.exists())
        self.assertEqual(self.launch("--max-vm-workers", "1", run_dir=self.tmp / "run2", name="other")[0], 0)

    def test_old_slot_of_a_launch_without_project_stops_counting(self):
        slot = self.kill_before_project()
        self.assertEqual(self.launch("--max-vm-workers", "1", run_dir=self.tmp / "run2", name="other")[0], 9)
        old = slot.stat().st_mtime - vm.NO_PROJECT_SLOT_SECONDS - 60
        os.utime(slot, (old, old))
        self.assertEqual(self.launch("--max-vm-workers", "1", run_dir=self.tmp / "run3", name="other")[0], 0)
        self.assertFalse(slot.exists())


class UndeliveredBriefTests(VMWorkerTest):
    """A launch that fails while sending the brief keeps its slot until the brief is known to be absent."""

    def setUp(self):
        super().setUp()
        self.p.fail_on = "chat_say"  # the fixture raises before the message reaches the chat
        code, _, err = self.launch()
        self.assertEqual(code, 1)
        self.assertIn("MAY HAVE BEEN SENT", err)
        self.p.fail_on = None
        self.run_dir = str(self.tmp / "run")
        self.assertEqual(self.record()["launch_check"]["result"], "pending")
        self.assertTrue(Path(self.record()["slot"]).exists())

    def test_wait_releases_the_slot_when_the_brief_never_arrived(self):
        code, out, _ = self.run_main("wait", "--run-dir", self.run_dir, "--poll", "0",
                                     "--undelivered-seconds", "0")
        self.assertEqual(code, 10, out)
        self.assertFalse(Path(self.record()["slot"]).exists())
        self.assertEqual(self.p.interrupts, 0)

    def test_wait_finishes_the_launch_check_when_the_brief_did_arrive(self):
        self.assertNotIn("message_id", self.record())  # the answer never came: the brief identifies it
        self.p.records.extend([{"kind": "user", "id": "m-other", "text": "another text",
                                "settings": {"model": MODEL, "reasoning_effort": EFFORT}}])
        code, _, _ = self.run_main("wait", "--run-dir", self.run_dir, "--poll", "0", "--undelivered-seconds", "0")
        self.assertEqual(code, 5)
        self.assertEqual(self.record()["launch_check"]["result"], "mismatch")

    def test_stop_release_frees_the_slot_when_interruption_fails(self):
        self.p.interrupt_error = "chat_stop answered 404: no such chat"
        code, _, _ = self.run_main("stop", "--run-dir", self.run_dir)
        self.assertEqual(code, 1)
        self.assertTrue(Path(self.record()["slot"]).exists())
        code, out, _ = self.run_main("stop", "--run-dir", self.run_dir, "--release")
        self.assertEqual(code, 6)
        self.assertIn("INTERRUPTION FAILED", out)
        self.assertFalse(Path(self.record()["slot"]).exists())


class RecordsIntegrationTests(VMWorkerTest):
    def test_codex_launcher_waits_for_a_vm_attempt_holding_its_slot(self):
        task = self.tmp / "task"
        attempt = task / "attempt-1"
        attempt.mkdir(parents=True)
        slot = self.tmp / "slot.json"
        slot.write_text("{}")
        (attempt / "run.json").write_text(json.dumps({"launcher": vm.VM_LAUNCHER, "slot": str(slot)}))
        state = codex.foreign_state(attempt, None)
        self.assertEqual((state["state"], state["cleanup"]), ("other-launcher", "pending"))
        self.assertTrue(codex.live_attempts(task))
        slot.unlink()
        self.assertEqual(codex.foreign_state(attempt, None)["cleanup"], "confirmed")
        self.assertFalse(codex.live_attempts(task))
        # A run.json written by something else is not taken for a VM attempt.
        (attempt / "run.json").write_text(json.dumps({"slot": str(self.tmp / "absent")}))
        self.assertEqual(codex.foreign_state(attempt, None)["state"], "not-launched")

    def test_codex_launcher_sees_the_vm_attempt_before_its_project_exists(self):
        project = self.tmp / "proj"
        shutil.copytree(TEMPLATE, project / "research")
        task = project / "research/tasks/T-0001"
        seen = []
        self.p.before_create = lambda: seen.append(codex.foreign_state(task / "attempt-1", None))
        self.assertEqual(self.launch("--task-dir", str(task))[0], 0)
        self.assertEqual((seen[0]["state"], seen[0]["cleanup"]), ("other-launcher", "pending"))

    def test_task_with_a_live_attempt_launches_nothing(self):
        project = self.tmp / "proj"
        shutil.copytree(TEMPLATE, project / "research")
        task = project / "research/tasks/T-0001"
        self.assertEqual(self.launch("--task-dir", str(task))[0], 0)  # attempt-1 holds its slot
        code, _, err = self.launch("--task-dir", str(task), name="vm-second")
        self.assertEqual(code, 9, err)
        self.assertIn("attempt-1", err)
        self.assertFalse((task / "attempt-2").exists())
        code, _, err = self.launch("--task-dir", str(task), "--allow-concurrent", name="vm-third")
        self.assertEqual(code, 0, err)
        self.assertTrue((task / "attempt-2/run.json").exists())


class RuntimeCommandTests(VMWorkerTest):
    def answer(self, body):
        return patch.object(vm, "post", lambda op, b, timeout=60: ("200", json.dumps(body)))

    def test_runtime_reports_without_launching(self):
        with self.answer({"state": "ready", "version": "0.55.0", "ipc_version": 6}):
            code, out, _ = self.run_main("runtime", "--team", TEAM)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["usable"])
        with self.answer({"state": "ready", "version": "0.60.0", "ipc_version": 7}):
            code, _, _ = self.run_main("runtime", "--team", TEAM)
        self.assertEqual(code, 5)
        self.assertEqual(self.p.calls, [])

    def test_a_newer_release_named_by_a_426_is_opened(self):
        """Since runtime 0.56.0, `open` at an older release answers 426 and names the release the VM runs."""
        asked = []
        def post(op, body, timeout=60):
            asked.append(body["version"])
            if body["version"] != "0.56.0":
                return "426", json.dumps({"error": "This VM runs Open Math OS 0.56.0; update the app.",
                                          "code": "failed_precondition", "runtime": "0.56.0"})
            return "200", json.dumps({"state": "ready", "version": "0.56.0", "ipc_version": 6})
        with patch.object(vm, "post", post):
            code, out, _ = self.run_main("runtime", "--team", TEAM)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["version"], "0.56.0")
            opened, version = vm.negotiate(TEAM, True)
        self.assertEqual((version, opened["ipc_version"]), ("0.56.0", 6))
        self.assertEqual(asked[:2], [vm.TESTED_RUNTIME, "0.56.0"])
        with patch.object(vm, "post", lambda op, b, timeout=60: ("426", '{"error": "update the app."}')):
            code, _, err = self.run_main("runtime", "--team", TEAM)
        self.assertEqual(code, 5, err)

    def test_an_asleep_vm_is_not_a_protocol_change(self):
        with self.answer({"state": "asleep"}):
            with self.assertRaises(RuntimeError) as raised:
                vm.negotiate(TEAM, False)
        self.assertNotIsInstance(raised.exception, vm.Exit)
        self.assertIn("asleep", str(raised.exception))


class ReminderRecordTests(VMWorkerTest):
    """Runtime 0.61.0 adds reminder records to an idle chat after its turn."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.launch()[0], 0)
        self.run_dir = str(self.tmp / "run")
        self.p.records.extend([{"kind": "turn_complete"}, {"kind": "reminders_paused"},
                               {"kind": "reminder_scheduled"}])

    def test_wait_sees_the_end_of_the_turn(self):
        code, out, _ = self.run_main("wait", "--run-dir", self.run_dir, "--poll", "0")
        self.assertEqual(code, 0, out)
        self.assertIn("DONE", out)
        self.assertTrue(json.loads((self.tmp / "run/usage.json").read_text())["complete"])

    def test_the_slot_count_sees_the_end_of_the_turn(self):
        """`live_slots` read the chat's very last record."""
        slot = Path(self.record()["slot"])
        self.assertTrue(slot.exists())
        self.assertEqual(vm.live_slots(self.slots), [])
        self.assertFalse(slot.exists())

    def test_a_reminder_after_the_fetch_does_not_block_delete(self):
        self.p.files[("proj-1", "handoff/r.md")] = b"r\n"
        self.p.records.insert(2, {"kind": "tool_result", "summary": json.dumps(
            {"output": f"{hashlib.sha256(b'r' + bytes([10])).hexdigest()}  handoff/r.md\n"})})
        self.p.listing = ["r.md"]
        code, out, _ = self.run_main("fetch", "--run-dir", self.run_dir, "--out", str(self.tmp / "out"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.record()["fetch"]["chat_done"], True)
        self.p.records.append({"kind": "reminders_paused"})
        code, out, err = self.run_main("delete", "--run-dir", self.run_dir)
        self.assertEqual(code, 0, err)


class FollowUpTests(VMWorkerTest):
    """`wait --follow-up`: new work under the reserve and the cap; `--send` sends it with the model and effort."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.launch()[0], 0)
        self.run_dir = str(self.tmp / "run")
        self.p.records.append({"kind": "turn_complete"})
        self.assertEqual(self.run_main("wait", "--run-dir", self.run_dir, "--poll", "0")[0], 0)
        self.assertFalse(Path(self.record()["slot"]).exists())  # the first turn released its slot
        self.text = self.tmp / "follow-up.md"
        self.text.write_text("Now prove the second claim.\n")

    def send(self, *extra):
        return self.run_main("wait", "--run-dir", self.run_dir, "--poll", "0", "--follow-up", "--send",
                             str(self.text), *extra)

    def end_turn_on_next_quota_reading(self):
        real = vm.quota

        def quota(team):
            if self.p.records[-1].get("kind") != "turn_complete" and self.p.messages >= 2:
                self.p.records.append({"kind": "turn_complete"})
            return real(team)
        return patch.object(vm, "quota", quota)

    def test_send_checks_and_follows_the_follow_up(self):
        with self.end_turn_on_next_quota_reading():
            code, out, err = self.send("--effort", "low")
        self.assertEqual(code, 0, out + err)
        said = [r for r in self.p.records if r["kind"] == "user"][-1]
        self.assertEqual((said["text"], said["settings"]), ("Now prove the second claim.\n",
                                                            {"model": MODEL, "reasoning_effort": "low"}))
        rec = self.record()
        self.assertEqual((rec["turns"][-1]["message_id"], rec["turns"][-1]["follow_up"]), ("m-2", True))
        self.assertNotIn("awaiting_follow_up", rec)
        self.assertFalse(Path(rec["slot"]).exists())

    def test_no_follow_up_below_the_reserve_or_on_an_unreadable_quota(self):
        self.p.spent["5h"] = 96.0  # 4% left, below the 5% reserve
        code, _, err = self.send("--max-minutes", "0.05")
        self.assertEqual(code, 7, err)
        self.p.spent["5h"], self.p.quota_error = 10.0, "org_model_usage answered 503"
        code, _, err = self.send()
        self.assertEqual(code, 4, err)
        self.assertEqual(self.p.messages, 1)  # the brief only
        self.assertNotIn("awaiting_follow_up", self.record())

    def test_no_follow_up_at_the_cap(self):
        other = self.tmp / "other"
        other.mkdir()
        (other / "run.json").write_text(json.dumps({"team": TEAM, "project": "x", "session": "s"}))
        (self.slots / "x.json").write_text(json.dumps({"run_dir": str(other)}))
        self.p.other = [{"kind": "user"}, {"kind": "tool_call", "arguments": "ls"}]  # still running
        rec = self.record()
        rec["max_vm_workers"] = 1
        (self.tmp / "run/run.json").write_text(json.dumps(rec))
        code, _, err = self.send()
        self.assertEqual(code, 9, err)
        self.assertEqual(self.p.messages, 1)
        self.assertNotIn("awaiting_follow_up", self.record())

    def test_send_refused_when_a_message_is_already_there_or_the_effort_is_not_offered(self):
        code, _, err = self.send("--effort", "xhigh")
        self.assertEqual(code, 1, err)
        self.p.records.append({"kind": "user", "id": "u-browser", "text": "sent in the browser"})
        code, _, err = self.send()
        self.assertEqual(code, 1, err)
        self.assertIn("already in the chat", err)
        self.assertEqual(self.p.messages, 1)
        code, _, err = self.run_main("wait", "--run-dir", self.run_dir, "--effort", "low")
        self.assertEqual(code, 1, err)

    def test_a_follow_up_recorded_with_other_settings_is_interrupted(self):
        real = self.p.say

        def say(project, message_id, text, settings):
            real(project, message_id, text, {"model": None, "reasoning_effort": "default"})
        with patch.object(self.p, "say", say):
            code, out, _ = self.send()
        self.assertEqual(code, 5, out)
        self.assertIn("follow-up check failed", out)
        self.assertEqual(self.p.interrupts, 1)

    def test_a_lost_answer_is_followed_and_checked_by_its_text(self):
        self.p.lose_answer = True
        with self.end_turn_on_next_quota_reading():
            code, out, err = self.send()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.record()["turns"][-1]["message_id"], "m-2")  # found in the chat by its text

    def test_an_undelivered_follow_up_releases_its_slot(self):
        self.p.fail_on = "chat_say"
        code, out, err = self.send("--undelivered-seconds", "0")
        self.assertEqual(code, 10, out + err)
        self.assertIn("MAY HAVE BEEN SENT", err)
        rec = self.record()
        self.assertNotIn("awaiting_follow_up", rec)
        self.assertFalse(Path(rec["slot"]).exists())
        self.assertEqual(self.p.interrupts, 0)

    def test_a_refused_follow_up_sends_nothing_and_releases_its_slot(self):
        real = self.p.call

        def call(operation, body, timeout=60):
            if operation == "chat_say":
                raise RuntimeError("chat_say answered 409: at most 32 explorations run in this VM at once")
            return real(operation, body, timeout)
        with patch.object(vm, "call", call):
            code, _, err = self.send()
        self.assertEqual(code, 1, err)
        self.assertIn("refused", err)
        rec = self.record()
        self.assertNotIn("awaiting_follow_up", rec)
        self.assertFalse(Path(rec["slot"]).exists())

    def test_a_browser_follow_up_that_never_came_is_dropped_at_the_time_limit(self):
        code, out, _ = self.run_main("wait", "--run-dir", self.run_dir, "--poll", "0", "--follow-up",
                                     "--max-minutes", "0.000001")
        self.assertEqual(code, 2, out)
        self.assertNotIn("awaiting_follow_up", self.record())
        self.assertFalse(Path(self.record()["slot"]).exists())


    def test_stop_cancels_a_pending_follow_up_and_ends_its_wait(self):
        self.p.fail_on = "chat_say"  # the message never reaches the chat: the follow-up stays pending
        real, stops = vm.quota, []

        def quota(team):  # `stop`, run from another shell while `wait` follows the follow-up
            if self.record().get("awaiting_follow_up", {}).get("say_attempted_at") and not stops:
                stops.append(self.run_main("stop", "--run-dir", self.run_dir))
            return real(team)
        with patch.object(vm, "quota", quota):
            code, out, err = self.send("--max-minutes", "0.05")  # exit 2, not a hang, if the stop is missed
        self.assertEqual(code, 11, out + err)
        self.assertIn("STOPPED", out)
        self.assertEqual(stops[0][0], 0)
        self.assertIn("pending follow-up cancelled", stops[0][1])
        rec = self.record()
        self.assertNotIn("awaiting_follow_up", rec)  # not written back by the `wait`
        self.assertIn("say_attempted_at", rec["cancelled_follow_up"])
        self.assertFalse(Path(rec["slot"]).exists())
        self.assertTrue(any("pending follow-up cancelled" in a["alert"] for a in rec["alerts"]))
        self.p.fail_on = None  # a later follow-up starts afresh, and is not taken for the stopped one
        with self.end_turn_on_next_quota_reading():
            code, out, err = self.send()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("awaiting_follow_up", self.record())

    def test_a_save_after_a_stop_keeps_the_stop(self):
        rec = self.record()
        rec["awaiting_follow_up"] = {"after_user_index": 0, "since": "2026-11-25T08:00:00+00:00"}
        (self.tmp / "run/run.json").write_text(json.dumps(rec))
        stale = self.record()  # a `wait`'s copy, loaded before the stop
        self.assertEqual(self.run_main("stop", "--run-dir", self.run_dir)[0], 0)
        stale["note"] = "saved by the wait"
        vm.save(self.run_dir, stale)
        rec = self.record()
        self.assertNotIn("awaiting_follow_up", rec)
        self.assertEqual(rec["note"], "saved by the wait")
        self.assertIn("stopped_at", rec)
        newer = dict(rec, awaiting_follow_up={"after_user_index": 0, "since": "2026-11-25T09:00:00+00:00"})
        vm.save(self.run_dir, newer)  # a follow-up started after the stop is kept
        self.assertIn("awaiting_follow_up", self.record())


class DeleteTests(VMWorkerTest):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.launch()[0], 0)
        self.run_dir = str(self.tmp / "run")
        self.data = b"certificate\n"
        self.p.files[("proj-1", "handoff/result.md")] = self.data
        self.p.records.append({"kind": "tool_result", "summary": json.dumps(
            {"output": f"{hashlib.sha256(self.data).hexdigest()}  handoff/result.md\n"})})
        self.p.listing = ["result.md"]

    def fetch(self):
        return self.run_main("fetch", "--run-dir", self.run_dir, "--out", str(self.tmp / "out"))

    def delete(self, *extra):
        return self.run_main("delete", "--run-dir", self.run_dir, *extra)

    def test_refused_while_running_or_without_a_fetch_of_the_final_state(self):
        code, _, err = self.delete()
        self.assertEqual(code, 1)
        self.assertIn("still running", err)
        self.assertEqual(self.fetch()[0], 0)  # a fetch of the running chat
        self.p.records.append({"kind": "turn_complete"})
        code, _, err = self.delete()
        self.assertEqual(code, 1)
        self.assertIn("no verified `fetch`", err)
        self.assertNotIn("project_delete", self.p.ops)

    def test_delete_saves_the_transcript_and_the_zip_then_trashes_only_this_project(self):
        self.p.records.append({"kind": "turn_complete"})
        self.assertEqual(self.fetch()[0], 0)
        code, out, err = self.delete()
        self.assertEqual(code, 0, err)
        answer = json.loads(out)
        self.assertEqual(answer["state"], "trash")
        run = self.tmp / "run"
        self.assertEqual(len(json.loads((run / "history.json").read_text())), len(self.p.records))
        self.assertTrue(zipfile.is_zipfile(run / "project.zip"))
        self.assertLess(self.p.ops.index("project_zip"), self.p.ops.index("project_delete"))
        self.assertEqual(self.record()["project_state"], "trash")
        self.assertFalse(Path(self.record()["slot"]).exists())
        self.assertEqual(self.delete()[0], 0)  # already in the trash: nothing more
        self.assertEqual(self.p.ops.count("project_delete"), 1)
        code, out, _ = self.run_main("restore", "--run-dir", self.run_dir)
        self.assertEqual((code, json.loads(out)["state"]), (0, "active"))

    def test_only_the_project_the_run_created(self):
        self.p.records.append({"kind": "turn_complete"})
        self.assertEqual(self.fetch()[0], 0)
        self.p.projects[0]["display_name"] = "renamed"
        code, _, err = self.delete()
        self.assertEqual(code, 1)
        self.assertIn("nothing deleted", err)
        self.assertNotIn("project_delete", self.p.ops)

    def test_unfetched_and_stale_or_pending_follow_ups(self):
        self.p.records.append({"kind": "turn_complete"})
        rec = self.record()
        user = max(i for i, r in enumerate(self.p.records) if r["kind"] == "user")
        rec["awaiting_follow_up"] = {"after_user_index": user, "since": "2026-11-24T08:00:00+00:00",
                                     "say_attempted_at": "2026-11-24T08:00:00+00:00"}
        (self.tmp / "run/run.json").write_text(json.dumps(rec))
        code, _, err = self.delete("--unfetched")
        self.assertEqual(code, 1)
        self.assertIn("has not reached the chat", err)
        del rec["awaiting_follow_up"]["say_attempted_at"]  # awaited from the browser, never came: stale
        (self.tmp / "run/run.json").write_text(json.dumps(rec))
        code, _, err = self.delete("--unfetched")
        self.assertEqual(code, 0, err)
        self.assertNotIn("awaiting_follow_up", self.record())


    def zip_download(self, data):
        real = self.p.transfer

        def transfer(path, fields=None, upload=None, method="POST", timeout=300):
            if path.startswith("project_zip?ticket="):
                self.p.ops.append("project_zip")
                return data
            return real(path, fields, upload, method, timeout)
        return patch.object(vm, "transfer", transfer)

    def test_a_damaged_or_unreadable_zip_deletes_nothing(self):
        self.p.records.append({"kind": "turn_complete"})
        self.assertEqual(self.fetch()[0], 0)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as z:
            z.writestr("files/README", "an intact directory over a damaged member")
        damaged = buffer.getvalue().replace(b"damaged member", b"damaged MEMBER", 1)
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(damaged)))  # what 3.28.0's check accepted
        for data, why in ((damaged, "files/README"), (b"not a zip", "unreadable archive")):
            with self.zip_download(data):
                code, _, err = self.delete()
            self.assertEqual(code, 1, err)
            self.assertIn(why, err)
            self.assertIn("nothing deleted", err)
            self.assertFalse((self.tmp / "run/project.zip").exists())
            self.assertEqual([f.name for f in (self.tmp / "run").glob(".project.zip.*")], [])
        self.assertNotIn("project_delete", self.p.ops)

    def test_a_stopped_follow_up_no_longer_blocks_delete(self):
        self.p.records.append({"kind": "turn_complete"})
        rec = self.record()
        user = max(i for i, r in enumerate(self.p.records) if r["kind"] == "user")
        rec["awaiting_follow_up"] = {"after_user_index": user, "since": "2026-11-24T08:00:00+00:00",
                                     "say_attempted_at": "2026-11-24T08:00:00+00:00"}
        (self.tmp / "run/run.json").write_text(json.dumps(rec))
        self.assertEqual(self.delete("--unfetched")[0], 1)
        code, out, _ = self.run_main("stop", "--run-dir", self.run_dir)
        self.assertEqual(code, 0)
        self.assertIn("pending follow-up cancelled", out)
        code, _, err = self.delete("--unfetched")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.record()["project_state"], "trash")


class RuntimeRouteTests(VMWorkerTest):
    """`--route runtime` keeps the web app's runtime protocol for launch, stop and fetch."""

    def test_launch_stop_and_fetch_on_the_runtime_route(self):
        code, out, err = self.launch("--route", "runtime")
        self.assertEqual(code, 0, err)
        rec = self.record()
        self.assertEqual((rec["route"], rec["session"], rec["runtime"]), ("runtime", "s-1", "0.55.0"))
        self.assertLess(self.p.ops.index("files.upload"), self.p.ops.index("conversation.say"))
        self.assertNotIn("chat_say", self.p.ops)
        run_dir = str(self.tmp / "run")
        self.p.files[("proj-1", "handoff/a.md")] = b"a"
        self.p.tree = {"handoff": [{"name": "a.md", "kind": "file"}]}
        self.p.records.append({"kind": "tool_result", "summary": json.dumps(
            {"output": f"{hashlib.sha256(b'a').hexdigest()}  handoff/a.md\n"})})
        code, out, _ = self.run_main("fetch", "--run-dir", run_dir, "--out", str(self.tmp / "out"))
        self.assertEqual(code, 0, out)
        self.assertIn("files.list", self.p.ops)
        self.assertEqual(self.run_main("stop", "--run-dir", run_dir)[0], 0)
        self.assertNotIn("chat_stop", self.p.ops)
        self.assertEqual(self.p.interrupts, 1)


if __name__ == "__main__":
    unittest.main()
