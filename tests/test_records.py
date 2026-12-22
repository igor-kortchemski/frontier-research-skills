#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Offline fixtures for check_records.py: invented project histories with known answers."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/frontier-orchestrator/scripts"
TEMPLATE = SCRIPTS.parent / "assets/research-template/research"
spec = importlib.util.spec_from_file_location("check_records", SCRIPTS / "check_records.py")
records = importlib.util.module_from_spec(spec)
spec.loader.exec_module(records)


def toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def front(fields, tables=(), body="Prose.\n"):
    lines = [f"{k} = {toml_value(v)}" for k, v in fields.items()]
    for name, rows in tables:
        for row in rows:
            lines += ["", f"[[{name}]]"] + [f"{k} = {toml_value(v)}" for k, v in row.items()]
    return "+++\n" + "\n".join(lines) + "\n+++\n\n" + body


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="frontier-records-")
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name)
        self.root = self.project / "research"
        self.root.mkdir()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def claim(self, rid, version=1, status="established", proofs=(), fresh="current",
              review="self", role="lemma", evidence="proof", reviews=(), body="Prose.\n", **extra):
        fields = {"id": rid, "version": version, "title": rid, "role": role, "status": status,
                  "evidence": evidence, "review": review, "fresh": fresh, **extra}
        rows = [{"id": pid, "uses": list(uses), "status": pstatus} for pid, uses, pstatus in proofs]
        self.write(f"claims/{rid}.md", front(fields, [("proofs", rows), ("reviews", list(reviews))], body))

    def source(self, rid="S-0001", transfer="direct", **extra):
        self.write(f"sources/{rid}.md", front({"id": rid, "citation": "Fixture", "version": "v1",
                                               "location": "Thm 1", "inspected": "2026-11-09",
                                               "transfer": transfer, **extra}))

    def task(self, rid, body):
        self.write(f"tasks/{rid}/task.toml", body)

    def run_check(self):
        return records.Records(self.root).load().check()

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = records.main(["--root", str(self.root), *argv])
        return code, out.getvalue(), err.getvalue()

    def errors_for(self, result, rid):
        return [e for e in result.errors if e.startswith(rid)]


class TemplateTests(unittest.TestCase):
    def test_shipped_template_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "research"
            shutil.copytree(TEMPLATE, root)
            result = records.Records(root).load().check()
            self.assertEqual(result.fatal, [])
            self.assertEqual(result.errors, [])


class ClaimSupportTests(Fixture):
    def test_narrowed_lemma_flags_every_unflagged_use(self):
        self.source()
        self.claim("C-0003", version=2, proofs=[("P", ["S-0001"], "complete")])
        users = [f"C-00{n}" for n in range(10, 15)]
        for rid in users:
            self.claim(rid, proofs=[("P", ["C-0003@1"], "complete")])
        self.claim("C-0020", proofs=[("P", ["C-0010@1"], "complete")])
        result = self.run_check()
        flagged = sorted(e.split(":")[0] for e in result.errors if "changed premises" in e)
        self.assertEqual(flagged, users)
        code, out, _ = self.main("affected", "C-0003")
        self.assertEqual(code, 0)
        self.assertEqual(sorted(line.split()[0] for line in out.splitlines()), users + ["C-0020"])

    def test_flagging_propagates_one_level_per_check(self):
        self.source()
        self.claim("C-0003", version=2, proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0010", fresh="needs-reassessment", proofs=[("P", ["C-0003@1"], "complete")])
        self.claim("C-0020", proofs=[("P", ["C-0010@1"], "complete")])
        result = self.run_check()
        self.assertEqual(self.errors_for(result, "C-0010"), [])
        self.assertTrue(any("C-0010@1 needs reassessment" in e for e in self.errors_for(result, "C-0020")))
        self.assertTrue(any(w.startswith("C-0010: needs reassessment") for w in result.warnings))

    def test_valid_alternative_proof_keeps_conclusion(self):
        self.source()
        self.claim("C-0003", version=2, proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0007", proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0020", proofs=[("P-A", ["C-0003@1"], "complete"), ("P-B", ["C-0007@1"], "complete")])
        result = self.run_check()
        self.assertEqual(result.errors, [])
        self.assertIn("C-0020", result.supported)

    def test_circular_support_is_rejected(self):
        self.claim("C-0030", proofs=[("P", ["C-0031@1"], "complete")])
        self.claim("C-0031", proofs=[("P", ["C-0030@1"], "complete")])
        result = self.run_check()
        self.assertEqual(len([e for e in result.errors if "possibly circular" in e]), 2)

    def test_established_on_candidate_or_refuted_premise_fails(self):
        self.source()
        self.claim("C-0040", status="candidate", proofs=[("P", ["S-0001"], "gap")])
        self.claim("C-0041", status="refuted", refuted_by="X-0001 counterexample",
                   proofs=[("P", ["S-0001"], "broken")])
        self.claim("C-0042", proofs=[("P", ["C-0040@1"], "complete")])
        self.claim("C-0043", proofs=[("P", ["C-0041@1"], "complete")])
        result = self.run_check()
        self.assertTrue(any("C-0040@1: not established" in e for e in self.errors_for(result, "C-0042")))
        self.assertTrue(any("C-0041@1 is refuted" in e for e in self.errors_for(result, "C-0043")))

    def test_premise_kinds_and_versions(self):
        self.source(transfer="mechanism")
        self.write("artifacts/E-0001.md", front({"id": "E-0001", "status": "interrupted",
                                                 "command": "run", "scope": "n <= 10",
                                                 "coverage": "n <= 6"}))
        self.claim("C-0050", proofs=[("P", ["S-0001", "E-0001"], "complete")])
        self.claim("C-0051", status="candidate", proofs=[("P", ["C-0050"], "gap")])
        self.claim("C-0052", status="candidate", proofs=[("P", ["C-0050@3"], "gap")])
        result = self.run_check()
        text = " ".join(result.errors)
        self.assertIn("transfer 'mechanism'", text)
        self.assertIn("artifact interrupted", text)
        self.assertIn("needs a version", text)
        self.assertIn("newer than C-0050's current 1", text)

    def test_independent_review_must_cover_current_version(self):
        self.source()
        body = "## Statement\n\nS.\n\n## Proof P\n\nStep 1. Step 2.\n\n## History\n\n- v1, v2.\n"
        self.claim("C-0060", version=2, proofs=[("P", ["S-0001"], "complete")], body=body)
        digest = self.main("digest", "C-0060", "P")[1].strip()
        old = {"version": 1, "independent": True, "reviewer": "R", "reconstructed": "all steps",
               "proof": "P", "proof_sha256": digest, "coverage": "complete"}
        self.claim("C-0060", version=2, review="independent", reviews=[old],
                   proofs=[("P", ["S-0001"], "complete")], body=body)
        result = self.run_check()
        self.assertTrue(any("no independent review of version 2" in e for e in result.errors))
        self.claim("C-0060", version=2, review="independent", reviews=[old, {**old, "version": 2}],
                   proofs=[("P", ["S-0001"], "complete")], body=body)
        self.assertEqual(self.run_check().errors, [])

    def test_independent_review_must_say_what_was_reconstructed(self):
        self.source()
        self.claim("C-0061", review="independent", reviews=[{"version": 1, "independent": True}],
                   proofs=[("P", ["S-0001"], "complete")])
        self.assertTrue(any("reconstructed" in e for e in self.run_check().errors))


class ProofBoundReviewTests(Fixture):
    """A review covers the exact proof text and premises it reviewed."""

    BODY = ("## Statement (version 1)\n\nFor all n, f(n) >= 0.\n\n"
            "## Proof P-A\n\nInduction on n; the step uses S-0001.\n\n"
            "## Proof P-B\n\nA direct bound from S-0002.\n\n"
            "## History\n\n- Version 1: recorded.\n")

    def setUp(self):
        super().setUp()
        self.source()
        self.source("S-0002")
        self.proofs = [("P-A", ["S-0001"], "complete")]

    def review(self, pid="P-A", coverage="complete", body=None, proofs=None):
        self.claim("C-0070", proofs=proofs or self.proofs, body=body or self.BODY)
        digest = self.main("digest", "C-0070", pid)[1].strip()
        self.assertRegex(digest, "^[0-9a-f]{64}$")
        return {"version": 1, "independent": True, "reviewer": "auditor", "reconstructed": "all",
                "outcome": "no defect", "proof": pid, "proof_sha256": digest, "coverage": coverage}

    def independent(self, reviews, body=None, proofs=None):
        self.claim("C-0070", review="independent", reviews=reviews,
                   proofs=proofs or self.proofs, body=body or self.BODY)
        return self.run_check()

    def test_reviewed_proof_passes(self):
        self.assertEqual(self.independent([self.review()]).errors, [])

    def test_proof_only_replacement_makes_review_pending(self):
        entry = self.review()
        body = self.BODY.replace("Induction on n", "A compactness argument")
        result = self.independent([entry], body=body)
        self.assertTrue(any("proof P-A changed since its review" in e for e in result.errors))
        self.assertTrue(any("changed after its independent review" in w for w in result.warnings))

    def test_changed_premise_with_unchanged_conclusion_makes_review_pending(self):
        entry = self.review()
        result = self.independent([entry], proofs=[("P-A", ["S-0002"], "complete")])
        self.assertTrue(any("proof P-A changed since its review" in e for e in result.errors))

    def test_partial_review_does_not_make_claim_independent(self):
        result = self.independent([self.review(coverage="partial")])
        self.assertTrue(any("reviewed only in part" in e for e in result.errors))

    def test_unchanged_alternative_proof_keeps_its_review(self):
        both = [("P-A", ["S-0001"], "complete"), ("P-B", ["S-0002"], "complete")]
        entry = self.review("P-B", proofs=both)
        body = self.BODY.replace("Induction on n", "A compactness argument")
        result = self.independent([entry], body=body, proofs=both)
        self.assertEqual(result.errors, [])

    def test_editorial_metadata_and_other_sections_do_not_invalidate(self):
        entry = self.review()
        body = (self.BODY.replace("- Version 1: recorded.", "- Version 1: recorded; typo fixed.")
                .replace("f(n) >= 0.", "f(n) \\geq 0.") + "\n")
        self.claim("C-0070", review="independent", reviews=[entry], proofs=self.proofs, body=body,
                   title="Renamed lemma")
        self.assertEqual(self.run_check().errors, [])

    def test_review_of_an_earlier_version_may_name_a_removed_proof(self):
        current = self.review()
        old = {**current, "version": 1, "proof": "P-OLD", "proof_sha256": "0" * 64}
        self.claim("C-0070", version=2, review="independent", reviews=[old, {**current, "version": 2}],
                   proofs=self.proofs, body=self.BODY)
        self.assertEqual(self.run_check().errors, [])

    def test_only_a_bound_review_makes_a_claim_independent(self):
        entry = self.review()
        for change, message in (({"proof": None}, "a review without a proof id"),
                                ({"proof": "P-Z"}, "a review without a proof id"),
                                ({"proof_sha256": None}, "a review without proof_sha256"),
                                ({"coverage": None}, "missing field 'coverage'")):
            with self.subTest(change=change):
                row = {k: v for k, v in {**entry, **change}.items() if v is not None}
                self.assertTrue(any(message in e for e in self.independent([row]).errors))
        # Unbound reviews are history: on a self-reviewed claim they raise nothing.
        row = {k: v for k, v in entry.items() if k not in ("proof", "proof_sha256")}
        self.claim("C-0070", reviews=[row], proofs=self.proofs, body=self.BODY)
        self.assertEqual(self.run_check().errors, [])

    def test_comment_in_a_code_block_does_not_end_the_proof(self):
        body = self.BODY.replace("the step uses S-0001.\n",
                                 "the step uses S-0001.\n\n```python\n# check small n\nprint(1)\n```\n\n"
                                 "Step 2: the bound holds for n >= 3.\n")
        entry = self.review(body=body)
        self.assertEqual(self.independent([entry], body=body).errors, [])
        changed = body.replace("n >= 3", "n >= 4")
        result = self.independent([entry], body=changed)
        self.assertTrue(any("proof P-A changed since its review" in e for e in result.errors))

    def test_a_proof_id_does_not_match_a_longer_id(self):
        body = ("## Proof P-1\n\nFirst argument.\n\n## Proof P-1.1\n\nSecond argument.\n")
        both = [("P-1", ["S-0001"], "complete"), ("P-1.1", ["S-0002"], "complete")]
        self.claim("C-0070", proofs=both, body=body)
        first = self.main("digest", "C-0070", "P-1")[1]
        self.claim("C-0070", proofs=[("P-1", ["S-0001"], "complete")],
                   body="## Proof P-1\n\nFirst argument.\n")
        self.assertEqual(self.main("digest", "C-0070", "P-1")[1], first)

    def test_duplicate_proof_section_is_an_error(self):
        body = self.BODY + "\n## Proof P-A\n\nAnother text under the same heading.\n"
        self.claim("C-0070", proofs=self.proofs, body=body)
        self.assertTrue(any("several '## Proof P-A' sections" in e for e in self.run_check().errors))

    def test_proof_without_a_section_cannot_be_bound(self):
        self.claim("C-0070", proofs=self.proofs, body="Prose without proof headings.\n")
        code, _, err = self.main("digest", "C-0070", "P-A")
        self.assertEqual(code, 2)
        self.assertIn("no '## Proof P-A' section", err)

    def test_proof_in_its_own_file(self):
        (self.project / "proof.tex").write_text("\\begin{proof}Induction.\\end{proof}\n")
        self.write("claims/C-0071.md", front(
            {"id": "C-0071", "version": 1, "title": "t", "role": "lemma", "status": "established",
             "evidence": "proof", "review": "self", "fresh": "current"},
            [("proofs", [{"id": "P", "uses": ["S-0001"], "status": "complete", "file": "proof.tex"}])]))
        code, out, _ = self.main("digest", "C-0071", "P")
        self.assertEqual(code, 0)
        before = out.strip()
        (self.project / "proof.tex").write_text("\\begin{proof}Compactness.\\end{proof}\n")
        self.assertNotEqual(self.main("digest", "C-0071", "P")[1].strip(), before)


class ConditionalTransferTests(Fixture):
    def test_unproved_obligation_blocks_established_but_allows_conditional_conclusion(self):
        self.claim("C-0003", status="candidate")
        self.source(transfer="conditional", missing=["C-0003@1"])
        self.claim("C-0020", proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0021", status="conditional", proofs=[("P", ["S-0001"], "complete")])
        result = self.run_check()
        self.assertNotIn("C-0020", result.supported)
        self.assertTrue(any("unmet transfer obligation" in e for e in self.errors_for(result, "C-0020")))
        self.assertEqual(self.errors_for(result, "C-0021"), [])

    def test_all_obligations_must_be_discharged(self):
        self.source("S-0002")
        self.claim("C-0003", proofs=[("P", ["S-0002"], "complete")])
        self.claim("C-0004", status="candidate")
        self.source(transfer="conditional", missing=["C-0003@1", "C-0004@1"])
        self.claim("C-0020", proofs=[("P", ["S-0001"], "complete")])
        self.assertNotIn("C-0020", self.run_check().supported)
        self.claim("C-0004", proofs=[("P", ["S-0002"], "complete")])
        result = self.run_check()
        self.assertEqual(result.errors, [])
        self.assertIn("C-0020", result.supported)

    def test_prose_absent_or_empty_obligations_cannot_establish_claim(self):
        self.claim("C-0020", proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0021", status="conditional", proofs=[("P", ["S-0001"], "complete")])
        for fields in ({}, {"missing": "uniformity lemma"}, {"missing": []}):
            with self.subTest(fields=fields):
                self.source(transfer="conditional", **fields)
                result = self.run_check()
                self.assertNotIn("C-0020", result.supported)
                self.assertTrue(any("needs versioned claim obligations" in e
                                    for e in self.errors_for(result, "C-0020")))
                self.assertEqual(self.errors_for(result, "C-0021"), [])

    def test_obligation_references_must_be_versioned_claims(self):
        self.claim("C-0003", status="candidate")
        self.source("S-0002")
        for ref, message in (("C-0003", "needs a version"),
                             ("S-0002", "must be versioned claim references")):
            with self.subTest(ref=ref):
                self.source(transfer="conditional", missing=[ref])
                self.assertTrue(any(message in e for e in self.run_check().errors))

    def test_stale_obligation_flags_consumers_but_preserves_alternative_proof(self):
        self.source("S-0002")
        self.source(transfer="conditional", missing=["C-0003@1"])
        self.claim("C-0020", proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0021", status="conditional", proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0022", proofs=[("P-A", ["S-0001"], "complete"),
                                     ("P-B", ["S-0002"], "complete")])
        changes = ({"version": 2}, {"fresh": "needs-reassessment"},
                   {"status": "refuted", "refuted_by": "counterexample"})
        for change in changes:
            with self.subTest(change=change):
                self.claim("C-0003", proofs=[("P", ["S-0002"], "complete")], **change)
                result = self.run_check()
                for rid in ("C-0020", "C-0021"):
                    self.assertTrue(any("changed premises" in e for e in self.errors_for(result, rid)))
                self.assertEqual(self.errors_for(result, "C-0022"), [])
                self.assertIn("C-0022", result.supported)

    def test_affected_follows_obligation_through_source_and_claims(self):
        self.claim("C-0003", status="candidate")
        self.source(transfer="conditional", missing=["C-0003@1"])
        self.claim("C-0020", status="conditional", proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0030", status="conditional", proofs=[("P", ["C-0020@1"], "complete")])
        self.task("T-0001", 'id = "T-0001"\nquestion = "q"\nstatus = "planned"\n'
                            '[inputs]\nclaims = ["C-0030@1"]\n')
        result = self.run_check()
        self.assertEqual(result.errors, [])
        self.assertEqual(set(result.dependents("C-0003")), {"S-0001", "C-0020", "C-0030", "T-0001"})

    def test_circular_support_through_source_is_rejected(self):
        self.source(transfer="conditional", missing=["C-0003@1"])
        self.claim("C-0003", proofs=[("P", ["S-0001"], "complete")])
        result = self.run_check()
        self.assertEqual(result.supported, set())
        self.assertTrue(any("possibly circular" in e for e in self.errors_for(result, "C-0003")))


class TaskTests(Fixture):
    def base(self):
        self.source()
        self.claim("C-0003", version=2, proofs=[("P", ["S-0001"], "complete")])
        (self.root / "tasks/T-0001/attempt-1").mkdir(parents=True)

    def late_task(self, integration="", status="returned"):
        self.task("T-0001", f'id = "T-0001"\nquestion = "q"\nstatus = "{status}"\n'
                            '[inputs]\nclaims = ["C-0003@1"]\n' + integration)

    def test_same_attempt_integrated_twice_is_unreadable(self):
        self.base()
        entry = '[integration."attempt-1"]\ndecision = "rejected"\n'
        self.late_task(entry + entry)
        code, _, err = self.main("check")
        self.assertEqual(code, 2)
        self.assertIn("unreadable TOML", err)

    def test_integration_names_an_existing_attempt_and_a_restriction(self):
        self.base()
        self.late_task('[integration."attempt-2"]\ndecision = "accepted"\n'
                       '[integration."attempt-1"]\ndecision = "accepted-restricted"\nresults = ["C-0009@1"]\n')
        text = " ".join(self.run_check().errors)
        self.assertIn("no folder attempt-2", text)
        self.assertIn("missing or empty field 'restriction'", text)
        self.assertIn("reference to missing record C-0009", text)

    def test_accepted_return_may_leave_its_results_elsewhere(self):
        self.base()
        self.write("tasks/T-0001/attempt-1/result.md", "Returned.")
        self.late_task('[integration."attempt-1"]\ndecision = "accepted"\n', status="closed")
        result = self.run_check()
        self.assertEqual((result.errors, result.warnings), ([], []))

    def test_live_tasks_cannot_share_owned_paths(self):
        for rid, status in (("T-0001", "running"), ("T-0002", "planned"), ("T-0003", "closed")):
            self.task(rid, f'id = "{rid}"\nquestion = "q"\nstatus = "{status}"\n'
                           f'owns = ["research/drafts/{"a/b" if rid == "T-0002" else "a"}"]\n')
        result = self.run_check()
        self.assertEqual(len([e for e in result.errors if "overlaps" in e]), 1)
        self.assertNotIn("T-0003", " ".join(result.errors))


class AttemptTests(Fixture):
    """Attempts are read from their folders, so none is forgotten."""

    def task_toml(self, status, integration="", extra=""):
        self.task("T-0001", f'id = "T-0001"\nquestion = "q"\nstatus = "{status}"\n{extra}{integration}')

    def attempt(self, name="attempt-1", **files):
        self.write(f"tasks/T-0001/{name}/brief.md", "Brief.")
        for filename, text in files.items():
            self.write(f"tasks/T-0001/{name}/{filename.replace('_', '-', 1) if filename == 'exit_status' else filename}", text)

    def summary(self):
        import json
        return json.loads(self.main("summary")[1])

    def test_unlisted_finished_attempt_needs_a_decision(self):
        self.task_toml("returned")
        self.attempt(exit_status="0\n")
        result = self.run_check()
        self.assertEqual(result.errors, [])
        self.assertTrue(any("attempt-1: finished without an integration decision" in w for w in result.warnings))
        self.assertEqual(self.summary()["pending_integrations"], ["T-0001 attempt-1"])

    def test_closed_task_does_not_hide_an_undecided_return(self):
        self.task_toml("closed")
        self.attempt(**{"result.md": "A partial proof."})
        self.assertEqual(self.summary()["pending_integrations"], ["T-0001 attempt-1"])
        self.task_toml("closed", '[integration."attempt-1"]\ndecision = "pending"\n')
        self.assertEqual(self.summary()["pending_integrations"], ["T-0001 attempt-1"])
        self.task_toml("closed", '[integration."attempt-1"]\ndecision = "rejected"\n')
        report = self.summary()
        self.assertEqual((report["pending_integrations"], report["warnings"]), ([], 0))

    def test_attempt_without_an_end_in_an_ended_task_is_to_reconcile(self):
        self.task_toml("cancelled")
        self.attempt(**{"launch.json": "{}"})
        self.attempt("attempt-2")
        reconcile = self.summary()["to_reconcile"]
        self.assertEqual(reconcile, ["T-0001 attempt-1: task cancelled, attempt running",
                                     "T-0001 attempt-2: task cancelled, attempt prepared"])
        # A decided native-subagent attempt may keep its result elsewhere.
        self.task_toml("cancelled", '[integration."attempt-2"]\ndecision = "rejected"\n')
        self.assertEqual(self.summary()["to_reconcile"], ["T-0001 attempt-1: task cancelled, attempt running"])

    def test_unconfirmed_cleanup_is_to_reconcile(self):
        self.task_toml("closed", '[integration."attempt-1"]\ndecision = "rejected"\n')
        self.attempt(exit_status="0\n", **{"settings.json": '{"cleanup": "unknown"}'})
        self.assertEqual(self.summary()["to_reconcile"], ["T-0001 attempt-1: cleanup unknown"])
        self.write("tasks/T-0001/attempt-1/cleanup.json", '{"cleanup": "confirmed"}')
        self.assertEqual(self.summary()["to_reconcile"], [])

    def test_codex_attempt_runs_until_its_exit_status(self):
        """A worker can write a report before it exits."""
        self.task_toml("running")
        self.attempt(**{"launch.json": "{}", "process.json": "{}", "result.md": "Partial.",
                        "final_message.md": ""})
        self.assertEqual(self.summary()["pending_integrations"], [])
        self.assertFalse(any("has finished" in w for w in self.run_check().warnings))
        self.write("tasks/T-0001/attempt-1/exit-status", "0\n")
        self.assertEqual(self.summary()["pending_integrations"], ["T-0001 attempt-1"])

    def test_vm_attempt_finishes_when_its_slot_is_released(self):
        slot = self.project / "slot.json"
        slot.write_text("{}")
        self.task_toml("running")
        self.attempt(**{"run.json": '{"slot": "%s"}' % slot})
        self.assertEqual(self.summary()["pending_integrations"], [])
        slot.unlink()
        self.assertEqual(self.summary()["pending_integrations"], ["T-0001 attempt-1"])
        self.assertTrue(any("attempt-1 has finished: record the return" in w for w in self.run_check().warnings))

    def test_older_records_keep_their_provenance_fields(self):
        """Earlier record formats carry fields the checker ignores."""
        self.source()
        self.claim("C-0001", proofs=[("P", ["S-0001"], "complete")])
        self.attempt(exit_status="0\n", **{"inputs.toml": 'claims = ["C-0001@1"]\ndrift_at_freeze = []\n'})
        self.task_toml("closed", '[integration."attempt-1"]\ndecision = "accepted"\nagainst = "abc"\n'
                                 'results = ["C-0001@1"]\napplicability_checked = true\n'
                                 '[integration."attempt-1".baseline]\nclaims = ["C-0001@1"]\nchanged = []\n',
                       extra='attempts = ["attempt-1"]\n[inputs]\nclaims = ["C-0001@1"]\ncommit = "abc"\n'
                             '[inputs.files]\n"gone.md" = "' + "0" * 64 + '"\n')
        result = self.run_check()
        self.assertEqual((result.errors, result.warnings), ([], []))

    def test_removed_commands_are_refused(self):
        self.task_toml("planned")
        for command in ("freeze", "baseline"):
            with self.subTest(command=command), self.assertRaises(SystemExit) as raised, \
                    contextlib.redirect_stderr(io.StringIO()):
                records.main(["--root", str(self.root), command, "T-0001", "attempt-1"])
            self.assertEqual(raised.exception.code, 2)

    def test_task_inputs_list_only_claims(self):
        self.source()
        self.task_toml("planned", extra='[inputs]\nclaims = ["S-0001"]\n')
        self.assertTrue(any("lists only versioned claim references" in e for e in self.run_check().errors))

    def test_malformed_record_is_reported_not_crashed(self):
        self.write("claims/C-0001.md", front(
            {"id": "C-0001", "version": 1, "title": "t", "role": "lemma", "status": "candidate",
             "evidence": "proof", "review": "self", "fresh": "current", "proofs": 5}))
        code, _, err = self.main("check")
        self.assertEqual(code, 2)
        self.assertIn("unexpected shape", err)

    def test_affected_finds_tasks_through_their_inputs(self):
        self.source()
        self.claim("C-0001", proofs=[("P", ["S-0001"], "complete")])
        self.task_toml("running", extra='[inputs]\nclaims = ["C-0001@1"]\n')
        self.assertIn("T-0001", self.run_check().dependents("C-0001"))


class EvidenceAvailabilityTests(Fixture):
    """Availability of decisive evidence is tracked apart from truth."""

    def setUp(self):
        super().setUp()
        import hashlib
        self.source()
        (self.project / "cert.json").write_text("{}")
        self.digest = hashlib.sha256(b"{}").hexdigest()

    def artifact(self, rid="E-0001", archive=None):
        extra = f'[outputs]\n"cert.json" = "{self.digest}"\n'
        if archive:
            extra += f'[archive]\n"cert.json" = "{archive}"\n'
        self.write(f"artifacts/{rid}.md", front({"id": rid, "status": "complete", "command": "c",
                                                 "scope": "s"}).replace("+++\n\nProse", extra + "+++\n\nProse"))

    def test_deleted_certificate_blocks_its_only_proof(self):
        self.artifact()
        self.claim("C-0080", evidence="certificate", proofs=[("P", ["E-0001"], "complete")])
        self.assertEqual(self.run_check().errors, [])
        (self.project / "cert.json").unlink()
        result = self.run_check()
        self.assertTrue(any("rests on unavailable evidence (E-0001: cert.json missing)" in e
                            for e in self.errors_for(result, "C-0080")))
        code, out, _ = self.main("summary")
        import json
        self.assertEqual(json.loads(out)["unavailable_evidence"], {"E-0001": ["cert.json"]})

    def test_corrupted_certificate_is_an_error(self):
        self.artifact()
        (self.project / "cert.json").write_text('{"tampered": true}')
        self.assertTrue(any("no longer matches" in e for e in self.run_check().errors))

    def test_archived_certificate_is_available(self):
        self.artifact(archive="zenodo:10.5281/fixture/cert.json")
        (self.project / "cert.json").unlink()
        self.claim("C-0080", evidence="certificate", proofs=[("P", ["E-0001"], "complete")])
        result = self.run_check()
        self.assertEqual(result.errors, [])
        self.assertEqual(result.warnings, [])

    def test_alternative_proof_with_available_evidence_keeps_claim(self):
        self.artifact()
        (self.project / "cert.json").unlink()
        self.claim("C-0080", proofs=[("P-A", ["E-0001"], "complete"), ("P-B", ["S-0001"], "complete")])
        self.assertEqual(self.errors_for(self.run_check(), "C-0080"), [])

    def test_unrestorable_evidence_is_flagged_not_refuted(self):
        self.artifact()
        (self.project / "cert.json").unlink()
        self.claim("C-0080", fresh="needs-reassessment", proofs=[("P", ["E-0001"], "complete")])
        result = self.run_check()
        self.assertEqual(result.errors, [])
        self.assertTrue(any(w.startswith("C-0080: needs reassessment") for w in result.warnings))

    def test_missing_exploratory_material_only_warns(self):
        self.artifact()
        (self.project / "cert.json").unlink()
        result = self.run_check()
        self.assertEqual(result.errors, [])
        self.assertTrue(any("cert.json not found" in w for w in result.warnings))

    def test_established_claim_needs_a_hashed_computation(self):
        """A computation behind an established claim records its output hashes."""
        self.write("artifacts/E-0002.md", front({"id": "E-0002", "status": "complete", "command": "c",
                                                 "scope": "s"}))
        self.claim("C-0080", evidence="certificate", proofs=[("P", ["E-0002"], "complete")])
        self.assertTrue(any("rests on computation E-0002, which records no 'outputs' hashes" in e
                            for e in self.errors_for(self.run_check(), "C-0080")))
        self.claim("C-0080", status="candidate", proofs=[("P", ["E-0002"], "complete")])
        self.assertEqual(self.run_check().errors, [])

    def test_archive_entries_must_be_hash_listed(self):
        self.write("artifacts/E-0002.md", front({"id": "E-0002", "status": "complete", "command": "c",
                                                 "scope": "s"}).replace(
            "+++\n\nProse", '[archive]\n"other.json" = "backup"\n+++\n\nProse'))
        self.assertTrue(any("not hash-listed" in e for e in self.run_check().errors))


class OperationsAndRecordTests(Fixture):
    def tasks(self):
        for rid, status in (("T-0001", "running"), ("T-0002", "closed"), ("T-0003", "closed")):
            self.task(rid, f'id = "{rid}"\nquestion = "q"\nstatus = "{status}"\n')

    def test_reservations(self):
        self.tasks()
        self.write("operations.toml",
                   '[limits]\ndelegated = 1\n'
                   '[[reservations]]\ntask = "T-0001"\nkind = "delegated"\nstate = "active"\n'
                   '[[reservations]]\ntask = "T-0002"\nkind = "delegated"\nstate = "active"\n'
                   '[[reservations]]\ntask = "T-0003"\nkind = "heavy-local"\nstate = "uncertain"\n')
        result = self.run_check()
        text = " ".join(result.errors)
        self.assertIn("exceed the limit 1", text)
        self.assertIn("T-0002 is closed: release", text)
        self.assertNotIn("T-0003 is closed: release", text)
        self.assertTrue(any("T-0003 is closed but" in w for w in result.warnings))

    def test_bounded_reservations_have_their_own_limit(self):
        """Bounded tasks are counted apart from the substantive ones."""
        self.tasks()
        self.write("operations.toml",
                   '[limits]\ndelegated = 1\nbounded = 1\n'
                   '[[reservations]]\ntask = "T-0001"\nkind = "delegated"\nstate = "active"\n'
                   '[[reservations]]\ntask = "T-0002"\nkind = "bounded"\nstate = "uncertain"\n')
        text = " ".join(self.run_check().errors)
        self.assertNotIn("exceed", text)
        self.assertNotIn("kind", text)
        self.write("operations.toml",
                   '[limits]\ndelegated = 3\nbounded = 1\n'
                   '[[reservations]]\ntask = "T-0002"\nkind = "bounded"\nstate = "uncertain"\n'
                   '[[reservations]]\ntask = "T-0003"\nkind = "bounded"\nstate = "uncertain"\n')
        self.assertIn("2 bounded reservations exceed the limit 1", " ".join(self.run_check().errors))

    def test_running_task_without_operations_file_warns(self):
        self.tasks()
        self.assertTrue(any("missing while tasks are running" in w for w in self.run_check().warnings))

    def test_routes_record_exclusions_and_next_steps(self):
        self.claim("C-0001", status="open", evidence="none", role="target")
        self.write("routes/R-0001.md", front({"id": "R-0001", "title": "t", "target": "C-0001",
                                              "mechanism": "m", "status": "excluded"}))
        self.write("routes/R-0002.md", front({"id": "R-0002", "title": "t", "target": "C-0001",
                                              "mechanism": "m", "status": "active"}))
        text = " ".join(self.run_check().errors)
        self.assertIn("R-0001: missing or empty field 'witness'", text)
        self.assertIn("R-0001: missing or empty field 'reopen_if'", text)
        self.assertIn("R-0002: missing or empty field 'next'", text)

    def test_artifact_output_hash_and_partial_coverage(self):
        (self.project / "out.txt").write_text("result")
        self.write("artifacts/E-0001.md", front({"id": "E-0001", "status": "partial", "command": "c",
                                                 "scope": "s"}) .replace(
            "+++\n\nProse", '[outputs]\n"out.txt" = "' + "0" * 64 + '"\n+++\n\nProse'))
        text = " ".join(self.run_check().errors)
        self.assertIn("must record its checked 'coverage'", text)
        self.assertIn("output file out.txt no longer matches", text)

    def test_identifiers_must_match_files(self):
        self.write("claims/C-0001.md", front({"id": "C-0002"}))
        code, _, err = self.main("check")
        self.assertEqual(code, 2)
        self.assertIn("does not match its file", err)
        self.write("claims/C-0001.md", "no front matter\n")
        self.assertIn("no TOML front matter", self.main("check")[2])

    def test_summary_lists_open_items(self):
        self.source()
        self.claim("C-0001", status="open", evidence="none", role="target")
        self.claim("C-0002", proofs=[("P", ["S-0001"], "complete")])
        self.claim("C-0003", fresh="needs-reassessment", proofs=[("P", ["S-0001"], "complete")])
        code, out, _ = self.main("summary")
        self.assertEqual(code, 0)
        import json
        report = json.loads(out)
        self.assertEqual(report["targets"], ["C-0001"])
        self.assertEqual(report["needs_reassessment"], ["C-0003"])
        self.assertEqual(report["established_without_independent_review"], ["C-0002", "C-0003"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
