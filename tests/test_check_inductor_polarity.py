"""check_inductor_polarity (DFA-30): on a chip whose power coil works one way
round, the board's silk has to show which end the coil's mark goes at.

The parts here (chip, coil, board) are used by the placement tests too."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import check_inductor_polarity as cip  # noqa: E402
import cluster_violations  # noqa: E402
import cpl_verify as cv  # noqa: E402

GOLDEN = REPO / "tests" / "golden"
BLINKY2 = GOLDEN / "blinky2" / "blinky2.kicad_pcb"
LX, OUT = "/VREG_LX", "/DVDD"
END = 1.55      # a dot this far from the coil's middle is past its pad
LX_PAD = ("48", "VREG_LX", LX)


def _net(name, number=None):
    """KiCad 10 writes a pad's net by name, KiCad 9 by number and name."""
    return f'(net "{name}")' if number is None else f'(net {number} "{name}")'


def _part(ref, value, at, pads, silk="", rot=0, side="F.Cu", attr="smd", net=None):
    """A footprint from (number, pin name, net, x) pads along its x axis. Its
    silk is in its own frame; a pad's angle on the board includes the part's."""
    return (
        f'(footprint "t:{ref}" (layer "{side}") (at {at[0]} {at[1]} {rot}) '
        f'(property "Reference" "{ref}" (at 0 0) (layer "F.Fab")) '
        f'(property "Value" "{value}" (at 0 0) (layer "F.Fab")) (attr {attr}) {silk} '
        + " ".join(
            f'(pad "{n}" smd rect (at {x} 0 {rot}) (size 0.8 0.8) (layers "{side}") '
            f'{_net(on, net)}' + (f' (pinfunction "{pin}")' if pin else "") + ")"
            for n, pin, on, x in pads) + ")")


def chip(pads=(LX_PAD,), ref="U1", value="RP2354A", at=(0, 0), **kw):
    """The chip, from (number, pin name, net) pads."""
    return _part(ref, value, at, [(*p, 0.5 * i) for i, p in enumerate(pads)], **kw)


def coil(silk="", ref="L1", nets=(LX, OUT), at=(20, 10), **kw):
    """The coil: pad 1 on the switching pin, pad 2 at the output, where an
    RP2350's coil has its mark."""
    return _part(ref, "3.3uH", at, [("1", "", nets[0], -0.8), ("2", "", nets[1], 0.8)],
                 silk, **kw)


def line(x0, y0, x1, y1, layer="F.SilkS"):
    return f'(fp_line (start {x0} {y0}) (end {x1} {y1}) (layer "{layer}"))'


def dot(x=END, y=0.0, layer="F.SilkS", head="fp"):
    return f'({head}_circle (center {x} {y}) (end {x + 0.1:g} {y}) (layer "{layer}"))'


def cuts(*ends):
    """An outline's cut corners at the given ends (1 is pad 2's, -1 pad 1's)."""
    return " ".join(line(s * 1.0, y * 1.0, s * 1.3, y * 0.7) for s in ends for y in (1, -1))


SIDES = line(-1.3, -1, 1.3, -1) + line(-1.3, 1, 1.3, 1)    # an outline's long sides


def board(tmp_path, *parts, name="b"):
    pcb = tmp_path / f"{name}.kicad_pcb"
    pcb.write_text('(kicad_pcb (version 20241229) (generator "t")\n'
                   '(layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n'
                   + "\n".join(parts) + ")\n", encoding="utf-8")
    return pcb


def _run(tmp_path, *parts):
    """The report, with the two facts it leaves out when empty put back."""
    return {"not_judged": [], "nothing_to_judge": None,
            **cip.run(["--pcb", str(board(tmp_path, *parts))])[0]}


def _found(payload):
    return [(v["severity"], v["kind"], v["refs"], v["shown_pad"])
            for v in payload["violations"]]


REVERSED = [("error", "inductor_reversed", ["L1", "U1"], "1")]
UNMARKED = [("error", "inductor_unmarked", ["L1", "U1"], None)]


@pytest.mark.parametrize("silk,want", [
    pytest.param(dot(END), [], id="dot"),
    pytest.param(dot(-END), REVERSED, id="dot, wrong end"),
    pytest.param(SIDES + dot(0.4, 0.3), [], id="dot on the body"),
    pytest.param(line(1.4, -1, 1.4, 1), [], id="bar"),
    pytest.param(line(-1.4, -1, -1.4, 1), REVERSED, id="bar, wrong end"),
    pytest.param(SIDES + cuts(1), [], id="cut corners"),
    pytest.param(SIDES + cuts(-1), REVERSED, id="cut corners, wrong end"),
    pytest.param(SIDES + cuts(1, -1) + dot(END), [], id="corners cut all round, and a dot"),
    pytest.param("", UNMARKED, id="nothing"),
    pytest.param(SIDES, UNMARKED, id="outline"),
    pytest.param(SIDES + cuts(1, -1), UNMARKED, id="corners cut all round"),
    pytest.param(dot(END) + dot(-END), UNMARKED, id="a dot at each end"),
    pytest.param(dot(END, 0.6) + dot(-END, -0.6), UNMARKED, id="a dot at each end, crosswise"),
    pytest.param(dot(0.0, 1.2), UNMARKED, id="a dot halfway")])
def test_the_mark_has_to_be_at_the_output_end(tmp_path, silk, want):
    p = _run(tmp_path, chip(), coil(silk))
    assert _found(p) == want
    fact, = p["coils"]
    assert (fact["ref"], fact["chip"], fact["pin"]) == ("L1", "U1", "VREG_LX")
    assert (fact["switch_pad"], fact["mark_pad"]) == ("1", "2")
    assert fact["shown_pad"] == (want[0][3] if want else "2")
    assert p["not_judged"] == [] and p["nothing_to_judge"] is None


def test_a_coil_wired_the_other_way_round_wants_its_mark_at_pad_1(tmp_path):
    parts = chip(), coil(dot(END), nets=(OUT, LX))
    v, = _run(tmp_path, *parts)["violations"]
    assert (v["kind"], v["mark_pad"], v["shown_pad"]) == ("inductor_reversed", "1", "2")
    assert _found(_run(tmp_path, chip(), coil(dot(-END), nets=(OUT, LX)))) == []


def test_the_finding_says_where_the_mark_goes_and_who_says_so(tmp_path):
    p = _run(tmp_path, chip(), coil(dot(-END), rot=90))
    v, = p["violations"]
    # turned 90, pad 2 is the upper one
    assert v["pos"] == [20, 9.2] and v["layer"] == "F.SilkS"
    assert "the coil's mark at pad 2, the end away from VREG_LX" in v["msg"]
    assert "the silkscreen marks pad 1" in v["msg"] and "RP2350 datasheet" in v["msg"]
    v, = _run(tmp_path, chip(), coil())["violations"]
    assert "the silkscreen doesn't say which end is which" in v["msg"]


@pytest.mark.parametrize("rot", [0, 45, 90, 180, 270])
def test_a_turned_coil_reads_the_same(tmp_path, rot):
    assert _found(_run(tmp_path, chip(), coil(dot(END), rot=rot))) == []
    assert _found(_run(tmp_path, chip(), coil(dot(-END), rot=rot))) == REVERSED


def test_a_coil_on_the_bottom_is_read_off_the_bottom_silk(tmp_path):
    def run(x, layer):
        return _run(tmp_path, chip(), coil(dot(x, layer=layer), side="B.Cu"))
    assert _found(run(END, "B.SilkS")) == []
    v, = run(-END, "B.SilkS")["violations"]
    assert (v["kind"], v["layer"]) == ("inductor_reversed", "B.SilkS")
    # a dot on the far side of the board marks nothing
    assert _found(run(END, "F.SilkS")) == UNMARKED


def test_a_mark_drawn_on_the_board_itself_counts(tmp_path):
    assert _found(_run(tmp_path, chip(), coil(), dot(20 + END, 10, head="gr"))) == []
    assert _found(_run(tmp_path, chip(), coil(), dot(20 - END, 10, head="gr"))) == REVERSED


def test_a_mark_between_two_parts_is_nobodys(tmp_path):
    near = _part("C1", "10uF", (23, 10), [("1", "", OUT, -0.8), ("2", "", "GND", 0.8)])
    p = _run(tmp_path, chip(), coil(), near, dot(20 + END, 10, head="gr"))
    assert p["violations"] == [] and p["coils"] == []
    left, = p["not_judged"]
    assert (left["chip"], left["ref"]) == ("U1", "L1")
    assert "also sits by another part" in left["why"] and "at pad 2" in left["why"]
    assert p["nothing_to_judge"] == "the coil could not be judged"
    # the footprint's own mark settles it
    assert _found(_run(tmp_path, chip(), coil(dot(-END)), near,
                       dot(20 + END, 10, head="gr"))) == REVERSED


# ------------------------------------------- which coil it is

@pytest.mark.parametrize("kw", [
    {"pads": (("48", "VREG_LX", LX),)}, {"pads": (("48", "VREG_LX_48", LX),)},
    {"value": "rp2350a"}, {"value": "RP2350B0A4"}, {"net": 5}])
def test_the_switching_pin_is_found_by_its_name(tmp_path, kw):
    p = _run(tmp_path, chip(**kw), coil(dot(-END), net=kw.get("net")))
    assert _found(p) == REVERSED


@pytest.mark.parametrize("pins,switch", [(60, 48), (80, 63)])
@pytest.mark.parametrize("extra", [0, 1, 4])
def test_without_pin_names_the_package_says_which_pin(tmp_path, pins, switch, extra):
    pads = [(str(n), "", LX if n == switch else f"/N{n}") for n in range(1, pins + extra + 1)]
    assert _found(_run(tmp_path, chip(pads), coil(dot(-END)))) == REVERSED


@pytest.mark.parametrize("pads", [
    [(str(n), "", f"/N{n}") for n in range(1, 41)],
    [("1", "VSYS", "/VSYS"), ("48", "GPIO47", LX)]])
def test_a_module_with_its_own_coil_is_not_judged(tmp_path, pads):
    p = _run(tmp_path, chip(pads), coil(dot(-END)))
    assert p["violations"] == [] and p["coils"] == []
    left, = p["not_judged"]
    assert left["chip"] == "U1" and left["ref"] is None
    assert left["why"].startswith("no VREG_LX pin found on U1")


@pytest.mark.parametrize("parts,why", [
    ([_part("FB1", "600R", (20, 10), [("1", "", LX, -0.8), ("2", "", OUT, 0.8)])],
     "no L part sits on U1's VREG_LX net (/VREG_LX)"),
    ([coil(attr="smd dnp")], "no L part sits on U1's VREG_LX net (/VREG_LX)"),
    ([coil(nets=(LX, LX))], "L1 has 2 pads, 2 of them on U1's VREG_LX net"),
    ([_part("L1", "3.3uH", (20, 10), [("1", "", LX, -1), ("2", "", OUT, 0), ("3", "", "GND", 1)])],
     "L1 has 3 pads, 1 of them on U1's VREG_LX net")])
def test_a_coil_that_cannot_be_told_is_listed_with_why(tmp_path, parts, why):
    p = _run(tmp_path, chip(), *parts)
    assert p["violations"] == [] and p["coils"] == []
    assert [n["why"][:len(why)] for n in p["not_judged"]] == [why]


@pytest.mark.parametrize("parts", [
    pytest.param([chip([("48", "VREG_LX", "unconnected-(U1-VREG_LX-Pad48)")]), coil()],
                 id="regulator not used"),
    pytest.param([chip(attr="smd dnp"), coil()], id="chip left off"),
    pytest.param([chip(value="RP2040"), coil()], id="another chip"),
    pytest.param([chip(value="RP2040"), coil(), '(gr_text "was RP2350" (at 0 0) (layer "F.SilkS"))'],
                 id="named in a note only")])
def test_a_board_with_no_such_coil_has_nothing_to_judge(tmp_path, parts):
    p = _run(tmp_path, *parts)
    assert p["violations"] == p["coils"] == p["not_judged"] == []
    assert p["nothing_to_judge"] == cip.NONE_HERE


def test_only_the_coil_on_the_switching_pin_is_judged(tmp_path):
    other = coil(ref="L2", nets=("/SW", "/5V"), at=(40, 10))
    p = _run(tmp_path, chip(), coil(dot(END)), other)
    assert p["violations"] == [] and [c["ref"] for c in p["coils"]] == ["L1"]


def test_a_board_without_such_a_chip_is_not_parsed(tmp_path, monkeypatch):
    def loads(_text):
        raise AssertionError("parsed")
    monkeypatch.setattr(cip.sexpdata, "loads", loads)
    p = _run(tmp_path, chip(value="STM32G431"), coil())
    assert p["nothing_to_judge"] == cip.NONE_HERE


def test_exit_codes(tmp_path, capsys):
    good, bad = (board(tmp_path, chip(), coil(dot(x)), name=n)
                 for x, n in ((END, "good"), (-END, "bad")))
    assert cip.main(["--pcb", str(good)]) == 0
    assert cip.main(["--pcb", str(bad)]) == 1
    assert cip.main(["--pcb", str(tmp_path / "none.kicad_pcb")]) == 2


# ------------------------------------------- the table and the planted faults

def test_the_table_is_complete():
    for r in cv.one_way_rows():
        assert set(r) == {"match", "mpn", "pin", "pins", "mark_end", "part",
                          "source", "cite", "verified"}
        assert r["mark_end"] in ("output", "switch") and r["verified"] is True
        assert re.search(r"p\. \d", r["cite"]) and r["source"] and r["part"]
        assert all(re.search(r["match"], m.strip(), re.I) for m in r["mpn"].split(","))
        assert r["pins"] and all(isinstance(n, int) and n <= size
                                 for size, n in r["pins"].items())


def test_a_row_can_want_the_mark_at_the_switching_end(tmp_path, monkeypatch):
    row = {**cv.one_way_rows()[0], "mark_end": "switch"}
    monkeypatch.setattr(cv, "one_way_rows", lambda: (row,))
    assert _found(_run(tmp_path, chip(), coil(dot(-END)))) == []
    v, = _run(tmp_path, chip(), coil(dot(END)))["violations"]
    assert "the coil's mark at pad 1, the end on VREG_LX" in v["msg"]


@pytest.mark.parametrize("kind", ["inductor_reversed", "inductor_unmarked"])
def test_the_planted_faults(kind):
    mutant = GOLDEN / "mutants" / kind.replace("inductor", "coil").replace("_", "-")
    v, = cip.run(["--pcb", str(mutant / "blinky2.kicad_pcb")])[0]["violations"]
    assert (v["kind"], v["refs"]) == (kind, ["L1", "U3"])
    assert cluster_violations.FIXER_HINTS[kind] == "silk"


def test_the_board_they_are_planted_in_has_nothing_to_judge():
    p = cip.run(["--pcb", str(BLINKY2)])[0]
    assert p["violations"] == [] and p["nothing_to_judge"] == cip.NONE_HERE
