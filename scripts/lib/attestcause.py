"""attestcause.py - why a release attestation no longer holds: the board or
the checker.

releaselib.verify decides whether a record still holds, and lists what
doesn't. It can't say who moved: "input netlist: changed since attestation"
reads the same when someone rewired the board and when pcb-flow began hashing
pin names (2026-12-21, which refused every release record at once, 16 of 21
with no board file changed). explain() takes that refusal and sorts each
problem:

    board        a file of the board differs from the record, by path
    checker      the files the record hashed are the same; pcb-flow reads or
                 requires something it didn't when the record was made
    cannot_tell  the record doesn't hold enough to say
    other        neither: stock facts gone old, a hold, an expired waiver, a
                 gate or sign-off that state.json records differently now

It only explains. Nothing here is read by verify, build, disposition or an
order, so no reason can turn a refusal into a pass.

How a changed hash is told apart, first match wins:
  1. the file still gives the recorded hash in a form pcb-flow used before
     (statelib.PAST_FORMS): the checker changed.
  2. the record holds the file's own sha256 (`input_files`, written by build
     since 2026-12-24): same bytes = checker, other bytes = board, each file
     named.
  3. neither: the board's file changed. That rests on PAST_FORMS being
     complete, which tests/test_attest.py pins.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import checklib
import statelib

_ROOT = Path(__file__).resolve().parents[2]

# What decides verify's answer, so a new record can say which of them changed.
CHECKER_FILES = (
    "reference/gates.yaml", "reference/invalidation.yaml",
    "reference/stackups.yaml", "scripts/gate.py", "scripts/netlist_audit.py",
    "scripts/order_submit.py", "scripts/state.py", "scripts/lib/checklib.py",
    "scripts/lib/fabhash.py", "scripts/lib/ledgerlib.py",
    "scripts/lib/releaselib.py", "scripts/lib/statelib.py",
)

# Files verify reads that no input kind hashes.
EXTRA_FILES = {"quote": "fab/quote.json",
               "restrictions": "fab/restrictions.json"}

RECORD_NEEDS = (
    "a sha256 of every board file (`input_files`, with each schematic sheet "
    "and each file under a folder) and of the checker's own files "
    "(`checker_files`). `attest.py build` writes both since 2026-12-24; an "
    "older record keeps what it has until the board is released again")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files_of(path: Path) -> list[Path]:
    """The files behind one input: the file, a schematic with every sheet
    below it, or every file under a folder."""
    if path.is_dir():
        return sorted(p for p in path.rglob("*") if p.is_file())
    if not path.is_file():
        return []
    if path.suffix.lower() != ".kicad_sch":
        return [path]
    return [path, *statelib.child_sheets(path)]


def _rel(path: Path, ws: Path) -> str:
    try:
        return path.resolve().relative_to(Path(ws).resolve()).as_posix()
    except ValueError:                  # a sheet outside the workspace
        return path.as_posix()


def _digests(ws: Path, path: Path) -> dict[str, str]:
    return {_rel(p, ws): _sha(p) for p in _files_of(path)}


def input_files(ws: Path, input_paths: dict) -> dict:
    """{kind: {path: sha256 of the bytes}} for a new record."""
    paths = {**input_paths, "stackup_md": "architecture/stackup.md",
             **EXTRA_FILES}
    return {kind: _digests(ws, Path(ws) / rel)
            for kind, rel in sorted(paths.items()) if rel}


def checker_files() -> dict[str, str]:
    """{path in pcb-flow: sha256} of CHECKER_FILES, for a new record. Line
    ends don't count, so a Windows checkout isn't another checker."""
    return {rel: statelib.hash_artifact(_ROOT / rel, "text_eol")
            for rel in CHECKER_FILES if (_ROOT / rel).is_file()}


class _Why:
    def __init__(self, ws: Path, att: dict):
        self.ws, self.att = Path(ws), att
        self.inputs = att.get("inputs") or {}
        self.paths = {**(att.get("input_paths") or {}),
                      "stackup_md": "architecture/stackup.md", **EXTRA_FILES}
        self.raw = att.get("input_files") or {}
        self.board: dict[str, str] = {}
        self.checker: list[str] = []
        self.unknown: list[str] = []
        self.other: list[str] = []
        self.not_covered: list[dict] = []
        try:
            self.state = checklib.load_json(self.ws / "state.json", "state")
        except checklib.CheckError:
            self.state = {}
        self.imap = statelib.load_map()

    # ---- one input ------------------------------------------------------
    def _path(self, kind: str) -> str:
        """Where the input is now; an input the record never had resolves by
        today's map."""
        if kind in self.imap["artifact_kinds"]:
            return statelib.kind_path(
                kind, self.att.get("board") or "", self.imap,
                self.state.get("artifacts") or {}, self.ws).replace("\\", "/")
        return self.paths[kind]

    def _hash(self, kind: str) -> str | None:
        """The input's hash as verify computes it."""
        if kind in self.imap["artifact_kinds"]:
            return statelib.hash_kind(
                self.ws, self.att.get("board") or "", kind, self.imap,
                self.state.get("artifacts") or {})[1]
        return statelib.hash_artifact(self.ws / self.paths[kind], "text_eol")

    def _add_board(self, path: str, change: str) -> None:
        self.board.setdefault(path, change)

    def _raw_diff(self, kind: str) -> dict[str, str] | None:
        """{path: changed|missing|added} against the recorded bytes; None when
        the record has none."""
        old = self.raw.get(kind)
        if not isinstance(old, dict):
            return None
        new = _digests(self.ws, self.ws / self._path(kind))
        out = {p: "missing" for p in old if p not in new}
        out |= {p: "added" for p in new if p not in old}
        out |= {p: "changed" for p in new if p in old and new[p] != old[p]}
        return dict(sorted(out.items()))

    def _moved_checker_files(self) -> list[str]:
        old = self.att.get("checker_files")
        if not isinstance(old, dict):
            return []
        new = checker_files()
        return sorted(f for f in old.keys() | new.keys()
                      if old.get(f) != new.get(f))

    def compare(self, kind: str) -> str:
        """Sort one input; 'same', 'board' or 'checker'."""
        rel, recorded = self._path(kind), self.inputs.get(kind)
        path = self.ws / rel
        if self._hash(kind) == recorded:
            return "same"
        if recorded is None or not path.exists():
            self._add_board(rel, "added" if recorded is None else "missing")
            return "board"
        form = statelib.past_form(path, recorded)
        if form is not None:
            self.checker.append(
                f"input {kind}: {rel} still matches the record the way "
                f"pcb-flow read it {form['until']}; {form['now']}")
            left = (statelib.child_sheets(path)
                    if form.get("missed") == "child sheets" else [])
            if left:
                self._uncovered(kind, [_rel(p, self.ws) for p in left],
                                "the record hashed only the root sheet")
            elif form.get("missed") not in (None, "child sheets"):
                self._uncovered(kind, [rel], form["missed"])
            return "checker"
        diff = self._raw_diff(kind)
        if diff == {}:
            moved = self._moved_checker_files()
            self.checker.append(
                f"input {kind}: every byte of {rel} is as recorded, but "
                "pcb-flow hashes it differently now"
                + (f" (changed since: {', '.join(moved)})" if moved else ""))
            return "checker"
        if diff:
            for p, change in diff.items():
                self._add_board(p, change)
        elif path.is_dir():
            self._add_board(rel + "/", "changed (some file in it)")
        elif path.suffix.lower() == ".kicad_sch" \
                and statelib.child_sheets(path):
            self._add_board(rel, "changed (it or a sheet under it)")
        else:
            self._add_board(rel, "changed")
        return "board"

    def _uncovered(self, kind: str, files: list[str], why: str) -> None:
        entry = {"input": kind, "files": files, "why": why}
        if entry not in self.not_covered:
            self.not_covered.append(entry)

    # ---- one problem ----------------------------------------------------
    def _follows(self, problem: str, kinds: tuple[str, ...],
                 otherwise: str) -> None:
        """A problem computed from these inputs: theirs is the cause when one
        of them differs; when none does, `otherwise` ('checker' or
        'unknown')."""
        bound = [k for k in kinds if k in self.inputs]
        if any([self.compare(k) != "same" for k in bound]):
            return
        if otherwise == "checker" and bound:
            self.checker.append(f"{problem} (the files it is read from are "
                                "as recorded)")
        else:
            self.unknown.append(problem)

    def sort(self, problem: str) -> None:
        for rx, handle in _RULES:
            m = rx.search(problem)
            if m:
                handle(self, problem, m)
                return
        self.unknown.append(problem)

    def _add_file(self, path: str) -> None:
        self._add_board(path, "changed" if (self.ws / path).is_file()
                        else "missing")

    def _file(self, _problem: str, m) -> None:
        self._add_file(m.group("path"))

    def _to_checker(self, problem: str, _m) -> None:
        self.checker.append(problem)

    def _to_other(self, problem: str, _m) -> None:
        self.other.append(problem)

    def _new_kind(self, _problem: str, m) -> None:
        kind = m.group("kind")
        rel = self._path(kind)
        path = self.ws / rel
        self.checker.append(
            f"input {kind}: pcb-flow requires a hash of {rel} now and didn't "
            "when the record was made")
        if path.exists():
            self._uncovered(kind, [rel + "/" if path.is_dir() else rel],
                            "the record has no hash of it")

    def _redirect(self, problem: str, m) -> None:
        reg = (self.state.get("artifacts") or {}).get(m.group("kind")) or {}
        if isinstance(reg, dict) and reg.get("kind") == m.group("kind"):
            self._add_board("state.json", f"points {m.group('kind')} at "
                                          f"{reg.get('path')}")
        else:
            self.unknown.append(problem)

    def _fab(self, problem: str, m) -> None:
        path = m.group("path")
        for kind in ("bom", "cpl", "bom_full"):
            if ((self.att.get("fab") or {}).get(kind) or {}).get("path") \
                    == path:
                self._follows(problem, (kind,), "unknown")
                return
        self._file(problem, m)

    def _waiver_file(self, problem: str, _m) -> None:
        self._follows(problem, ("waivers",), "unknown")

    def _judgment(self, problem: str, _m) -> None:
        """The strict report is byte for byte the attested one, or verify
        would not have judged it: the waivers or the criteria moved."""
        rec = self.att.get("waivers") or {}
        if rec.get("path") and statelib.hash_artifact(
                self.ws / rec["path"], "json_canonical") != rec.get("hash"):
            self._add_file(rec["path"])
        elif self.expired:
            self.other.append(problem)
        else:
            self.checker.append(f"{problem} (the report and its waivers are "
                                "as recorded)")


def _follow(kinds: tuple[str, ...], otherwise: str):
    return lambda self, problem, m: self._follows(problem, kinds, otherwise)


# verify's messages, first match wins. One no rule knows is reported as
# cannot_tell, in verify's own words, never guessed at.
_RULES = [(re.compile(rx), fn) for rx, fn in (
    (r"^input (?P<kind>\w+): changed since",
     lambda s, p, m: s.compare(m["kind"])),
    (r"^input (?P<kind>\w+): not bound", _Why._new_kind),
    (r"^input (?P<kind>\w+): resolution moved", _Why._redirect),
    (r"^attest_schema |^attested under checker_version", _Why._to_checker),
    (r"^gates\.yaml has no ", _Why._to_checker),
    (r"^(report|fab) \w+: not bound", _Why._to_checker),
    (r"^gate sim: required but not bound", _follow(("sims",), "checker")),
    (r"^gate \w+: required but not bound", _Why._to_checker),
    (r"^report \S+: (checker_version|report_schema|produced by|unreadable)",
     _Why._to_checker),
    (r"^report \S+: input_digest", _follow(("pcb",), "checker")),
    (r"^report (?P<path>\S+): changed or missing", _Why._file),
    (r"^fab (?P<path>\S+): changed or missing", _Why._fab),
    (r"^fab (?P<path>\S+): (missing|bytes changed)", _Why._file),
    (r"^waiver \[.*\]: (expired|unparsable expires)", _Why._to_other),
    (r"^waivers (?P<path>\S+): changed or missing", _Why._file),
    (r"^waivers |^waiver resolution changed", _Why._waiver_file),
    (r"^waiver \[|^(verify|dfm)_release: ", _Why._judgment),
    (r"^(copper weight|inner copper) now derives",
     _follow(("stackup_md",), "checker")),
    (r"^layer count now", _follow(("pcb",), "checker")),
    (r"^quote spec |^(?P<path>fab/quote\.json) unreadable",
     lambda s, p, m: s._add_board("fab/quote.json", "changed")),
    (r"^fab/restrictions\.json changed|^restrictions unreadable",
     lambda s, p, m: s._add_board("fab/restrictions.json", "changed")),
    (r"^release\.not_applicable\.|^gate \w+: attested not-applicable",
     _follow(("constraints",), "checker")),
    (r"^state board |state\.json: version|state file",
     lambda s, p, m: s._add_board("state.json", "changed")),
    (r"^gate \w+: (now records|carries|records 'fail')|^artifact .*: carries"
     r"|^open issues: |^human checkpoint |^a HOLD restriction|^ledger: ",
     _Why._to_other),
)]


def _some(items: list[str], n: int = 6) -> str:
    more = f" +{len(items) - n} more" if len(items) > n else ""
    return ", ".join(items[:n]) + more


def explain(ws: Path, att: dict | None, problems: list[str]) -> dict:
    """The cause of a refusal, from the record, the tree and verify's own
    problem list. `verdict` is board, checker, both, cannot_tell, or neither
    (only `other` reasons, or no record to compare with)."""
    if att is None:
        return {"verdict": "neither",
                "summary": "There is no release record to compare with.",
                "other": list(problems)}
    if any(p.startswith("seal mismatch") for p in problems):
        return {"verdict": "board",
                "summary": "The release record itself was edited after it was "
                           "issued, so nothing in it can be compared.",
                "board_files": [{"path": "fab/attestation.json",
                                 "change": "changed"}]}
    w = _Why(ws, att)
    w.expired = any(re.match(r"waiver \[.*\]: expired", p) for p in problems)
    for p in problems:
        w.sort(p)
    checker = list(dict.fromkeys(w.checker))
    unknown = list(dict.fromkeys(w.unknown))
    verdict = ("both" if w.board and checker else "board" if w.board
               else "checker" if checker else "cannot_tell" if unknown
               else "neither")
    board_files = [{"path": p, "change": c} for p, c in sorted(
        w.board.items())]
    named = _some([b["path"] for b in board_files])
    text = {
        "both": f"The board and the checker both changed. Board files that "
                f"differ from the record: {named}.",
        "board": f"The board changed. Files that differ from the record: "
                 f"{named}.",
        "checker": "The checker changed. Every board file the record hashed "
                   "is as it was.",
        "cannot_tell": "Can't tell whether the board or the checker changed: "
                       "the record doesn't hold enough.",
        "neither": "Neither the board's files nor the checker is the reason.",
    }[verdict]
    if w.not_covered:
        text += (" The record never covered "
                 + _some([f"the pin names in {e['files'][0]}"
                          if e["input"] == "netlist" else _some(e["files"])
                          for e in w.not_covered])
                 + ", so a change there can't be ruled out.")
    if w.other:
        text += " Other reasons it is refused: " + "; ".join(
            _short(p) for p in w.other) + "."
    out = {"verdict": verdict, "summary": text}
    moved = w._moved_checker_files()
    for key, val in (("board_files", board_files),
                     ("checker_changes", checker),
                     ("checker_files_changed", moved),
                     ("cannot_tell", unknown),
                     ("not_covered", w.not_covered), ("other", w.other)):
        if val:
            out[key] = val
    if (unknown or w.not_covered) and not (
            att.get("input_files") and att.get("checker_files")):
        out["record_needs"] = RECORD_NEEDS
    return out


def _short(problem: str) -> str:
    return re.split(r" - |\.$| \(ledger\.py", problem)[0]
