#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Offline checks of the Codex account choice and the time limit.

A fake `codex` answers `app-server` quota reads from a file in its CODEX_HOME
and plays the worker for `exec`. No real account, credential or model is used.
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/frontier-orchestrator/scripts"
WORKER = SCRIPTS / "codex_worker.py"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


worker = load("worker_accounts", WORKER)
quota = load("quota_accounts", SCRIPTS / "codex_quota.py")
SESSION = "22222222-2222-2222-2222-222222222222"

FAKE = r'''#!/usr/bin/env python3
import json, os, pathlib, sys, time
home = pathlib.Path(os.environ.get("CODEX_HOME", "unset"))
if sys.argv[1:2] == ["app-server"]:
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("id") == 1:
            print(json.dumps({"id": 1, "result": {}}), flush=True)
        elif message.get("method") == "account/rateLimits/read":
            data = json.loads((home / "fake-quota.json").read_text())
            print(json.dumps({"id": message["id"], "result": data}), flush=True)
    sys.exit(0)
pathlib.Path("home.txt").write_text(str(home))
time.sleep(60 if os.environ.get("FAKE_WORKER_MODE") == "hang" else 0.2)
'''


def reading(used_weekly, hours_to_reset=72, blocked=False, extra=None):
    limit = {"planType": "fake",
             "primary": {"usedPercent": used_weekly, "windowDurationMins": 10080,
                         "resetsAt": int(time.time() + 3600 * hours_to_reset)}}
    if extra:
        limit["secondary"] = extra
    return {"ordinaryUsageAllowed": not blocked, "rateLimitsByLimitId": {"codex": limit}}


class ReserveTests(unittest.TestCase):
    def test_tapered_reserve(self):
        now = 1_000_000
        self.assertEqual(quota.reserve_for("weekly", now + 72 * 3600, now), 20)
        self.assertEqual(quota.reserve_for("weekly", now + 24 * 3600, now), 10)
        self.assertEqual(quota.reserve_for("weekly", now + 3600, now), 5)
        self.assertEqual(quota.reserve_for("five-hour", now + 30 * 60, now), 5)
        self.assertEqual(quota.reserve_for("five-hour", now + 60, now), 2)

    def test_missing_or_passed_reset_takes_the_maximum(self):
        self.assertEqual(quota.reserve_for("weekly", None, 1000), 20)
        self.assertEqual(quota.reserve_for("five-hour", 999, 1000), 10)

    def test_other_windows_have_no_preset(self):
        self.assertIsNone(quota.reserve_for("90-minute", 5000, 1000))

    def test_margin_in_summary(self):
        from datetime import datetime, timezone
        report = quota.summarize(reading(85), datetime.now(timezone.utc))
        window = report["limits"][0]["windows"][0]
        self.assertEqual((window["remaining_percent"], window["reserve_percent"],
                          window["margin_percent"]), (15, 20.0, -5.0))

    def test_choice_weights_margin_and_excludes_blocked(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        a = quota.assess({"name": "a", "weight": 1.0}, quota.summarize(reading(50), now))
        b = quota.assess({"name": "b", "weight": 2.0}, quota.summarize(reading(60), now))
        c = quota.assess({"name": "c", "weight": 9.0}, quota.summarize(reading(10, blocked=True), now))
        d = quota.assess({"name": "d", "weight": 1.0}, quota.summarize(reading(81), now))
        self.assertEqual(quota.choose([a, b, c, d])["name"], "b")  # 2 x 20 > 1 x 30
        self.assertFalse(c["eligible"])
        self.assertFalse(d["eligible"])
        self.assertIsNone(quota.choose([c, d]))

    def test_unknown_usage_is_not_eligible(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        missing = reading(None, extra={"usedPercent": 10, "windowDurationMins": 300,
                                       "resetsAt": int(time.time() + 1800)})
        account = quota.assess({"name": "m", "weight": 1.0}, quota.summarize(missing, now))
        self.assertEqual(account["unknown_windows"], ["weekly"])
        self.assertFalse(account["eligible"])

    def test_invalid_usage_values_make_only_their_account_ineligible(self):
        """Malformed numbers must not become capacity."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        valid = quota.assess({"name": "ok", "weight": 1.0}, quota.summarize(reading(50), now))
        for value in (float("nan"), float("inf"), -1, True, "10"):
            with self.subTest(value=value):
                bad = quota.assess({"name": "bad", "weight": 1.0}, quota.summarize(reading(value), now))
                self.assertFalse(bad["eligible"])
                self.assertEqual(bad["unknown_windows"], ["weekly"])
                self.assertIn("invalid_used_percent", bad["reading"]["limits"][0]["windows"][0])
                self.assertEqual(quota.choose([bad, valid])["name"], "ok")

    def test_reserve_is_decided_on_unrounded_margins(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        equal = quota.assess({"name": "eq", "weight": 1.0}, quota.summarize(reading(80), now))
        below = quota.assess({"name": "lt", "weight": 1.0}, quota.summarize(reading(80.004), now))
        self.assertTrue(equal["eligible"])
        self.assertFalse(below["eligible"])  # 19.996% remaining against a 20% reserve
        self.assertEqual(below["reading"]["limits"][0]["windows"][0]["margin_percent"], 0.0)

    def test_window_without_preset_takes_the_largest_reserve(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        month = {"windowDurationMins": 43200, "resetsAt": int(time.time() + 86400 * 20)}
        full = quota.assess({"name": "f", "weight": 1.0},
                            quota.summarize(reading(10, extra={**month, "usedPercent": 99}), now))
        fine = quota.assess({"name": "g", "weight": 1.0},
                            quota.summarize(reading(10, extra={**month, "usedPercent": 30}), now))
        self.assertFalse(full["eligible"])
        self.assertTrue(fine["eligible"])
        self.assertEqual(fine["headroom"], 50.0)

    def test_weight_must_be_positive(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "accounts.json"
            path.write_text(json.dumps({"accounts": [{"name": "a", "codex_home": tmp, "weight": 0}]}))
            with self.assertRaises(ValueError):
                quota.load_accounts(path)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        try:
            available = (worker.parse_start(worker.start_time(os.getpid())) is not None
                         and os.getpid() in worker.process_table())
        except OSError:
            available = False
        if not available:
            self.skipTest("local process inspection with ps is unavailable")
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-accounts-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.fake = self.base / "fake_codex.py"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o700)
        self.task = self.base / "task"
        self.task.mkdir()
        (self.task / "brief.md").write_text("Offline test only.")
        self.homes = {}
        for name in ("alpha", "beta"):
            home = self.base / f"codex-{name}"
            home.mkdir()
            self.homes[name] = home
        self.accounts = self.base / "accounts.json"
        self.accounts.write_text(json.dumps({"accounts": [
            {"name": "alpha", "codex_home": str(self.homes["alpha"]), "weight": 1},
            {"name": "beta", "codex_home": str(self.homes["beta"]), "weight": 1}]}))

    def quota(self, name, used):
        (self.homes[name] / "fake-quota.json").write_text(json.dumps(reading(used)))

    def launch(self, *extra, mode="finish"):
        env = {"HOME": str(self.base), "PATH": os.environ["PATH"]}
        env["FAKE_WORKER_MODE"] = mode
        result = subprocess.run(
            [sys.executable, str(WORKER), "launch", "--task-dir", str(self.task),
             "--cd", str(self.task), "--model", "offline-fake", "--effort", "high",
             "--codex", str(self.fake), "--grace", "0.2", "--accounts", str(self.accounts), *extra],
            capture_output=True, text=True, env=env, timeout=120)
        return result.returncode, json.loads(result.stdout.strip().splitlines()[-1])

    def attempts(self):
        return sorted(p.name for p in self.task.glob("attempt-*"))

    def test_auto_runs_on_the_account_with_margin(self):
        self.quota("alpha", 95)
        self.quota("beta", 40)
        code, report = self.launch()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["codex_account"], "beta")
        self.assertEqual((self.task / "home.txt").read_text(), str(self.homes["beta"]))
        settings = json.loads((self.task / "attempt-1/settings.json").read_text())
        self.assertEqual(settings["codex_account"]["name"], "beta")
        self.assertFalse(settings["time_limit_reached"])

    def test_no_account_above_reserve_launches_nothing(self):
        self.quota("alpha", 95)
        self.quota("beta", 85)
        code, report = self.launch()
        self.assertEqual(code, 75, report)
        self.assertIn("nothing launched", report["error"])
        self.assertEqual(self.attempts(), [])

    def test_named_account_below_reserve_is_refused(self):
        self.quota("alpha", 40)
        self.quota("beta", 95)
        code, report = self.launch("--account", "beta")
        self.assertEqual(code, 75, report)
        self.assertEqual(self.attempts(), [])

    def weights(self, alpha, beta):
        self.accounts.write_text(json.dumps({"accounts": [
            {"name": "alpha", "codex_home": str(self.homes["alpha"]), "weight": alpha},
            {"name": "beta", "codex_home": str(self.homes["beta"]), "weight": beta}]}))

    def test_unreadable_account_is_not_chosen(self):
        self.weights(1, 5)
        self.quota("alpha", 40)  # beta has no fake reading: its read fails
        code, report = self.launch()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["codex_account"], "alpha")

    def test_malformed_reading_blocks_only_its_account(self):
        self.weights(1, 5)
        self.quota("alpha", 40)
        bad = reading(10)
        bad["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = "ten"
        (self.homes["beta"] / "fake-quota.json").write_text(json.dumps(bad))
        code, report = self.launch()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["codex_account"], "alpha")

    def test_no_readable_account_exits_2_with_the_errors(self):
        """A failed reading is not a quota floor: 2 and the errors, not 75 (a route closed unnoticed)."""
        code, report = self.launch()
        self.assertEqual(code, 2, report)
        self.assertIn("no Codex account could be read", report["error"])
        self.assertIn("alpha", report["error"])
        self.assertIn("beta", report["error"])
        self.assertEqual(self.attempts(), [])

    def test_named_unreadable_account_exits_2(self):
        self.quota("alpha", 40)  # beta has no fake reading: its read fails
        code, report = self.launch("--account", "beta")
        self.assertEqual(code, 2, report)
        self.assertIn("account beta could not be read", report["error"])
        self.assertEqual(self.attempts(), [])

    def test_mixed_readable_and_unreadable_below_reserve_exits_75(self):
        self.quota("alpha", 95)  # readable but below its reserve; beta unreadable
        code, report = self.launch()
        self.assertEqual(code, 75, report)
        self.assertIn("unreadable", report["error"])
        self.assertEqual(self.attempts(), [])

    def test_named_account_runs_there(self):
        self.quota("alpha", 10)
        self.quota("beta", 60)
        self.weights(5, 1)
        code, report = self.launch("--account", "beta")
        self.assertEqual(code, 0, report)
        self.assertEqual((self.task / "home.txt").read_text(), str(self.homes["beta"]))

    def test_unknown_account_name_is_refused(self):
        code, report = self.launch("--account", "nobody")
        self.assertEqual(code, 2, report)
        self.assertIn("unknown account", report["error"])
        self.assertEqual(self.attempts(), [])

    def test_invalid_time_limit_is_refused(self):
        for value in ("nan", "inf", "0"):
            result = subprocess.run(
                [sys.executable, str(WORKER), "launch", "--task-dir", str(self.task),
                 "--model", "m", "--effort", "high", "--max-minutes", value],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 2, value)
            self.assertEqual(self.attempts(), [])

    def test_inherit_skips_the_accounts(self):
        code, report = self.launch("--account", "inherit")
        self.assertEqual(code, 0, report)
        self.assertIsNone(report["codex_account"])
        self.assertEqual((self.task / "home.txt").read_text(), "unset")

    def test_resume_stays_on_the_session_account(self):
        log = self.homes["beta"] / "sessions/2026/11/11" / f"rollout-x-{SESSION}.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text("")
        self.quota("alpha", 10)
        self.quota("beta", 60)
        code, report = self.launch("--resume", SESSION)
        self.assertEqual(code, 0, report)
        self.assertEqual(report["codex_account"], "beta")
        self.assertEqual((self.task / "home.txt").read_text(), str(self.homes["beta"]))
        self.quota("beta", 95)
        code, report = self.launch("--resume", SESSION)
        self.assertEqual(code, 75, report)

    def test_time_limit_stops_the_worker(self):
        self.quota("alpha", 40)
        self.quota("beta", 40)
        started = time.monotonic()
        code, report = self.launch("--max-minutes", "0.03", mode="hang")
        self.assertEqual(code, 124, report)
        self.assertLess(time.monotonic() - started, 30)
        self.assertTrue(report["time_limit_reached"])
        self.assertEqual(report["cleanup"], "confirmed")
        attempt = self.task / "attempt-1"
        self.assertEqual((attempt / "exit-status").read_text().strip(), "124")
        settings = json.loads((attempt / "settings.json").read_text())
        self.assertTrue(settings["time_limit_reached"])
        self.assertEqual(settings["requested"]["max_minutes"], 0.03)


if __name__ == "__main__":
    unittest.main()
