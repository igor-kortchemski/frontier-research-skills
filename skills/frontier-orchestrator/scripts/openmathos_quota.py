#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Read an explicitly selected Open Math OS team's Platform API quota.

Sends only POST /v1/org_model_usage; no model is called. The Platform key
(not a Model API key) comes first from OPENMATHOS_PLATFORM_KEY, or from an
explicitly configured exact macOS Keychain item. There is no implicit Keychain
lookup. Credentials and raw API responses are never printed.

Adapted from the Lean orchestration quota reader.
Source adaptation credits LeanAutoformalizationSkills by Scott Armstrong,
copyright 2026 Scott Armstrong; https://github.com/scottnarmstrong/LeanAutoformalizationSkills,
see ATTRIBUTION.md for the original public source.
Source license: Creative Commons Attribution 4.0 International (CC BY 4.0),
https://creativecommons.org/licenses/by/4.0/; see the source repository LICENSE.
Changes: explicit team, opt-in exact Keychain lookup, safe failures, strict validation,
UTC observations and unrounded quota readings. Reserve policy lives in the launchers.
"""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys

BASE = "https://os.openmathmodel.org/v1"
KEY_NAME = "OPENMATHOS_PLATFORM_KEY"


def child_environment():
    """Do not pass any Open Math credential variables to child processes."""
    return {name: value for name, value in os.environ.items()
            if not name.casefold().startswith("openmathos_")}


def normalize_key(value):
    # Preserve spaces; remove one terminal line ending, not extra blank lines.
    key = value[:-2] if value.endswith("\r\n") else value.removesuffix("\n").removesuffix("\r")
    if not key or "\n" in key or "\r" in key:
        raise RuntimeError("Platform key is empty or multiline")
    return key


def keychain_secret(service, account, path=None):
    """Read only the designated item; never expose security's diagnostics."""
    try:
        found = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", service,
             "-a", account, "-w",
             str(path if path is not None else Path.home() / "Library/Keychains/login.keychain-db")],
            capture_output=True, text=True, timeout=180, env=child_environment())
    except subprocess.TimeoutExpired:
        raise RuntimeError("Keychain access timed out; check the macOS access prompt") from None
    except (OSError, UnicodeError):
        return None
    return found.stdout if found.returncode == 0 else None


def call(key, team, timeout):
    """Read quota with the bearer header on stdin, never in argv."""
    try:
        found = subprocess.run(
            ["/usr/bin/curl", "--disable", "--silent", "--show-error",
             "--max-time", str(timeout), "--request", "POST", "--header", "@-",
             "--header", "Content-Type: application/json", "--data-binary",
             json.dumps({"team": team}), "--write-out", "\n%{http_code}",
             f"{BASE}/org_model_usage"],
            input=f"Authorization: Bearer {key}\n", capture_output=True, text=True,
            timeout=timeout + 5, env=child_environment())
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise RuntimeError("quota request could not complete") from None
    if found.returncode != 0:
        raise RuntimeError("quota request failed")
    payload, separator, status = found.stdout.rpartition("\n")
    if not separator or status != "200":
        if len(status) == 3 and status.isascii() and status.isdigit():
            raise RuntimeError(f"quota request answered HTTP {status}")
        raise RuntimeError("quota request returned an invalid HTTP status")
    try:
        return json.loads(payload)
    except (ValueError, RecursionError):
        raise RuntimeError("quota response is not valid JSON") from None


def finite_number(value, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and (value > 0 if positive else value >= 0)
    except OverflowError:
        return False


def normalize_usage(usage, team):
    if not isinstance(usage, dict) or not isinstance(usage.get("windows"), list):
        raise RuntimeError("quota response has no valid windows list")
    windows = usage["windows"]
    names = [w.get("window") if isinstance(w, dict) else None for w in windows]
    if len(names) != 2 or any(not isinstance(n, str) for n in names) or set(names) != {"5h", "week"}:
        raise RuntimeError("quota response must contain exactly the 5h and week windows")
    report = {"observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "team": team, "currency": "USD", "windows": []}
    for name in ("5h", "week"):
        w = next(w for w in windows if w["window"] == name)
        limit, spent = w.get("limit_usd"), w.get("spent_usd")
        if not finite_number(limit, positive=True) or not finite_number(spent):
            raise RuntimeError("quota response has invalid USD amounts")
        if "resets_at" not in w:
            raise RuntimeError("quota response has no reset field")
        reset = w["resets_at"]
        # A window with nothing spent has not started and has no scheduled reset
        # (`"resets_at": null`, `"spent_usd": 0.0`).
        # An explicit null is accepted only then; with any spending it still
        # fails, and an absent field always fails (above).
        if reset is None and spent == 0:
            pass
        else:
            try:
                if not isinstance(reset, str):
                    raise ValueError
                reset_time = datetime.fromisoformat(reset.replace("Z", "+00:00"))
                if reset_time.tzinfo is None or reset_time.utcoffset() is None:
                    raise ValueError
                reset = reset_time.astimezone(timezone.utc).isoformat()
            except (ValueError, OverflowError):
                raise RuntimeError("quota response has an invalid timezone-aware reset timestamp") from None
        remaining = 100 * ((limit - spent) / limit)
        if not math.isfinite(remaining):
            raise RuntimeError("quota response has an unrepresentable remaining percentage")
        report["windows"].append({
            "window": {"5h": "five-hour", "week": "weekly"}[name],
            "window_id": name, "limit_usd": limit, "spent_usd": spent,
            "remaining_percent": remaining, "resets_at": reset})
    return report


def positive_timeout(value):
    try:
        number = float(value)
        if math.isfinite(number) and number > 0:
            return number
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("timeout must be finite and positive")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--team", required=True, help="explicit team id (o-…)")
    parser.add_argument("--json", action="store_true", help="print the normalized reading as JSON")
    parser.add_argument("--timeout", type=positive_timeout, default=20,
                        help="request timeout in seconds (default 20)")
    parser.add_argument("--keychain-service", help="exact Keychain service; requires --keychain-account")
    parser.add_argument("--keychain-account", help="exact Keychain account; requires --keychain-service")
    parser.add_argument("--keychain-path", help="Keychain file (default for explicit lookup: login Keychain)")
    args = parser.parse_args(argv)
    if not args.team.strip():
        parser.error("--team must not be empty")
    if ((args.keychain_service is None) != (args.keychain_account is None)
            or (args.keychain_path is not None and args.keychain_service is None)):
        parser.error("Keychain lookup requires both --keychain-service and --keychain-account")
    if any(value is not None and not value.strip() for value in
           (args.keychain_service, args.keychain_account, args.keychain_path)):
        parser.error("Keychain options must not be empty")
    try:
        key = (os.environ[KEY_NAME] if KEY_NAME in os.environ else
               keychain_secret(args.keychain_service, args.keychain_account, args.keychain_path)
               if args.keychain_service is not None else None)
        if key is None:
            raise RuntimeError("no Platform key; set OPENMATHOS_PLATFORM_KEY or explicitly configure a Keychain item")
        report = normalize_usage(call(normalize_key(key), args.team, args.timeout), args.team)
    except RuntimeError as error:
        print(f"Open Math OS quota unavailable: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0
    print(f"Observed at {report['observed_at']} (team {args.team}; USD)")
    for w in report["windows"]:
        print(f"  {w['window']}: ${w['spent_usd']} of ${w['limit_usd']} spent,"
              f" {w['remaining_percent']}% remaining, "
              + (f"resets {w['resets_at']}" if w["resets_at"] is not None
                 else "not started (no reset scheduled)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
