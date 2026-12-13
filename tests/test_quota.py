# SPDX-License-Identifier: CC-BY-4.0
"""Offline quota regression checks; subprocess is always mocked."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/frontier-orchestrator/scripts" / "openmathos_quota.py"
spec = importlib.util.spec_from_file_location("quota", SCRIPT)
quota = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quota)
KEY = "test-secret-do-not-echo"
BODY_MARKER = "private-response-marker"
KEYCHAIN = ["--keychain-service", "fixture-platform-service",
            "--keychain-account", "fixture-platform-account"]


def valid_usage():
    return {"windows": [
        {"window": "5h", "limit_usd": 100, "spent_usd": 90.001,
         "resets_at": "2026-11-05T15:30:00+01:00"},
        {"window": "week", "limit_usd": 1000, "spent_usd": 10,
         "resets_at": "2026-11-12T00:00:00Z"}]}


def response(usage):
    return subprocess.CompletedProcess([], 0, json.dumps(usage) + "\n200", "")


class QuotaTests(unittest.TestCase):
    def run_main(self, result=None, env=None, argv=None, exception=None):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(quota.os.environ, env or {}, clear=True), \
                patch.object(quota.subprocess, "run", return_value=result,
                             side_effect=exception) as run, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = quota.main(argv or ["--team", "o-explicit", "--json"])
        return code, out.getvalue(), err.getvalue(), run

    def assert_safe_failure(self, result=None, **kwargs):
        code, out, err, run = self.run_main(result, **kwargs)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("quota unavailable:", err)
        self.assertNotIn(KEY, err)
        self.assertNotIn(BODY_MARKER, err)
        return run

    def test_team_is_required_before_any_subprocess(self):
        with patch.object(quota.subprocess, "run") as run, \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                quota.main(["--json"])
        self.assertEqual(error.exception.code, 2)
        run.assert_not_called()

    def test_missing_key_has_no_implicit_keychain_lookup(self):
        run = self.assert_safe_failure()
        run.assert_not_called()

    def test_configured_exact_keychain_lookup(self):
        run = self.assert_safe_failure(subprocess.CompletedProcess([], 44, KEY, BODY_MARKER),
                                      env={"HOME": "/fixture/home"},
                                      argv=["--team", "o-explicit", *KEYCHAIN])
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["/usr/bin/security", "find-generic-password", "-s",
                         "fixture-platform-service", "-a", "fixture-platform-account", "-w",
                         "/fixture/home/Library/Keychains/login.keychain-db"])
        self.assertEqual(kwargs["timeout"], 180)
        self.assertTrue(kwargs["capture_output"])
        self.assertEqual(run.call_count, 1)

    def test_keychain_timeout_and_oserror_are_safe(self):
        for error in [subprocess.TimeoutExpired([KEY], 180, KEY, BODY_MARKER), OSError(KEY)]:
            with self.subTest(error=type(error).__name__):
                self.assert_safe_failure(exception=error, argv=["--team", "o-explicit", *KEYCHAIN])

    def test_explicit_empty_and_multiline_keys_do_not_fallback(self):
        for key in ["", "\n", KEY + "\n\n", KEY + "\rInjected: yes", KEY + "\nInjected: yes"]:
            with self.subTest(key_kind=len(key)):
                run = self.assert_safe_failure(env={quota.KEY_NAME: key},
                                               argv=["--team", "o-explicit", *KEYCHAIN])
                run.assert_not_called()

    def test_key_only_in_stdin_and_usage_only_request(self):
        code, out, err, run = self.run_main(response(valid_usage()),
                                           env={quota.KEY_NAME: KEY + "\n",
                                                "OpenMathOS_API_KEY": "test-model-secret",
                                                "OPENMATHOS_OTHER": "other-secret"})
        self.assertEqual(code, 0, err)
        self.assertEqual(run.call_count, 1)
        args, kwargs = run.call_args
        command = args[0]
        self.assertEqual(command[0:2], ["/usr/bin/curl", "--disable"])
        self.assertEqual(command[-1], "https://os.openmathmodel.org/v1/org_model_usage")
        self.assertEqual(command[command.index("--request") + 1], "POST")
        self.assertEqual(command[command.index("--header") + 1], "@-")
        self.assertEqual(json.loads(command[command.index("--data-binary") + 1]),
                         {"team": "o-explicit"})
        self.assertNotIn(KEY, repr(command))
        self.assertNotIn(quota.KEY_NAME, kwargs["env"])
        self.assertFalse(any(name.casefold().startswith("openmathos_")
                             for name in kwargs["env"]))
        self.assertEqual(kwargs["input"], "Authorization: Bearer " + KEY + "\n")
        self.assertNotIn(KEY, out + err)
        reading = json.loads(out)
        self.assertEqual(reading["team"], "o-explicit")
        self.assertEqual(reading["currency"], "USD")
        self.assertTrue(reading["observed_at"].endswith("+00:00"))
        window = reading["windows"][0]
        self.assertEqual(window["window_id"], "5h")
        self.assertEqual(window["spent_usd"], 90.001)
        self.assertLess(window["remaining_percent"], 10)
        self.assertNotEqual(window["remaining_percent"], round(window["remaining_percent"], 1))
        self.assertEqual(window["resets_at"], "2026-11-05T14:30:00+00:00")

    def test_keychain_success_preserves_spaces_and_removes_line_endings(self):
        with patch.object(quota.subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, " " + KEY + " \n", ""),
                response(valid_usage())]) as run, \
                patch.dict(quota.os.environ, {}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(quota.main(["--team", "o-explicit", *KEYCHAIN]), 0)
        self.assertEqual(run.call_args.kwargs["input"], "Authorization: Bearer  " + KEY + " \n")

    def test_environment_takes_priority_over_configured_keychain(self):
        code, _out, err, run = self.run_main(response(valid_usage()),
                    env={quota.KEY_NAME: KEY}, argv=["--team", "o-explicit", *KEYCHAIN])
        self.assertEqual(code, 0, err)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][0], "/usr/bin/curl")

    def test_explicit_keychain_path_and_filtered_environment(self):
        path = "/fixture/custom.keychain-db"
        run = self.assert_safe_failure(subprocess.CompletedProcess([], 44, KEY, BODY_MARKER),
                    env={"OPENMATHOS_API_KEY": "fixture-model-secret"},
                    argv=["--team", "o-explicit", *KEYCHAIN, "--keychain-path", path])
        self.assertEqual(run.call_args.args[0][-1], path)
        self.assertFalse(any(name.casefold().startswith("openmathos_")
                             for name in run.call_args.kwargs["env"]))

    def test_incomplete_or_empty_keychain_configuration_fails_before_subprocess(self):
        cases = [["--keychain-service", "fixture"], ["--keychain-account", "fixture"],
                 ["--keychain-path", "/fixture/keychain"],
                 ["--keychain-service", "", "--keychain-account", "fixture"],
                 [*KEYCHAIN, "--keychain-path", " "]]
        for options in cases:
            with self.subTest(options=options), patch.object(quota.subprocess, "run") as run, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    quota.main(["--team", "o-explicit", *options])
                self.assertEqual(error.exception.code, 2)
                run.assert_not_called()

    def test_http_transport_json_and_status_errors_never_echo_raw_data(self):
        cases = [subprocess.CompletedProcess([], 1, KEY, BODY_MARKER),
                 subprocess.CompletedProcess([], 0, KEY + BODY_MARKER + "\n403", ""),
                 subprocess.CompletedProcess([], 0, KEY + BODY_MARKER + "\n200", ""),
                 subprocess.CompletedProcess([], 0, "body\n" + KEY + BODY_MARKER, "")]
        for result in cases:
            with self.subTest(kind=result.returncode, size=len(result.stdout)):
                self.assert_safe_failure(result, env={quota.KEY_NAME: KEY})
        for error in [subprocess.TimeoutExpired([KEY], 20, KEY, BODY_MARKER), OSError(KEY)]:
            self.assert_safe_failure(env={quota.KEY_NAME: KEY}, exception=error)

    def test_malformed_windows_fail_closed(self):
        cases = [None, [], {}, {"windows": None}, {"windows": {}}, {"windows": []},
                 {"windows": [None, None]}, {"windows": [{"window": []}, {}]}]
        for names in [["5h"], ["week"], ["5h", "5h"], ["5h", "week", "day"],
                      ["5h", "day"]]:
            cases.append({"windows": [{**valid_usage()["windows"][0], "window": name}
                                      for name in names]})
        for case in cases:
            with self.subTest(case=case):
                self.assert_safe_failure(response(case), env={quota.KEY_NAME: KEY})

    def test_invalid_amounts_and_timestamps_fail_closed(self):
        mutations = [(field, value) for field in ("limit_usd", "spent_usd")
                     for value in [None, True, False, "10", -1, float("nan"),
                                   float("inf"), float("-inf"), 10**400]]
        mutations += [("limit_usd", 0), ("resets_at", None),
                      ("resets_at", "2026-11-05T00:00:00"),
                      ("resets_at", "2026-11-05"), ("resets_at", "invalid")]
        for field, value in mutations:
            case = copy.deepcopy(valid_usage())
            case["windows"][0][field] = value
            with self.subTest(field=field, value_type=type(value).__name__):
                self.assert_safe_failure(response(case), env={quota.KEY_NAME: KEY})

    def test_unstarted_window_without_spending_has_no_reset(self):
        # An idle 5h window reports resets_at null and 0 spent.
        for index in (0, 1):
            usage = valid_usage()
            usage["windows"][index].update(spent_usd=0.0, resets_at=None)
            with self.subTest(window=usage["windows"][index]["window"]):
                code, out, err, _ = self.run_main(response(usage), env={quota.KEY_NAME: KEY})
                self.assertEqual(code, 0, err)
                window = json.loads(out)["windows"][index]
                self.assertIsNone(window["resets_at"])
                self.assertEqual(window["remaining_percent"], 100)
                code, out, err, _ = self.run_main(response(usage), env={quota.KEY_NAME: KEY},
                                                  argv=["--team", "o-explicit"])
                self.assertEqual(code, 0, err)
                self.assertIn("not started (no reset scheduled)", out)

    def test_missing_reset_with_spending_still_fails_closed(self):
        for spent in (0.01, 10):
            usage = valid_usage()
            usage["windows"][1].update(spent_usd=spent, resets_at=None)
            with self.subTest(spent=spent):
                self.assert_safe_failure(response(usage), env={quota.KEY_NAME: KEY})

    def test_absent_reset_field_fails_even_without_spending(self):
        # Only an explicit null denotes an unstarted window; an absent field is a schema change.
        for index in (0, 1):
            for spent in (0, 0.0, 10):
                usage = valid_usage()
                usage["windows"][index]["spent_usd"] = spent
                del usage["windows"][index]["resets_at"]
                with self.subTest(window=index, spent=spent):
                    self.assert_safe_failure(response(usage), env={quota.KEY_NAME: KEY})

    def test_over_limit_remains_a_valid_negative_percentage(self):
        usage = valid_usage()
        usage["windows"][0]["spent_usd"] = 110
        code, out, err, _ = self.run_main(response(usage), env={quota.KEY_NAME: KEY})
        self.assertEqual(code, 0, err)
        self.assertLess(json.loads(out)["windows"][0]["remaining_percent"], 0)

    def test_reserve_equality_is_not_lost_to_subtraction_from_one(self):
        usage = valid_usage()
        usage["windows"][0].update(limit_usd=250, spent_usd=225)
        code, out, err, _ = self.run_main(response(usage), env={quota.KEY_NAME: KEY})
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["windows"][0]["remaining_percent"], 10)

    def test_nonfinite_ratio_is_a_safe_failure(self):
        usage = valid_usage()
        usage["windows"][0].update(limit_usd=1e-300, spent_usd=1e300)
        self.assert_safe_failure(response(usage), env={quota.KEY_NAME: KEY})

    def test_invalid_timeout_does_not_access_keychain_or_network(self):
        for value in ["0", "-1", "nan", "inf", "bad"]:
            with patch.object(quota.subprocess, "run") as run, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    quota.main(["--team", "o-explicit", "--timeout", value])
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
