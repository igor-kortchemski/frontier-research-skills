#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Offline metadata/credential boundaries; all keys are invented test strings."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

WORKER = Path(__file__).resolve().parents[1] / "skills/frontier-orchestrator/scripts" / "codex_worker.py"
spec = importlib.util.spec_from_file_location("worker_metadata", WORKER)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
THREAD = "11111111-1111-1111-1111-111111111111"
START = "2026-11-05T12:00:00+00:00"
PS_START = "Thu Nov 05 12:00:00 2026"


class SandboxTests(unittest.TestCase):
    def command(self, sandbox, resume=None, bypass=False, linux=True):
        args = SimpleNamespace(codex="codex", resume=resume, model="m", effort="high", provider=None,
                               sandbox=sandbox, dangerously_bypass_approvals_and_sandbox=bypass,
                               skip_git_repo_check=False)
        with patch.object(worker, "deny_read_enforced", return_value=linux):
            return worker.build_command(args, Path("/t/attempt-1"))

    def test_profile_denies_reading_keys_and_web_search_is_off(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": home}))
        for sandbox, base in (("workspace-write", ":workspace"), ("read-only", ":read-only")):
            for resume in (None, "019abc"):
                cmd = self.command(sandbox, resume)
                joined = " ".join(cmd)
                self.assertIn('web_search="disabled"', cmd)
                self.assertNotIn("--sandbox", cmd)
                self.assertNotIn("sandbox_mode", joined)
                self.assertIn('default_permissions="worker"', cmd)
                self.assertIn(f'permissions.worker.extends="{base}"', cmd)
                self.assertIn(f'"{home}/.ssh"="none"', joined)
                filesystem = next(c for c in cmd if c.startswith("permissions.worker.filesystem="))
                self.assertNotIn("*", filesystem)
                self.assertIn(f'"{home}/.ssh"="none"', filesystem)
                self.assertNotIn("~", joined)

    def test_globs_are_expanded_at_launch_into_plain_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            for login in (".codex/auth.json", ".codex-sample-b/auth.json", ".claude-sample/.credentials.json"):
                (Path(tmp) / login).parent.mkdir(parents=True)
                (Path(tmp) / login).write_text("fixture")
            (Path(tmp) / ".config/claude-sample").mkdir(parents=True)
            (Path(tmp) / ".codex-empty").mkdir()
            with patch.dict(os.environ, {"HOME": tmp}):
                args = SimpleNamespace(codex="codex", resume=None, model="m", effort="high", provider=None,
                                       sandbox="read-only", dangerously_bypass_approvals_and_sandbox=False,
                                       skip_git_repo_check=False)
                with patch.object(worker, "deny_read_enforced", return_value=True):
                    cmd = worker.build_command(args, Path("/t/attempt-1"))
            joined = next(c for c in cmd if c.startswith("permissions.worker.filesystem="))
            expected = [f"{tmp}/.codex/auth.json", f"{tmp}/.codex-sample-b/auth.json", f"{tmp}/.claude-sample/.credentials.json",
                        f"{tmp}/.ssh", f"{tmp}/.gemini", f"{tmp}/.config/claude-sample"]
            for path in expected:
                self.assertIn(f'"{path}"="none"', joined)
                self.assertIn(path, args.deny_read_paths)
            self.assertNotIn("*", joined)
            self.assertNotIn(".codex-empty", joined)
            self.assertEqual(len(args.deny_read_paths), len(set(args.deny_read_paths)))

    def test_plain_modes_where_the_profile_does_not_apply(self):
        cmd = self.command("workspace-write", linux=False)
        self.assertEqual(cmd[cmd.index("--sandbox") + 1], "workspace-write")
        self.assertNotIn("default_permissions", " ".join(cmd))
        self.assertIn('sandbox_mode="read-only"', self.command("read-only", "019abc", linux=False))
        cmd = self.command("danger-full-access")
        self.assertEqual(cmd[cmd.index("--sandbox") + 1], "danger-full-access")
        self.assertNotIn("permissions.", " ".join(cmd))
        cmd = self.command("workspace-write", bypass=True)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", cmd)
        self.assertNotIn("--sandbox", cmd)
        self.assertIn('web_search="disabled"', cmd)

    def test_worker_features_and_separate_final_message(self):
        for resume in (None, "019abc"):
            for sandbox in worker.SANDBOXES:
                cmd = self.command(sandbox, resume)
                disabled = {value for flag, value in zip(cmd, cmd[1:]) if flag == "--disable"}
                self.assertLessEqual({"apps", "plugins", "goals", "multi_agent", "multi_agent_v2"}, disabled)
                self.assertEqual(cmd[cmd.index("--output-last-message") + 1], "/t/attempt-1/final_message.md")


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-worker-metadata-")
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.attempt = base / "attempt-1"
        self.attempt.mkdir()
        (self.attempt / "process.json").write_text(json.dumps({"launched_at": START}))
        events = [{"type": "thread.started", "thread_id": THREAD},
                  {"type": "turn.completed", "usage": {"input_tokens": 17, "output_tokens": 9}}]
        (self.attempt / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
        home = base / "codex-home"
        self.log = home / "sessions/2026/11/05" / f"rollout-fixture-{THREAD}.jsonl"
        self.log.parent.mkdir(parents=True)
        self.env = patch.dict(os.environ, {"CODEX_HOME": str(home)}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def settings(self, records):
        self.log.write_text("\n".join(map(json.dumps, records)))
        return worker.session_settings(self.attempt, "wanted-model", "high")

    def test_response_and_tool_nested_claims_do_not_confirm_settings(self):
        settings = self.settings([
            {"type": "response_item", "payload": {"model": "wanted-model", "effort": "high",
             "nested": {"total_token_usage": {"input_tokens": 999}}}},
            {"type": "event_msg", "payload": {"type": "tool_result",
             "result": {"model": "wanted-model", "reasoning_effort": "high"}}}])
        self.assertEqual(settings["observed"], {"model": [], "effort": []})
        self.assertFalse(settings["harness_settings_match"])
        self.assertFalse(settings["mismatch"])
        self.assertEqual(settings["usage"], {"input_tokens": 17, "output_tokens": 9})
        self.assertIsNone(settings["provider_effective_effort"])

    def test_prior_turn_ignored_current_context_matches(self):
        settings = self.settings([
            {"type": "turn_context", "timestamp": "2026-11-05T11:59:59Z",
             "payload": {"model": "old-model", "effort": "low"}},
            {"type": "turn_context", "timestamp": "2026-11-05T12:00:01Z",
             "payload": {"model": "wanted-model", "effort": "high"}}])
        self.assertEqual(settings["observed"], {"model": ["wanted-model"], "effort": ["high"]})
        self.assertTrue(settings["harness_settings_match"])
        self.assertFalse(settings["mismatch"])

    def test_missing_metadata_remains_unknown(self):
        settings = self.settings([])
        self.assertFalse(settings["harness_settings_match"])
        self.assertFalse(settings["mismatch"])
        self.assertEqual(settings["observed"], {"model": [], "effort": []})
        partial = self.settings([{"type": "turn_context", "timestamp": "2026-11-05T12:00:01Z",
                                  "payload": {"model": "wanted-model"}}])
        self.assertFalse(partial["harness_settings_match"])
        self.assertFalse(partial["mismatch"])

    def test_current_context_mismatch_is_reported(self):
        settings = self.settings([{"type": "turn_context", "timestamp": "2026-11-05T12:00:01Z",
                                   "payload": {"model": "other-model", "effort": "medium"}}])
        self.assertTrue(settings["mismatch"])
        self.assertFalse(settings["harness_settings_match"])


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-worker-credentials-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        (self.base / "brief.md").write_text("Offline test; no real credentials.")
        self.args = SimpleNamespace(task_dir=str(self.base), brief=None, cd=str(self.base),
                                    account="inherit", accounts="/nonexistent", max_minutes=None,
                                    provider="openmathos", codex="fake-codex", model="test-model",
                                    effort="high", resume=None, sandbox="workspace-write",
                                    dangerously_bypass_approvals_and_sandbox=False,
                                    skip_git_repo_check=False, grace=0,
                                    keychain_service=None, keychain_account=None, keychain_path=None,
                                    openmathos_team="o-fixture", platform_keychain_service=None,
                                    platform_keychain_account=None, platform_keychain_path=None,
                                    reserve_percent=5, stop_percent=2, quota_poll=5)

    @contextlib.contextmanager
    def offline_launch(self, environment, keychain):
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"HOME": str(self.base), **environment}, clear=True))
            stack.enter_context(patch.object(worker, "openmathos_remaining", return_value={
                "5h": 90.0, "week": 90.0, "observed_at": "2026-11-25T08:00:00+00:00"}))
            stack.enter_context(patch.object(worker, "start_time", return_value=PS_START))
            stack.enter_context(patch.object(worker, "process_table", return_value={os.getpid(): ()}))
            key = stack.enter_context(patch.object(worker, "keychain_secret", return_value=keychain))
            popen = stack.enter_context(patch.object(worker.subprocess, "Popen"))
            stack.enter_context(patch.object(worker.signal, "signal"))
            stack.enter_context(patch.object(worker, "remember_tree", return_value={}))
            stack.enter_context(patch.object(worker, "stop_tree", return_value={}))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            yield key, popen

    def test_missing_or_multiline_key_never_launches(self):
        self.args.keychain_service = "fixture-service"
        self.args.keychain_account = "fixture-account"
        for key in (None, "", "fixture-first\nfixture-second", "fixture-first\rfixture-second"):
            with self.subTest(key=repr(key)), self.offline_launch({}, key) as (_keychain, popen):
                self.assertEqual(worker.launch(self.args), 2)
                popen.assert_not_called()
                self.assertEqual(list(self.base.glob("attempt-*")), [])

    def test_missing_key_never_implicitly_looks_up_keychain(self):
        with self.offline_launch({}, "fixture-keychain-secret") as (keychain, popen):
            self.assertEqual(worker.launch(self.args), 2)
            keychain.assert_not_called()
            popen.assert_not_called()

    def test_environment_including_empty_value_takes_priority(self):
        self.args.keychain_service = "fixture-service"
        self.args.keychain_account = "fixture-account"
        for key in ("", "fixture\ninvalid"):
            with self.subTest(kind=len(key)), self.offline_launch(
                    {"OPENMATHOS_API_KEY": key}, "fixture-keychain-secret") as (keychain, popen):
                self.assertEqual(worker.launch(self.args), 2)
                keychain.assert_not_called()
                popen.assert_not_called()

    def test_configured_keychain_is_passed_exactly(self):
        self.args.keychain_service = "fixture-service"
        self.args.keychain_account = "fixture-account"
        self.args.keychain_path = "/fixture/custom.keychain-db"
        with self.offline_launch({}, "fixture-keychain-secret") as (keychain, popen):
            popen.return_value = SimpleNamespace(pid=999999, wait=Mock(return_value=0),
                                                poll=Mock(return_value=0))
            self.assertEqual(worker.launch(self.args), 0)
            keychain.assert_called_once_with("fixture-service", "fixture-account",
                                            "/fixture/custom.keychain-db")
            self.assertEqual(popen.call_args.kwargs["env"]["OPENMATHOS_API_KEY"],
                             "fixture-keychain-secret")

    def test_open_math_without_a_team_never_launches(self):
        """Called directly, `launch` also refuses Open Math OS without the team whose quota it must read."""
        self.args.openmathos_team = None
        with self.offline_launch({"OPENMATHOS_API_KEY": "fixture-secret"}, None) as (_keychain, popen):
            self.assertEqual(worker.launch(self.args), 2)
            popen.assert_not_called()
        self.assertEqual(list(self.base.glob("attempt-*")), [])

    def test_native_provider_needs_no_openmath_key(self):
        self.args.provider = None
        with self.offline_launch({}, None) as (keychain, popen):
            popen.return_value = SimpleNamespace(pid=999999, wait=Mock(return_value=0),
                                                poll=Mock(return_value=0))
            self.assertEqual(worker.launch(self.args), 0)
            keychain.assert_not_called()
            self.assertNotIn("OPENMATHOS_API_KEY", popen.call_args.kwargs["env"])

    def test_keychain_subprocess_is_exact_and_credentials_are_filtered(self):
        for path in (None, "/fixture/custom.keychain-db"):
            with self.subTest(path=path), patch.dict(os.environ, {
                    "HOME": str(self.base), "OPENMATHOS_API_KEY": "fixture-secret", "openmathos_other": "fixture-other"
                    }, clear=True), patch.object(worker.subprocess, "run",
                    return_value=subprocess.CompletedProcess([], 0, "fixture-key\n", "")) as run:
                self.assertEqual(worker.keychain_secret("fixture-service", "fixture-account", path),
                                 "fixture-key")
                self.assertEqual(run.call_args.args[0], ["/usr/bin/security", "find-generic-password",
                    "-a", "fixture-account", "-s", "fixture-service", "-w",
                    path if path is not None else str(Path.home() / "Library/Keychains/login.keychain-db")])
                self.assertEqual(run.call_args.kwargs["timeout"], 180)
                self.assertFalse(any(k.upper().startswith("OPENMATHOS_")
                                     for k in run.call_args.kwargs["env"]))

    def test_keychain_timeout_and_oserror_are_safe(self):
        for error in (subprocess.TimeoutExpired(["fixture-secret"], 180,
                                               "fixture-secret", "fixture-private"),
                      OSError("fixture-secret")):
            with self.subTest(error=type(error).__name__), patch.object(
                    worker.subprocess, "run", side_effect=error):
                if isinstance(error, subprocess.TimeoutExpired):
                    with self.assertRaisesRegex(RuntimeError, "^Keychain access timed out;"):
                        worker.keychain_secret("fixture-service", "fixture-account")
                else:
                    self.assertIsNone(worker.keychain_secret("fixture-service", "fixture-account"))

    def test_incomplete_or_empty_keychain_configuration_fails_before_launch(self):
        cases = [["--keychain-service", "fixture"], ["--keychain-account", "fixture"],
                 ["--keychain-path", "/fixture/keychain"],
                 ["--keychain-service", "", "--keychain-account", "fixture"],
                 ["--keychain-service", "fixture", "--keychain-account", " "]]
        for options in cases:
            with self.subTest(options=options), patch.object(worker, "launch") as launch, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    worker.main(["launch", "--task-dir", str(self.base), "--model", "fixture",
                                 "--effort", "high", "--provider", "openmathos", *options])
                self.assertEqual(error.exception.code, 2)
                launch.assert_not_called()

    def test_trusted_client_gets_only_model_key_and_command_excludes_shell_keys(self):
        self.args.keychain_service = "fixture-service"
        self.args.keychain_account = "fixture-account"
        environment = {"OPENMATHOS_API_KEY": "fixture-model-secret",
                       "OPENMATHOS_PLATFORM_API_KEY": "fixture-platform-secret",
                       "openmathos_other_key": "fixture-other-secret", "PATH": "/usr/bin:/bin"}
        with self.offline_launch(environment, None) as (keychain, popen):
            popen.return_value = SimpleNamespace(pid=999999, wait=Mock(return_value=0),
                                                poll=Mock(return_value=0))
            self.assertEqual(worker.launch(self.args), 0)
            keychain.assert_not_called()
            command = popen.call_args.args[0]
            client_env = popen.call_args.kwargs["env"]
            self.assertEqual(client_env["OPENMATHOS_API_KEY"], "fixture-model-secret")
            self.assertNotIn("OPENMATHOS_PLATFORM_API_KEY", client_env)
            self.assertNotIn("openmathos_other_key", client_env)
            self.assertIn('--ignore-user-config', command)
            disabled = {value for flag, value in zip(command, command[1:]) if flag == "--disable"}
            self.assertLessEqual({"apps", "plugins", "goals"}, disabled)
            self.assertIn('shell_environment_policy.filters={"OPENMATHOS_*"="exclude"}', command)
            self.assertIn('shell_environment_policy.inherit="core"', command)
            if worker.deny_read_enforced():
                self.assertIn('permissions.worker.extends=":workspace"', command)
            else:
                self.assertEqual(command[command.index("--sandbox") + 1], "workspace-write")
            self.assertNotIn("fixture-model-secret", " ".join(command))
            self.assertNotIn("fixture-platform-secret", " ".join(command))
        artifacts = "".join(p.read_text() for p in (self.base / "attempt-1").rglob("*") if p.is_file())
        self.assertNotIn("fixture-model-secret", artifacts)
        self.assertNotIn("fixture-platform-secret", artifacts)

    def test_shell_guard_reaches_client_and_shells(self):
        home = self.base / "fixture-home"
        environment = {"OPENMATHOS_API_KEY": "fixture-model-secret", "HOME": str(home),
                       "PATH": "/usr/bin:/bin"}
        with self.offline_launch(environment, None) as (_keychain, popen):
            popen.return_value = SimpleNamespace(pid=999999, wait=Mock(return_value=0),
                                                poll=Mock(return_value=0))
            self.assertEqual(worker.launch(self.args), 0)
            command = popen.call_args.args[0]
            client_env = popen.call_args.kwargs["env"]
        guard = self.base.resolve() / "attempt-1" / "zdotdir"
        self.assertEqual(sorted(p.name for p in guard.iterdir()), sorted(worker.SHELL_GUARD_FILES))
        self.assertEqual(client_env["ZDOTDIR"], str(guard))
        self.assertEqual(client_env["CODEX_WORKER_USER_ZDOTDIR"], str(home))
        self.assertIn("shell_environment_policy.set={ZDOTDIR=" + json.dumps(str(guard))
                      + ", CODEX_WORKER_USER_ZDOTDIR=" + json.dumps(str(home)) + "}", command)
        self.assertLess(command.index('shell_environment_policy.filters={"OPENMATHOS_*"="exclude"}'),
                        command.index("-"))

    def test_user_startup_directory_precedence(self):
        cases = [({"HOME": "/fixture/home"}, "/fixture/home"),
                 ({"HOME": "/fixture/home", "ZDOTDIR": "/fixture/zdot"}, "/fixture/zdot"),
                 ({"HOME": "/fixture/home", "ZDOTDIR": "/fixture/guard",
                   "CODEX_WORKER_USER_ZDOTDIR": "/fixture/user"}, "/fixture/user")]
        for environment, expected in cases:
            with self.subTest(environment=environment), patch.dict(os.environ, environment, clear=True):
                self.assertEqual(worker.user_zdotdir(), expected)

    def test_unwritable_shell_guard_launches_nothing_and_blocks_nothing(self):
        with self.offline_launch({"OPENMATHOS_API_KEY": "fixture-model-secret"}, None) as (_k, popen), \
                patch.object(worker, "write_shell_guard", side_effect=OSError("fixture")):
            self.assertEqual(worker.launch(self.args), 2)
            popen.assert_not_called()
        self.assertEqual((self.base / "attempt-1" / "exit-status").read_text(), "2\n")
        self.assertEqual(worker.live_attempts(self.base), [])


@unittest.skipUnless(Path("/bin/zsh").is_file(), "needs /bin/zsh")
class ShellGuardTests(unittest.TestCase):
    """Real zsh with invented startup files: the guard runs them, then drops OPENMATHOS_*."""

    PROBE = ('print -r -- "key=${OPENMATHOS_API_KEY-unset} lower=${openmathos_lower-unset} '
             'moved=${MOVED_MARKER-unset} home_profile=${HOME_PROFILE-unset} '
             'nested=$(zsh -c \'print -r -- ${OPENMATHOS_API_KEY-unset}\')"')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-worker-shell-")
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        (self.home / "moved").mkdir(parents=True)
        # The user's .zshenv exports a key and moves ZDOTDIR; the moved .zprofile
        # exports a lowercase variant and a marker; the home .zprofile must be skipped.
        (self.home / ".zshenv").write_text(
            'export OPENMATHOS_API_KEY=fixture-zshenv-secret\nexport ZDOTDIR="$HOME/moved"\n')
        (self.home / "moved/.zprofile").write_text(
            "export openmathos_lower=fixture-lower-secret\nexport MOVED_MARKER=read\n")
        (self.home / ".zprofile").write_text("export HOME_PROFILE=read\n")
        self.attempt = base / "dir with space and 'quote'" / "attempt-1"
        self.attempt.mkdir(parents=True)

    def run_zsh(self, extra, login=True):
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", **extra}
        return subprocess.run(["/bin/zsh", "-lc" if login else "-c", self.PROBE], env=env,
                              capture_output=True, text=True, timeout=30, cwd=self.tmp.name).stdout.strip()

    def test_control_without_guard_exports_the_fixture_key(self):
        self.assertEqual(self.run_zsh({}), "key=fixture-zshenv-secret lower=fixture-lower-secret "
                         "moved=read home_profile=unset nested=fixture-zshenv-secret")

    def test_guard_runs_user_files_and_removes_keys(self):
        guard = worker.write_shell_guard(self.attempt)
        extra = {"ZDOTDIR": str(guard), "CODEX_WORKER_USER_ZDOTDIR": str(self.home)}
        self.assertEqual(self.run_zsh(extra), "key=unset lower=unset moved=read "
                         "home_profile=unset nested=unset")
        self.assertEqual(self.run_zsh(extra, login=False), "key=unset lower=unset moved=unset "
                         "home_profile=unset nested=unset")
        # A key already in the environment is removed too.
        self.assertEqual(self.run_zsh({**extra, "OPENMATHOS_API_KEY": "fixture-env-secret"}),
                         "key=unset lower=unset moved=read home_profile=unset nested=unset")


class LifecycleFaultTests(unittest.TestCase):
    """Failures after a successful spawn must not skip cleanup or the exit record."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-worker-faults-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        (self.base / "brief.md").write_text("Offline fault-injection fixture.")
        self.args = SimpleNamespace(task_dir=str(self.base), brief=None, cd=str(self.base),
                                    account="inherit", accounts="/nonexistent", max_minutes=None,
                                    provider=None, codex="fake-codex", model="test-model",
                                    effort="high", resume=None, sandbox="workspace-write",
                                    dangerously_bypass_approvals_and_sandbox=False,
                                    skip_git_repo_check=False, grace=0, allow_concurrent=False,
                                    keychain_service=None, keychain_account=None, keychain_path=None)
        self.attempt = self.base / "attempt-1"

    def process(self, code=0):
        return SimpleNamespace(pid=999999, returncode=code, wait=Mock(return_value=code),
                               poll=Mock(return_value=code), kill=Mock())

    @contextlib.contextmanager
    def offline(self, process, write_fault=None, cleanup_fault=None):
        original_write = worker.write_atomic

        def write(path, text):
            if path.name == write_fault:
                raise OSError("fixture write failure")
            original_write(path, text)

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"HOME": str(self.base)}, clear=True))
            stack.enter_context(patch.object(worker, "start_time", return_value=PS_START))
            stack.enter_context(patch.object(worker, "process_table", return_value={os.getpid(): ()}))
            spawn = stack.enter_context(patch.object(worker.subprocess, "Popen", return_value=process))
            stack.enter_context(patch.object(worker, "write_atomic", side_effect=write))
            stack.enter_context(patch.object(worker.signal, "signal"))
            stack.enter_context(patch.object(worker, "remember_tree", return_value={}))
            cleanup = stack.enter_context(patch.object(
                worker, "stop_tree", return_value={}, side_effect=cleanup_fault))
            out = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            yield spawn, cleanup, out

    def test_launch_intention_precedes_spawn(self):
        seen = {}

        def spawn(*_args, **_kwargs):
            seen["intent"] = json.loads((self.attempt / "launch.json").read_text())
            return self.process()

        with self.offline(self.process()) as (popen, _cleanup, _out):
            popen.side_effect = spawn
            self.assertEqual(worker.launch(self.args), 0)
        self.assertEqual(seen["intent"]["command"][0], "fake-codex")
        self.assertEqual(len(seen["intent"]["brief_sha256"]), 64)

    def test_process_record_failure_still_cleans_up_and_records_exit(self):
        with self.offline(self.process(), write_fault="process.json") as (spawn, cleanup, out):
            code = worker.launch(self.args)
        self.assertEqual(spawn.call_count, 1)
        self.assertEqual(cleanup.call_count, 1)
        self.assertEqual(code, 0)  # the fixture worker had already exited normally
        self.assertTrue((self.attempt / "launch.json").exists())
        self.assertFalse((self.attempt / "process.json").exists())
        self.assertEqual((self.attempt / "exit-status").read_text().strip(), "0")
        settings = json.loads((self.attempt / "settings.json").read_text())
        self.assertIn("fixture write failure", " ".join(settings["launcher_errors"]))
        self.assertIn("supervision:", json.loads(out.getvalue())["errors"][0])

    def test_cleanup_failure_still_records_exit_status(self):
        with self.offline(self.process(), cleanup_fault=OSError("fixture cleanup failure")) as (
                _spawn, cleanup, out):
            code = worker.launch(self.args)
        self.assertEqual(cleanup.call_count, 1)
        self.assertEqual(code, 0)
        self.assertTrue((self.attempt / "process.json").exists())
        self.assertEqual((self.attempt / "exit-status").read_text().strip(), "0")
        settings = json.loads((self.attempt / "settings.json").read_text())
        self.assertEqual(settings["cleanup"], "unknown")
        self.assertIsNone(settings["surviving_processes"])
        self.assertEqual(json.loads(out.getvalue())["cleanup"], "unknown")

    def test_unrecordable_exit_status_is_reported_as_failure(self):
        with self.offline(self.process(), write_fault="exit-status") as (_spawn, _cleanup, out):
            code = worker.launch(self.args)
        self.assertEqual(code, 1)
        report = json.loads(out.getvalue())
        self.assertFalse(report["exit_recorded"])
        self.assertEqual(report["exit_code"], 0)
        self.assertIn("exit record:", report["errors"][0])

    def test_refuses_second_launch_while_attempt_is_unresolved(self):
        self.attempt.mkdir()  # launch intended, then neither exit status nor process record
        (self.attempt / "launch.json").write_text("{}")
        with self.offline(self.process()) as (spawn, _cleanup, out):
            self.assertEqual(worker.launch(self.args), 2)
        spawn.assert_not_called()
        self.assertEqual(json.loads(out.getvalue())["attempts"][0]["state"], "unverified")
        self.assertFalse((self.base / "attempt-2").exists())
        self.args.allow_concurrent = True
        with self.offline(self.process()) as (spawn, _cleanup, _out):
            self.assertEqual(worker.launch(self.args), 0)
        spawn.assert_called_once()
        self.assertTrue((self.base / "attempt-2" / "exit-status").exists())

    def run_worker(self, report=None, message="Summary."):
        """Simulate a worker's report followed by the client's last message."""
        def spawn(cmd, **kwargs):
            if report is not None:
                (self.attempt / "result.md").write_text(report)
            if message is not None:
                Path(cmd[cmd.index("--output-last-message") + 1]).write_text(message)
            return self.process()

        with self.offline(self.process()) as (popen, _cleanup, out):
            popen.side_effect = spawn
            self.assertEqual(worker.launch(self.args), 0)
        self.assertEqual((self.attempt / "exit-status").read_text().strip(), "0")
        return json.loads(out.getvalue())

    def test_worker_report_survives_final_message(self):
        outcome = self.run_worker(report="Detailed derivation.")
        self.assertEqual((self.attempt / "result.md").read_text(), "Detailed derivation.")
        self.assertEqual(Path(outcome["final_message"]), self.attempt / "final_message.md")
        self.assertEqual(Path(outcome["final_message"]).read_text(), "Summary.")
        self.assertEqual(outcome["result_source"], "worker")

    def test_empty_worker_report_is_preserved(self):
        outcome = self.run_worker(report="")
        self.assertEqual((self.attempt / "result.md").read_text(), "")
        self.assertEqual(outcome["result_source"], "worker")

    def test_message_is_copied_when_there_is_no_report(self):
        mask = os.umask(0o002)
        try:
            outcome = self.run_worker()
        finally:
            os.umask(mask)
        self.assertEqual(outcome["result_source"], "final message")
        self.assertEqual((self.attempt / "result.md").stat().st_mode & 0o777, 0o600)
        (self.attempt / "final_message.md").write_text("Edited later.")
        self.assertEqual((self.attempt / "result.md").read_text(), "Summary.")

    def test_blank_message_creates_no_report(self):
        outcome = self.run_worker(message="  \n")
        self.assertFalse((self.attempt / "result.md").exists())
        self.assertIsNone(outcome["result_source"])

    def test_absent_message_creates_no_report(self):
        outcome = self.run_worker(message=None)
        self.assertFalse((self.attempt / "result.md").exists())
        self.assertIsNone(outcome["result_source"])

    def test_report_arriving_during_publication_wins(self):
        link = os.link

        def concurrent_report(source, target):
            Path(target).write_text("Detailed derivation.")
            link(source, target)

        with patch.object(worker.os, "link", side_effect=concurrent_report):
            outcome = self.run_worker()
        self.assertEqual((self.attempt / "result.md").read_text(), "Detailed derivation.")
        self.assertEqual(outcome["result_source"], "worker")
        self.assertNotIn("errors", outcome)

    def test_non_regular_report_is_left_in_place_and_reported(self):
        for kind in ("directory", "fifo", "dangling symlink", "symlink"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                message = root / "final_message.md"
                message.write_text("Summary.")
                report = root / "result.md"
                if kind == "directory":
                    report.mkdir()
                elif kind == "fifo":
                    os.mkfifo(report)
                else:
                    report.symlink_to(message if kind == "symlink" else root / "missing")
                original = report.lstat()
                with self.assertRaisesRegex(ValueError, "result.md must be a regular file"):
                    worker.publish_result(root)
                self.assertEqual(report.lstat(), original)
                self.assertEqual(message.read_text(), "Summary.")

    def test_directory_arriving_during_publication_is_reported(self):
        link = os.link

        def concurrent_directory(source, target):
            Path(target).mkdir()
            link(source, target)

        with patch.object(worker.os, "link", side_effect=concurrent_directory):
            outcome = self.run_worker()
        self.assertTrue((self.attempt / "result.md").is_dir())
        self.assertIsNone(outcome["result_source"])
        self.assertIn("result.md must be a regular file", outcome["errors"][0])

    def test_failed_publication_keeps_message_and_reports_error(self):
        with patch.object(worker.os, "link", side_effect=OSError("cannot link")):
            outcome = self.run_worker()
        self.assertFalse((self.attempt / "result.md").exists())
        self.assertEqual((self.attempt / "final_message.md").read_text(), "Summary.")
        self.assertIsNone(outcome["result_source"])
        self.assertIn("cannot link", outcome["errors"][0])

    def test_finished_attempt_does_not_block_next_launch(self):
        with self.offline(self.process()) as _:
            self.assertEqual(worker.launch(self.args), 0)
        with self.offline(self.process()) as (spawn, _cleanup, _out):
            self.assertEqual(worker.launch(self.args), 0)
        spawn.assert_called_once()
        self.assertTrue((self.base / "attempt-2" / "exit-status").exists())

    # A worker's exit is not the end of what it started.

    def test_unknown_cleanup_blocks_replacement_until_cancel_confirms(self):
        with self.offline(self.process(), cleanup_fault=OSError("fixture cleanup failure")):
            self.assertEqual(worker.launch(self.args), 0)
        state = worker.inspect(self.attempt)[1]
        self.assertEqual((state["state"], state["cleanup"]), ("finished", "unknown"))
        # Every process tracked during the run is kept for `cancel` to check.
        settings = json.loads((self.attempt / "settings.json").read_text())
        self.assertIn("999999", settings["surviving_identities"])
        with self.offline(self.process()) as (spawn, _cleanup, out):
            self.assertEqual(worker.launch(self.args), 2)
        spawn.assert_not_called()
        self.assertEqual(json.loads(out.getvalue())["attempts"][0]["cleanup"], "unknown")
        cancel = SimpleNamespace(attempt_dir=str(self.attempt), task_dir=None, grace=0)
        with self.offline(self.process()), patch.object(worker, "leftovers", return_value={}):
            self.assertEqual(worker.cancel(cancel), 0)
        self.assertEqual(worker.inspect(self.attempt)[1]["cleanup"], "confirmed")
        with self.offline(self.process()) as (spawn, _cleanup, _out):
            self.assertEqual(worker.launch(self.args), 0)
        spawn.assert_called_once()

    def test_cancel_without_recorded_identities_does_not_confirm(self):
        self.attempt.mkdir()  # supervised, but ps failed before anything was recorded
        (self.attempt / "launch.json").write_text("{}")
        (self.attempt / "exit-status").write_text("0\n")
        (self.attempt / "settings.json").write_text(json.dumps({"cleanup": "unknown"}))
        self.assertEqual([b["cleanup"] for b in worker.live_attempts(self.base)], ["unknown"])
        cancel = SimpleNamespace(attempt_dir=str(self.attempt), task_dir=None, grace=0)
        with self.offline(self.process()) as (_spawn, _stop, out):
            self.assertEqual(worker.cancel(cancel), 3)
        self.assertIn("--allow-concurrent", json.loads(out.getvalue())["note"])
        self.assertFalse((self.attempt / "cleanup.json").exists())

    def test_survivors_after_zero_exit_block_replacement(self):
        with self.offline(self.process()) as (_spawn, cleanup, _out):
            cleanup.return_value = {999998: "sleep"}
            self.assertEqual(worker.launch(self.args), 0)
        settings = json.loads((self.attempt / "settings.json").read_text())
        self.assertEqual(settings["cleanup"], "incomplete")
        self.assertIn("999998", settings["surviving_identities"])
        busy = worker.live_attempts(self.base)
        self.assertEqual([b["cleanup"] for b in busy], ["incomplete"])

    def test_interrupted_leader_with_live_child_blocks_replacement(self):
        self.attempt.mkdir()
        (self.attempt / "process.json").write_text(json.dumps(
            {"pid": 999999, "pgid": 999999, "started": PS_START, "launcher_pid": 999997}))
        with patch.object(worker, "command_line", return_value=None), \
                patch.object(worker, "leftovers", return_value={999998: "child"}):
            busy = worker.live_attempts(self.base)
        self.assertEqual(busy[0]["state"], "interrupted")
        self.assertEqual(busy[0]["leftover_processes"], {999998: "child"})
        with patch.object(worker, "command_line", return_value=None), \
                patch.object(worker, "leftovers", return_value={}):
            self.assertEqual(worker.live_attempts(self.base), [])

    def test_confirmed_cleanup_and_failed_spawn_do_not_block(self):
        with self.offline(self.process()):
            self.assertEqual(worker.launch(self.args), 0)
        self.assertEqual(worker.inspect(self.attempt)[1]["cleanup"], "confirmed")
        failed = self.base / "attempt-2"
        failed.mkdir()
        (failed / "exit-status").write_text("127\n")
        self.assertEqual(worker.inspect(failed)[1]["cleanup"], "not-applicable")
        self.assertEqual(worker.live_attempts(self.base), [])

    # Attempts of the same task made without this launcher.

    def test_native_subagent_attempt_neither_blocks_nor_is_signalled(self):
        self.attempt.mkdir()  # as the records contract has the coordinator prepare it
        (self.attempt / "brief.md").write_text("brief")
        (self.attempt / "inputs.toml").write_text('commit = "abc"\n')
        self.assertEqual(worker.inspect(self.attempt)[1]["state"], "not-launched")
        self.assertEqual(worker.live_attempts(self.base), [])
        cancel = SimpleNamespace(attempt_dir=str(self.attempt), task_dir=None, grace=0)
        with self.offline(self.process()) as (_spawn, stop, out), \
                patch.object(worker, "leftovers") as left:
            self.assertEqual(worker.cancel(cancel), 3)
        stop.assert_not_called()
        left.assert_not_called()
        self.assertIn("TaskStop", json.loads(out.getvalue())["note"])
        with self.offline(self.process()) as (spawn, _cleanup, _out):
            self.assertEqual(worker.launch(self.args), 0)
        spawn.assert_called_once()
        self.assertTrue((self.base / "attempt-2" / "exit-status").exists())

    def test_claude_worker_attempt_blocks_until_its_cleanup_is_confirmed(self):
        self.attempt.mkdir()
        (self.attempt / "process.json").write_text(json.dumps(
            {"pid": 999999, "pgid": 999999, "started": PS_START, "launcher_pid": 999997,
             "session_id": "s-1", "reservation": "r-1"}))
        state = worker.inspect(self.attempt)[1]
        self.assertEqual((state["state"], state["cleanup"]), ("other-launcher", "pending"))
        (self.attempt / "exit-status").write_text("0\n")
        (self.attempt / "outcome.json").write_text(json.dumps({"cleanup": "incomplete"}))
        self.assertEqual([b["cleanup"] for b in worker.live_attempts(self.base)], ["incomplete"])
        cancel = SimpleNamespace(attempt_dir=str(self.attempt), task_dir=None, grace=0)
        with self.offline(self.process()) as (_spawn, stop, _out), \
                patch.object(worker, "leftovers") as left:
            self.assertEqual(worker.cancel(cancel), 3)  # the Claude launcher's cancel resolves it
        stop.assert_not_called()
        left.assert_not_called()
        self.assertFalse((self.attempt / "cleanup.json").exists())
        (self.attempt / "cleanup.json").write_text(json.dumps({"cleanup": "confirmed"}))
        self.assertEqual(worker.live_attempts(self.base), [])
        (self.attempt / "cleanup.json").unlink()
        (self.attempt / "outcome.json").write_text(json.dumps({"cleanup": "confirmed"}))
        self.assertEqual(worker.live_attempts(self.base), [])

    # The attempt retains the research brief.

    def test_research_task_attempt_holds_its_brief_and_no_frozen_inputs(self):
        """The launcher stores the brief without freezing the task inputs."""
        import hashlib
        project = self.base / "project"
        task = project / "research/tasks/T-0001"
        task.mkdir(parents=True)
        (task / "brief.md").write_text("Use notes.md.")
        (task / "task.toml").write_text('id = "T-0001"\nquestion = "q"\nstatus = "running"\n'
                                        '[inputs]\nclaims = ["C-0001@2"]\n')
        self.args.task_dir = str(task)
        with self.offline(self.process()):
            self.assertEqual(worker.launch(self.args), 0)
        self.assertFalse((task / "attempt-1/inputs.toml").exists())
        self.assertEqual((task / "attempt-1/brief.md").read_text(), "Use notes.md.")
        launch = json.loads((task / "attempt-1/launch.json").read_text())
        self.assertEqual(launch["brief_sha256"], hashlib.sha256(b"Use notes.md.").hexdigest())
        self.assertNotIn("input_drift", launch)


if __name__ == "__main__":
    unittest.main(verbosity=2)
