"""The Hive connectors each board step needs, asked for only when the run
reaches that step (reference/step-connectors.json, bin/connectors.py,
goal-to-board G5c): no step before the quote names one, the quote names
exactly the JLCPCB sign-in, the board being out names a reach channel and the
fab's mail, and `state.py set-phase` lists a step's connectors as the run
enters it and never again on a re-set. Stdlib only, no KiCad."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "bin"))

import connectors  # noqa: E402

# what `h2 approve ask --setup` takes (core h2 SETUP_KINDS); reach:* is a
# placeholder the run fills with the one channel the person reads
KIND = re.compile(r"signin:jlcpcb|link|reach:(\*|[a-z0-9][a-z0-9-]{0,39})")


def _kinds(phase):
    return [c["kind"] for c in connectors.needed(phase)]


def test_table_shape():
    t = connectors.load()
    assert t, "the table reads"
    for ph, cs in t.items():
        assert ph in ("P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8",
                      "P9", "P10", "done"), ph
        for c in cs:
            assert KIND.fullmatch(c["kind"]), c
            assert c.get("why") and c.get("at"), c


def test_nothing_before_the_quote():
    for ph in ("P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"):
        assert _kinds(ph) == [], ph


def test_quote_is_the_jlcpcb_signin_only():
    assert _kinds("P10") == ["signin:jlcpcb"]


def test_board_out_reach_and_fab_mail():
    assert _kinds("done") == ["reach:*", "reach:email"]


def test_broken_table_reads_as_none(tmp_path):
    bad = tmp_path / "t.json"
    for text in ("", "{", '{"steps": 3}', '{"steps": {"P10": "x"}}', "[]"):
        bad.write_text(text)
        assert connectors.needed("P10", bad) == [], text


def _set(ws, phase):
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "state.py"),
                        "set-phase", "--workspace", str(ws), "--phase", phase],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def test_set_phase_lists_on_entry_only(tmp_path):
    ws = tmp_path / "ws"
    subprocess.run([sys.executable, str(REPO / "scripts" / "state.py"), "init",
                    "--workspace", str(ws), "--board", "b"],
                   capture_output=True, text=True, check=True)
    for cp in ("3", "4"):  # the picture stops are not what this test is about
        subprocess.run([sys.executable, str(REPO / "scripts" / "state.py"), "human",
                        "--workspace", str(ws), "--checkpoint", cp, "--status",
                        "skipped", "--note", "no board in this test"],
                       capture_output=True, text=True, check=True)
    for ph in ("P1", "P5", "P9"):
        assert "connectors_needed" not in _set(ws, ph), ph
    got = _set(ws, "P10")["connectors_needed"]
    assert [c["kind"] for c in got] == ["signin:jlcpcb"]
    assert "connectors_needed" not in _set(ws, "P10"), "a re-set asks nothing"
    got = _set(ws, "done")["connectors_needed"]
    assert [c["kind"] for c in got] == ["reach:*", "reach:email"]


def test_cli():
    out = subprocess.run([sys.executable, "-I", str(REPO / "bin" / "connectors.py"),
                          "--phase", "P10", "--json"],
                         capture_output=True, text=True, check=True).stdout
    assert [c["kind"] for c in json.loads(out)["P10"]] == ["signin:jlcpcb"]
    out = subprocess.run([sys.executable, "-I", str(REPO / "bin" / "connectors.py"),
                          "--phase", "P4"], capture_output=True, text=True,
                         check=True).stdout
    assert out.strip() == "P4: none"
