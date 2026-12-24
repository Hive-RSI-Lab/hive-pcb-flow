"""routelib's .kicad_dru condition reader (#1308). KiCad 10 reads each
rule's (condition "...") through its expression evaluator, and one word or
symbol it does not know there (matches, and, not, a single =, $) drops the
WHOLE file while kicad-cli says nothing, as a bad value does (#1273). A
board's waivers and fab floors then vanish from DRC. kicad10_cond_probe.json
is what KiCad 10.0.6's DRC did with 36 such conditions; dru_condition_errors
is held to it and to the value fixture's 190 files. Pure text tests; no
KiCad needed."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import routelib  # noqa: E402

FIX = REPO / "tests" / "fixtures" / "dru_values"
COND = json.loads((FIX / "kicad10_cond_probe.json").read_text("utf-8"))
VALUES = json.loads((FIX / "kicad10_probe.json").read_text("utf-8"))


def _values_text(case: dict) -> str:
    """A value-fixture case's file as that probe wrote it (its _source)."""
    lines = (VALUES["base"] + case["text"] + "\n").splitlines(keepends=True)
    text = "".join(ln for ln in lines
                   if ln.rstrip("\n") not in case.get("drop", ()))
    if case.get("crlf"):
        text = text.replace("\n", "\r\n")
    if case.get("bom"):
        text = "﻿" + text
    return text


def test_cond_fixture_is_consistent():
    cases = COND["cases"]
    assert len(cases) == 36
    for name, case in cases.items():
        assert case["kicad"] == ("void" if case["violations"] == 56
                                 else "ok"), name
        assert case["violations"] in (0, 56), name
    assert {c["kicad"] for c in cases.values()} == {"ok", "void"}


@pytest.mark.parametrize("name", sorted(COND["cases"]))
def test_dru_condition_errors_matches_kicad(name):
    case = COND["cases"][name]
    errs = routelib.dru_condition_errors(VALUES["base"] + case["text"] + "\n")
    if case["kicad"] == "void":
        assert errs, f"{name}: KiCad dropped the file, nothing was found"
        assert all(e.startswith('rule "') for e in errs), errs
    else:
        assert errs == [], f"{name}: KiCad read it, yet: {errs}"


@pytest.mark.parametrize("name", sorted(VALUES["cases"]))
def test_dru_condition_errors_never_flags_a_file_kicad_read(name):
    """No false alarm on the value probe's 190 files, and the three it
    holds whose condition KiCad could not read are named."""
    case = VALUES["cases"][name]
    errs = routelib.dru_condition_errors(_values_text(case))
    if case["kicad"] == "ok":
        assert errs == [], f"{name}: KiCad read it, yet: {errs}"
    if name in ("c25_bare_cond", "d64_cond_tab", "d65_cond_single_eq",
                "d68_cond_unbal"):
        assert errs, name


def test_dru_parse_errors_is_values_then_conditions():
    text = ('(version 1)\n'
            '(rule "v" (constraint clearance (min 0.5MM)))\n'
            '(rule "c" (constraint clearance (min 0.2mm))\n'
            "  (condition \"A.NetName matches 'QDD_VCC*'\"))\n")
    errs = routelib.dru_parse_errors(text)
    assert errs == (routelib.dru_unit_errors(text)
                    + routelib.dru_condition_errors(text))
    assert len(errs) == 2
    assert errs[0].startswith('rule "v"')
    assert errs[1].startswith('rule "c": (condition "A.NetName matches')
    assert "'matches'" in errs[1]
    assert routelib.dru_parse_errors("") == []


def test_dru_condition_errors_messages():
    """The words a reader acts on: what was found and what KiCad takes."""
    def one(cond):
        errs = routelib.dru_condition_errors(
            f'(version 1)\n(rule "r" (condition "{cond}"))\n')
        assert len(errs) == 1, errs
        return errs[0]
    assert "word 'and'" in one("A.NetName == 'X' and B.NetName == 'Y'")
    assert "single '='" in one("A.NetName = 'X'")
    assert "single '&'" in one("A.NetName == 'X' & B.NetName == 'Y'")
    assert "'$'" in one("A.NetName == 'X' && $")
    assert "1 ( open" in one("(A.NetName == 'X'")
    assert "never opened" in one("A.NetName == 'X')")
    # words inside a string, after a dot, or as a unit are fine
    assert routelib.dru_condition_errors(
        '(version 1)\n(rule "r" (condition '
        "\"A.NetName == 'and matches $' && A.Width > 0.2 mm && "
        "A.intersectsCourtyard('J1') && L == 'F.Cu'\"))\n") == []
