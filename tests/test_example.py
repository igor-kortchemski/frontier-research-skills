# SPDX-License-Identifier: CC-BY-4.0
"""Replay the circle example and change a premise on a disposable copy."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "skills/frontier-orchestrator/scripts/check_records.py"
EXAMPLE = ROOT / "examples/cyclic-marks"


class CircleCampaign(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "cyclic-marks"
        shutil.copytree(EXAMPLE, self.project)
        self.research = self.project / "research"

    def records(self, *args, expected_exit=0):
        result = subprocess.run(
            [sys.executable, "-B", str(CHECKER), "--root", "research", "--json", *args],
            cwd=self.project, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, expected_exit, result.stderr + result.stdout)
        return json.loads(result.stdout)

    def test_exact_table_and_evidence(self):
        replay = subprocess.run(
            [sys.executable, "-B", "enumerate_marks.py"],
            cwd=self.project, capture_output=True, text=True, check=True,
        )
        table = self.project / "maxima.tsv"
        self.assertEqual(replay.stdout, table.read_text())
        rows = replay.stdout.splitlines()[1:]
        self.assertEqual(len(rows), 10)
        for size, row in enumerate(rows, start=3):
            length, maximum, word = row.split("\t")
            self.assertEqual(int(length), size)
            self.assertEqual(int(maximum), 2 * size // 3)
            self.assertEqual(len(word), size)
            self.assertEqual(word.count("1"), int(maximum))
            for start in range(size):
                self.assertTrue(any(word[(start + offset) % size] == "0" for offset in range(3)))

        self.assertEqual(self.records("check"), {"errors": [], "warnings": []})
        summary = self.records("summary")
        self.assertEqual(summary["established_without_independent_review"],
                         ["C-0001", "C-0002", "C-0003"])
        self.assertEqual(summary["pending_integrations"], [])

        table.unlink()
        errors = self.records("check", expected_exit=1)["errors"]
        self.assertEqual(len(errors), 1)
        self.assertIn("C-0003", errors[0])
        self.assertIn("maxima.tsv", errors[0])

    def test_narrowed_lemma_requires_a_new_boundary_argument(self):
        lemma = self.research / "claims/C-0002.md"
        narrowed = lemma.read_text().replace("version = 1", "version = 2")
        narrowed = narrowed.replace(r"n \ge 3", r"n \ge 4")
        self.assertIn(r"n \ge 4", narrowed)
        lemma.write_text(narrowed + "\nVersion 2 restricts the lemma to four or more positions.\n")

        affected = self.records("affected", "C-0002")
        self.assertEqual(set(affected), {"C-0001", "R-0001", "R-0002"})
        errors = self.records("check", expected_exit=1)["errors"]
        self.assertEqual(len(errors), 1)
        self.assertIn("C-0001", errors[0])
        self.assertIn("C-0002@1 superseded", errors[0])

        target = self.research / "claims/C-0001.md"
        original = target.read_text()
        target.write_text(original.replace('fresh = "current"', 'fresh = "needs-reassessment"'))
        self.assertEqual(self.records("summary")["needs_reassessment"], ["C-0001"])

        boundary = ("At size 3 a legal word has a blank, so it has at most two ones. "
                    "For every larger size the [triple count]")
        repaired = original.replace("The [triple count]", boundary)
        self.assertIn(boundary, repaired)
        target.write_text(repaired.replace("C-0002@1", "C-0002@2"))
        warnings = self.records("check")["warnings"]
        self.assertTrue(any("R-0001" in w and "C-0002@1 superseded" in w for w in warnings))
        route = self.research / "routes/R-0001.md"
        route.write_text(route.read_text().replace("C-0002@1", "C-0002@2"))
        self.assertEqual(self.records("check"), {"errors": [], "warnings": []})


if __name__ == "__main__":
    unittest.main()
