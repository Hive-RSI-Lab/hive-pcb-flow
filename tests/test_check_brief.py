"""check_brief (#1706): the finished board against its brief and its notes.
Every board here is synthetic, with holes and parts placed by hand."""
from __future__ import annotations

import sys
import time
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
         back=0, size=(90, 60), extra="", thick=1.6, edge=None):
    body = "".join(hole(f"H{i}", at) for i, at in enumerate(holes, 1))
    body += "".join(part(f"U{i}", "MAX31856MUD+T", 20 + 8 * i, 20,
                         nets=(f"N{i}", f"M{i}")) for i in range(1, tc + 1))
    body += "".join(part(f"C{i}", "100nF", 10 + 5 * i, 40, "B.Cu",
                         nets=(f"P{i}", f"Q{i}")) for i in range(1, back + 1))
    (tmp_path / "b.kicad_pcb").write_text(
        '(kicad_pcb (version 20260206) (generator "test")\n'
        f'(general (thickness {thick}))\n(layers (0 "F.Cu" signal) '
        '(2 "B.Cu" signal) (25 "Edge.Cuts" user))\n(setup)\n'
        + (edge or f'(gr_rect (start 0 0) (end {size[0]} {size[1]}) (stroke '
           '(width 0.1)) (fill no) (layer "Edge.Cuts"))\n')
        + f'{body}{extra})\n', encoding="utf-8")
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
    assert any("mentions 80 x 60" in s for s in p["not_judged"])


def test_hard_line_it_cannot_check_is_listed(tmp_path):
    p = make(tmp_path)
    assert any("all connectors on one long edge" in s for s in p["not_judged"])


SECTIONS = {1: "Function", 2: "Interfaces", 5: "Size & mounting"}


def judge(tmp_path, line, sec=2, **k):
    p = make(tmp_path, f"# R\n\n## {sec}. {SECTIONS.get(sec, 'X')}\n\n{line}\n", **k)
    return kinds(p), p.get("not_judged", [])


@pytest.mark.parametrize("line", [
    "3 to 4 thermocouple inputs HARD.",
    "3 or 4 thermocouples.",
    "Not 4 thermocouples but 3.",
    "Either 4 x MAX31856 or 1 x LTC2983.",
    "Order 10 MAX31856 for spares.",
    "The kiln has 4 thermocouples.",
    "The old board had 4 thermocouple inputs.",
    "4 thermocouple inputs, one spare and unpopulated.",
    "Rev 5 thermocouple input.",
    "16 thermocouple connector pins.",
])
def test_a_number_in_doubt_is_listed(tmp_path, line):
    got, left = judge(tmp_path, line, tc=3)
    assert got == [] and any("no plain demand" in s for s in left)


@pytest.mark.parametrize("line", [
    "- 4 type-K thermocouples.",
    "Four MAX31856, soft-start on the 24 V rail, HARD.",
    "2 type-K thermocouples and 5 type-S thermocouples HARD.",
])
def test_a_plain_count_fails(tmp_path, line):
    assert judge(tmp_path, line, tc=3)[0] == ["brief_part_count"]


def test_a_part_marked_dnp_is_not_on_the_board(tmp_path):
    dnp = part("U4", "MAX31856MUD+T", 60, 20, nets=("N9", "M9")).replace(
        '(property "Reference"', '(attr smd dnp) (property "Reference"')
    assert judge(tmp_path, "Four MAX31856.", tc=3, extra=dnp)[0] == [
        "brief_part_count"]


@pytest.mark.parametrize("line", [
    "No 4 x M3 mounting holes are needed.",
    "The case has 4 M3 mounting holes.",
    "The heatsink needs 4 x M3 holes.",
])
def test_holes_nobody_asked_of_the_board(tmp_path, line):
    assert judge(tmp_path, line, holes=[])[0] == []


def test_the_larger_hole_demand_counts(tmp_path):
    brief = ("# R\n\n## 1. P\n\n2 x M3 mounting holes hold the heatsink.\n\n"
             "## 5. Size\n\n- 4 x M3 mounting holes HARD.\n")
    assert kinds(make(tmp_path, brief, holes=CORNERS[:2])) == [
        "brief_hole_missing"]


@pytest.mark.parametrize("line, holes, size", [
    ("4 x M3 corner holes HARD, connectors 2 mm from the edge.",
     [(5, 5), (85, 5), (5, 55), (85, 55)], (90, 60)),
    ("4 mounting holes HARD, not at the corners.",
     [(45, 3.5), (45, 56.5), (3.5, 30), (86.5, 30)], (90, 60)),
    ("4 mounting holes at the heatsink corners.",
     [(30, 20), (50, 20), (30, 40), (50, 40)], (90, 60)),
    ("4 x M3 corner holes.",
     [(4.5, 4.5), (25.5, 4.5), (4.5, 15.5), (25.5, 15.5)], (30, 20)),
])
def test_holes_that_are_right(tmp_path, line, holes, size):
    assert judge(tmp_path, line, holes=holes, size=size)[0] == []


@pytest.mark.parametrize("line", [
    "Must fit in a 100 x 80 mm enclosure.",
    "Fits inside a 100 x 80 x 30 mm box HARD.",
    "OLED cutout 30 x 20 mm.",
    "Outline at least 80 x 50 mm.",
    "A 4-layer board is not needed.",
    "Layers: 4, or 6 if the pulse loop asks for it.",
])
def test_a_size_that_is_not_the_outline_is_listed(tmp_path, line):
    got, left = judge(tmp_path, line, sec=5)
    assert got == [] and any("section 5 mentions" in s for s in left)


@pytest.mark.parametrize("line", [
    "Outline no more than 100 x 80 mm HARD.",
    "Outline not to exceed 100 x 80 mm HARD.",
    "Up to 4 layers.",
])
def test_a_cap_that_holds(tmp_path, line):
    got, left = judge(tmp_path, line, sec=5)
    assert got == [] and not any("section 5 mentions" in s for s in left)


def test_a_wish_in_the_next_sentence_excuses_no_outline(tmp_path):
    line = "Outline 80 x 50 mm HARD. Screw positions about 3 mm in."
    assert judge(tmp_path, line, sec=5)[0] == ["brief_fact_off"]


def test_firm_lines_of_every_section_are_listed(tmp_path):
    p = make(tmp_path, "# R\n\n## 3. I\n\n- USB HARD on the left.\n\n"
             "## 5. S\n\nHARD limits:\n\n- height below 12 mm\n\n"
             "## 6. F\n\nThe mask is black. HARD.\n\n"
             "- 4 thermocouple inputs HARD, all on one edge.\n")
    left = "\n".join(p["not_judged"])
    for said in ("USB HARD", "height below 12 mm", "mask is black",
                 "all on one edge"):
        assert said in left


def test_a_judged_line_says_what_was_judged(tmp_path):
    _, left = judge(tmp_path, "4 thermocouple inputs HARD, all on one edge.")
    assert any("only its thermocouple input judged" in s for s in left)


def test_a_board_without_outline_still_has_its_parts_counted(tmp_path):
    p = make(tmp_path, tc=3, size=(0, 0))
    assert set(kinds(p)) == {"brief_part_count"}
    assert any("no outline" in s for s in p["not_judged"])


@pytest.mark.parametrize("said", [
    "Round 1 left 20 connections unrouted.",
    "After the first pass there are 20 connections still open.",
    "2 nets not routed on purpose: NC1, NC2.",
    "3 nets are open drain.",
    "First draft: 14 parts on the bottom.",
    "At most 5 parts on the bottom.",
    "MOSFET thermal cutoff at 150 C.\n\nKiln trip at 1300 C.",
])
def test_notes_about_something_else(tmp_path, said):
    assert make(tmp_path, None, f"# N\n\n{said}\n", back=2)["violations"] == []


def test_a_log_is_not_the_notes(tmp_path):
    make(tmp_path, None)
    (tmp_path / "LEARNINGS.md").write_text("20 connections are still open.\n")
    p, _ = cb.run(["--pcb", str(tmp_path / "b.kicad_pcb")])
    assert p["violations"] == []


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


@pytest.mark.parametrize("line", [
    "Preferred: 6 thermocouple inputs.",
    "Target 6 thermocouple inputs.",
    "Room for 6 thermocouple inputs later.",
    "6 thermocouple inputs in rev B.",
    "6 thermocouple inputs reduced to 3 by the owner.",
    "8 thermocouple inputs system-wide, 3 on this board.",
    "4 thermocouple types (K, J, N, S) in software.",
    "Averages 16 thermocouple readings per second.",
    "The board reads 3 of the kiln's 4 thermocouples.",
    "There are 6 thermocouples in the furnace.",
    "Tested with 10 type-K thermocouples.",
    "Pin 7 MAX31856 must be tied low.",
    "Channel 4 thermocouple input must be the kiln top.",
    "Dumps 8 MAX31856 registers.",
    "6 thermocouple terminals.",
])
def test_a_number_that_counts_something_else(tmp_path, line):
    assert judge(tmp_path, line, tc=3)[0] == []


@pytest.mark.parametrize("line", [
    "The board shall read four type-K thermocouples.",
    "Inputs: 4 thermocouples (type K), HARD.",
    "4 pcs MAX31856MUD+ (TSSOP-14).",
    "A controller reads 4 type-K thermocouples and 2 PT100 RTDs.",
    "- Thermocouples: 4 x type K, differential, cold-junction compensated.",
    "TC1-TC4: four MAX31856 converters, each with its own cold junction.",
])
def test_a_demand_in_its_usual_words_fails(tmp_path, line):
    assert judge(tmp_path, line, tc=3)[0] == ["brief_part_count"]


@pytest.mark.parametrize("line", [
    "The lid is held by 6 screw holes in the enclosure wall.",
    "Enclosure: 6 x M3 screw holes in its end plates.",
    "Plus 5 tooling holes on the panel rails.",
    "About 6 mounting holes.",
])
def test_holes_in_something_else(tmp_path, line):
    assert judge(tmp_path, line, sec=5)[0] == []


@pytest.mark.parametrize("where", [
    "near the corners, 12 mm in from the edges",
    "at the corners, inset 12 mm",
    "at the corners, 12 mm edge distance",
    "at the corners, 9 mm from each edge to the hole wall",
    "at the corners, (12,12), (78,12), (12,48), (78,48)",
])
def test_corner_holes_with_a_place_of_their_own(tmp_path, where):
    got, _ = judge(tmp_path, f"4 x M3 mounting holes {where}.", sec=5,
                   holes=[(12, 12), (78, 12), (12, 48), (78, 48)])
    assert got == []


def test_hole_sets_and_screw_size_are_flagged(tmp_path):
    got, left = judge(tmp_path, "- 4 x M3 corner holes.\n"
                      "- 4 x M2.5 mounting holes.", sec=5)
    assert got == [] and any("8 in all" in s for s in left)
    got, left = judge(tmp_path, "4 x M4 mounting holes.", sec=5)
    assert got == [] and any("M4 screw doesn't pass" in s for s in left)


@pytest.mark.parametrize("line", [
    "Max. board size 100 x 80 mm.", "Target outline 100 x 80 mm.",
    "Approx. outline 100 x 80 mm.", "Outline ~100 x 80 mm.",
    "Outline 100 x 80 mm preferred.", "Size budget: 100 x 80 mm.",
    "Outline under 100 x 80 mm.", "Board must fit 100 x 80 mm.",
    "Old board outline 100 x 80 mm.", "Max. 4 layers.", "2-4 layers.",
    "4 layers preferred.", "The board carries a module, 25.5 x 18 mm.",
    "The board sits on a 100 x 80 mm plate.",
    "Size: the USB plug needs a 12 x 7 mm opening.",
])
def test_a_size_that_is_a_wish_a_cap_or_another_thing(tmp_path, line):
    assert judge(tmp_path, line, sec=5)[0] == []


@pytest.mark.parametrize("line", [
    "Max. board size 80 mm x 50 mm.", "| Outline | 80 x 50 mm | HARD |",
    "Board must not exceed 80 x 50 mm.", "The PCB shall be four layers.",
    "Layers: 4 HARD.",
])
def test_a_plain_size_fails(tmp_path, line):
    assert judge(tmp_path, line, sec=5)[0] == ["brief_fact_off"]


def test_a_doubtful_size_that_fits_is_the_reviewers_call(tmp_path):
    got, left = judge(tmp_path, "Outline 80 x 50 mm.\n\nThe old board was "
                      "90 x 60 mm.", sec=5)
    assert got == [] and any("section 5 mentions" in s for s in left)


def test_every_way_to_say_hard_is_listed_whole(tmp_path):
    long = "must " + "word " * 80 + "end"
    p = make(tmp_path, "# R\n\n## 2. HARD limits\n\n### Size\n\n- height 12\n\n"
             "## 3. I\n\n- Hard requirement: fused\n- Slow fuse (hard)\n\n"
             "| Item | Hard |\n|---|---|\n| Relay | yes |\n\n"
             f"- HARD:\n  - sub item\n\n- {long}\n\n## 4. X\n\n- free line\n")
    left = "\n".join(p["not_judged"])
    for said in ("height 12", "fused", "Slow fuse", "Relay", "sub item", long):
        assert said in left
    assert "free line" not in left


@pytest.mark.parametrize("said", [
    "6 nets are unconnected because the pins are spares.",
    "2 nets are open with the jumper removed.",
    "2 connections are open on J3, for the customer.",
    "Freerouting: 7 connections are still open; the rest by hand.",
    "5 parts are on the back order list.",
    "4 parts are on the bottom of the BOM.",
    "## Round 1\n\n7 connections are still open.",
    "Zone 1 trips at 1200 C.\n\nZone 2 trips at 1250 C.",
])
def test_notes_that_say_more_than_the_count(tmp_path, said):
    assert make(tmp_path, None, f"# N\n\n{said}\n")["violations"] == []


@pytest.mark.parametrize("said", [
    "5 connections are still open, so it is not ready.",
    "5 connections are still open, so this board is not ready for the fab.",
    "There are 5 unrouted nets.", "3 nets are not routed yet.",
    "7 nets remain unrouted.", "14 parts are on the bottom side.",
    "Bottom side: 14 parts.",
])
def test_notes_that_are_wrong(tmp_path, said):
    assert kinds(make(tmp_path, None, f"# N\n\n{said}\n")) == [
        "notes_count_off"]


@pytest.mark.parametrize("line", [
    "8 thermocouple inputs, 3 on this board.",
    "8 thermocouple inputs, split over two boards.",
    "4 thermocouple inputs, 3 fitted now.",
    "4 x MAX31856, or 1 x LTC2983.",
    "4 thermocouple inputs (TBD).",
    "4 thermocouple inputs, minimum 3.",
    "4 thermocouple inputs with one on the daughterboard.",
    "4 thermocouples with a mux in front of the converters.",
    "Four MAX31856 HARD, no external ADC.",
    "sixteen thermocouple inputs, more or less.",
])
def test_a_count_qualified_in_another_clause_is_listed(tmp_path, line):
    got, left = judge(tmp_path, line, tc=3)
    assert got == [] and any("no plain demand" in s for s in left)


@pytest.mark.parametrize("line", [
    "6 x M3 mounting holes (in the lid).",
    "6 x M3 mounting holes, on the enclosure.",
    "6 M3 holes: 4 in the board and 2 in the lid.",
    "6 mounting holes with two in the heatsink bracket.",
    "Heatsink, 6 x M3 screw holes.",
    "The DIN clip is from Phoenix, it has 6 mounting holes.",
])
def test_holes_qualified_in_another_clause_are_listed(tmp_path, line):
    got, left = judge(tmp_path, line, sec=5)
    assert got == [] and any("no plain demand" in s for s in left)


@pytest.mark.parametrize("line, wrong", [
    ("Board size: {} mm (max).", True), ("Board size {} mm, max.", True),
    ("| Size | {} mm | max |", True), ("| Board | max | {} mm |", True),
    ("Outline {} mm (upper limit).", True),
    ("Outline {} mm, excluding connectors.", False),
    ("Outline {} mm, not binding.", False), ("Board {} mm (TBC).", False),
    ("Outline {} mm, smaller is better.", False),
])
def test_a_size_qualified_in_the_next_clause(tmp_path, line, wrong):
    assert judge(tmp_path, line.format("100 x 80"), sec=5)[0] == []
    got, left = judge(tmp_path, line.format("80 x 50"), sec=5)
    assert got == (["brief_fact_off"] if wrong else [])
    assert wrong or any("section 5 mentions" in s for s in left)


def test_layers_qualified_in_the_next_clause(tmp_path):
    assert judge(tmp_path, "| Layers | 4 | maximum |", sec=5)[0] == []
    assert judge(tmp_path, "4 layers, 2 also works.", sec=5)[0] == []


@pytest.mark.parametrize("line, sec", [
    ("Mounting: 4x M3, one per corner", 5), ("| Mounting holes | 4 x M3 |", 5),
    ("M3 mounting holes (4x)", 5), ("A mounting hole at each corner.", 5),
    ("4 x \u00d83.2 mm holes", 5), ("Board size: 80 x 50", 5),
    ("| Size (mm) | 80 x 50 |", 5), ("Width 80 mm, height 50 mm", 5),
    ("Outline 80 mm wide x 50 mm deep", 5), ("Outline 8 x 5 cm", 5),
    ("Stackup: 4L", 5), ("Thermocouple inputs: 4", 2),
    ("Reads eight K-type probes", 2), ("MAX31856 x 4", 2), ("MAX31856 (4x)", 2), ("Outline 80 x 50 mm.", 1),
])
def test_a_demand_in_a_form_it_cannot_read_is_listed(tmp_path, line, sec):
    got, left = judge(tmp_path, line, sec=sec, holes=[], tc=3)
    assert got == [] and any(line.strip(". ") in s for s in left)


def test_corner_holes_in_other_words_are_listed_even_when_enough(tmp_path):
    got, left = judge(tmp_path, "4 x M3 corner holes, like the last one.", sec=5,
                      holes=[(12, 12), (78, 12), (12, 48), (78, 48)])
    assert got == [] and any("places aren't judged" in s for s in left)


def test_a_third_number_is_the_thickness_or_a_box(tmp_path):
    assert judge(tmp_path, "Board: 80 x 50 x 1.6 mm", sec=5)[0] == [
        "brief_fact_off"]
    assert judge(tmp_path, "Board: 90 x 60 x 1.6 mm", sec=5)[0] == []
    assert judge(tmp_path, "Board: 80 x 50 x 30 mm", sec=5)[0] == []


@pytest.mark.parametrize("head", [
    "**HARD limits**\n", "HARD limits\n-----------\n", "HARD limits:\n",
    "The following are HARD, all of\nthem without exception:\n",
    "All of the following is required.\n", "Non-negotiable:\n",
])
def test_items_under_a_firm_line_are_listed(tmp_path, head):
    left = "\n".join(make(tmp_path, f"# R\n\n## 7. S\n\n{head}\n- fused input\n"
                          "- 12 mm\n\n## 8. T\n\n- free line\n")["not_judged"])
    assert "fused input" in left and ": - 12 mm" in left
    assert "free line" not in left


def test_sub_bullets_of_a_firm_item_are_listed(tmp_path):
    left = "\n".join(make(tmp_path, "# R\n\n1. HARD\n   - fused input\n"
                          "2. Soft\n   - blue\n")["not_judged"])
    assert "fused input" in left and "blue" not in left


@pytest.mark.parametrize("said", [
    "3 nets are open, so I routed them by hand.",
    "There are 3 open nets, so the router is run again below.",
    "## 2026-12-01\n\n3 nets are still open.\n\n## 2026-12-05\n\nAll nets routed.",
    "3 nets are still open. The finisher then closed them.",
    "## Problems met\n\n3 nets are still open.",
    "## Round 1\n\n### Routing\n\n3 nets are still open.",
    "Round 1\n-------\n\n3 nets are still open.",
])
def test_a_count_in_the_story_of_the_work_is_listed(tmp_path, said):
    p = make(tmp_path, None, f"# N\n\n{said}\n")
    assert p["violations"] == []
    assert any("open, in passing" in s for s in p["not_judged"])


@pytest.mark.parametrize("head", ["## 8. Status", "## Layout\n\n### Known issues"])
def test_a_count_under_a_heading_on_the_present_fails(tmp_path, head):
    assert kinds(make(tmp_path, None, f"# N\n\n{head}\n\n3 nets are still open.\n"
                      )) == ["notes_count_off"]


@pytest.mark.parametrize("above", [
    "### Enclosure\n\n", "**Heatsink**\n\n", "Heatsink:\n", "Heatsink:\n\n",
    "### Optional\n\n", "Nice to have:\n\n", "**Next revision:**\n",
    "### Open questions\n\n", "Targets (soft):\n", "The next revision gets these.\n\n",
])
@pytest.mark.parametrize("line", [
    "6 x M3 mounting holes.", "Outline 120 x 80 mm HARD.", "4 layers.",
    "8 thermocouple inputs."])
def test_what_stands_above_a_line_can_qualify_it(tmp_path, above, line):
    got, left = judge(tmp_path, f"{above}- {line}", sec=5)
    assert got == [] and any(line.split()[1].lower() in s.lower() or "mentions" in s
                             for s in left)


@pytest.mark.parametrize("above", [
    "### Mounting and outline\n\n", "**Size**\n\n", "HARD requirements:\n\n",
    "Mechanical:\n", "### 5.1 Board (binding)\n\n",
    "### Enclosure\n\n- IP20, snap-fit.\n\n### Board\n\n",
    "Nice to have:\n\n- a buzzer\n\nThe board is hard.\n\n",
    "- Enclosure:\n  - IP20\n",
])
@pytest.mark.parametrize("line, kind", [
    ("6 x M3 mounting holes.", "brief_hole_missing"),
    ("Outline 120 x 80 mm HARD.", "brief_fact_off"),
    ("4 layers.", "brief_fact_off"),
    ("8 thermocouple inputs.", "brief_part_count")])
def test_a_demand_under_known_words_still_fails(tmp_path, above, line, kind):
    assert judge(tmp_path, f"{above}- {line}", sec=5)[0] == [kind]


def test_a_nested_item_belongs_to_its_parent(tmp_path):
    got, left = judge(tmp_path, "- Expansion board:\n  - 8 thermocouple inputs\n"
                      "  - 80 x 50 mm outline", sec=5)
    assert got == [] and len(left) >= 2


@pytest.mark.parametrize("head, row", [
    ("| Item | Max |", "| Outline | 100 x 80 mm |"),
    ("| Item | Max |", "| Layers | 4 |"),
    ("| Item | Min | Max |", "| Outline | 80 x 50 mm | 100 x 80 mm |"),
])
def test_a_table_head_can_make_a_number_a_limit(tmp_path, head, row):
    rule = "|" + "---|" * (head.count("|") - 1)
    assert judge(tmp_path, f"{head}\n{rule}\n{row}", sec=5)[0] == []


def test_a_plain_table_still_fails(tmp_path):
    assert judge(tmp_path, "| Item | Value |\n|---|---|\n| Outline | 80 x 50 mm |",
                 sec=5)[0] == ["brief_fact_off"]


@pytest.mark.parametrize("line", [
    "Sensor board: 20 x 10 mm.", "Sensor size: 20 x 10 mm.",
    "Network board: 20 x 10 mm.", "Converter outline: 20 x 10 mm.",
    "| Thermocouple connector size | 20 x 10 mm |", "Sensor board: 4 layers.",
    "Mounting holes on the board: 80 x 50 mm.", "| Board mounting | 80 x 50 mm |",
    "Board: 80 x 50 mm, mounting holes.",
    "6 x M3 screw holes, for the connectors.",
    "6 x M3 holes, for the screw terminals.",
])
def test_the_size_or_holes_of_another_thing(tmp_path, line):
    got, left = judge(tmp_path, line, sec=5)
    assert got == [] and left


@pytest.mark.parametrize("line", [
    "4 thermocouple inputs, as on the REV2 board.",
    "4 thermocouple inputs, for the V2 board.",
    "4 thermocouple inputs, on the connector board.",
    "4 thermocouple inputs, both boards.",
    "| MAX31856 | 4 |", "MAX31856: 4", "MAX31856, qty 4", "4 pieces of MAX31856",
    "Four converters, MAX31856", "8 channels of temperature",
])
def test_a_count_it_cannot_judge_is_listed(tmp_path, line):
    got, left = judge(tmp_path, line, tc=3)
    assert got == [] and left


@pytest.mark.parametrize("line", [
    "Four M3 standoffs", "Fixing points: 4", "80*50 mm", "80 mm (W), 50 mm (H)",
    "50 mm square board", "Diameter 50 mm", "Four copper planes"])
def test_other_words_for_size_and_holes_are_listed(tmp_path, line):
    got, left = judge(tmp_path, line, sec=5)
    assert got == [] and left


def test_one_per_corner_is_a_corner_demand(tmp_path):
    holes = [CORNERS[0], CORNERS[1], (20, 40), CORNERS[3]]
    assert judge(tmp_path, "4 x M3 mounting holes, one per corner, HARD.", sec=5,
                 holes=holes)[0] == ["brief_hole_missing"]


def test_a_firm_table_after_a_blank_line_is_listed(tmp_path):
    _, left = judge(tmp_path, "HARD requirements:\n\n| Fuse | 2 A |\n")
    assert any("| Fuse | 2 A |" in s for s in left)


@pytest.mark.parametrize("above", ["Candidate B:\n\n- ", "The other placement tried:\n\n"])
def test_a_note_led_in_by_another_case_is_listed(tmp_path, above):
    p = make(tmp_path, notes=f"# N\n\n## Placement\n\n{above}14 parts are on the "
             "bottom side.\n")
    assert kinds(p) == [] and any("bottom parts" in s for s in p["not_judged"])


@pytest.mark.parametrize("said", ["4 M3 holes with " + "at each corner " * 60,
                                  "4 " + "A-1-" * 480])
def test_repeated_words_take_no_time(tmp_path, said):
    t = time.monotonic()
    judge(tmp_path, said)
    assert time.monotonic() - t < 5


@pytest.mark.parametrize("lines", [
    "### Sensor board\n- Outline 20 x 10 mm\n- 4 layers\n- 6 x M3 mounting holes",
    "Sensor board:\n- Size: 20 x 10 mm",
    "- Sensor board\n  - Size: 20 x 10 mm",
    "**Converter board**\n- Size: 20 x 10 mm",
    "### Connectors\n- Size: 20 x 10 mm",
    "- Input connector:\n  - Size: 20 x 10 mm",
    "### Soft requirements\n- Size: 20 x 10 mm",
    "- Enclosure: Hammond 1455. 6 x M3 mounting holes.",
    "- LCD module plugs into J2. Size 51.8 x 36.2 mm.",
    "- LCD module plugs into J2.\n  Size 51.8 x 36.2 mm.",
    "The enclosure is a Hammond 1455.\n\n- Size: 120 x 80 mm\n- 6 x M3 mounting holes",
    "- ESP32 module on top. Size 18 x 25.5 mm.",
    "- 2.0\" TFT on J2. Size 51.8 x 36.2 mm.",
    "- The mounting plate is steel. 6 x M3 holes.",
    "The bracket is steel. 6 x M3 mounting holes.",
    "- The camera module plugs into J3. Outline 25 x 24 mm, hard.",
    "- The enclosure is a Hammond 1455. Outline 120 x 80 mm, HARD.",
    "- The enclosure is a Hammond 1455. Outline 30 x 20 mm, HARD. 6 x M3 mounting holes.",
    "- No case yet, the box is a Hammond 1455. Size 120 x 80 mm.",
    "- No-name LCD on J2. Size 51 x 36 mm.",
    "- The enclosure is a Hammond 1455.\n\n  Size 120 x 80 mm.",
    "- The board's enclosure is a Hammond 1455. Size 120 x 80 mm.",
])
def test_a_size_under_or_after_another_thing_is_listed(tmp_path, lines):
    found, left = judge(tmp_path, lines, sec=5)
    assert not found and left


def test_a_count_after_another_thing_is_listed(tmp_path):
    found, left = judge(tmp_path, "This board plugs into the PLC. The controller "
                        "has 8 thermocouple inputs.")
    assert not found and left


@pytest.mark.parametrize("lines", [
    "The board sits beside the kiln in a steel box. Outline 30 x 20 mm, HARD.",
    "- Enclosure: Hammond 1455.\n- Outline 30 x 20 mm, HARD.",
    "The LCD plugs into J2. The board is 30 x 20 mm, HARD.",
    "### Physical limits\n- Outline 30 x 20 mm, HARD.",
    "The enclosure is a Hammond 1455.\n\nOutline 30 x 20 mm, HARD.",
    "The enclosure is a Hammond 1455.\n\n- Outline 30 x 20 mm, HARD.",
    "No enclosure. Outline 30 x 20 mm.",
    "- The enclosure is a Hammond 1455.\n\nOutline 30 x 20 mm.",
    "Case: none. Outline 30 x 20 mm.",
])
def test_the_boards_own_size_still_fails(tmp_path, lines):
    assert judge(tmp_path, lines, sec=5)[0] == ["brief_fact_off"]


@pytest.mark.parametrize("line, fails", [
    ("Rails: two AMS1117-3.3 regulators, one for the MCU and one for the sensor.", True),
    ("Two AMS1117-3.3 regulators, one per rail.", True),
    ("2x AMS1117-3.3.", True),
    ("One AMS1117-3.3 regulator.", False),
    ("Up to two AMS1117-3.3 regulators.", False),
    ("Two AMS1117-3.3 regulators, one as a spare.", False),
    ("Two AMS1117-3.3 regulators, one for the MCU and one for the sensor board.", False),
    ("Two AMS1117-5.0 regulators.", False),      # swapped for another: no count
])
def test_a_part_number_with_a_voltage_in_it(line, fails):
    """The planted board brief-part-short, whose heading is "2. Power"."""
    text = f"# Requirements\n\n## 2. Power\n\n- {line}\n"
    (at, said), = [x for x in cb.demands(text)[0] if "AMS1117" in x[1]]
    vios, _, _ = cb.judge_counts({"U2": ["AMS1117-3.3", "SOT-223-3_TabPin2"]},
                                 cb.rows(), at, said, cb.in_place(cb.above(text), at))
    assert [v["kind"] for v in vios] == ["brief_part_count"] * fails


@pytest.mark.parametrize("line, values", [
    ("Two AMS1117-3.3 regulators.", ["AMS1117"]),
    ("Two AMS1117-3.3 regulators.", ["AMS1117 3.3V"]),
    ("Two AMS1117-3.3 regulators.", ["AMS1117-5.0"]),
    ("Two AMS1117-3.3 regulators.", ["AMS1117-3.3", "AMS1117-3V3"]),
    ("Two AMS1117-3.3 regulators.", ["AMS1117-3.3", "AMS1117-33"]),
    ("Two TPS7A02-3.3 LDOs.", ["TPS7A0233PDBVR"]),
    ("AMS1117-3.3, two of them.", ["AMS1117"]),
    ("Two AMS1117-3V3 regulators.", ["AMS1117-3.3"]),
    ("Two AMS1117-33 regulators.", ["AMS1117-3.3"]),
    ("AMS1117-3V3, two of them.", ["AMS1117-3.3"]),
    ("Two AMS1117-3V3 regulators.", ["AMS1117-3.3", "AMS1117-3V3"]),
    ("Two AMS1117-33 regulators.", ["AMS1117-33", "AMS1117-3.3"]),
    ("Two TPS7A0233 LDOs.", ["TPS7A02-3.3"]),
    ("Two TPS7A0233 LDOs.", ["TPS7A0233PDBVR", "TPS7A02-3.3"]),
])
def test_a_voltage_written_another_way_is_listed(line, values):
    parts = {f"U{i}": [v, "SOT-223-3_TabPin2"] for i, v in enumerate(values, 2)}
    vios, _, left = cb.judge_counts(parts, cb.rows(), 5, line)
    assert not vios
    assert left or cb.unread(line, cb.rows(), {}, parts)


@pytest.mark.parametrize("line, values", [
    ("Four AMS1117-3.3 regulators.", ["AMS1117-3.3", "AMS1117-5.0"]),
    ("Two MAX31856 converters.", ["MAX31856", "MAX31855"]),
])
def test_too_few_however_the_voltage_is_written_still_fails(line, values):
    parts = {f"U{i}": [v, "SOIC-8"] for i, v in enumerate(values, 2)}
    vios, _, _ = cb.judge_counts(parts, [], 5, line)
    assert [v["kind"] for v in vios] == ["brief_part_count"]


# ---------------------------------------------- where the holes are, to 0.2 mm

IN_4 = [(4, 4), (86, 4), (4, 56), (86, 56)]
HOLES_4 = "Four M3 mounting holes (H1 to H4, tied to GND) 4 mm in from each edge"


@pytest.mark.parametrize("line", [
    HOLES_4 + ": 82 x 52 mm apart.", HOLES_4 + ".",
    "4 x M3 mounting holes at the corners (4 mm from each edge).",
    "Four M3 mounting holes (3.2 mm drill), 4 mm from the board edges, "
    "one in each corner.",
])
def test_a_hole_off_the_distance_in_the_brief(tmp_path, line):
    assert judge(tmp_path, line, sec=5, holes=IN_4)[0] == []
    # 0.1 mm is drawing slack
    near = [(4, 4), (85.9, 4), (4, 56), (86, 56)]
    assert judge(tmp_path, line, sec=5, holes=near)[0] == []
    for x in (85.5, 86.5):
        p = make(tmp_path, f"# R\n\n## 5. Size\n\n{line}\n",
                 holes=[(4, 4), (x, 4), (4, 56), (86, 56)])
        assert kinds(p) == ["brief_hole_off"]
        v = p["violations"][0]
        assert v["severity"] == "error" and v["refs"] == ["H2"]
        assert v["corner"] == "top right" and "H2" in v["msg"]


def test_a_missing_corner_hole_is_said_once(tmp_path):
    got, _ = judge(tmp_path, HOLES_4 + ": 82 x 52 mm apart.", sec=5,
                   holes=IN_4[:3] + [(70, 40)])
    assert got == ["brief_hole_missing"]


def test_holes_so_far_apart(tmp_path):
    line = "Four M3 mounting holes, {} mm apart."
    for said in ("82 x 52", "52 x 82"):
        assert judge(tmp_path, line.format(said), sec=5, holes=IN_4)[0] == []
    # a pattern that isn't in the middle of the board is still the pattern
    shifted = [(x + 2, y) for x, y in IN_4]
    assert judge(tmp_path, line.format("82 x 52"), sec=5, holes=shifted)[0] == []
    # and a fifth hole doesn't break it
    assert judge(tmp_path, line.format("82 x 52"), sec=5,
                 holes=[(45, 30)] + IN_4)[0] == []
    assert judge(tmp_path, line.format("80 x 52"), sec=5,
                 holes=IN_4)[0] == ["brief_hole_off"]


@pytest.mark.parametrize("line", [
    "Four M3 mounting holes about 4 mm in from each edge.",
    "Four M3 mounting holes, ~82 x 52 mm apart.",
    "ASSUMED: four M3 mounting holes 4 mm in from each edge.",
    "Four M3 mounting holes 4 mm in from each edge preferred.",
    "Four M3 mounting holes at least 3 mm from each edge.",
    "Four M3 mounting holes 4 mm from the top edge.",
    "Four M3 mounting holes on the case, 4 mm in from each edge of the lid.",
])
def test_a_hole_distance_that_is_no_plain_demand(tmp_path, line):
    holes = [(4.6, 4), (86, 4.6), (4, 56), (86, 56)]
    assert judge(tmp_path, line, sec=5, holes=holes)[0] == []


# ------------------------------------------------------------- the parts' side

@pytest.mark.parametrize("line", [
    "- Every part on the front.", "All parts on the top side.",
    "All SMT parts on the top side only.", "Parts are on the front only.",
    "No parts on the back.", "All components must be placed on the top.",
    "JLCPCB PCBA, top side only.", "No SMD components on the bottom side.",
    "JLCPCB PCBA, single-sided: all SMT parts on the top side only.",
    "| Placement | All parts on the front | HARD |",
])
@pytest.mark.parametrize("sec", [5, 7])
def test_a_part_on_the_wrong_side(tmp_path, line, sec):
    assert judge(tmp_path, line, sec=sec)[0] == []
    p = make(tmp_path, f"# R\n\n## {sec}. Assembly\n\n{line}\n", back=2)
    assert kinds(p) == ["brief_part_side"]
    v = p["violations"][0]
    assert v["severity"] == "error" and v["refs"] == ["C1", "C2"]
    assert "C1, C2" in v["msg"] and v["side"] == "back"


def test_a_brief_without_numbered_sections_is_read_too(tmp_path):
    brief = "# R\n\n**The board**\n\n- 90 x 60 mm.\n- Every part on the front.\n"
    assert kinds(make(tmp_path, brief, back=1)) == ["brief_part_side"]
    assert make(tmp_path, brief)["violations"] == []


def test_the_front_can_be_the_empty_side(tmp_path):
    p = make(tmp_path, "# R\n\n## 5. Size\n\nAll parts on the back.\n", tc=1, back=1)
    assert kinds(p) == ["brief_part_side"]
    assert p["violations"][0]["refs"] == ["U1"]


def test_underneath_is_not_always_the_board(tmp_path):
    got, _ = judge(tmp_path, "All SMT parts on the top side only.\n\nThe question "
                   "is kept underneath it for the record.", back=1)
    assert got == ["brief_part_side"]
    got, left = judge(tmp_path, "All SMT parts on the top side only.\n\nC1 sits "
                      "underneath the board.", back=1)
    assert got == [] and any("parts' side" in s for s in left)


def test_two_lines_that_say_the_same_give_one_finding(tmp_path):
    got, _ = judge(tmp_path, "All SMT parts on the top side.\n\n"
                   "Every part on the front.\n\nNo parts on the back.", back=2)
    assert got == ["brief_part_side"]


@pytest.mark.parametrize("line", [
    "All parts on the front preferred.", "ASSUMED: all parts on the front.",
    "Every part on the front except the display.",
    "Every part on the front where it fits.",
    "All connectors on the front.", "All tall parts on the front.",
    "Every part on the front, C1 and C2 on the back.",
    "Every part on the front.\n\nThe decoupling goes on the back.",
    "All SMT parts on the top side.\n\nTwo-sided assembly is fine.",
    "Should every part be on the front?",
    "If the board is cheap to build, every part on the front.",
    "The carrier has every part on the front.",
    "On the old board: every part on the front.",
])
def test_a_side_in_doubt_is_listed(tmp_path, line):
    got, left = judge(tmp_path, line, back=2)
    assert got == []
    if "part" in line:
        assert any("side" in s for s in left)
    # nothing on the back: nothing to say
    assert not any("parts' side" in s for s in judge(tmp_path, line)[1])


def odd(ref, lib="t:P", attr="", pad="smd rect"):
    drill = "(drill 0.8)" if pad.startswith("thru") else ""
    return (f'(footprint "{lib}" (layer "B.Cu") (at 50 50) {attr} '
            f'(property "Reference" "{ref}") (property "Value" "x") '
            f'(pad "1" {pad} (at 0 0) (size 1.6 1.6) {drill} (layers "*.Cu") '
            '(net "Z")))\n')


@pytest.mark.parametrize("extra", [
    odd("TP1"), odd("FID1"), odd("X1", "Fiducial:Fiducial_1mm"),
    odd("J9", "TestPoint:TestPoint_Pad_D1.0mm"), odd("C9", attr="(attr smd dnp)"),
    odd("G1", attr="(attr board_only exclude_from_pos_files exclude_from_bom)"),
    odd("H9", "MountingHole:MountingHole_3.2mm_M3_Pad", pad="thru_hole circle"),
])
def test_what_is_no_part_may_be_on_the_back(tmp_path, extra):
    assert judge(tmp_path, "Every part on the front.", extra=extra)[0] == []


def test_a_pin_header_on_the_back_is_no_smd_part(tmp_path):
    pins = odd("J1", "Connector:PinHeader", "(attr through_hole)",
               "thru_hole circle")
    assert judge(tmp_path, "All SMT parts on the top side.", extra=pins)[0] == []
    assert judge(tmp_path, "Every part on the front.",
                 extra=pins)[0] == ["brief_part_side"]


# ------------------------------------------------- thickness, corners (L64)

def rounded(r, w=90, h=60, cut=()):
    """An outline of lines and arcs with corners of radius r; the ones in
    `cut` (0 to 3, clockwise from the top left) are cut off straight."""
    def line(a, b):
        return (f'(gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (stroke '
                '(width 0.1)) (layer "Edge.Cuts"))\n')
    k = r * (1 - 0.5 ** 0.5)
    turns = [((0, r), (k, k), (r, 0)), ((w - r, 0), (w - k, k), (w, r)),
             ((w, h - r), (w - k, h - k), (w - r, h)),
             ((r, h), (k, h - k), (0, h - r))]
    out = ""
    for i, (a, m, b) in enumerate(turns):
        out += line(a, b) if i in cut else (
            f'(gr_arc (start {a[0]} {a[1]}) (mid {m[0]} {m[1]}) (end {b[0]} {b[1]})'
            ' (stroke (width 0.1)) (layer "Edge.Cuts"))\n')
        out += line(b, turns[(i + 1) % 4][0])
    return out


ASKED = ("- 90 x 60 mm, corners rounded at 4 mm radius, 2 layers, 1.6 mm FR4, "
         "1 oz copper, ENIG.")


def facts(payload):
    return [v.get("fact") for v in payload["violations"]]


def five(tmp_path, line, **k):
    return make(tmp_path, f"# R\n\n## 5. Board\n\n{line}\n", **k)


def test_the_boards_line_of_a_real_brief(tmp_path):
    good = five(tmp_path, ASKED, edge=rounded(4))
    assert good["violations"] == []
    assert good["checked"][0]["facts"] == {
        "layers": 2, "thickness": 1.6, "corner radius": 4.0, "outline": (90, 60)}
    assert facts(five(tmp_path, ASKED, edge=rounded(4), thick=0.8)) == ["thickness"]
    p = five(tmp_path, ASKED)
    assert facts(p) == ["corner radius"]
    assert "has square corners" in p["violations"][0]["msg"]


@pytest.mark.parametrize("line", [
    ASKED, "- 90 x 60 mm, 2 layers.", "- 90 x 60 mm, 4 mm corner radius.",
    "- 90 x 60 mm, 1.6 mm FR4, 2 layers, ENIG."])
def test_a_size_beside_the_boards_other_facts_is_the_boards(tmp_path, line):
    """layout-test: the brief said 100 x 30 mm in the line with the layers,
    without the word board, and a 101 mm board passed."""
    p = five(tmp_path, line + "\n- Four M3 holes: 82 x 52 mm apart.",
             edge=rounded(4, w=91), holes=())
    said = [v["msg"] for v in p["violations"] if v.get("fact") == "outline"]
    assert len(said) == 1 and said[0].endswith("says 90 x 60 mm")
    assert facts(five(tmp_path, line, edge=rounded(4))) == []


@pytest.mark.parametrize("line", [
    "- 80 x 50 mm.",                                    # nothing says whose
    "- 80 x 50 mm, mounting holes.",
    "- Sensor head 80 x 50 mm, 2 layers.",
    "- 80 x 50 mm sensor head, 2 layers.",
    "- About 80 x 50 mm, 2 layers.",
    "- 2 layers, 80 x 50 mm heatsink area.",
    "- Heater: 80 x 50 mm, 2 layers.",
    "- Camera module:\n  - 80 x 50 mm, 2 layers."])
def test_a_size_that_may_be_another_things_fails_nothing(tmp_path, line):
    assert facts(five(tmp_path, line)) == []


@pytest.mark.parametrize("line", [
    "2 layers, 1.6 mm FR-4, HASL lead-free, green.",
    "- Board thickness: 1.6 mm +/- 10 %.",
    "| Item | Value |\n|---|---|\n| Board thickness | **1.6 mm** |",
    "- Outline 90 x 60 x 1.6 mm HARD.",
    "- The board is 1.6 mm thick.",
    "- Stackup: 2 layers, 1.6 mm, 1 oz.",
])
def test_a_board_of_another_thickness(tmp_path, line):
    assert facts(five(tmp_path, line, thick=0.8)) == ["thickness"]
    for near in (1.6, 1.58, 1.55):
        assert five(tmp_path, line, thick=near)["violations"] == []


@pytest.mark.parametrize("line", [
    "- Board thickness 1.6 mm? Default: YES.",
    "- ASSUMED: 1.6 mm FR-4.",
    "- 2 layers, 1.6 mm FR-4 (open question 7 on thickness).",
    "- The enclosure wall is 1.6 mm thick.",
    "- 0.8 mm to 1.6 mm FR-4.",
    "- Copper thickness 0.5 mm.",
    "- 4 standoffs, 3 mm thick.",
    "- 2 layers, 3.2 mm drill, 1.0 mm track to edge.",
    "- 1.6 mm FR-4 if the connector allows it.",
])
def test_a_thickness_in_doubt_fails_nothing(tmp_path, line):
    assert facts(five(tmp_path, line, thick=1.2)) == []


def test_a_size_is_no_thickness(tmp_path):
    p = five(tmp_path, ASKED, edge=rounded(4), thick=0.8)
    assert p["violations"][0]["msg"].endswith("says 1.6 mm thick")
    gap = "- 2 layers, 0.15 mm, 1 oz."
    assert five(tmp_path, gap, thick=0.8)["violations"] == []


@pytest.mark.parametrize("line,what", [
    ("- 4 layers, 1.6 mm FR-4.", ["4 layers", "1.6 mm thick"]),
    ("- Board: 2 layers, 1.6 mm FR-4, HASL, green (brief-stated).", ["1.6 mm thick"]),
])
def test_another_sections_word_on_the_board_is_listed(tmp_path, line, what):
    brief = f"# R\n\n## 5. Board\n\n- Small.\n\n## 7. Assembly\n\n{line}\n"
    p = make(tmp_path, brief, thick=0.8)
    assert p["violations"] == []
    said = [s for s in p["not_judged"] if "outside section 5" in s]
    assert len(said) == len(what) and all(w in s for w, s in zip(what, said))
    assert ":9: " in said[0]
    if "4 layers" not in what:
        assert not any("outside section 5" in s for s in make(tmp_path, brief).get("not_judged", []))


def test_a_thickness_it_cannot_read_is_listed(tmp_path):
    left = five(tmp_path, "- Thickness as the JLC7628 stackup gives it.")["not_judged"]
    assert any("names thickness in words" in s for s in left)


@pytest.mark.parametrize("line", [
    "- Corner radius: 3 mm.", "- 3.0 mm corner radius.",
    "| Corner radius | **3.0 mm**, all four corners |",
    "- Rounded corners, 3 mm radius.", "- 3 mm rounded corners.",
    "- Outline 90 x 60 mm HARD, 3 mm corner radius, 1.6 mm thick.",
    "- The corners are rounded to 3 mm.",
    "- Outline 90 x 60 mm HARD, 2 layers, 1.6 mm FR-4, 3 mm corner radius.",
    "- 2 layers, 1.6 mm (FR-4), corners rounded at 3 mm.",
])
def test_corners_not_as_round_as_asked(tmp_path, line):
    assert facts(five(tmp_path, line)) == ["corner radius"]
    assert facts(five(tmp_path, line, edge=rounded(6))) == ["corner radius"]
    for near in (3, 2.8):
        assert five(tmp_path, line, edge=rounded(near))["violations"] == []


@pytest.mark.parametrize("line", [
    "- Bend radius 3 mm at the corners of the cable.",
    "- Corner radius about 3 mm.", "- ASSUMED: 3 mm corner radius.",
    "- Keep 3 mm radius free round each screw in the corners.",
    "- Internal corners 1 mm radius.",
])
def test_a_radius_in_doubt_fails_nothing(tmp_path, line):
    assert facts(five(tmp_path, line)) == []


def test_corners_neither_square_nor_round_are_listed(tmp_path):
    p = five(tmp_path, "- 4 mm corner radius.", edge=rounded(4, cut=(2,)))
    assert p["violations"] == []
    assert any("neither square nor round" in s for s in p["not_judged"])


def test_one_square_corner_is_named_by_its_place(tmp_path):
    edge = rounded(4).replace(
        f"(gr_arc (start 90 56) (mid {90 - 4 * (1 - 0.5 ** 0.5)} "
        f"{60 - 4 * (1 - 0.5 ** 0.5)}) (end 86 60)",
        "(gr_line (start 90 60) (end 86 60)").replace(
        "(start 90 4) (end 90 56)", "(start 90 4) (end 90 60)")
    v, = five(tmp_path, "- 4 mm corner radius.", edge=edge)["violations"]
    assert v["fact"] == "corner radius" and tuple(v["pos"]) == (90, 60)


def test_kicads_own_rounded_rectangle(tmp_path):
    edge = ('(gr_rect (start 0 0) (end 90 60) (radius 4) (stroke (width 0.1)) '
            '(fill no) (layer "Edge.Cuts"))\n')
    p = five(tmp_path, "- Outline 90 x 60 mm.\n- 4 mm corner radius.", edge=edge)
    assert p["violations"] == []
    assert p["checked"][0]["facts"]["corner radius"] == 4


# ----------------------------------------------------- printed volts (L64)

def ink(*texts, side="F", at=(45, 30)):
    return "".join(
        f'(gr_text "{t}" (at {at[0]} {at[1] + 4 * i}) (layer "{side}.SilkS") '
        '(effects (font (size 1 1) (thickness 0.15))))\n'
        for i, t in enumerate(texts))


TAKES = ("15 to 20 V DC comes in on a barrel jack (J5) or a screw terminal (J4), "
         "and is passed on through J1 and J2.")


def volts(tmp_path, brief, *texts, **k):
    p = make(tmp_path, f"# R\n\n## 3. Power\n\n{brief}\n",
             extra=ink(*texts, **k))
    return [v["text"] for v in p["violations"]], p.get("not_judged", [])


@pytest.mark.parametrize("brief", [
    TAKES, "- Input: 15-20 V DC.", "- Input: 18 V DC nominal, 15-20 V operating",
    "| I1 | DC input | in | 15-20 V DC, 18 V nominal |",
    "- Power input (J1): 2-pin screw terminal. DC only, 15\u201320 V.",
])
@pytest.mark.parametrize("text", [
    "15-30V IN", "IN 15-30V DC", "VIN 9-20V", "INPUT MAX 30V",
    "DC IN 15V \u2013 24V",
])
def test_a_label_that_promises_more_volts(tmp_path, brief, text):
    assert volts(tmp_path, brief, text)[0] == [text]
    assert volts(tmp_path, brief, text, side="B")[0] == [text]


@pytest.mark.parametrize("text", [
    "15-20V IN", "IN 15-20V DC", "18V IN", "VIN 16-19V", "IN MAX 20V",
    "15-20.5V IN", "OUT 15-30V", "IN 15-20V OUT 5-30V", "FUSE 30V", "AIN 0-30V",
    "+12V", "15-30V TANT", "R15-30",
])
def test_a_label_that_is_right_or_no_input(tmp_path, text):
    got, left = volts(tmp_path, TAKES, text)
    assert got == [] and not any("is the label right" in s for s in left)


@pytest.mark.parametrize("brief", [
    "- Input: 15-20 V, ASSUMED.", "- Input 15-20 V? Default: yes.",
    "- 18 V DC input.", "- Input: 15-20 V; a 28 V input on J9 too.",
    "- Analog inputs: 0-20 V. Supply 18 V.",
])
def test_volts_in_doubt_are_listed(tmp_path, brief):
    got, left = volts(tmp_path, brief, "15-30V IN")
    assert got == [] and any("is the label right" in s for s in left)


def test_a_second_inputs_label_is_listed(tmp_path):
    got, left = volts(tmp_path, TAKES, "5V IN")
    assert got == [] and any('"5V IN"' in s for s in left)


@pytest.mark.parametrize("brief", [
    "- Input: 12-24 V nominal. The design accepts 10.8-28 V continuous.",
    "- Input 12-24 V.\n- Absolute range 10.8-28 V.",
])
def test_the_wider_range_the_board_accepts(tmp_path, brief):
    got, left = volts(tmp_path, brief, "10.8-28V IN")
    assert got == [] and not any("is the label right" in s for s in left)


def test_a_bare_range_by_the_input_connector(tmp_path):
    jack = part("J5", "JACK", 45, 27) + part("J3", "OUT", 10, 27)

    def run(x):
        p = make(tmp_path, f"# R\n\n{TAKES}\n",
                 extra=jack + ink("15-30V", at=(x, 30)))
        return kinds(p)
    assert run(45) == ["brief_volts_label"]
    assert run(10) == [] and run(70) == []


def test_hidden_text_is_no_label(tmp_path):
    hid = ink("15-30V IN").replace("(effects", "(hide yes) (effects")
    assert kinds(make(tmp_path, f"# R\n\n{TAKES}\n", extra=hid)) == []


# ------------------------------------------- copper, finish, material (L69)

def stack(cu=0.035, finish="ENIG", material="FR4", back=None, inner=()):
    """A (stackup) block: two copper layers, or more with `inner`."""
    def copper(name, t):
        return f'(layer "{name}" (type "copper")' + (
            "" if t is None else f" (thickness {t})") + ")\n"
    coppers = [("F.Cu", cu), *((f"In{i}.Cu", t) for i, t in enumerate(inner, 1)),
               ("B.Cu", cu if back is None else back)]
    out = copper(*coppers[0])
    for i, c in enumerate(coppers[1:], 1):
        out += (f'(layer "dielectric {i}" (type "core") (thickness 1.51) '
                f'(material "{material}"))\n') + copper(*c)
    return "(stackup\n" + out + (
        f'(copper_finish "{finish}")\n' if finish else "") + ")\n"


def fab(tmp_path, line, **k):
    """Section 5 holding `line`, on a board built as `stack(**k)`."""
    return five(tmp_path, line, extra=stack(**k))


WRONG = {"outer copper": {"cu": 0.0175}, "finish": {"finish": "HAL lead-free"},
         "material": {"material": "CEM-1"}}


@pytest.mark.parametrize("fact", WRONG)
def test_a_board_file_that_orders_another_board(tmp_path, fact):
    """layout-test list 4: three planted faults in the stackup block. The board
    would have come back in half-ounce copper, in tin, or on CEM-1."""
    line = ASKED.replace("corners rounded at 4 mm radius, ", "")
    good = fab(tmp_path, line)
    assert good["violations"] == []
    assert good["checked"][0]["facts"] == {
        "layers": 2, "thickness": 1.6, "outline": (90, 60),
        "outer copper": [1.0, 1.0], "finish": "ENIG", "material": ["FR4"]}
    p = fab(tmp_path, line, **WRONG[fact])
    assert kinds(p) == ["brief_fact_off"] and facts(p) == [fact]
    assert p["violations"][0]["severity"] == "error"


@pytest.mark.parametrize("line, want", [
    ("- Stackup: 2 layers, 1.6 mm FR-4, HASL, 1 oz.",
     ["outer copper", "material", "finish"]),
    ("- 2 layers, 1.6 mm FR-4, HASL lead-free, green.", ["material", "finish"]),
    ("- Copper: 1 oz (35 um).", ["outer copper"]),
    ("- Copper weight: 1 oz outer, 0.5 oz inner.", ["outer copper"]),
    ("- 35 \u00b5m copper.", ["outer copper"]),
    ("- Surface finish: lead-free HASL.", ["finish"]),
    ("- HASL or OSP.", ["finish"]),
    ("- Material: FR-4, Tg 155.", ["material"]),
    ("- Lead-free HASL and 1 oz copper.", ["outer copper", "finish"]),
    ("| Item | Value |\n|---|---|\n| Copper weight | 1 oz |\n| Surface finish | HASL |",
     ["outer copper", "finish"]),
])
def test_ways_to_ask_for_copper_finish_and_material(tmp_path, line, want):
    p = fab(tmp_path, line, cu=0.07, finish="ENIG", material="RO4350B")
    assert sorted(facts(p)) == sorted(want)
    assert fab(tmp_path, line, finish="HAL lead-free")["violations"] == []


@pytest.mark.parametrize("line", [
    "- Copper weight: 1 oz or 2 oz, decided at P2.",
    "- ASSUMED: 1 oz, HASL, FR-4.",
    "- 2 layers, 1.6 mm FR-4, HASL, 1 oz (open question 7).",
    "- 1 oz copper if the thermals allow it.",
    "- 1 oz = 35 um is only 2.4 skin depths.",
    "- At least 1 oz copper.",
    "- The adapter is 1.6 mm FR-4, HASL, 1 oz.",
    "- Heater:\n  - FR-4, 1 oz, HASL.",
    "- HASL on the connector tabs.",
    "- 25 um copper in the vias.",
    "- Not FR-4, HASL.",
])
def test_copper_finish_and_material_in_doubt_fail_nothing(tmp_path, line):
    p = fab(tmp_path, line, cu=0.07, finish="ENIG", material="RO4350B")
    assert p["violations"] == []


def test_the_boards_own_value_elsewhere_in_the_brief_goes_to_the_reviewer(tmp_path):
    """Two real briefs: one asks for HASL and amends it to ENIG on the next
    line, one leaves 1 oz or 2 oz open and settles it further down."""
    for line, k in (
            ("- 2 layers, HASL lead-free.\n\n*(Amended B: ENIG. See decisions.md 14.)*", {}),
            ("- 1 oz copper.\n\n## 7. Assembly\n\n- 2 oz copper, since P9.", {"cu": 0.07})):
        p = fab(tmp_path, line, **k)
        assert p["violations"] == []
        assert any("elsewhere" in s for s in p["not_judged"]), p["not_judged"]


def test_inner_copper_has_its_own_weight(tmp_path):
    line = "- Copper: 1 oz outer / 0.5 oz inner."
    # JLC writes its half ounce as 0.0152 mm
    for half in (0.0175, 0.0152):
        assert fab(tmp_path, line, inner=(half, half))["violations"] == []
    p = fab(tmp_path, line, inner=(0.0152, 0.035))
    assert facts(p) == ["inner copper"] and "In2.Cu" in p["violations"][0]["msg"]
    assert facts(fab(tmp_path, "- 1 oz copper on all layers.", inner=(0.0152, 0.0152))
                 ) == ["inner copper"]
    # a bare "1 oz" is the outside: fabs put half an ounce inside by default
    assert fab(tmp_path, "- 1 oz copper.", inner=(0.0152, 0.0152))["violations"] == []


def test_one_outer_side_off_is_enough(tmp_path):
    p = fab(tmp_path, "- 1 oz copper.", back=0.07)
    assert facts(p) == ["outer copper"] and "B.Cu" in p["violations"][0]["msg"]


def test_lead_in_the_tin(tmp_path):
    line = "- HASL lead-free."
    p = fab(tmp_path, line, finish="HASL")      # which one, it doesn't say
    assert p["violations"] == []
    assert any("lead" in s and "HASL" in s for s in p["not_judged"])


@pytest.mark.parametrize("finish", ["HASL", "HAL SnPb"])
def test_a_finish_nobody_chose_is_listed(tmp_path, finish):
    """board_init writes HASL on every board; order_submit then takes the finish
    from quote.json, so the word in the board file orders nothing."""
    p = fab(tmp_path, "- 1.6 mm FR4, 1 oz copper, ENIG.", finish=finish)
    assert p["violations"] == []
    assert any("quote.json" in s and finish in s for s in p["not_judged"])


def test_a_board_file_that_says_nothing_is_listed(tmp_path):
    line = "- 1.6 mm FR4, 1 oz copper, ENIG."
    p = five(tmp_path, line)
    assert p["violations"] == []
    assert sum("no stackup" in s for s in p["not_judged"]) == 1
    p = fab(tmp_path, line, cu=None, finish="None", material="Panasonic X")
    assert p["violations"] == []
    for what in ("outer copper", "finish", "material"):
        assert any(what in s and "board file" in s for s in p["not_judged"]), what


def test_copper_and_finish_outside_section_5_are_listed(tmp_path):
    brief = "# R\n\n## 5. Board\n\n- Small.\n\n## 7. Assembly\n\n- 2 oz copper, OSP.\n"
    p = make(tmp_path, brief, extra=stack())
    assert p["violations"] == []
    assert sum("outside section 5" in s for s in p["not_judged"]) == 2
    good = make(tmp_path, brief, extra=stack(cu=0.07, finish="OSP"))
    assert not any("outside section 5" in s for s in good.get("not_judged", []))


def test_aluminium_parts_are_no_laminate(tmp_path):
    p = fab(tmp_path, "- No aluminium electrolytics near the edge.\n"
                      "- The case is aluminium.")
    assert not any("material" in s for s in p.get("not_judged", []))
    p = fab(tmp_path, "- Material: aluminium.")
    assert facts(p) == ["material"]
