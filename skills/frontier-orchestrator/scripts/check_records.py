#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-4.0
"""Check the book-keeping of a frontier research campaign.

Reads the records described in references/research-records.md, under a
research directory (default: ./research):

  claims/C-*.md, routes/R-*.md, sources/S-*.md, examples/X-*.md,
  artifacts/E-*.md   Markdown with TOML front matter between `+++` lines
  tasks/T-*/task.toml, and the task's attempt-N/ folders as the launchers
                     (or the coordinator, for a native subagent) leave them
  operations.toml    untracked: coordinator, limits, reservations

`check` validates identifiers, references and claim versions, promotions of
claims to established, flagging of stale support, independent reviews bound to
the text of the proof reviewed, the hashes of computations behind established
claims and their availability, the attempts of each task (every finished one
needs an integration decision; one whose end or cleanup is unknown needs
reconciling), ownership of live tasks, and reservations.
`affected ID` lists every record that depends on ID, directly or transitively.
`summary` lists the open items a STATUS.md should mention.
`digest C-NNNN PROOF` prints the digest an independent review of that proof
records.

It checks book-keeping only, never mathematics: an established claim passes
when its recorded support is complete, not because its proof is correct.
Read-only. Python 3.11+ (tomllib), standard library only.
Exit codes: 0 no errors, 1 errors found, 2 unreadable records or usage error.
"""
# Check current proof text, dependencies and the availability of evidence.
# Older records can retain unused frozen-input and baseline fields.
# Offered under CC BY 4.0 with the rest of the package, without warranty.
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tomllib

KINDS = {"C": "claims", "R": "routes", "S": "sources", "X": "examples", "E": "artifacts"}
ID = re.compile(r"^([CRSXET])-(\d{4,})$")
REF = re.compile(r"^([CRSXET])-(\d{4,})(?:@(\d+))?$")

CLAIM_STATUS = {"open", "candidate", "conditional", "established", "refuted", "disputed", "withdrawn"}
EVIDENCE = {"none", "proof", "certificate", "rigorous-bound", "finite-check", "heuristic"}
REVIEW = {"none", "self", "independent"}
FRESH = {"current", "needs-reassessment"}
ROLE = {"target", "lemma", "reduction", "equivalence", "obstruction", "counterexample", "other"}
PROOF_STATUS = {"complete", "gap", "broken"}
ROUTE_STATUS = {"active", "deferred", "excluded", "completed"}
TRANSFER = {"direct", "conditional", "mechanism", "excluded", "background"}
ARTIFACT_STATUS = {"complete", "partial", "interrupted", "failed"}
TASK_STATUS = {"planned", "running", "returned", "closed", "cancelled"}
DECISION = {"pending", "accepted", "accepted-restricted", "rejected", "superseded", "duplicate"}
RESERVATION_KIND = {"delegated", "bounded", "heavy-local"}
RESERVATION_STATE = {"active", "uncertain"}
LIVE_TASK = {"planned", "running"}
ACCEPTED = {"accepted", "accepted-restricted"}
REVIEW_COVERAGE = {"complete", "partial"}
SHA256 = re.compile(r"^[0-9a-f]{64}$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
ATTEMPT = re.compile(r"^attempt-(\d+)$")
ENDED = {"returned", "closed", "cancelled"}


def filled(value):
    """A non-empty string or a non-empty list (a reference list counts)."""
    return (isinstance(value, str) and bool(value.strip())) or (isinstance(value, list) and bool(value))


def read_json(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def attempt_state(attempt):
    """How an attempt folder stands, from the files its launcher or the coordinator left: (state, cleanup).

    state: "finished" (exit-status of a Codex worker, outcome.json of a Claude worker, result.md of a
    local task, or a VM run whose slot is released), "running" (a launcher record
    without an end), or "prepared" (a brief and nothing else). cleanup: the launcher's word when it
    recorded one. A Codex attempt ends only with its exit-status: its result.md exists, empty, while
    the worker runs, so the launcher's records are read before result.md.
    """
    cleanup = None
    for name in ("cleanup.json", "outcome.json", "settings.json"):
        value = (read_json(attempt / name) or {}).get("cleanup")
        if isinstance(value, str):
            cleanup = value
            break
    if (attempt / "exit-status").exists() or (attempt / "outcome.json").exists():
        return "finished", cleanup
    if (attempt / "run.json").exists():
        slot = (read_json(attempt / "run.json") or {}).get("slot")
        return ("finished" if isinstance(slot, str) and not Path(slot).exists() else "running"), cleanup
    if (attempt / "launch.json").exists() or (attempt / "process.json").exists():
        return "running", cleanup
    if (attempt / "result.md").exists():
        return "finished", cleanup
    return "prepared", cleanup


def proof_digest_of(text, uses):
    """Digest of a proof: its text (trailing spaces and outer blank lines ignored) and its premises."""
    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    premises = sorted(ref for ref in uses if isinstance(ref, str)) if isinstance(uses, list) else []
    payload = json.dumps({"text": "\n".join(lines), "uses": premises}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


class Records:
    def __init__(self, root):
        self.root = root
        self.project = root.parent
        self.items = {}       # id -> front matter
        self.paths = {}       # id -> path
        self.bodies = {}      # id -> Markdown body
        self.operations = None
        self.unavailable = {}  # artifact id -> hash-listed files missing and not archived
        self.supported = set()
        self.pending, self.reconcile = [], []  # "T-NNNN attempt-N" awaiting a decision; to reconcile
        self.errors, self.warnings, self.fatal = [], [], []

    def error(self, where, message):
        self.errors.append(f"{where}: {message}")

    def warn(self, where, message):
        self.warnings.append(f"{where}: {message}")

    # ---------- loading ----------

    def load(self):
        if not self.root.is_dir():
            self.fatal.append(f"research directory not found: {self.root}")
            return self
        for prefix, folder in KINDS.items():
            for path in sorted((self.root / folder).glob("*.md")):
                self.add(path, prefix, *self.front_matter(path))
        for path in sorted((self.root / "tasks").glob("*/task.toml")):
            try:
                data = tomllib.loads(path.read_text())
            except (tomllib.TOMLDecodeError, UnicodeError, OSError) as error:
                self.fatal.append(f"{self.rel(path)}: unreadable TOML ({error})")
                continue
            self.add(path, "T", data, "", expected=path.parent.name)
        ops = self.root / "operations.toml"
        if ops.exists():
            try:
                self.operations = tomllib.loads(ops.read_text())
            except (tomllib.TOMLDecodeError, UnicodeError, OSError) as error:
                self.fatal.append(f"operations.toml: unreadable TOML ({error})")
        return self

    def front_matter(self, path):
        try:
            text = path.read_text()
        except (UnicodeError, OSError) as error:
            self.fatal.append(f"{self.rel(path)}: unreadable ({error})")
            return None, ""
        if not text.startswith("+++\n"):
            self.fatal.append(f"{self.rel(path)}: no TOML front matter (first line must be +++)")
            return None, ""
        end = text.find("\n+++\n", 3)
        if end < 0:
            self.fatal.append(f"{self.rel(path)}: front matter is not closed by a +++ line")
            return None, ""
        try:
            return tomllib.loads(text[4:end + 1]), text[end + 5:]
        except tomllib.TOMLDecodeError as error:
            self.fatal.append(f"{self.rel(path)}: unreadable front matter ({error})")
            return None, ""

    def add(self, path, prefix, data, body, expected=None):
        if data is None:
            return
        rid = data.get("id")
        where = self.rel(path)
        match = ID.match(rid) if isinstance(rid, str) else None
        if not match or match.group(1) != prefix:
            self.fatal.append(f"{where}: id must be {prefix}-NNNN, found {rid!r}")
            return
        if rid != (expected or path.stem):
            self.fatal.append(f"{where}: id {rid} does not match its file or directory name")
            return
        if rid in self.items:
            self.fatal.append(f"{where}: duplicate id {rid} (also {self.rel(self.paths[rid])})")
            return
        self.items[rid], self.paths[rid], self.bodies[rid] = data, path, body

    def rel(self, path):
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)

    # ---------- helpers ----------

    def kind(self, rid):
        return rid.split("-", 1)[0]

    def of_kind(self, prefix):
        return {rid: d for rid, d in self.items.items() if self.kind(rid) == prefix}

    def parse_ref(self, where, ref, need_version=False):
        """Return (id, version or None), or None after reporting a bad reference."""
        match = REF.match(ref) if isinstance(ref, str) else None
        if not match:
            self.error(where, f"malformed reference {ref!r}")
            return None
        rid = f"{match.group(1)}-{match.group(2)}"
        version = int(match.group(3)) if match.group(3) else None
        if rid not in self.items:
            self.error(where, f"reference to missing record {rid}")
            return None
        if self.kind(rid) == "C":
            current = self.items[rid].get("version")
            if version is None and need_version:
                self.error(where, f"claim reference {ref} needs a version (e.g. {rid}@{current})")
                return None
            if version is not None and isinstance(current, int) and version > current:
                self.error(where, f"{ref} names a version newer than {rid}'s current {current}")
                return None
        elif version is not None:
            self.error(where, f"only claim references carry a version: {ref}")
            return None
        return rid, version

    def enum(self, where, data, key, allowed, required=True):
        value = data.get(key)
        if value is None:
            if required:
                self.error(where, f"missing field '{key}'")
            return None
        if value not in allowed:
            self.error(where, f"'{key}' is {value!r}; expected one of {sorted(allowed)}")
            return None
        return value

    def text(self, where, data, key, required=True):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            if required:
                self.error(where, f"missing or empty field '{key}'")
            return None
        return value

    def check_hashes(self, where, table, label, archived=()):
        """Compare hash-listed files with the project; return those missing and not archived."""
        if table is None:
            return []
        if not isinstance(table, dict):
            self.error(where, f"'{label}' must be a table of path = sha256")
            return []
        missing = []
        for name, digest in table.items():
            path = self.project / name
            if not path.is_file():
                if name not in archived:
                    missing.append(name)
                    self.warn(where, f"{label} file {name} not found (relative to {self.project})")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                self.error(where, f"{label} file {name} no longer matches its recorded sha256")
        return missing

    def proof_sections(self, rid, pid):
        """Each '## Proof ID' section of a claim body.

        A section runs to the next level-1 or level-2 heading; lines inside fenced
        code (a `# comment` in a Sage block) are text, never headings. The id must
        be followed by the end of the line, a space, ':' or '(' ('P-1.1' is not 'P-1').
        """
        heading = re.compile(r"^##\s+Proof\s+" + re.escape(str(pid)) + r"(?:[\s:(].*)?$")
        sections, current, fence = [], None, None
        for line in self.bodies[rid].splitlines():
            if fence is not None:
                stripped = line.strip()
                if stripped and set(stripped) == {fence[0]} and len(stripped) >= len(fence):
                    fence = None
            elif FENCE.match(line):
                fence = FENCE.match(line).group(1)
            elif re.match(r"#{1,2}\s", line):
                if current is not None:
                    sections.append(current)
                current = [] if heading.match(line) else None
                continue
            if current is not None:
                current.append(line)
        if current is not None:
            sections.append(current)
        return ["\n".join(section) for section in sections]

    def proof_text(self, rid, proof):
        """A proof's text: its `file`, else its '## Proof ID' section of the claim body; None if absent."""
        if isinstance(proof.get("file"), str):
            path = self.project / proof["file"]
            try:
                return path.read_text() if path.is_file() else None
            except (OSError, UnicodeError):
                return None
        sections = self.proof_sections(rid, proof.get("id"))
        return sections[0] if sections else None

    def proof_digest(self, rid, proof):
        text = self.proof_text(rid, proof)
        return None if text is None else proof_digest_of(text, proof.get("uses", []))

    # ---------- checks ----------

    def check(self):
        # Artifacts first: claim support needs to know which evidence is unavailable.
        for rid, data in self.of_kind("E").items():
            self.check_artifact(rid, data)
        claims = self.of_kind("C")
        for rid, data in claims.items():
            self.check_claim(rid, data)
        self.check_support(claims)
        for rid, data in self.of_kind("R").items():
            self.check_route(rid, data)
        for rid, data in self.of_kind("S").items():
            self.check_source(rid, data)
        for rid, data in self.of_kind("X").items():
            self.check_example(rid, data)
        tasks = self.of_kind("T")
        for rid, data in tasks.items():
            self.check_task(rid, data)
        self.check_ownership(tasks)
        self.check_operations(tasks)
        return self

    def check_claim(self, rid, data):
        version = data.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            self.error(rid, "'version' must be an integer >= 1")
        self.text(rid, data, "title")
        self.enum(rid, data, "role", ROLE)
        status = self.enum(rid, data, "status", CLAIM_STATUS)
        evidence = self.enum(rid, data, "evidence", EVIDENCE)
        review = self.enum(rid, data, "review", REVIEW)
        self.enum(rid, data, "fresh", FRESH)
        if not self.bodies[rid].strip():
            self.warn(rid, "no prose: the statement and argument belong in the body")
        proofs = data.get("proofs", [])
        if not isinstance(proofs, list):
            self.error(rid, "'proofs' must be an array of tables ([[proofs]])")
            proofs = []
        seen = set()
        for proof in proofs:
            pid = proof.get("id") if isinstance(proof, dict) else None
            where = f"{rid} proof {pid}"
            if not isinstance(pid, str) or pid in seen:
                self.error(rid, f"each proof needs a distinct string id, found {pid!r}")
                continue
            seen.add(pid)
            self.enum(where, proof, "status", PROOF_STATUS)
            if "file" in proof and not filled(proof["file"]):
                self.error(where, "'file' must be a project-relative path to the proof's text")
            uses = proof.get("uses", [])
            if not isinstance(uses, list):
                self.error(where, "'uses' must be an array of references")
                continue
            for ref in uses:
                parsed = self.parse_ref(where, ref, need_version=True)
                if parsed and self.kind(parsed[0]) in ("R", "T"):
                    self.error(where, f"{parsed[0]} is not a premise; routes and tasks cannot support a proof")
                if parsed and parsed[0] == rid:
                    self.error(where, "a proof cannot use the claim it proves")
        if status == "established" and evidence in ("none", "heuristic"):
            self.error(rid, f"established with evidence '{evidence}'")
        if status in ("established", "conditional") and not proofs:
            self.error(rid, f"{status} but no proof is recorded")
        if status == "refuted" and not filled(data.get("refuted_by")):
            self.error(rid, "refuted needs 'refuted_by' (a reference or a short description)")
        reviews = data.get("reviews", [])
        if not isinstance(reviews, list):
            self.error(rid, "'reviews' must be an array of tables ([[reviews]])")
            reviews = []
        by_id = {p["id"]: p for p in proofs if isinstance(p, dict) and isinstance(p.get("id"), str)}
        for pid, proof in by_id.items():
            if not isinstance(proof.get("file"), str) and len(self.proof_sections(rid, pid)) > 1:
                self.error(rid, f"several '## Proof {pid}' sections: a review could bind to either; "
                                "give each proof one section")
        # A review covers a proof only for the exact text and premises it reviewed: a repaired
        # proof of an unchanged statement needs its own review. Only the review that makes the
        # claim independent must be bound (proof id and proof_sha256); others are history.
        covered, outdated, partial, unbound = set(), set(), set(), []
        for entry in reviews:
            if not isinstance(entry, dict) or not isinstance(entry.get("version"), int):
                self.error(rid, "each review needs an integer 'version'")
                continue
            if isinstance(version, int) and entry["version"] > version:
                self.error(rid, f"review of version {entry['version']} is newer than the claim")
            if not entry.get("independent"):
                continue
            if not filled(entry.get("reconstructed")):
                self.error(rid, "an independent review must say what was 'reconstructed'")
            if entry["version"] != version:
                continue  # history: its proof may since have been renamed or removed
            pid, digest = entry.get("proof"), entry.get("proof_sha256")
            if pid not in by_id or not (isinstance(digest, str) and SHA256.match(digest)):
                unbound.append(f"a review without {'a proof id' if pid not in by_id else 'proof_sha256'}"
                               + (f" (check_records.py digest {rid} {pid})" if pid in by_id else ""))
                continue
            where = f"{rid} review of proof {pid}"
            coverage = self.enum(where, entry, "coverage", REVIEW_COVERAGE)
            current = self.proof_digest(rid, by_id[pid])
            if current is None:
                self.error(where, f"no '## Proof {pid}' section in the body, or unreadable 'file': "
                                  "nothing to bind the review to")
            elif current != digest:
                outdated.add(pid)
            elif coverage == "complete":
                covered.add(pid)
            else:
                partial.add(pid)
        for pid in sorted(outdated - covered):
            self.warn(rid, f"proof {pid} changed after its independent review: that review is pending")
        complete_ids = {pid for pid, p in by_id.items() if p.get("status") == "complete"}
        if review == "independent" and not covered & complete_ids:
            notes = [f"proof {pid} changed since its review" for pid in sorted(outdated - covered)]
            notes += [f"proof {pid} reviewed only in part" for pid in sorted(partial - covered)]
            notes += unbound
            self.error(rid, f"review is 'independent' but no independent review of version {version} "
                            "covers the current text of a complete proof"
                            + (f" ({'; '.join(notes)})" if notes else "")
                            + ": review it, or set review = \"self\"")

    def premise_problem(self, ref, supported):
        """Why a premise cannot support an established conclusion, or None."""
        match = REF.match(ref) if isinstance(ref, str) else None
        if not match:
            return f"{ref}: malformed"
        rid = f"{match.group(1)}-{match.group(2)}"
        data = self.items.get(rid)
        if data is None:
            return f"{ref}: missing"
        prefix = self.kind(rid)
        if prefix == "C":
            version = int(match.group(3)) if match.group(3) else None
            if version is None:
                return f"{ref}: no version"
            if version != data.get("version"):
                return f"{ref}: superseded (current version {data.get('version')})"
            if data.get("status") in ("refuted", "withdrawn"):
                return f"{ref}: {data.get('status')}"
            if data.get("fresh") != "current":
                return f"{ref}: needs reassessment"
            if rid not in supported:
                return f"{ref}: not established" + ("" if data.get("status") != "established"
                                                    else " on recorded support")
            return None
        if prefix == "S":
            transfer = data.get("transfer")
            if transfer == "direct":
                return None
            if transfer == "conditional":
                missing = data.get("missing")
                if not isinstance(missing, list) or not missing:
                    return f"{ref}: conditional transfer needs versioned claim obligations"
                for condition in missing:
                    match = REF.match(condition) if isinstance(condition, str) else None
                    if not match or match.group(1) != "C" or not match.group(3):
                        return f"{ref}: conditional transfer needs versioned claim obligations"
                    problem = self.premise_problem(condition, supported)
                    if problem:
                        return f"{ref}: unmet transfer obligation ({problem})"
                return None
            return f"{ref}: transfer '{transfer}'"
        if prefix == "E":
            return None if data.get("status") == "complete" else f"{ref}: artifact {data.get('status')}"
        if prefix == "X":
            return None if data.get("verified") is True else f"{ref}: example not verified"
        return f"{ref}: not a premise"

    def stale(self, ref):
        """A premise whose version or status changed: support that must be reassessed."""
        match = REF.match(ref) if isinstance(ref, str) else None
        if not match:
            return None
        rid = f"{match.group(1)}-{match.group(2)}"
        data = self.items.get(rid)
        if data is None:
            return None
        if match.group(1) == "S" and data.get("transfer") == "conditional":
            missing = data.get("missing")
            if isinstance(missing, list):
                reasons = [self.stale(condition) for condition in missing
                           if isinstance(condition, str) and condition.startswith("C-")]
                reasons = [reason for reason in reasons if reason]
                if reasons:
                    return f"{ref}: " + "; ".join(reasons)
            return None
        if match.group(1) != "C" or not match.group(3):
            return None
        if int(match.group(3)) != data.get("version"):
            return f"{ref} superseded by version {data.get('version')}"
        if data.get("status") in ("refuted", "withdrawn"):
            return f"{ref} is {data.get('status')}"
        if data.get("fresh") == "needs-reassessment":
            return f"{ref} needs reassessment"
        return None

    def check_support(self, claims):
        def complete(data):
            return [p for p in data.get("proofs", []) if isinstance(p, dict) and p.get("status") == "complete"
                    and isinstance(p.get("uses", []), list)]

        # Least fixed point: a claim is supported when it is established, current,
        # and has a complete proof whose premises are all usable. Circular support
        # never enters the set.
        supported, changed = set(), True
        while changed:
            changed = False
            for rid, data in claims.items():
                if rid in supported or data.get("status") != "established" or data.get("fresh") != "current":
                    continue
                if any(all(self.premise_problem(ref, supported) is None for ref in p.get("uses", []))
                       for p in complete(data)):
                    supported.add(rid)
                    changed = True
        self.supported = supported
        for rid, data in claims.items():
            status, fresh = data.get("status"), data.get("fresh")
            proofs = complete(data)
            if status in ("established", "conditional") and fresh == "current" and proofs:
                stale = [[s for s in (self.stale(ref) for ref in p.get("uses", [])) if s] for p in proofs]
                if all(stale):
                    reasons = "; ".join(sorted({s for group in stale for s in group}))
                    self.error(rid, f"every complete proof rests on changed premises ({reasons}): "
                                    "set fresh = \"needs-reassessment\" and reassess")
                    continue
                # Availability is tracked apart from truth: a lost certificate does not
                # refute the claim, but no proof resting on it can be reproduced.
                lost = [[ref for ref in p.get("uses", []) if isinstance(ref, str) and ref in self.unavailable]
                        for p in proofs]
                if all(lost):
                    detail = "; ".join(f"{ref}: {', '.join(self.unavailable[ref])} missing"
                                       for ref in sorted({r for group in lost for r in group}))
                    self.error(rid, f"every complete proof rests on unavailable evidence ({detail}): restore "
                                    "the files or record an [archive] locator in the artifact; if they cannot "
                                    "be restored, set fresh = \"needs-reassessment\" (the claim is not refuted)")
            if status == "established" and fresh == "current":
                # A computation behind an established claim must be reproducible: its outputs hashed.
                for ref in sorted({r for p in proofs for r in p.get("uses", []) if isinstance(r, str)}):
                    eid = ref.split("@")[0]
                    if self.kind(eid) == "E" and eid in self.items and not (
                            isinstance(self.items[eid].get("outputs"), dict) and self.items[eid]["outputs"]):
                        self.error(rid, f"rests on computation {eid}, which records no 'outputs' hashes: "
                                        "hash the outputs that establish it")
            if status == "established" and fresh == "current" and rid not in supported:
                if not proofs:
                    self.error(rid, "established without a complete proof")
                    continue
                problems = "; ".join(f"{p.get('id')}: " + ", ".join(
                    x for x in (self.premise_problem(ref, supported) for ref in p.get("uses", [])) if x)
                    for p in proofs)
                self.error(rid, f"established, but no complete proof rests only on established, current "
                                f"premises (possibly circular): {problems}")
            if fresh == "needs-reassessment":
                self.warn(rid, f"needs reassessment (status {status})")
            elif status in ("candidate", "open", "disputed"):
                for p in data.get("proofs", []):
                    for ref in p.get("uses", []) if isinstance(p, dict) else []:
                        reason = self.stale(ref)
                        if reason:
                            self.warn(rid, f"proof {p.get('id')}: {reason}")

    def check_route(self, rid, data):
        self.text(rid, data, "title")
        self.text(rid, data, "mechanism")
        status = self.enum(rid, data, "status", ROUTE_STATUS)
        target = data.get("target")
        if target is None:
            self.error(rid, "missing field 'target'")
        else:
            parsed = self.parse_ref(rid, target)
            if parsed and self.kind(parsed[0]) != "C":
                self.error(rid, "'target' must be a claim")
        for ref in data.get("uses", []):
            if self.parse_ref(rid, ref) and status in {"active", "completed"}:
                if reason := self.stale(ref):
                    self.warn(rid, f"reassess route: {reason}")
        if status == "excluded":
            self.text(rid, data, "witness")
            self.text(rid, data, "reopen_if")
        if status == "active":
            self.text(rid, data, "next")
        if status == "deferred":
            self.text(rid, data, "reopen_if")

    def check_source(self, rid, data):
        self.text(rid, data, "citation")
        transfer = self.enum(rid, data, "transfer", TRANSFER)
        self.text(rid, data, "inspected")
        if transfer in ("direct", "conditional"):
            for key in ("version", "location"):
                if not filled(data.get(key)):
                    self.warn(rid, f"relied-upon source without '{key}'")
        missing = data.get("missing")
        if transfer == "conditional" and not filled(missing):
            self.warn(rid, "conditional transfer: record the 'missing' lemma (claim reference or text)")
        if isinstance(missing, list):
            for ref in missing:
                parsed = self.parse_ref(rid, ref, need_version=True)
                if parsed and self.kind(parsed[0]) != "C":
                    self.error(rid, "'missing' obligations must be versioned claim references")

    def check_example(self, rid, data):
        self.text(rid, data, "title")
        if not isinstance(data.get("verified"), bool):
            self.error(rid, "'verified' must be true or false")
        for ref in data.get("separates", []):
            self.parse_ref(rid, ref)

    def check_artifact(self, rid, data):
        self.enum(rid, data, "status", ARTIFACT_STATUS)
        self.text(rid, data, "command")
        self.text(rid, data, "scope")
        archive = data.get("archive", {})
        if not isinstance(archive, dict):
            self.error(rid, "'archive' must be a table of path = locator")
            archive = {}
        listed = set()
        for label in ("inputs", "outputs"):
            if isinstance(data.get(label), dict):
                listed |= set(data[label])
        for name, locator in archive.items():
            if name not in listed:
                self.error(rid, f"archives {name}, which is not hash-listed in 'inputs' or 'outputs'")
            if not filled(locator):
                self.error(rid, f"archive entry {name} needs a locator from which its exact bytes can be restored")
        missing = (self.check_hashes(rid, data.get("inputs"), "input", archive)
                   + self.check_hashes(rid, data.get("outputs"), "output", archive))
        if missing:
            self.unavailable[rid] = missing
        if data.get("status") in ("partial", "interrupted") and not data.get("coverage"):
            self.error(rid, f"{data.get('status')} computation must record its checked 'coverage'")

    def check_task(self, rid, data):
        self.text(rid, data, "question")
        status = self.enum(rid, data, "status", TASK_STATUS)
        task_dir = self.paths[rid].parent
        if data.get("route") is not None:
            parsed = self.parse_ref(rid, data["route"])
            if parsed and self.kind(parsed[0]) != "R":
                self.error(rid, "'route' must be a route")
        # [inputs] claims name the versioned claims a task relies on, for `affected`.
        # Older records may carry an 'attempts' list, [inputs] files or a commit: ignored.
        inputs = data.get("inputs", {})
        if not isinstance(inputs, dict):
            self.error(rid, "'inputs' must be a table")
            inputs = {}
        claims = inputs.get("claims", [])
        if not isinstance(claims, list):
            self.error(rid, "[inputs] 'claims' must be an array of versioned claim references")
            claims = []
        for ref in claims:
            parsed = self.parse_ref(rid, ref, need_version=True)
            if parsed and self.kind(parsed[0]) != "C":
                self.error(rid, f"[inputs] 'claims' lists only versioned claim references, found {ref}")
        # The attempts are the attempt-N folders themselves, never a list kept by hand.
        attempts = sorted((d for d in task_dir.iterdir() if d.is_dir() and ATTEMPT.match(d.name)),
                          key=lambda d: int(ATTEMPT.match(d.name).group(1)))
        integration = data.get("integration", {})
        if not isinstance(integration, dict):
            self.error(rid, "'integration' must be a table keyed by attempt name")
            integration = {}
        names = {d.name for d in attempts}
        decisions = {}
        for name, entry in integration.items():
            where = f"{rid} integration {name}"
            if name not in names:
                self.error(where, f"no folder {name} in {self.rel(task_dir)}")
            if not isinstance(entry, dict):
                self.error(where, "must be a table")
                continue
            decision = decisions[name] = self.enum(where, entry, "decision", DECISION)
            for ref in entry.get("results", []) if isinstance(entry.get("results", []), list) else []:
                self.parse_ref(where, ref)
            if decision == "accepted-restricted":
                self.text(where, entry, "restriction")
        for attempt in attempts:
            name, where = attempt.name, f"{rid} {attempt.name}"
            state, cleanup = attempt_state(attempt)
            if state == "finished":
                if decisions.get(name) in (None, "pending"):
                    self.pending.append(f"{rid} {name}")
                    self.warn(where, "finished without an integration decision")
                if cleanup in ("incomplete", "unknown"):
                    self.reconcile.append(f"{rid} {name}: cleanup {cleanup}")
                    self.warn(where, f"cleanup {cleanup}: confirm with the launcher's cancel before "
                                     "releasing its slot")
                if status == "running" and attempt == attempts[-1]:
                    self.warn(rid, f"{name} has finished: record the return and update the task status")
            elif status in ENDED and not (state == "prepared" and decisions.get(name) not in (None, "pending")):
                # A decided native-subagent attempt may keep its result elsewhere: nothing to reconcile.
                self.reconcile.append(f"{rid} {name}: task {status}, attempt {state}")
                self.warn(where, f"the task is {status} but this attempt shows no end ({state}): "
                                 "check that it stopped, then record its outcome")

    def check_ownership(self, tasks):
        owned = []
        for rid, data in tasks.items():
            if data.get("status") not in LIVE_TASK:
                continue
            for path in data.get("owns", []):
                parts = Path(path).parts
                for other, other_parts in owned:
                    if other != rid and (parts[:len(other_parts)] == other_parts
                                         or other_parts[:len(parts)] == parts):
                        self.error(rid, f"owns {path}, which overlaps a path owned by live task {other}")
                owned.append((rid, parts))

    def check_operations(self, tasks):
        ops = self.operations
        if ops is None:
            running = [rid for rid, d in tasks.items() if d.get("status") == "running"]
            if running:
                self.warn("operations.toml", f"missing while tasks are running: {', '.join(running)}")
            return
        limits = ops.get("limits", {})
        counts = {kind: 0 for kind in RESERVATION_KIND}
        reserved = set()
        for index, entry in enumerate(ops.get("reservations", [])):
            where = f"operations.toml reservation {index + 1}"
            if not isinstance(entry, dict):
                self.error(where, "must be a table")
                continue
            task = entry.get("task")
            kind = self.enum(where, entry, "kind", RESERVATION_KIND)
            state = self.enum(where, entry, "state", RESERVATION_STATE)
            if task not in tasks:
                self.error(where, f"reserves for unknown task {task!r}")
                continue
            reserved.add(task)
            if kind:
                counts[kind] += 1
            task_status = tasks[task].get("status")
            if task_status in ("closed", "cancelled", "returned"):
                if state == "uncertain":
                    self.warn(where, f"{task} is {task_status} but remote or process completion is "
                                     "uncertain: keep until resolved")
                else:
                    self.error(where, f"{task} is {task_status}: release the reservation once "
                                      "termination is confirmed")
        for kind, key in (("delegated", "delegated"), ("bounded", "bounded"), ("heavy-local", "heavy_local")):
            limit = limits.get(key)
            if isinstance(limit, int) and counts[kind] > limit:
                self.error("operations.toml", f"{counts[kind]} {kind} reservations exceed the limit {limit}")
        for rid, data in tasks.items():
            if data.get("status") == "running" and rid not in reserved:
                self.warn(rid, "running without a reservation in operations.toml")

    # ---------- queries ----------

    def dependents(self, target):
        """Records depending on target (any version), transitively, with the edge that links them."""
        found, queue = {}, [target]
        while queue:
            current = queue.pop(0)
            for rid, data in self.items.items():
                if rid in found or rid == target:
                    continue
                refs = []
                prefix = self.kind(rid)
                if prefix == "C":
                    refs = [r for p in data.get("proofs", []) if isinstance(p, dict)
                            for r in p.get("uses", [])]
                elif prefix == "S" and data.get("transfer") == "conditional":
                    missing = data.get("missing")
                    refs = missing if isinstance(missing, list) else []
                elif prefix == "R":
                    refs = list(data.get("uses", [])) + [data.get("target") or ""]
                elif prefix == "T":
                    inputs = data.get("inputs", {})
                    claims = inputs.get("claims", []) if isinstance(inputs, dict) else []
                    refs = list(claims) if isinstance(claims, list) else []
                elif prefix == "X":
                    refs = list(data.get("separates", []))
                hits = [r for r in refs if isinstance(r, str) and r.split("@")[0] == current]
                if hits:
                    found[rid] = f"uses {', '.join(sorted(set(hits)))}"
                    if prefix in ("C", "S"):
                        queue.append(rid)
        return found

    def summary(self):
        claims, tasks = self.of_kind("C"), self.of_kind("T")
        by_status = {}
        for rid, data in claims.items():
            by_status.setdefault(data.get("status"), []).append(rid)
        return {
            "targets": sorted(r for r, d in claims.items() if d.get("role") == "target"),
            "claims_by_status": {k: sorted(v) for k, v in sorted(by_status.items(), key=lambda x: str(x[0]))},
            "needs_reassessment": sorted(r for r, d in claims.items() if d.get("fresh") == "needs-reassessment"),
            "established_without_independent_review": sorted(
                r for r, d in claims.items() if d.get("status") == "established" and d.get("review") != "independent"),
            "active_routes": {r: d.get("next") for r, d in sorted(self.of_kind("R").items())
                              if d.get("status") == "active"},
            "live_tasks": {r: d.get("status") for r, d in sorted(tasks.items()) if d.get("status") in LIVE_TASK},
            "pending_integrations": sorted(self.pending),
            "to_reconcile": sorted(self.reconcile),
            "reservations": (self.operations or {}).get("reservations", []),
            "unavailable_evidence": {r: files for r, files in sorted(self.unavailable.items())},
        }

    # ---------- helpers for the coordinator ----------

    def digest_text(self, claim, pid):
        if self.kind(claim) != "C" or claim not in self.items:
            raise LookupError(f"unknown claim {claim}")
        proofs = [p for p in self.items[claim].get("proofs", []) if isinstance(p, dict) and p.get("id") == pid]
        if not proofs:
            raise LookupError(f"{claim} has no proof {pid}")
        digest = self.proof_digest(claim, proofs[0])
        if digest is None:
            raise LookupError(f"{claim} proof {pid}: no '## Proof {pid}' section in the body, "
                              "and no readable 'file'")
        return digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default="research", help="research directory (default: ./research)")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("check", help="validate the records")
    affected = sub.add_parser("affected", help="list records depending on an id")
    affected.add_argument("id")
    sub.add_parser("summary", help="open items for STATUS.md")
    digest = sub.add_parser("digest", help="digest of a proof's current text, for its review record")
    digest.add_argument("claim")
    digest.add_argument("proof")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (TypeError, AttributeError, KeyError, ValueError, UnicodeError) as error:
        # A record of an unexpected shape must not pass for "errors found" (exit 1).
        print(f"FATAL a record of unexpected shape stopped the checker ({type(error).__name__}: "
              f"{error}): fix the record, or report a checker defect", file=sys.stderr)
        return 2


def run(args):
    records = Records(Path(args.root).resolve()).load()
    if records.fatal:
        for line in records.fatal:
            print(f"FATAL {line}", file=sys.stderr)
        return 2
    if args.action == "digest":
        try:
            print(records.digest_text(args.claim, args.proof))
        except LookupError as error:
            print(f"FATAL {error}", file=sys.stderr)
            return 2
        return 0
    if args.action == "affected":
        target = args.id.split("@")[0]
        if target not in records.items:
            print(f"FATAL unknown id {target}", file=sys.stderr)
            return 2
        found = records.dependents(target)
        if args.json:
            print(json.dumps(found, indent=2))
        else:
            for rid, how in sorted(found.items()):
                print(f"{rid}  {how}  ({records.rel(records.paths[rid])})")
            if not found:
                print(f"nothing depends on {target}")
        return 0
    records.check()
    if args.action == "summary":
        report = records.summary()
        report["errors"], report["warnings"] = len(records.errors), len(records.warnings)
        print(json.dumps(report, indent=2))
        return 1 if records.errors else 0
    if args.json:
        print(json.dumps({"errors": records.errors, "warnings": records.warnings}, indent=2))
    else:
        for line in records.errors:
            print(f"ERROR {line}")
        for line in records.warnings:
            print(f"WARN  {line}")
        print(f"{len(records.items)} records, {len(records.errors)} errors, {len(records.warnings)} warnings")
    return 1 if records.errors else 0


if __name__ == "__main__":
    sys.exit(main())
