"""silk_fix keeps the silk strokes a part's polarity or pin-1 mark reads from
(#2248): it deleted one of an LED's two cathode chamfers because DRC named it,
and reported pass.

The boards are small text files; place_edit and DRC are stood in for by a
stub that deletes the named strokes from the file and reports a finding for
each named stroke still on it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import check_silk  # noqa: E402
import kc  # noqa: E402
import place_edit  # noqa: E402
import silk_fix  # noqa: E402

# an imported LED: cut corners at x < 0, the sides, and a plain far end
LED = {"cut-a": (-1.7, 0.4, -1.4, 0.7), "cut-b": (-1.4, -0.7, -1.7, -0.4),
       "flat": (-1.7, -0.4, -1.7, 0.4),
       "side-a": (-1.4, 0.7, 1.47, 0.7), "side-b": (-1.4, -0.7, 1.47, -0.7),
       "end": (1.47, -0.7, 1.47, 0.7)}
KA = (("1", -0.75, "K"), ("2", 0.75, "A"))
BARE = (("1", -0.75, ""), ("2", 0.75, ""))


def _part(ref, fpid, pads, strokes, rot=0):
    silk = "\n".join(
        f'(fp_line (start {a} {b}) (end {c} {d}) (stroke (width 0.12)) '
        f'(layer "F.SilkS") (uuid "{u}"))'
        for u, (a, b, c, d) in strokes.items())
    pad = "".join(
        f'(pad "{n}" smd rect (at {x} 0 {rot}) (size 0.6 0.8) (layers "F.Cu")'
        + (f' (pinfunction "{fn}")' if fn else "") + ")" for n, x, fn in pads)
    return (f'(footprint "{fpid}" (layer "F.Cu") (at 20 20 {rot}) '
            f'(property "Reference" "{ref}" (at 0 -4) (layer "F.Fab"))\n'
            f'{silk}\n{pad})')


@pytest.fixture
def fix(tmp_path, monkeypatch):
    """fix(part, named strokes, uuid=) -> (payload, strokes left, board)."""
    pcb = tmp_path / "b.kicad_pcb"

    def on_board():
        return set(re.findall(r'\(uuid "([^"]+)"\)', pcb.read_text()))

    def apply_ops(board, ops):
        for op in ops:
            for u in op.get("uuid", []):
                pcb.write_text(re.sub(rf'\(fp_line.*\(uuid "{u}"\)\)\n?', "",
                                      pcb.read_text()))
        return [{"op": op["op"]} for op in ops]

    def go(part, named, at=None, ref="D1", argv=()):
        pcb.write_text(f"(kicad_pcb {part})")

        def drc(cli, board):
            return {"violations": [
                {"check": "silk_over_copper", "severity": "warning", "items": [
                    {"msg": f"Segment of {ref} on F.Silkscreen",
                     "pos": at or [0, 0], "uuid": "" if at else u}]}
                for u in named if u in on_board()]}
        monkeypatch.setattr(kc, "resolve_cli", lambda: "cli")
        monkeypatch.setattr(kc, "run_drc", drc)
        monkeypatch.setattr(place_edit, "apply_ops", apply_ops)
        payload, _ = silk_fix.run(["--pcb", str(pcb), *argv])
        return payload, on_board(), pcb
    return go


@pytest.mark.parametrize("pads", [KA, BARE], ids=["pads-named", "guessed"])
@pytest.mark.parametrize("cut", ["cut-a", "cut-b"])
def test_a_named_chamfer_of_an_led_stays_and_is_listed(fix, pads, cut):
    """The planted fault of #2248, with the cathode known and only guessed."""
    payload, left, pcb = fix(_part("D1", "X:LED-SMD_L1.6-W0.8", pads, LED),
                             [cut])
    assert left == set(LED)
    assert payload["status"] == "violations" and payload["applied"] == 0
    (row,) = payload["left"]
    assert "D1" in row and cut in row
    vios, fact = check_silk.check_polarity_marks(pcb)
    assert vios == [] and fact["ok"] == (1 if pads is KA else 0)


def test_only_the_mark_stays_when_other_strokes_are_named_too(fix):
    payload, left, _ = fix(_part("D1", "X:LED-SMD_L1.6-W0.8", KA, LED),
                           ["cut-a", "end"])
    assert left == set(LED) - {"end"}
    assert len(payload["left"]) == 1 and "cut-a" in payload["left"][0]
    assert payload["marks_changed"] == []


def test_a_stroke_the_mark_does_not_need_still_goes(fix):
    payload, left, _ = fix(_part("D1", "X:LED-SMD_L1.6-W0.8", KA, LED),
                           ["end"])
    assert left == set(LED) - {"end"}
    assert payload["status"] == "pass" and payload["left"] == []


def test_a_part_with_no_polarity_is_cleared_as_before(fix):
    payload, left, _ = fix(_part("R1", "X:R0603", BARE, LED), list(LED),
                           ref="R1")
    assert left == set() and payload["status"] == "pass"


def test_dry_run_lists_the_kept_stroke_and_plans_no_op_for_it(fix):
    payload, _, _ = fix(_part("D1", "X:LED-SMD_L1.6-W0.8", KA, LED),
                        ["cut-a"], argv=["--dry-run"])
    assert payload["ops"] == [] and "cut-a" in payload["left"][0]


@pytest.mark.parametrize("rot,at", [(0, [18.45, 20.55]), (90, [20.55, 21.55])])
def test_a_finding_with_only_a_position_keeps_the_chamfer(fix, rot, at):
    """No uuid in the report: the stroke is found by its place, on a turned
    part too."""
    payload, left, _ = fix(_part("D1", "X:LED-SMD_L1.6-W0.8", KA, LED, rot),
                           ["cut-a"], at=at)
    assert left == set(LED) and payload["applied"] == 0
    assert "kept" in payload["left"][0]


def test_an_ic_pin_1_dot_stays(fix):
    pads = [("1", -1, ""), ("2", 0, ""), ("3", 1, "")]
    ic = _part("U1", "X:SOT", pads, {"side": (-1, 2, 1, 2)}).replace(
        "(layer \"F.SilkS\") (uuid \"side\"))",
        "(layer \"F.SilkS\") (uuid \"side\"))\n"
        "(fp_circle (center -1.2 0.9) (end -1.1 0.9) (layer \"F.SilkS\") "
        "(uuid \"dot\"))")
    payload, left, _ = fix(ic, ["dot", "side"], ref="U1")
    assert left == {"dot"} and "dot" in payload["left"][0]


def test_a_mark_that_changed_anyway_is_not_a_pass(fix, monkeypatch):
    """The last reading decides, whatever the plan let through."""
    monkeypatch.setattr(silk_fix, "keep_marks", lambda ops, marks, first: (
        first.setdefault("D1", marks.reading("D1")) and ops, []))
    payload, _, _ = fix(_part("D1", "X:LED-SMD_L1.6-W0.8", KA, LED), ["cut-a"])
    assert payload["silk_after"] == 0 and payload["status"] == "violations"
    assert [r["ref"] for r in payload["marks_changed"]] == ["D1"]


@pytest.mark.parametrize("pads", [KA, BARE], ids=["pads-named", "guessed"])
def test_a_diodes_bar_stays_when_its_side_lines_lean_the_same_way(fix, pads):
    """Side lines that reach further at one end don't mark the cathode, so
    the bar across that end can't go."""
    sma = {"bar": (-1.7, -0.7, -1.7, 0.7), "side-a": (-1.7, 0.7, 1.0, 0.7),
           "side-b": (-1.7, -0.7, 1.0, -0.7)}
    payload, left, _ = fix(_part("D1", "Diode_SMD:D_SMA", pads, sma), ["bar"])
    assert left == set(sma)
    assert len(payload["left"]) == 1 and "bar" in payload["left"][0]
