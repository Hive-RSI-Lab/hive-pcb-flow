"""check_iron_room (DFA-28, dfm family `iron_room`): pads of two parts too close
for a soldering iron, on a board or a part soldered by hand.

Boards are 0603 chips (test_tombstone._chip): pads 0.8 x 0.95 mm at x -0.75 and
+0.75, so two chips on one row, centres D apart, have D - 2.3 mm between the
nearest pads. HDR is a 2-pin through-hole part, pads 1.6 mm round, one above
the other. ROOM_MM is 1.27.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS / "lib"), str(REPO / "tests"),
                str(REPO / "tests/golden/mutations")]
import check_iron_room as ir  # noqa: E402
import checklib  # noqa: E402
import dfm_check  # noqa: E402
import geom  # noqa: E402
import mutlib  # noqa: E402
import pads_hidden_under_a_coil  # noqa: E402
from pads_hidden_under_a_coil import coil  # noqa: E402
from test_tombstone import _chip, _pcb  # noqa: E402

HAND = {"requirements.md": "- Hand-soldered: keep room for an iron.\n"}


def _hdr(ref, x, y, layer="F.Cu"):
    pads = "".join(
        f'    (pad "{n}" thru_hole circle (at 0 {dy}) (size 1.6 1.6) '
        f'(drill 1.0) (layers "*.Cu" "*.Mask") (net "N{n}"))\n'
        for n, dy in ((1, 0), (2, 2.54)))
    return (f'  (footprint "t:HDR" (at {x} {y}) (layer "{layer}") '
            f'(attr through_hole)\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'{pads}  )\n')


def _row(gap):
    return _chip("C1", 10, 10) + _chip("C2", 12.3 + gap, 10)


def _check(tmp_path, body, docs=HAND, **classes):
    bg = geom.load_board(_pcb(tmp_path, body))
    cl = {r: classes.get(r, "smt_placed") for r in bg.footprints}
    return ir.check(bg, cl, docs)


@pytest.mark.parametrize("gap, found", [(0.4, 1), (1.26, 1), (1.27, 0), (2, 0)])
def test_the_limit(tmp_path, gap, found):
    vs, facts = _check(tmp_path, _row(gap))
    assert len(vs) == facts["iron_room"]["pairs"] == found
    if found:
        v = vs[0]
        assert (v["kind"], v["severity"]) == ("dfm_iron_room", "warning")
        assert v["refs"] == ["C1", "C2"]
        assert v["gap_mm"] == pytest.approx(gap, abs=0.006)
        assert "keep room for an iron" in v["msg"]


def test_a_machine_built_board_is_left_alone(tmp_path):
    for docs in ({}, {"requirements.md": "- Assembly: JLC economy PCBA.\n"}):
        vs, facts = _check(tmp_path, _row(0.3), docs)
        assert vs == [] and facts["iron_room"]["hand_parts"] == 0


def test_a_hand_fitted_part_on_a_machine_built_board(tmp_path):
    """C2 is fitted by hand: its gap to C1 counts, C1's to C3 doesn't."""
    body = _row(0.5) + _chip("C3", 10 - 2.3 - 0.5, 10)
    vs, _ = _check(tmp_path, body, {}, C2="hand_install")
    assert [sorted(v["refs"]) for v in vs] == [["C1", "C2"]]
    assert "soldered by hand: C2" in vs[0]["msg"]


def test_a_part_with_several_neighbours_is_one_finding(tmp_path):
    body = _row(0.5) + _chip("C3", 10 - 2.3 - 0.4, 10)
    vs, facts = _check(tmp_path, body)
    assert [v["refs"] for v in vs] == [["C1", "C2", "C3"]]
    assert "to C3 (0.40 mm), C2 (0.50 mm)" in vs[0]["msg"]     # nearest first
    assert facts["iron_room"]["pairs"] == 2
    assert [i["msg"] for i in vs[0]["items"]] == [
        "C1 pad 1 to C3 pad 2: 0.40 mm", "C1 pad 2 to C2 pad 1: 0.50 mm"]


def test_a_part_that_is_not_fitted_is_left_out(tmp_path):
    body = _chip("C1", 10, 10) + _chip("C2", 12.8, 10, dnp=True)
    assert _check(tmp_path, body)[0] == []
    assert _check(tmp_path, _row(0.5), C2="dnp")[0] == []


def test_a_through_hole_pin_is_soldered_from_the_far_side(tmp_path):
    """C1's right pad ends at x 11.15. J1's pins start at 11.65: 0.5 mm. The
    iron meets both only with J1 on the back, its pins coming up to C1."""
    chip = _chip("C1", 10, 10)
    assert _check(tmp_path, chip + _hdr("J1", 12.45, 10))[0] == []
    vs, _ = _check(tmp_path, chip + _hdr("J1", 12.45, 10, layer="B.Cu"))
    assert [v["refs"] for v in vs] == [["C1", "J1"]]
    assert vs[0]["layer"] == "F.Cu"


def test_two_through_hole_parts_are_not_judged(tmp_path):
    body = _hdr("J1", 10, 10) + _hdr("J2", 12.1, 10)
    assert _check(tmp_path, body)[0] == []


@pytest.mark.parametrize("text", [
    "- Hand-soldered: keep room for an iron.",
    "Hand-assembled; nothing here needs a stencil.",
    "Bare boards from JLC, hand-assembled: top side only",
    "| Method | **hand-solder / bench build of 5.** NOT JLC PCBA. |",
    "Assembly: by hand",
    "The prototype is\nassembled by hand.",
])
def test_papers_that_say_the_board_is_built_by_hand(text):
    assert ir.built_by_hand({"requirements.md": text})


@pytest.mark.parametrize("text", [
    "- hand-solderable package preferred",
    "- The two headers are hand-soldered by the owner.",
    "- J1 and J2 on the boards are hand-soldered.",
    "- Boards are hand-soldered after SMT where a part was missed.",
    "Method: hand-solder, post-PCBA",
    "Assembly: JLC PCBA, otherwise by hand",
    "- Boards may be hand-assembled.",
    "- (b) Hand assembly.",
    "Is the board hand-soldered?",
    "- No hand-soldered parts.",
    "- The board is not hand-soldered.",
    "Assembly: hand or JLC, undecided",
    "- Boards are hand-soldered or wave soldered.",
    "## Hand assembly notes",
    "- Through-hole parts are hand-soldered.",
])
def test_papers_that_do_not(text):
    assert ir.built_by_hand({"requirements.md": text}) is None


def test_the_link_for_the_limit_is_in_the_check():
    assert ir.ROOM_FROM in ir.__doc__
    assert ir.ROOM_MM == pytest.approx(50 * 0.0254)


def test_cli(tmp_path):
    pcb = _pcb(tmp_path, _row(0.5))
    rep, _ = ir.run(["--pcb", str(pcb)])
    assert rep["status"] == "pass" and "built by hand" in rep["nothing_to_judge"]
    rep, _ = ir.run(["--pcb", str(pcb), "--hand-built"])
    assert [v["kind"] for v in rep["violations"]] == [ir.KIND]
    (tmp_path / "requirements.md").write_text(HAND["requirements.md"])
    rep, _ = ir.run(["--pcb", str(pcb)])
    assert rep["status"] == "violations"
    with pytest.raises(checklib.CheckError):
        ir.run(["--pcb", str(tmp_path / "none.kicad_pcb")])


def test_dfm_check_runs_and_skips_it(tmp_path):
    import kc
    try:
        kc.resolve_cli()
    except Exception:
        pytest.skip("no kicad-cli")
    assert dfm_check.DFM_FAMILIES["iron_room"] == ir.KINDS
    pcb = _pcb(tmp_path, _row(0.5))
    (tmp_path / "requirements.md").write_text(HAND["requirements.md"])
    skip = ("netlist", "zone_fill")
    rep = dfm_check.run(pcb, polarity=False, skip=skip)
    assert [v["check"] for v in rep["violations"]
            if v["kind"] == ir.KIND] == ["dfm"]
    assert "iron_room" in rep["coverage"]["ran"]
    # either of the two families that read the papers can be skipped alone
    for off in ("iron_room", "tht_solder"):
        rep = dfm_check.run(pcb, polarity=False, skip=(*skip, off))
        assert off not in rep["coverage"]["ran"]
        assert (ir.KIND in {v["kind"] for v in rep["violations"]}) \
            == (off == "tht_solder")


def _coil(tmp_path, docs=HAND, cls="smt_placed", **how):
    return [v for v in _check(tmp_path, coil(at=(10, 10), **how), docs,
                              L90=cls)[0] if v["kind"] == ir.HIDDEN]


@pytest.mark.parametrize("show, found", [
    (-0.2, 1), (0, 1), (0.1, 1), (0.19, 1), (0.2, 0), (0.6, 0)])
def test_pads_that_end_under_the_part(tmp_path, show, found):
    vs = _coil(tmp_path, show=show)
    assert len(vs) == found
    if found:
        v = vs[0]
        assert (v["severity"], v["refs"], v["shows_mm"]) == (
            "warning", ["L90"], max(show, 0))
        assert ("shows nothing" in v["msg"]) == (show <= 0)
        assert "keep room for an iron" in v["msg"]


def test_a_pad_wider_than_the_part_can_be_heated(tmp_path):
    assert _coil(tmp_path, wide=2.9) == []
    assert len(_coil(tmp_path, wide=2.8)) == 1


def test_an_oven_pad_is_fine_for_an_oven(tmp_path):
    assert _coil(tmp_path, {}) == []
    (v,) = _coil(tmp_path, {}, "hand_install", layer="B.Cu")
    assert "L90 is soldered by hand" in v["msg"] and v["layer"] == "B.Cu"


def test_a_part_with_no_body_drawn_is_listed(tmp_path):
    vs, facts = _check(tmp_path, _chip("C1", 10, 10))
    assert vs == [] and facts["iron_room"]["no_body_drawn"] == ["C1"]


def test_an_open_frame_round_the_pads_is_no_body(tmp_path):
    """As a shop's own footprints have it on the Fab layer: four corners."""
    body = coil(at=(10, 10), show=-0.1)
    lines = "".join(
        f'(fp_line (start {x} -1.5) (end {x} -1) (layer "F.Fab")) '
        f'(fp_line (start {x} 1) (end {x} 1.5) (layer "F.Fab")) '
        for x in (-2, 2))
    i = body.index("(fp_rect")
    body = body[:i] + lines + body[body.index("\n", i):]
    vs, facts = _check(tmp_path, body)
    assert vs == [] and facts["iron_room"]["no_body_drawn"] == ["L90"]


def test_the_planted_coil_is_found(tmp_path):
    text, how = pads_hidden_under_a_coil.surgery(mutlib.load_golden("blinky2"))
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(text, encoding="utf-8")
    (tmp_path / "requirements.md").write_text(
        how["sidecars"]["requirements.md"], encoding="utf-8")
    skip = [f for f in dfm_check.DFM_FAMILIES if f != "iron_room"]
    got = [v for v in dfm_check.run(pcb, skip=skip)["violations"]
           if v.get("kind") == ir.HIDDEN]
    assert [v["refs"] for v in got] == [["L90"]]
