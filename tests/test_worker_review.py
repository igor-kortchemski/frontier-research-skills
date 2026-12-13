#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Offline process regressions: fake CLI only, no credentials or API calls."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
WORKER = Path(__file__).resolve().parents[1] / "skills/frontier-orchestrator/scripts" / "codex_worker.py"
spec = importlib.util.spec_from_file_location("worker_review", WORKER)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)

FAKE = '''#!/usr/bin/env python3
import os, pathlib, signal, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"], start_new_session=True)
pathlib.Path("child.pid").write_text(str(child.pid))
if os.environ.get("FAKE_WORKER_MODE") == "finish":
    time.sleep(1.5)
else:
    time.sleep(60)
'''


def live(pid):
    return pid in worker.process_table()


class ProcessTests(unittest.TestCase):
    def setUp(self):
        # A sandbox may deny ps. Check before creating any child processes;
        # these six integration checks then require a run with local ps access.
        try:
            available = (worker.parse_start(worker.start_time(os.getpid())) is not None
                         and os.getpid() in worker.process_table())
        except OSError:
            available = False
        if not available:
            self.skipTest("local process inspection with ps is unavailable")
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-worker-process-")
        self.base = Path(self.tmp.name)
        self.fake = self.base / "fake_codex.py"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o700)
        (self.base / "brief.md").write_text("Offline test only.")
        self.unrelated = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"], start_new_session=True)
        self.children = []
        self.launcher = None

    def tearDown(self):
        for pid in self.children + [self.unrelated.pid]:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.unrelated.wait()
        if self.launcher and self.launcher.poll() is None:
            self.launcher.kill()
            self.launcher.wait()
        self.tmp.cleanup()

    def launch(self, mode):
        env = {"HOME": str(self.base), "PATH": os.environ["PATH"]}
        env["FAKE_WORKER_MODE"] = mode
        self.launcher = subprocess.Popen(
            [sys.executable, str(WORKER), "launch", "--task-dir", str(self.base),
             "--cd", str(self.base), "--model", "offline-fake", "--effort", "high",
             "--codex", str(self.fake), "--grace", "0.1", "--account", "inherit"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 5
        while not (self.base / "child.pid").exists():
            if time.monotonic() > deadline:
                self.fail("fake worker did not create child")
            time.sleep(0.03)
        pid = int((self.base / "child.pid").read_text())
        self.children.append(pid)
        time.sleep(0.65)  # allow launcher's next descendant snapshot
        return pid

    def test_cancel_retains_detached_term_ignoring_child(self):
        child = self.launch("wait")
        result = subprocess.run([sys.executable, str(WORKER), "cancel", "--task-dir",
                                 str(self.base), "--grace", "0.1"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.launcher.communicate(timeout=10)
        self.assertFalse(live(child))
        self.assertIsNone(self.unrelated.poll())

    def test_success_cleans_detached_leftovers(self):
        child = self.launch("finish")
        out, err = self.launcher.communicate(timeout=10)
        self.assertEqual(self.launcher.returncode, 0, out + err)
        self.assertFalse(live(child))
        attempt = self.base / "attempt-1"
        self.assertTrue((attempt / "settings.json").exists())
        self.assertEqual((attempt / "exit-status").read_text().strip(), "0")
        self.assertIsNone(self.unrelated.poll())

    def test_root_gone_group_cleanup(self):
        script = ("import pathlib,subprocess,sys,time; "
                  "p=subprocess.Popen([sys.executable,'-c',"
                  "'import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(60)']); "
                  "pathlib.Path(sys.argv[1]).write_text(str(p.pid));time.sleep(.4)")
        parent = subprocess.Popen([sys.executable, "-c", script,
                                   str(self.base / "orphan.pid")], start_new_session=True)
        began = worker.parse_start(worker.start_time(parent.pid))
        parent.wait(timeout=5)
        child = int((self.base / "orphan.pid").read_text())
        self.children.append(child)
        survivors = worker.stop_tree(parent.pid, parent.pid, 0.1, follow_root=False,
                                     window=(began, worker.datetime.now(worker.timezone.utc)))
        self.assertEqual(survivors, {})
        self.assertFalse(live(child))
        self.assertIsNone(self.unrelated.poll())

    def test_failed_spawn_cancel_has_no_process_record(self):
        attempt = self.base / "attempt-1"
        attempt.mkdir()
        (attempt / "exit-status").write_text("127\n")
        result = subprocess.run([sys.executable, str(WORKER), "cancel", "--attempt-dir",
                                 str(attempt)], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIsNone(json.loads(result.stdout)["surviving_processes"])
        self.assertIsNone(self.unrelated.poll())

    def test_unverified_cancel_does_not_signal(self):
        attempt = self.base / "attempt-1"
        attempt.mkdir()
        (attempt / "launch.json").write_text("{}")  # launch intended, no process record
        result = subprocess.run([sys.executable, str(WORKER), "cancel", "--attempt-dir",
                                 str(attempt), "--grace", "0.1"],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["state"], "unverified")
        self.assertIsNone(self.unrelated.poll())

    def test_stale_pid_identity_does_not_signal(self):
        old_start = worker.parse_start(worker.start_time(self.unrelated.pid))
        old_start = old_start.replace(year=old_start.year - 1)
        worker.signal_tree({self.unrelated.pid: (old_start, "unrelated")}, signal.SIGKILL)
        self.assertIsNone(self.unrelated.poll())


if __name__ == "__main__":
    unittest.main(verbosity=2)
