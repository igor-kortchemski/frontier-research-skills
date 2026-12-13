# SPDX-License-Identifier: CC-BY-4.0
"""Check the installed skill layout using only the Python standard library."""

from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("frontier-research", "frontier-proof-audit", "frontier-exact-certificate",
          "frontier-orchestrator")


class Package(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "sample project"
        self.skills = self.project / ".claude/skills"
        for name in SKILLS:
            shutil.copytree(ROOT / "skills" / name, self.skills / name)

    def test_installed_layout(self):
        for name in SKILLS:
            skill = self.skills / name
            text = (skill / "SKILL.md").read_text()
            metadata = text.split("---\n", 2)[1]
            self.assertIn(f"name: {name}\n", metadata)
            self.assertIn("description:", metadata)
            self.assertTrue((skill / "agents/openai.yaml").is_file())
            for script in skill.glob("scripts/*.py"):
                result = subprocess.run(
                    [sys.executable, "-IB", str(script), "--help"], cwd=self.project,
                    capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout.lower())

    def test_documentation_links(self):
        for page in [*ROOT.glob("*.md"), *ROOT.glob("examples/**/*.md"), *self.skills.rglob("*.md")]:
            for target in re.findall(r"\]\(([^)]+)\)", page.read_text()):
                if target.startswith(("https://", "http://")):
                    continue
                path, _, fragment = target.partition("#")
                dest = (page.parent / path).resolve() if path else page.resolve()
                self.assertTrue(dest.exists(), (page.name, target))
                if fragment:
                    headings = re.findall(r"^#+ (.*)$", dest.read_text(), re.MULTILINE)
                    anchors = [re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings]
                    self.assertIn(fragment, anchors, (page.name, target))

    def test_start_a_local_campaign(self):
        orchestrator = self.skills / "frontier-orchestrator"
        agents = orchestrator / "assets/agents"
        self.assertEqual(len(list(agents.glob("*.md"))), 4)
        shutil.copytree(orchestrator / "assets/research-template/research", self.project / "research")
        checker = orchestrator / "scripts/check_records.py"
        for command in [("check",), ("summary",), ("affected", "C-0002"), ("digest", "C-0002", "P-A")]:
            result = subprocess.run(
                [sys.executable, "-IB", str(checker), "--root", "research", *command],
                cwd=self.project, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertTrue(result.stdout.strip())

    def test_tool_discovery_requires_opt_in_to_run_commands(self):
        import runpy
        from unittest.mock import patch

        script = self.skills / "frontier-orchestrator/scripts/tool_probe.py"
        inventory = runpy.run_path(str(script))
        with patch.object(subprocess, "run", side_effect=AssertionError("unexpected tool invocation")):
            inventory["probe"](timeout=1, ports=False, versions=False)
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "sample", "")):
            report = inventory["probe"](timeout=1, ports=False, versions=True)
        self.assertEqual(report["tools"]["python3"]["version"], "sample")
