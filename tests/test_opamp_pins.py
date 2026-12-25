"""KiCad's own op-amp symbols name the pins of every amplifier + and - and
leave the output's name empty (#2233). fixtures/opamps/kicad10.net is KiCad
10.0.8's export of three of them: U1 LM358 (a follower and a gain of 2), U2
MCP6001 (a follower into 2.2 nF) and U3 LM324 (four followers)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import check_cap_load as ccl  # noqa: E402
import signal_limits  # noqa: E402
import sim_blocks  # noqa: E402
import sim_board  # noqa: E402

NET = REPO / "tests" / "fixtures" / "opamps" / "kicad10.net"
PCB = REPO / "tests" / "golden" / "usbbuck4" / "usbbuck4.kicad_pcb"


def _part(pins: dict, units=()) -> dict:
    """pins {number: function}; '' is an unnamed output, V+ a supply."""
    return {"units": list(units), "pins": {
        n: {"net": f"/N{n}", "fn": [f] if f else [],
            "type": "output" if not f else
            "power_in" if f.startswith("V") else "input"}
        for n, f in pins.items()}}


def _trios(c) -> list[tuple]:
    return [(u["unit"], u["inp"], u["inn"], u["out"])
            for u in signal_limits.amp_unit_pins(c)]


def test_kicads_own_symbols_are_read_from_a_real_export():
    comps = sim_board.load_board(NET)["comps"]
    assert _trios(comps["U1"]) == [("A", "3", "2", "1"), ("B", "5", "6", "7")]
    assert _trios(comps["U2"]) == [("", "3", "4", "1")]
    assert [t[3] for t in _trios(comps["U3"])] == ["1", "7", "8", "14"]


DUAL_10 = {"1": "-", "2": "+", "3": "V-", "6": "+", "7": "-", "8": "",
           "9": "V+", "10": ""}


def test_a_dual_off_the_standard_pins_is_paired_by_the_symbols_units():
    # the ADA4691-2's numbers: pin 1 is unit A's - input, not its output
    units = [("A", ["2", "1", "10"]), ("B", ["6", "7", "8"]),
             ("C", ["3", "9"])]
    assert _trios(_part(DUAL_10, units)) == [("A", "2", "1", "10"),
                                             ("B", "6", "7", "8")]
    # with no units in the netlist nothing says which output is whose
    assert _trios(_part(DUAL_10)) == []


@pytest.mark.parametrize("pad", [{}, {"9": "V-"}])
def test_a_standard_dual_is_paired_by_number_without_units(pad):
    c = _part({"1": "", "2": "-", "3": "+", "4": "V-", "5": "+", "6": "-",
               "7": "", "8": "V+", **pad})
    assert _trios(c) == [("A", "3", "2", "1"), ("B", "5", "6", "7")]


def _find(comps_edit=None):
    board = sim_board.load_board(NET)
    if comps_edit:
        comps_edit(board["comps"])
    bd = sim_blocks.Board(board, {}, None, {})
    skipped: list = []
    store = sim_blocks.ModelStore({}, fetch=False)
    return sim_blocks.find_stages(bd, skipped, store, []), skipped


def test_an_op_amp_that_is_not_judged_is_listed_as_skipped():
    """No row and no vendor model, or pins nobody could pair: each says so,
    so the coverage can't read 1.0 over them."""
    stages, skipped = _find()
    got = {s.rstrip("ABCD") for s in (x["ref"] for x in stages + skipped)}
    assert got == {"U1", "U2", "U3"}
    assert any(s["ref"] == "U2" and "no GBW" in s["why"] for s in skipped)

    def no_outputs(comps):
        for p in comps["U2"]["pins"].values():
            p["type"] = "passive"
    _, skipped = _find(no_outputs)
    assert [s["why"] for s in skipped if s["ref"] == "U2"] == [
        "MCP6001: no output pin found that goes with its + and - inputs, "
        "so none of its stages was judged"]


def test_the_cable_check_reads_an_unnamed_output_with_its_own_feedback():
    viols, seen = ccl.check(PCB, NET)
    assert seen["opamps"] == ["U1", "U2", "U3"]
    assert [(v["kind"], v["refs"]) for v in viols] == [
        ("cap_load_unknown", ["C1", "U2"])]
    assert "U2.1 (output) drives 2.2 nF" in viols[0]["msg"]
    board = ccl.Board(ccl.parse_netlist(NET))
    # unit A follows on pin 2; unit B's gain of 2 is not read off pin 2
    assert ccl.noise_gain(board, "U1", "", "/OUT1", "1")[1] == "follower"
    ng, how, _ = ccl.noise_gain(board, "U1", "", "/OUT2", "7")
    assert ng == pytest.approx(2.0) and how == "1 + R1/R2"


def test_a_comparator_from_kicads_library_is_not_an_op_amp():
    parsed = ccl.parse_netlist(NET)
    parsed["components"]["U2"].update(value="TLV3501AIDBV",
                                      libsource=("Comparator", "TLV3501AIDBV"))
    found = [r for r, _ in ccl.opamps(ccl.Board(parsed), ccl.load_table())]
    assert found == ["U1", "U3"]
