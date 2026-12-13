#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Offline checks of the Open Math OS quota reserve and stop of codex_worker.py.

The quota reader is replaced by scripted readings (or, for the reader itself, by
an invented quota script), and a fake `codex` plays the worker. Every key is an
invented test string; no network, model or Open Math OS call is made.
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/frontier-orchestrator/scripts"
WORKER = SCRIPTS / "codex_worker.py"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


worker = load("worker_openmath_quota", WORKER)
quota_script = load("openmathos_quota_reserve", SCRIPTS / "openmathos_quota.py")
TEAM = "o-fixture-team"
MODEL_KEY = "fixture-model-key-not-real"
PLATFORM_KEY = "fixture-platform-key-not-real"
REAL_POPEN = subprocess.Popen

# The worker: records the names (not values) of its environment, then finishes,
# hangs, or waits for the test to release it, and exits with FAKE_WORKER_CODE.
FAKE = r'''#!/usr/bin/env python3
import json, os, pathlib, sys, time
here = pathlib.Path.cwd()
(here / "worker-env.json").write_text(json.dumps(sorted(os.environ)))
mode = os.environ.get("FAKE_WORKER_MODE")
if mode == "hang":
    time.sleep(60)
deadline = time.time() + 60
while mode == "wait" and not (here / "release").exists() and time.time() < deadline:
    time.sleep(0.05)
sys.exit(int(os.environ.get("FAKE_WORKER_CODE", "0")))
'''

# An invented quota script for the reader's own test: it reports whether the
# Platform key reached it and its arguments, and prints a fixed reading.
FAKE_READER = r'''
import json, os, pathlib, sys
out = pathlib.Path(os.environ["FAKE_READER_LOG"])
out.write_text(json.dumps({"argv": sys.argv[1:],
                           "platform_key_seen": os.environ.get("OPENMATHOS_PLATFORM_KEY") == "%s"}))
print(json.dumps({"observed_at": "2026-11-25T10:00:00+00:00", "team": "x", "currency": "USD",
                  "windows": [{"window": "five-hour", "window_id": "5h", "remaining_percent": 42.5},
                              {"window": "weekly", "window_id": "week", "remaining_percent": 17}]}))
''' % PLATFORM_KEY


def ok(five_hour, week):
    return {"5h": float(five_hour), "week": float(week), "observed_at": "2026-11-25T10:00:00+00:00"}


class QuotaReserveTests(unittest.TestCase):
    def setUp(self):
        try:
            available = (worker.parse_start(worker.start_time(os.getpid())) is not None
                         and os.getpid() in worker.process_table())
        except OSError:
            available = False
        if not available:
            self.skipTest("local process inspection with ps is unavailable")
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-openmath-quota-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.fake = self.base / "fake_codex.py"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o700)
        self.task = self.base / "task"
        self.task.mkdir()
        (self.task / "brief.md").write_text("Offline test only.")
        self.readings = []  # scripted: (5h, week), an exception, or a callable giving one
        self.after = (50, 50)  # once the script is used up
        self.reads = []
        self.workers = []

    def read(self, team, keychain=(None, None, None), timeout=20):
        self.reads.append((team, tuple(keychain)))
        step = self.readings.pop(0) if self.readings else self.after
        if callable(step):
            step = step()
        if isinstance(step, Exception):
            raise step
        return ok(*step)

    def spawn(self, *args, **kwargs):
        proc = REAL_POPEN(*args, **kwargs)
        if args and args[0] and args[0][0] == str(self.fake):
            self.workers.append(proc)
        return proc

    def release_and_wait(self):
        """Let the worker end, and wait until it has: it exits during this reading."""
        (self.task / "release").write_text("")
        self.workers[0].wait(timeout=30)

    def launch(self, *extra, mode="finish", code=0, provider=True):
        argv = ["launch", "--task-dir", str(self.task), "--cd", str(self.task),
                "--model", "offline-fake", "--effort", "high", "--codex", str(self.fake),
                "--grace", "0.2"]
        if provider:
            argv += ["--provider", "openmathos", "--openmathos-team", TEAM, "--quota-poll", "0.005"]
        else:
            argv += ["--account", "inherit"]
        environment = {"HOME": str(self.base), "PATH": os.environ["PATH"],
                       "OPENMATHOS_API_KEY": MODEL_KEY, "OPENMATHOS_PLATFORM_KEY": PLATFORM_KEY,
                       "FAKE_WORKER_MODE": mode, "FAKE_WORKER_CODE": str(code)}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, environment, clear=True))
            stack.enter_context(patch.object(worker, "openmathos_remaining", side_effect=self.read))
            stack.enter_context(patch.object(worker.subprocess, "Popen", side_effect=self.spawn))
            stack.enter_context(patch.object(worker.signal, "signal"))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            try:
                result = worker.main([*argv, *extra])
            except SystemExit as error:
                result = error.code
        lines = out.getvalue().strip().splitlines()
        return result, json.loads(lines[-1]) if lines else None, err.getvalue()

    def attempts(self):
        return sorted(p.name for p in self.task.glob("attempt-*"))

    def settings(self):
        return json.loads((self.task / "attempt-1/settings.json").read_text())

    def assert_nothing_spawned(self):
        self.assertEqual(self.attempts(), [])
        self.assertEqual(self.workers, [])
        self.assertFalse((self.task / "worker-env.json").exists())

    def assert_no_key_recorded(self):
        text = "".join(p.read_text() for p in (self.task / "attempt-1").rglob("*") if p.is_file())
        self.assertNotIn(PLATFORM_KEY, text)
        self.assertNotIn(MODEL_KEY, text)

    # Before the launch

    def test_launch_refused_below_the_reserve_on_either_window(self):
        for five_hour, week in ((4.99, 80), (80, 4.99)):
            with self.subTest(five_hour=five_hour, week=week):
                self.readings = [(five_hour, week)]
                code, report, _ = self.launch()
                self.assertEqual(code, 75, report)
                self.assertIn("nothing launched", report["error"])
                self.assertIn("5% reserve", report["error"])
                self.assertEqual(report["openmathos_quota"]["team"], TEAM)
                self.assert_nothing_spawned()

    def test_exactly_the_reserve_left_launches(self):
        self.readings = [(5, 5)]
        code, report, _ = self.launch()
        self.assertEqual(code, 0, report)
        self.assertEqual(self.settings()["openmathos_quota"]["at_launch"], ok(5, 5))

    def test_unreadable_quota_before_launch_exits_2(self):
        """A failed reading is not a quota floor: 2, nothing spawned."""
        self.readings = [RuntimeError("Open Math OS quota unavailable: fixture failure")]
        code, report, _ = self.launch()
        self.assertEqual(code, 2, report)
        self.assertIn("could not be read", report["error"])
        self.assertIn("fixture failure", report["error"])
        self.assert_nothing_spawned()

    def test_missing_team_is_refused(self):
        argv = ["launch", "--task-dir", str(self.task), "--model", "offline-fake", "--effort", "high",
                "--codex", str(self.fake), "--provider", "openmathos"]
        for extra in ([], ["--openmathos-team", " "]):
            with self.subTest(extra=extra), patch.object(worker, "openmathos_remaining") as reader, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as error:
                    worker.main([*argv, *extra])
                self.assertEqual(error.exception.code, 2)
                self.assertIn("--openmathos-team", err.getvalue())
                reader.assert_not_called()
                self.assert_nothing_spawned()

    def test_stop_must_lie_between_0_and_the_reserve(self):
        for extra in (["--stop-percent", "11"], ["--stop-percent", "-1"],
                      ["--reserve-percent", "5", "--stop-percent", "6"], ["--stop-percent", "nan"],
                      ["--reserve-percent", "100"], ["--quota-poll", "0"]):
            with self.subTest(extra=extra):
                code, report, err = self.launch(*extra)
                self.assertEqual(code, 2, err)
                self.assertEqual(self.reads, [])
                self.assert_nothing_spawned()

    def test_without_the_provider_nothing_is_read(self):
        code, report, _ = self.launch(provider=False)
        self.assertEqual(code, 0, report)
        self.assertEqual(self.reads, [])
        self.assertNotIn("openmathos_quota", report)
        self.assertNotIn("openmathos_quota", self.settings())
        launch = json.loads((self.task / "attempt-1/launch.json").read_text())
        self.assertNotIn("openmathos_quota", launch)

    # While the worker runs

    def test_worker_below_the_reserve_finishes_with_its_own_code(self):
        self.readings = [(60, 60), (4, 40), (50, 3), lambda: (self.release_and_wait(), (50, 3))[1]]
        code, report, err = self.launch("--platform-keychain-service", "fixture-service",
                                        "--platform-keychain-account", "fixture-account",
                                        mode="wait", code=3)
        self.assertEqual(code, 3, report)
        self.assertEqual(err.count("below the 5% reserve"), 1, err)
        self.assertIn("the worker finishes", err)
        self.assertEqual(self.reads[0], (TEAM, ("fixture-service", "fixture-account", None)))
        self.assertGreaterEqual(len(self.reads), 4)
        attempt = self.task / "attempt-1"
        self.assertEqual((attempt / "exit-status").read_text().strip(), "3")
        record = self.settings()["openmathos_quota"]
        self.assertEqual(record["team"], TEAM)
        self.assertEqual((record["reserve_percent"], record["stop_percent"]), (5, 2))
        self.assertEqual(record["at_launch"], ok(60, 60))
        self.assertEqual(record["last"], ok(50, 3))
        self.assertIsNotNone(record["below_reserve_at"])
        self.assertIsNone(record["stopped"])
        self.assertNotIn("stop_after_exit", record)
        self.assertEqual(self.settings()["cleanup"], "confirmed")
        launch = json.loads((attempt / "launch.json").read_text())
        self.assertEqual(launch["openmathos_quota"]["at_launch"], ok(60, 60))
        # The worker got the Model API key only, never the Platform key.
        names = json.loads((self.task / "worker-env.json").read_text())
        self.assertEqual([n for n in names if n.upper().startswith("OPENMATHOS_")], ["OPENMATHOS_API_KEY"])
        self.assert_no_key_recorded()

    def test_below_the_stop_the_worker_is_stopped(self):
        self.readings = [(60, 60), (40, 1.5)]
        started = time.monotonic()
        code, report, err = self.launch(mode="hang")
        self.assertEqual(code, 75, report)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(report["cleanup"], "confirmed")
        self.assertIn("below the 2% stop", report["openmathos_quota"]["stopped"])
        self.assertEqual(err.count("below the 5% reserve"), 1, err)
        attempt = self.task / "attempt-1"
        self.assertEqual((attempt / "exit-status").read_text().strip(), "75")
        settings = self.settings()
        self.assertEqual(settings["cleanup"], "confirmed")
        self.assertFalse(settings["time_limit_reached"])
        record = settings["openmathos_quota"]
        self.assertIn("below the 2% stop", record["stopped"])
        self.assertEqual(record["last"], ok(40, 1.5))
        self.assertIsNotNone(record["below_reserve_at"])
        self.assertNotIn("stop_after_exit", record)
        self.assertEqual(worker.live_attempts(self.task), [])
        self.assert_no_key_recorded()

    def test_three_failed_readings_in_a_row_stop_the_worker(self):
        failure = RuntimeError("Open Math OS quota unavailable: fixture failure")
        # A good reading between failures starts the count again.
        self.readings = [(60, 60), failure, failure, (50, 50), failure, failure, failure]
        code, report, err = self.launch(mode="hang")
        self.assertEqual(code, 75, report)
        self.assertEqual(len(self.reads), 7)
        self.assertEqual(report["cleanup"], "confirmed")
        record = self.settings()["openmathos_quota"]
        self.assertIn("3 times in a row", record["stopped"])
        self.assertEqual(record["failed_readings_in_a_row"], 3)
        self.assertEqual(record["last"], ok(50, 50))
        self.assertIsNone(record["below_reserve_at"])
        self.assertNotIn("below the 5% reserve", err)
        self.assertEqual((self.task / "attempt-1/exit-status").read_text().strip(), "75")

    def test_worker_ending_during_the_stopping_reading_keeps_its_code(self):
        self.readings = [(60, 60), lambda: (self.release_and_wait(), (40, 1))[1]]
        code, report, _ = self.launch(mode="wait", code=5)
        self.assertEqual(code, 5, report)
        self.assertEqual((self.task / "attempt-1/exit-status").read_text().strip(), "5")
        record = self.settings()["openmathos_quota"]
        self.assertIsNone(record["stopped"])
        self.assertIn("below the 2% stop", record["stop_after_exit"])
        self.assertEqual(self.settings()["cleanup"], "confirmed")


class ReaderTests(unittest.TestCase):
    """The reading function itself, with an invented quota script or answer."""

    def test_reader_runs_the_quota_script_with_the_platform_key_and_options(self):
        with tempfile.TemporaryDirectory(prefix="frontier-openmath-reader-") as tmp:
            script = Path(tmp) / "fake_quota.py"
            script.write_text(FAKE_READER)
            log = Path(tmp) / "log.json"
            with patch.object(worker, "OPENMATHOS_QUOTA_READER", script), \
                    patch.dict(os.environ, {"OPENMATHOS_PLATFORM_KEY": PLATFORM_KEY,
                                            "FAKE_READER_LOG": str(log)}, clear=True):
                left = worker.openmathos_remaining(TEAM, ("fixture-service", "fixture-account",
                                                          "/fixture/custom.keychain-db"))
            self.assertEqual(left, {"5h": 42.5, "week": 17.0, "observed_at": "2026-11-25T10:00:00+00:00"})
            seen = json.loads(log.read_text())
            self.assertTrue(seen["platform_key_seen"])
            self.assertEqual(seen["argv"], [f"--team={TEAM}", "--json", "--timeout", "20",
                                            "--keychain-service=fixture-service",
                                            "--keychain-account=fixture-account",
                                            "--keychain-path=/fixture/custom.keychain-db"])

    def test_reader_parses_the_real_scripts_output(self):
        usage = {"windows": [{"window": "5h", "limit_usd": 10, "spent_usd": 2.5,
                              "resets_at": "2026-11-25T12:00:00Z"},
                             {"window": "week", "limit_usd": 100, "spent_usd": 91,
                              "resets_at": "2026-11-30T00:00:00Z"}]}
        output = json.dumps(quota_script.normalize_usage(usage, TEAM))
        with patch.object(worker.subprocess, "run",
                          return_value=subprocess.CompletedProcess([], 0, output, "")) as run:
            left = worker.openmathos_remaining(TEAM)
        self.assertEqual((left["5h"], left["week"]), (75.0, 9.0))
        command = run.call_args.args[0]
        self.assertEqual(command[:3], [sys.executable, "-I", str(SCRIPTS.resolve() / "openmathos_quota.py")])
        self.assertFalse(any(part.startswith("--keychain") for part in command))
        self.assertIsNone(run.call_args.kwargs.get("env"))  # the coordinator's own environment

    def test_failed_or_malformed_readings_raise(self):
        good = {"windows": [{"window_id": "5h", "remaining_percent": 50},
                            {"window_id": "week", "remaining_percent": 50}]}
        cases = [subprocess.CompletedProcess([], 1, "", "Open Math OS quota unavailable: no Platform key\n"),
                 subprocess.CompletedProcess([], 0, "not json", ""),
                 subprocess.CompletedProcess([], 0, json.dumps({"windows": good["windows"][:1]}), ""),
                 subprocess.CompletedProcess([], 0, json.dumps(
                     {"windows": [{"window_id": "5h", "remaining_percent": True},
                                  {"window_id": "week", "remaining_percent": 50}]}), ""),
                 subprocess.CompletedProcess([], 0, json.dumps(
                     {"windows": [{"window_id": "5h", "remaining_percent": "50"},
                                  {"window_id": "week", "remaining_percent": 50}]}), ""),
                 subprocess.CompletedProcess([], 0, '{"windows": [{"window_id": "5h", "remaining_percent": NaN},'
                                                    ' {"window_id": "week", "remaining_percent": 50}]}', ""),
                 subprocess.TimeoutExpired(["fixture"], 1), OSError("fixture")]
        for case in cases:
            with self.subTest(case=repr(case)[:80]):
                effect = {"side_effect": case} if isinstance(case, Exception) else {"return_value": case}
                with patch.object(worker.subprocess, "run", **effect), self.assertRaises(RuntimeError) as error:
                    worker.openmathos_remaining(TEAM)
                if isinstance(case, subprocess.CompletedProcess) and case.returncode:
                    self.assertIn("no Platform key", str(error.exception))


if __name__ == "__main__":
    unittest.main()
