"""check_brief (#1706): the finished board against its brief and its notes.
Every board here is synthetic, with holes and parts placed by hand."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import check_brief as cb  # noqa: E402

CORNERS = [(3.5, 3.5), (86.5, 3.5), (3.5, 56.5), (86.5, 56.5)]
BRIEF = """# Requirements

## 1. Purpose

Reads {tc} type-K thermocouples. Binding: 90 x 60 mm, 2 layers, 4 x M3 corner
holes and all connectors on one long edge are HARD.

## 2. Electrical

- TC1-TC4: four MAX31856 converters.

## 5. Size & mounting

- Outline 90 x 60 mm HARD, 2 layers.
- 4 x M3 mounting holes at the corners (3.5 mm from each edge).
"""


def hole(ref, at):
    return (f'(footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") '
            f'(at {at[0]} {at[1]}) (property "Reference" "{ref}") '
            '(pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) '
            '(layers "*.Cu" "*.Mask")))\n')


def part(ref, value, x, y, side="F.Cu", nets=("A", "B")):
    pads = "".join(f'(pad "{i + 1}" smd rect (at {i * 2} 0) (size 1 1) '
                   f'(layers "{side}") (net "{n}"))' for i, n in enumerate(nets))
    return (f'(footprint "t:P" (layer "{side}") (at {x} {y}) '
            f'(property "Reference" "{ref}") (property "Value" "{value}") '
            f'{pads})\n')


def make(tmp_path, brief=BRIEF.format(tc=4), notes=None, holes=CORNERS, tc=4,
         back=0, size=(90, 60), extra=""):
    body = "".join(hole(f"H{i}", at) for i, at in enumerate(holes, 1))
    body += "".join(part(f"U{i}", "MAX31856MUD+T", 20 + 8 * i, 20,
                         nets=(f"N{i}", f"M{i}")) for i in range(1, tc + 1))
    body += "".join(part(f"C{i}", "100nF", 10 + 5 * i, 40, "B.Cu",
                         nets=(f"P{i}", f"Q{i}")) for i in range(1, back + 1))
    (tmp_path / "b.kicad_pcb").write_text(
        '(kicad_pcb (version 20260206) (generator "test")\n'
        '(general (thickness 1.6))\n(layers (0 "F.Cu" signal) '
        '(2 "B.Cu" signal) (25 "Edge.Cuts" user))\n(setup)\n'
        f'(gr_rect (start 0 0) (end {size[0]} {size[1]}) (stroke (width 0.1)) '
        f'(fill no) (layer "Edge.Cuts"))\n{body}{extra})\n', encoding="utf-8")
    if brief:
        (tmp_path / "requirements.md").write_text(brief, encoding="utf-8")
    if notes:
        (tmp_path / "DESIGN-NOTES.md").write_text(notes, encoding="utf-8")
    payload, _ = cb.run(["--pcb", str(tmp_path / "b.kicad_pcb")])
    return payload


def kinds(payload):
    return [v["kind"] for v in payload["violations"]]


def test_board_as_asked_passes(tmp_path):
    p = make(tmp_path)
    assert p["violations"] == [] and p["status"] == "pass"
    assert {c["what"] for c in p["checked"][0]["counts"]} == {
        "thermocouple input", "MAX31856"}


def test_two_holes_off_their_corners(tmp_path):
    p = make(tmp_path, holes=CORNERS[:2] + [(69, 41), (3.5, 44)])
    assert kinds(p) == ["brief_hole_missing"] * 2
    assert {v["corner"] for v in p["violations"]} == {"bottom left",
                                                      "bottom right"}


def test_a_missing_hole_is_counted_and_named(tmp_path):
    p = make(tmp_path, holes=CORNERS[:3])
    assert kinds(p) == ["brief_hole_missing"] * 2
    assert p["violations"][0]["found"] == 3


def test_three_converters_where_four_are_asked(tmp_path):
    p = make(tmp_path, tc=3)
    assert set(kinds(p)) == {"brief_part_count"}
    assert all((v["wanted"], v["found"]) == (4, 3) for v in p["violations"])


def test_more_than_asked_passes(tmp_path):
    assert make(tmp_path, tc=5)["violations"] == []


@pytest.mark.parametrize("line", [
    "Up to 6 type-K thermocouples in a later version.",
    "Optional: 6 x MAX31856.",
    "ASSUMED 6 thermocouple inputs.",
])
def test_no_demand_no_finding(tmp_path, line):
    assert make(tmp_path, f"# R\n\n## 2. E\n\n{line}\n")["violations"] == []


def test_channel_part_it_does_not_know_is_not_judged(tmp_path):
    p = make(tmp_path, "# R\n\n## 2. E\n\n- 4 type-K thermocouples.\n", tc=0,
             extra=part("U9", "LTC2983", 50, 50))
    assert p["violations"] == []
    assert any("thermocouple" in s for s in p["not_judged"])


def test_size(tmp_path):
    hard = "# R\n\n## 5. Size\n\n- Outline 80 x 60 mm HARD, 4 layers.\n"
    assert kinds(make(tmp_path, hard)) == ["brief_fact_off"] * 2
    cap = "# R\n\n## 5. Size\n\n- Outline at most {} mm.\n"
    assert kinds(make(tmp_path, cap.format("80 x 60"))) == ["brief_fact_off"]
    assert make(tmp_path, cap.format("100 x 80"))["violations"] == []


@pytest.mark.parametrize("line", [
    "- Outline: about 80 x 60 mm, a SOFT target.",
    "- Outline: RELAXABLE (no HARD cap), 80 x 60 mm.",
])
def test_a_size_target_goes_to_the_reviewer(tmp_path, line):
    p = make(tmp_path, f"# R\n\n## 5. Size\n\n{line}\n")
    assert p["violations"] == []
    assert any("aims for 80 x 60" in s for s in p["not_judged"])


def test_hard_line_it_cannot_check_is_listed(tmp_path):
    p = make(tmp_path)
    assert any("all connectors on one long edge" in s for s in p["not_judged"])


NOTES = """# Notes

Trip point: **1300 C**. The part's own step puts it at 1298 C for type K.
A slow probe trips about 20 C late (about 1320 C).
2 parts are on the bottom side.
"""


def test_true_notes_pass(tmp_path):
    p = make(tmp_path, notes=NOTES, back=2)
    assert p["violations"] == [] and p["checked"][0]["said"]


def test_wrong_notes(tmp_path):
    p = make(tmp_path, back=2, notes=NOTES.replace("2 parts", "14 parts")
             + "\n20 connections are still open.\n\nIt trips at 1250 C.\n")
    assert sorted(kinds(p)) == ["notes_count_off", "notes_count_off",
                                "notes_two_values"]


def test_open_connections_on_an_open_board_are_not_judged(tmp_path):
    loose = part("R1", "1k", 60, 40, nets=("Z", "Y")) \
        + part("R2", "1k", 70, 40, nets=("Z", "W"))
    p = make(tmp_path, notes="# N\n\n3 connections are still open.\n",
             extra=loose)
    assert p["violations"] == []
    assert any("open connections" in s for s in p["not_judged"])


def test_nothing_to_judge(tmp_path):
    p = make(tmp_path, brief=None)
    assert p["status"] == "pass" and "no requirements.md" in p["nothing_to_judge"]
