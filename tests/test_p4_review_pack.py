"""D6o: the schematic-reviewer reads a prebuilt review pack.

Replay of usbc_ldo cohorts d6fl/d6fm/d6fn put the fresh schematic-reviewer
on P4's critical path (3 to 10 min). The long reviews spent most of it on
discovery (`ls -R`, `--help`, ad hoc netlist parsing, looking up the JSON
shape) and on re-running deterministic inputs (sch-pdf, netlist_audit,
check_calcs, pdftotext). `scripts/review_pack.py` builds those in about a
second before the spawn; these tests pin the prose that routes the reviewer
to it and the pack's own helpers.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import review_pack as rp  # noqa: E402

NET = ROOT / "tests" / "s7_regen" / "blinky2" / "golden.net"


def _flat(path: str) -> str:
    return re.sub(r"\s+", " ", (ROOT / path).read_text(encoding="utf-8"))


def test_playbook_runs_pack_before_reviewer():
    text = _flat("docs/playbook.md")
    assert "Before the fresh `schematic-reviewer`, run `scripts/review_pack.py .`" in text
    assert "spawn the reviewer in the same message" in text
    assert "The reviewer reads the pack and does not re-run it" in text


def test_recipe_p4_runs_pack_in_spawn_message():
    text = _flat("reference/recipes/full-run.md")
    assert ("Then `review_pack.py` (about 1 s) and, in the same message, "
            "`schematic-reviewer` (fresh; it reads `reports/review-pack/INDEX.md`)") in text


def test_reviewer_brief_reads_pack_not_reruns():
    text = _flat("agents/schematic-reviewer.md")
    assert "FIRST read `reports/review-pack/INDEX.md`" in text
    assert "read them, do not re-run them" in text
    assert "No `--help` discovery" in text
    assert "No sims: `sim-analyst` owns them" in text
    assert "reports/review-pack/netlist.txt" in text
    assert "reports/review-pack/failure-modes.txt" in text
    # the old self-render line is gone
    assert "render it yourself" not in text


def test_finding_shape_matches_brief():
    brief = _flat("agents/schematic-reviewer.md")
    for key in ('"check": "schematic-review"', '"source": "review.schematic"',
                '"fault_class"', '"class_mode"'):
        assert key in rp.FINDING_SHAPE and key in brief


def test_netlist_text_lists_parts_and_nets():
    pytest.importorskip("simlib")
    text = rp.netlist_text(NET)
    assert text.startswith("# Parts:")
    assert "# Nets:" in text
    parts, nets = text.split("# Nets:")
    # every part line is followed by pin lines that name a net
    assert re.search(r"^\S+ .* \| .* \| \S+$", parts, re.M)
    assert re.search(r"^  \S+\(.*\) -> \S+", parts, re.M)
    assert re.search(r"^GND: ", nets, re.M) or re.search(r"^\S*GND\S*: ", nets, re.M)


def test_failure_modes_text_has_ids():
    pytest.importorskip("yaml")
    lines = rp.failure_modes_text().splitlines()
    assert lines[0].startswith("# id | category | mode")
    assert any(ln.startswith("MECH-01 | MECH | ") for ln in lines)


def test_find_schematic(tmp_path):
    ws = tmp_path / "brd"
    (ws / "kicad").mkdir(parents=True)
    (ws / "kicad" / "other.kicad_sch").write_text("")
    assert rp.find_schematic(ws) == (ws.resolve(), (ws / "kicad" / "other.kicad_sch").resolve())
    (ws / "kicad" / "brd.kicad_sch").write_text("")
    assert rp.find_schematic(ws)[1] == (ws / "kicad" / "brd.kicad_sch").resolve()
    assert rp.find_schematic(ws / "kicad" / "other.kicad_sch")[0] == ws.resolve()
    (ws / "kicad" / "brd.kicad_sch").unlink()
    (ws / "kicad" / "third.kicad_sch").write_text("")
    with pytest.raises(rp.checklib.CheckError):
        rp.find_schematic(ws)


def test_index_marks_failed_step(tmp_path):
    out = tmp_path / "reports" / "review-pack"
    steps = {
        "netlist": {"cmd": "kc.py netlist", "rc": 0, "s": 0.4, "stderr_tail": []},
        "schematic_pdf": {"cmd": "kc.py sch-pdf", "rc": 2, "s": 0.1,
                          "stderr_tail": ["kicad-cli: not found"]},
        "check_calcs": {"cmd": "check_calcs.py", "rc": 0, "s": 0.3, "stderr_tail": [],
                        "counts": "pass, 0 error / 0 warning"},
    }
    md = rp.index_md(tmp_path, out, "brd", steps, ["schematic_pdf"], ["gate-erc.json"])
    assert "FAILED rc 2: kicad-cli: not found" in md
    assert "ok, pass, 0 error / 0 warning (0.3 s)" in md
    assert "not run (no netlist)" in md  # netlist_audit had no step
    assert "`reports/review-pack/netlist.txt`" in md
    assert "`gate-erc.json`" in md
    assert md.rstrip().endswith("FAILED steps: schematic_pdf")
    assert rp.FINDING_SHAPE in md


def test_report_counts(tmp_path):
    p = tmp_path / "r.json"
    p.write_text('{"status": "fail", "violations": [{"severity": "error"}, '
                 '{"severity": "warning"}, {"severity": "warning"}]}')
    assert rp.report_counts(p) == "fail, 1 error / 2 warning"
    assert rp.report_counts(tmp_path / "missing.json") == ""
