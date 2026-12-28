"""Connector mating check (lib/matinglib.py, check_mating.py, the place gate's
"mating" family).

Each synthetic case builds its own board and asserts both the connector or
part that is flagged and the one that is not. The two real-board cases are
the owner's: PCB-0021-A lipo-boost J4 (USB-A, mouth into the board toward L1)
and PCB-0018-A bldc-motor-driver J701/J702 (mouths into the board, backs at
the edge), read from trimmed copies frozen before and after each fix under
tests/fixtures/mating/ (README there), never from the live boards repo. The
golden corpus's planted fault (usb-faces-inward) is checked here too, and
PCB-0023-A's edge-launch SMAs, whose 3D models face into the board, are read
from the boards repo through tests/_boards.py (skipped when it is absent).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_mating  # noqa: E402
import matinglib  # noqa: E402
import place_metrics  # noqa: E402
import placelib  # noqa: E402
import yaml  # noqa: E402
from _boards import real_board  # noqa: E402

FIXTURES = REPO / "tests" / "fixtures" / "mating"
GOLDEN = REPO / "tests" / "golden"


def _pad(num, x, y, w, h, kind="smd rect", layers='"F.Cu"'):
    return (f'    (pad "{num}" {kind} (at {x} {y}) (size {w} {h})'
            f' (layers {layers}))\n')


def _fp(ref, fpid, x, y, angle=0.0, pads="", cy=(-1.0, -1.0, 1.0, 1.0),
        layer="F.Cu", extra=""):
    crt = "F.CrtYd" if layer == "F.Cu" else "B.CrtYd"
    at = f"(at {x} {y} {angle})" if angle else f"(at {x} {y})"
    return (f'  (footprint "t:{fpid}" (layer "{layer}")\n    {at}\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n'
            f'    (attr smd)\n'
            f'    (fp_rect (start {cy[0]} {cy[1]}) (end {cy[2]} {cy[3]})'
            f' (stroke (width 0.05)) (fill no) (layer "{crt}"))\n'
            f'{pads}{extra})\n')


def _board(tmp_path, body, w=30.0, h=20.0) -> Path:
    p = tmp_path / "b.kicad_pcb"
    p.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end {w} {h}) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
""", encoding="utf-8")
    return p


# A USB-C-like receptacle: the contact row at the back (local y = -2), two
# shell tabs further forward, body reaching to y = +4 - the mouth is +y.
USBC_PADS = "".join(_pad(str(i + 1), -1.5 + 0.5 * i, -2.0, 0.3, 1.0)
                    for i in range(7)) + \
    _pad("S1", -4.0, 1.0, 1.2, 1.8) + _pad("S2", 4.0, 1.0, 1.2, 1.8)
USBC_CY = (-4.5, -3.0, 4.5, 4.0)


def usbc(ref, x, y, angle=0.0):
    return _fp(ref, "USB-C_TEST", x, y, angle, USBC_PADS, USBC_CY)


def small(ref, x, y, fpid="R0603_H0.5", layer="F.Cu"):
    return _fp(ref, fpid, x, y, pads=_pad("1", -0.5, 0, 0.5, 0.5)
               + _pad("2", 0.5, 0, 0.5, 0.5), layer=layer)


def _run(pcb):
    return matinglib.violations(placelib.PlaceModel(pcb), pcb)


def test_family_table_matches_and_skips():
    assert matinglib.family_of("aiee:USB-A-TH_U-A-24DD-Y-13")["family"] == "usb_a"
    assert matinglib.family_of(
        "aiee:CONN-SMD_SH-SM08B-GHS-TB")["family"] == "wire_to_board_side"
    assert matinglib.family_of("x:FPC-SMD_24P-P0.50")["family"] == "fpc_ffc"
    assert matinglib.family_of("aiee:HDR-TH_4P-P2.54-V-M")["entry"] == "vertical"
    # top-entry wire headers whose names carry no "vertical" word
    for name in ("lib:CONN-TH_47053-1000",
                 "lib:CONN-TH_3P-P2.50_A2501WV2-3P",
                 "lib:CONN-SMD_53398-0271", "lib:CONN-TH_530470210"):
        fam = matinglib.family_of(name)
        assert (fam["family"], fam["entry"]) == ("wire_to_board_top", "vertical")
    assert matinglib.family_of("lib:CONN-TH_147053-1000") is None
    # PicoBlade side entry, by number alone (#2000)
    for name in ("lib:CONN-SMD_53261-0271", "lib:CONN-TH_530480210"):
        fam = matinglib.family_of(name)
        assert (fam["family"], fam["entry"]) == ("wire_to_board_side",
                                                 "horizontal")
    assert matinglib.family_of("lib:CONN-SMD_153398-0271") is None
    # the DO-214AC diode package is called SMA too - not a connector
    assert matinglib.family_of("aiee:SMA_L4.3-W2.6-LS5.2-RD") is None
    assert matinglib.family_of("aiee:CONN-TH_P5.08_NOSUCH-5.08-2P") is None
    # BAT Wireless KE = "PCB-end" edge launch (PCB-0023-A), KWE = right
    # angle; both enter parallel to the board. Plain SMA-SMD is vertical.
    for name in ("aiee:SMA-SMD_BWSMA-KE-P001", "aiee:SMA-TH_BWSMA-KWE-Z001"):
        assert matinglib.family_of(name)["family"] == "sma_edge", name
    assert matinglib.family_of("aiee:SMA-SMD_BWSMA-KHD-P001")["family"] \
        == "sma_vertical"
    # #428: KE-Z001 (C496549) is the vertical THT jack, KE-P001 the edge one
    for name in ("rfkit:SMA-TH_BWSMA-KE-Z001", "x:BWSMA-KE-Z001",
                 "x:SMA-TH_5P-L6.5-W6.5-H9.8"):
        assert matinglib.family_of(name)["family"] == "sma_vertical", name
    assert matinglib.family_of("x:BWSMA-KE-P001")["family"] == "sma_edge"
    assert matinglib.family_of("x:BWSMA-KE")["family"] == "sma_edge"


def test_mouth_read_from_pad_layout_and_rotation(tmp_path):
    pcb = _board(tmp_path, usbc("J1", 15, 17) + usbc("J2", 26, 10, 90))
    m = placelib.PlaceModel(pcb)
    assert matinglib.mouth_local(m.footprints["J1"]) == "+y"
    _, facts = matinglib.violations(m, pcb)
    by = {f["ref"]: f for f in facts}
    assert by["J1"]["mouth"] == "+y"
    # angle 90 turns local +y to board +x (abs = pos + R(-angle).local)
    assert by["J2"]["mouth"] == "+x"


def test_mouth_at_edge_passes_and_faces_inward_fails(tmp_path):
    # J1: mouth (+y) over the bottom edge. J2: back at the top edge, mouth
    # down into 11 mm of board.
    pcb = _board(tmp_path, usbc("J1", 8, 17) + usbc("J2", 22, 4.5))
    vs, facts = _run(pcb)
    assert not [v for v in vs if "J1" in v["refs"]]
    inward = [v for v in vs if v["kind"] == "mating_faces_inward"]
    assert [v["refs"] for v in inward] == [["J2"]]
    assert inward[0]["nearest_edge"] == "-y" and inward[0]["mouth"] == "+y"


def test_mouth_inset_beyond_tolerance(tmp_path):
    # front of the courtyard at y = 18: 2 mm inside the bottom edge (> 1.0)
    pcb = _board(tmp_path, usbc("J1", 8, 14) + usbc("J2", 22, 16.5))
    vs, _ = _run(pcb)
    assert [v["refs"] for v in vs if v["kind"] == "mating_mouth_inset"] \
        == [["J1"]]  # J2's front sits 0.5 mm over the edge: fine
    assert not [v for v in vs if "J2" in v["refs"]]
    # J1 gets the error, not the #1615 warning as well
    assert not [v for v in vs if v["kind"] == "mating_mouth_recessed"]


def test_usb_mouth_recessed_warns_past_0p2(tmp_path):
    # #1615: courtyard fronts 0.1 mm (J1) and 0.46 mm (J2) inside the bottom
    # edge at y = 20. J1 is near flush; J2 passed on main and now warns.
    pcb = _board(tmp_path, usbc("J1", 8, 15.9) + usbc("J2", 22, 15.54))
    vs, facts = _run(pcb)
    by = {f["ref"]: f for f in facts}
    assert by["J1"]["gap_mm"] == pytest.approx(0.1, abs=0.01)
    assert by["J2"]["gap_mm"] == pytest.approx(0.46, abs=0.01)
    rec = [v for v in vs if v["kind"] == "mating_mouth_recessed"]
    assert [v["refs"] for v in rec] == [["J2"]]
    assert rec[0]["severity"] == "warning" and rec[0]["mouth"] == "+y"
    assert rec[0]["gap_mm"] == pytest.approx(0.46, abs=0.01)
    assert not [v for v in vs if v["severity"] == "error"]
    # a placement fault: the place score counts it
    assert [v["kind"] for v in place_metrics.illegal(vs)] \
        == ["mating_mouth_recessed"]


# A barrel jack: three pads at the back (local y = -4), body reaching to
# y = +6, 9 mm wide - the mouth is +y.
def jack(ref, x, y, angle=0.0, layer="F.Cu"):
    return _fp(ref, "BarrelJack_TEST", x, y, angle, "".join(
        _pad(str(i + 1), 3.0 * (i - 1), -4.0, 1.5, 1.5) for i in range(3)),
        (-4.5, -5.0, 4.5, 6.0), layer)


def _collide(pcb):
    vs, _ = _run(pcb)
    return [v for v in vs if v["kind"] == "mating_plugs_collide"]


def test_two_jacks_too_close_for_two_plugs(tmp_path):
    # bottom edge at y = 20: J1 and J2 12.2 mm apart, J3 14.3 mm past J2
    pcb = _board(tmp_path, jack("J1", 10, 14) + jack("J2", 22.2, 14)
                 + jack("J3", 36.5, 14), w=60)
    got = _collide(pcb)
    assert [v["refs"] for v in got] == [["J1", "J2"]]
    v = got[0]
    assert v["severity"] == "warning" and v["mouth"] == "+y"
    assert v["pitch_mm"] == pytest.approx(12.2, abs=0.01)
    assert v["need_mm"] == pytest.approx(14.2, abs=0.01)
    assert [x["kind"] for x in place_metrics.illegal(got)] \
        == ["mating_plugs_collide"]


def test_plugs_collide_reads_across_a_side_edge(tmp_path):
    # turned 90 degrees both mouths face the right edge, at x = 30
    pcb = _board(tmp_path, jack("J1", 24, 10, 90) + jack("J2", 24, 22, 90),
                 h=40)
    got = _collide(pcb)
    assert [(v["refs"], v["mouth"]) for v in got] == [(["J1", "J2"], "+x")]
    assert got[0]["pitch_mm"] == pytest.approx(12.0, abs=0.01)


def test_plugs_that_never_meet_are_quiet(tmp_path):
    # J1 faces the bottom edge and J2 the top one; J3 is under the board; J4
    # is a USB-C beside J1, a family with no plug width
    pcb = _board(tmp_path, jack("J1", 10, 34) + jack("J2", 20, 6, 180)
                 + jack("J3", 20, 34, layer="B.Cu") + usbc("J4", 18, 36), h=40)
    vs, facts = _run(pcb)
    assert {f["ref"]: f["mouth"] for f in facts} \
        == {"J1": "+y", "J2": "-y", "J3": "+y", "J4": "+y"}
    assert not [v for v in vs if v["kind"] == "mating_plugs_collide"]


def test_mouth_warn_only_on_usb_families():
    t = matinglib.load_table()
    warn = {f["family"]: f.get("mouth_warn_mm") for f in t["families"]}
    assert warn["usb_c"] == 0.2 and warn["usb_micro_mini"] == 0.2
    assert warn["usb_a"] is None and warn["barrel_jack"] is None
    assert "mouth_warn_mm" not in t["defaults"]
    for f in t["families"]:
        if f.get("mouth_warn_mm") is not None:
            assert f["mouth_warn_mm"] < f["mouth_tol_mm"], f["family"]


def test_insertion_zone_blocked_by_part_in_front_only(tmp_path):
    # J1 faces into the board from the top edge; R1 in front of its mouth
    # blocks, R2 off to the side does not, R3 in front but on the back side
    # does not.
    pcb = _board(tmp_path, usbc("J1", 15, 4.5) + small("R1", 15, 14)
                 + small("R2", 3, 14) + small("R3", 16, 16, layer="B.Cu"))
    vs, facts = _run(pcb)
    blocked = [v for v in vs if v["kind"] == "mating_zone_blocked"]
    assert len(blocked) == 1 and blocked[0]["blocked_by"] == ["R1"]


def test_vertical_header_needs_finger_room(tmp_path):
    hdr = "".join(_pad(str(i + 1), 2.54 * i, 0, 1.7, 1.7, "thru_hole circle",
                       '"*.Cu"') for i in range(4))
    body = (_fp("J1", "HDR-TH_4P-P2.54-V-M", 5, 10, pads=hdr,
                cy=(-1.3, -1.3, 8.9, 1.3))
            + small("C1", 8, 13, fpid="CAP_D6.3-H5.4")     # tall, 1.7 mm off
            + small("R1", 10, 13)                           # short, close
            + small("C2", 8, 18, fpid="CAP_D6.3-H5.4")     # tall, far
            + _fp("J2", "HDR-TH_4P-P2.54-V-M", 5, 13, pads=hdr,
                  cy=(-1.3, -1.3, 8.9, 1.3)))              # header beside
    pcb = _board(tmp_path, body)
    vs, facts = _run(pcb)
    blocked = [v for v in vs if v["kind"] == "mating_zone_blocked"]
    assert sorted(v["connector"] for v in blocked) == ["J1", "J2"]
    assert all(v["blocked_by"] == ["C1"] for v in blocked)


def test_symmetric_pads_warn_not_guess(tmp_path):
    pads = _pad("1", -1, 0, 0.6, 0.6) + _pad("2", 1, 0, 0.6, 0.6)
    pcb = _board(tmp_path, _fp("J1", "USB-C_SYM", 15, 10, pads=pads,
                               cy=(-2, -2, 2, 2)))
    vs, _ = _run(pcb)
    assert [(v["kind"], v["severity"]) for v in vs] == [
        ("mating_direction_unknown", "warning")]


def test_place_gate_and_verify_check_carry_it(tmp_path):
    pcb = _board(tmp_path, usbc("J1", 15, 4.5) + usbc("J2", 8, 17))
    payload, _ = place_metrics.run(["--pcb", str(pcb)])
    assert "mating" in payload["coverage"]["failed"]
    assert [f["ref"] for f in payload["metrics"]["mating"]] == ["J1", "J2"]
    rep, _ = check_mating.run(["--pcb", str(pcb)])
    assert rep["status"] == "violations"
    assert {v["connector"] for v in rep["violations"]} == {"J1"}
    assert all(v["source"] == "check_mating" for v in rep["violations"])


# ------------------------------------------ a mate that lies on the board

def fpc(ref, x, y, angle=0.0):
    return _fp(ref, "FPC-SMD_TEST", x, y, angle, USBC_PADS, USBC_CY)


def _mates(*entries):
    return {"mates": [dict(e) for e in entries]}


# J1 at (8, 10) turned 90: mouth +x, courtyard front at x = 12, 11 mm of
# board ahead of it. The display's tail lies from x = 11 to 25.
TAIL = {"ref": "J1", "mate": "onboard_flex", "corridor": [[11, 6, 25, 14]]}


def test_onboard_flex_mate_replaces_the_edge_rule(tmp_path):
    pcb = _board(tmp_path, fpc("J1", 8, 10, 90) + small("R2", 20, 17))
    m = placelib.PlaceModel(pcb)
    vs, _ = matinglib.violations(m, pcb)
    assert {v["kind"] for v in vs} == {"mating_faces_inward"}
    vs, facts = matinglib.violations(m, pcb, _mates(TAIL))
    assert vs == []
    assert facts[0]["mate"] == "onboard_flex" and facts[0]["mouth"] == "+x"


def test_onboard_flex_corridor_blocked_except_by_the_mate(tmp_path):
    # R1 under the tail blocks; DS1 is the display itself; R2 beside the
    # tail and R3 under it on the back side do not
    pcb = _board(tmp_path, fpc("J1", 8, 10, 90) + small("R1", 20, 10)
                 + small("DS1", 24, 12) + small("R2", 20, 17)
                 + small("R3", 16, 10, layer="B.Cu"))
    vs, facts = _run_with(pcb, _mates({**TAIL, "mate_refs": ["DS1"]}))
    assert [(v["kind"], v["blocked_by"]) for v in vs] == [
        ("mating_zone_blocked", ["R1"])]
    assert facts[0]["blocked_by"] == ["R1"]


def test_onboard_flex_corridor_off_the_mouth_is_misaligned(tmp_path):
    # the corridor runs above the socket, never crossing its mouth face
    pcb = _board(tmp_path, fpc("J1", 8, 10, 90))
    vs, _ = _run_with(pcb, _mates({**TAIL, "corridor": [[14, 0, 25, 4]]}))
    assert [v["kind"] for v in vs] == ["mating_mate_misaligned"]
    # facing the other way (mouth -x) with the tail at +x: misaligned too
    pcb = _board(tmp_path, fpc("J1", 8, 10, 270))
    vs, _ = _run_with(pcb, _mates(TAIL))
    assert "mating_mate_misaligned" in [v["kind"] for v in vs]


def test_bad_mates_entries_fail_loud(tmp_path):
    pcb = _board(tmp_path, fpc("J1", 8, 10, 90))
    vs, _ = _run_with(pcb, _mates(
        {**TAIL, "ref": "J9"}, {**TAIL, "mate": "cable"},
        {**TAIL, "corridor": []}))
    bad = [v for v in vs if v["kind"] == "mating_mate_invalid"]
    assert len(bad) == 3 and all(v["severity"] == "error" for v in bad)
    # none of them applied: J1 still falls to the edge rule
    assert "mating_faces_inward" in [v["kind"] for v in vs]


def test_declared_mate_on_an_unlisted_footprint_is_checked(tmp_path):
    pcb = _board(tmp_path, _fp("J1", "HIROSE_FH12_TEST", 8, 10, 90,
                               USBC_PADS, USBC_CY) + small("R1", 20, 10))
    vs, facts = _run_with(pcb, _mates(TAIL))
    assert facts[0]["family"] == "declared"
    assert [v["blocked_by"] for v in vs] == [["R1"]]


def test_gate_and_verify_read_mates_from_constraints(tmp_path):
    import json
    pcb = _board(tmp_path, fpc("J1", 8, 10, 90))
    rep, _ = check_mating.run(["--pcb", str(pcb)])
    assert rep["status"] == "violations"
    (tmp_path / "constraints.json").write_text(
        json.dumps({"placement": _mates(TAIL)}), encoding="utf-8")
    rep, _ = check_mating.run(["--pcb", str(pcb)])
    assert rep["status"] == "pass", rep["violations"]
    payload, _ = place_metrics.run(["--pcb", str(pcb)])
    assert "mating" not in payload["coverage"]["failed"]


def _run_with(pcb, placement):
    return matinglib.violations(placelib.PlaceModel(pcb), pcb, placement)


# ---------------------------------------------------- the owner's two boards

def _frozen(name):
    return _run(FIXTURES / f"{name}.kicad_pcb")


def test_lipo_boost_fails_on_j4_before_its_fix():
    vs, _ = _frozen("lipo_boost_before")
    j4 = {v["kind"]: v for v in vs if v["connector"] == "J4"}
    assert set(j4) == {"mating_faces_inward", "mating_zone_blocked"}
    assert j4["mating_faces_inward"]["nearest_edge"] == "+x"
    assert j4["mating_faces_inward"]["mouth"] == "-x"
    assert j4["mating_zone_blocked"]["blocked_by"] == ["L1"]
    # J2, the battery plug at the bottom edge, mates fine
    assert {v["connector"] for v in vs} == {"J4"}


def test_lipo_boost_passes_once_j4_faces_the_edge():
    vs, facts = _frozen("lipo_boost_after")
    assert vs == []
    j4 = next(f for f in facts if f["ref"] == "J4")
    assert j4["mouth"] == j4["nearest_edge"] == "+x"


def test_bldc_motor_driver_fails_on_j701_and_j702_before_their_fix():
    vs, _ = _frozen("bldc_motor_driver_before")
    inward = {v["connector"]: v for v in vs
              if v["kind"] == "mating_faces_inward"}
    assert set(inward) == {"J701", "J702"}
    for v in inward.values():
        assert v["nearest_edge"] == "-y" and v["mouth"] == "+y"
    blocked = {v["connector"]: v["blocked_by"] for v in vs
               if v["kind"] == "mating_zone_blocked"}
    assert blocked == {"J701": ["F701"], "J702": ["U301"]}
    # J601, the vertical box header beside them, mates fine
    assert not [v for v in vs if v["connector"] == "J601"]


def test_bldc_motor_driver_passes_once_j701_and_j702_face_the_edge():
    vs, facts = _frozen("bldc_motor_driver_after")
    assert vs == []
    for f in facts:
        if f["ref"] in ("J701", "J702"):
            assert f["mouth"] == f["nearest_edge"] == "-y"


# ------------------------------------------------ the golden corpus mutant

def test_golden_usb_faces_inward_mutant_caught():
    m = yaml.safe_load((GOLDEN / "manifest.yaml").read_text(
        encoding="utf-8"))["mutants"]["usb-faces-inward"]
    assert m["check"] == "check_mating"
    rep, _ = check_mating.run(["--pcb", str(
        GOLDEN / "mutants" / "usb-faces-inward" / f"{m['board']}.kicad_pcb")])
    inward = [v for v in rep["violations"] if v["kind"] == m["expect"]["kind"]]
    assert [v["refs"] for v in inward] == [[m["expect"]["ref"]]]
    assert inward[0]["mouth"] == "+x" and inward[0]["nearest_edge"] == "-x"
    # the golden it was made from mates fine
    gold, _ = check_mating.run(["--pcb", str(
        GOLDEN / m["board"] / f"{m['board']}.kicad_pcb")])
    assert gold["status"] == "pass"


# ---------------------------------- the straddle class and the 3D model's way

# An edge-launch SMA like PCB-0023-A's BWSMA-KE-P001: five SMD pads at
# x = 0 (three on F.Cu, two on B.Cu, the legs clamping the board edge), the
# flange and barrel reaching to +x - the mouth is +x.
STRADDLE_PADS = "".join(_pad(str(i), 0, y, 4.8, 1.2)
                        for i, y in ((1, 2.55), (2, -2.55), (5, 0.0))) + \
    "".join(_pad(str(i), 0, y, 4.8, 1.2, layers='"B.Cu"')
            for i, y in ((3, -2.55), (4, 2.55)))
STRADDLE_CY = (-2.65, -3.25, 4.42, 3.25)


def _box_wrl(path, x0, x1, y0, y1, z0, z1):
    """A one-shape VRML box (mm in, VRML units of 2.54 mm out)."""
    pts = ", ".join(f"{x / 2.54} {y / 2.54} {z / 2.54}"
                    for x in (x0, x1) for y in (y0, y1) for z in (z0, z1))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#VRML V2.0 utf8\nShape { geometry IndexedFaceSet {"
                    f" coord Coordinate {{ point [ {pts} ] }} }} }}\n",
                    encoding="utf-8")
    return path


def _sma(ref, fpid, x, y, angle=0.0, model=None, rot=(0, 0, 0)):
    extra = ""
    if model is not None:
        extra = (f'    (model "{model}" (offset (xyz 0 0 0))'
                 f' (scale (xyz 1 1 1))'
                 f' (rotate (xyz {rot[0]} {rot[1]} {rot[2]})))\n')
    return _fp(ref, fpid, x, y, angle, STRADDLE_PADS, STRADDLE_CY,
               extra=extra)


def test_pads_on_both_sides_make_a_vertical_name_horizontal(tmp_path):
    # named like a vertical SMA, but its legs straddle the board: J1 faces
    # the right edge, J2 beside it (turned 180) faces into 25 mm of board
    pcb = _board(tmp_path, _sma("J1", "SMA-SMD_TEST", 27.5, 5)
                 + _sma("J2", "SMA-SMD_TEST", 27.5, 15, 180))
    vs, facts = _run(pcb)
    by = {f["ref"]: f for f in facts}
    for ref in ("J1", "J2"):
        assert by[ref]["family"] == "sma_vertical"
        assert by[ref]["entry"] == "horizontal"
        assert by[ref]["entry_from"] == "pads on both outer layers"
    assert by["J1"]["mouth"] == by["J1"]["nearest_edge"] == "+x"
    inward = [v for v in vs if v["kind"] == "mating_faces_inward"]
    assert [v["connector"] for v in inward] == ["J2"]
    assert not [v for v in vs if v["connector"] == "J1"]


def test_one_sided_vertical_sma_stays_vertical(tmp_path):
    pads = "".join(_pad(str(i), x, y, 1.0, 1.0) for i, (x, y) in
                   enumerate(((0, 0), (-2, -2), (2, -2), (-2, 2), (2, 2))))
    pcb = _board(tmp_path, _fp("J1", "SMA-SMD_TEST", 15, 10, pads=pads,
                               cy=(-3, -3, 3, 3)))
    _, facts = _run(pcb)
    assert facts[0]["entry"] == "vertical" and "entry_from" not in facts[0]


def test_model_turned_round_is_caught_and_a_shifted_one_is_not(tmp_path):
    # The model is drawn mouth +x from the leg line, like the copper. J1
    # carries it as drawn; J2 turned 180 about z (PCB-0023-A's fault: it
    # then lies wholly behind the legs); J3 pushed 9 mm back by its offset,
    # so its centre sits behind the legs but it still reaches ahead of them
    # (PCB-0025-A J101's case, 5.6 mm back): misplaced, not turned round.
    wrl = _box_wrl(tmp_path / "lib" / "t.3dshapes" / "sma.wrl",
                   0.45, 13.95, -3.25, 3.25, -3.25, 3.25)
    shifted = _sma("J3", "SMA-SMD_BWSMA-KE-P001", 27.5, 17, model=wrl)
    shifted = shifted.replace("(offset (xyz 0 0 0))", "(offset (xyz -9 0 0))")
    pcb = _board(tmp_path, _sma("J1", "SMA-SMD_BWSMA-KE-P001", 27.5, 3,
                                model=wrl)
                 + _sma("J2", "SMA-SMD_BWSMA-KE-P001", 27.5, 10, model=wrl,
                        rot=(0, 0, 180)) + shifted)
    vs, facts = _run(pcb)
    by = {f["ref"]: f for f in facts}
    assert by["J1"]["family"] == "sma_edge"
    assert by["J1"]["model_span_mm"] == [0.45, 13.95]
    assert by["J2"]["model_span_mm"] == [-13.95, -0.45]
    assert by["J3"]["model_span_mm"] == [-8.55, 4.95]
    assert [(v["kind"], v["connector"]) for v in vs] == [
        ("mating_model_reversed", "J2")]
    v = vs[0]
    assert v["mouth"] == "+x" and v["model_mouth"] == "-x"
    assert v["severity"] == "error"


def test_model_found_beside_the_board_and_absent_is_not_failed(tmp_path):
    # a path baked in another checkout resolves to the workspace's
    # lib/*.3dshapes; no .wrl at all is a fact, never a failure
    ws = tmp_path / "ws"
    _box_wrl(ws / "lib" / "t.3dshapes" / "sma.wrl",
             0.45, 13.95, -3.25, 3.25, -3.25, 3.25)
    (ws / "kicad").mkdir()
    pcb = _board(ws / "kicad", _sma(
        "J1", "SMA-SMD_BWSMA-KE-P001", 27.5, 5,
        model="/elsewhere/lib/t.3dshapes/sma.wrl", rot=(0, 0, 180))
        + _sma("J2", "SMA-SMD_BWSMA-KE-P001", 27.5, 15,
               model="/elsewhere/lib/t.3dshapes/gone.step"))
    vs, facts = _run(pcb)
    by = {f["ref"]: f for f in facts}
    assert [v["connector"] for v in vs] == ["J1"]
    assert by["J2"]["model_span_mm"] is None


def test_gan_rf_inverter_smas_face_their_edges_with_models_turned_round():
    """PCB-0023-A J101/J102/J501 (owner, 2026-10-06: "SMAs backwards"): the
    copper faces each SMA's edge, the 3D model (rotate 0 270 180) faces
    into the board. Before the fix the name read as a vertical SMA and the
    direction was never checked."""
    ws = real_board("gan-rf-inverter")
    pcb = next((ws / "kicad").glob("*.kicad_pcb"))
    vs, facts = _run(pcb)
    smas = {f["ref"]: f for f in facts if f["ref"] in ("J101", "J102", "J501")}
    assert set(smas) == {"J101", "J102", "J501"}
    for f in smas.values():
        assert f["family"] == "sma_edge" and f["entry"] == "horizontal"
        assert f["mouth"] == f["nearest_edge"]
    copper = [v for v in vs if v["connector"] in smas
              and v["kind"] != "mating_model_reversed"]
    assert copper == []
    # the model fault is flagged for exactly the SMAs whose model still lies
    # behind the legs, so this holds before and after the board is fixed
    reversed_ = {v["connector"] for v in vs
                 if v["kind"] == "mating_model_reversed"}
    assert reversed_ == {r for r, f in smas.items()
                         if f["model_span_mm"] and f["model_span_mm"][1] < 1}
    assert all(f["model_span_mm"] is not None for f in smas.values())


def _xt60(ref, x, y, angle=0.0):
    """Amass XT60PW-M as hw-lab's boards carry it: power pins at the rear, legs
    toward the mouth, the body running -x from the pins."""
    tht = 'thru_hole circle'
    lay = '"*.Cu"'
    pads = (_pad("1", 3, 3.6, 3.8, 3.8, tht, lay).replace(" (layers", " (drill 2) (layers")
            + _pad("2", 3, -3.6, 3.8, 3.8, tht, lay).replace(" (layers", " (drill 2) (layers")
            + _pad("3", -3, -6.8, 1.4, 1.4, tht, lay).replace(" (layers", " (drill 1) (layers")
            + _pad("4", -3, 6.8, 1.4, 1.4, tht, lay).replace(" (layers", " (drill 1) (layers"))
    return _fp(ref, "CONN-TH_XT60PW-M", x, y, angle, pads, cy=(-13.2, -7.8, 5.2, 7.8))


def test_xt60_is_a_mating_connector(tmp_path):
    """hc-power J1: rot 90 put the mouth into the board, and the check passed it
    because no family knew the part."""
    table = matinglib.load_table()
    for name in ("CONN-TH_XT60PW-M", "TH_2P-XT60PW-F", "CONN-TH_XT30PW-M",
                 "AMASS_XT30PW-M_1x02_P2.50mm_Horizontal", "CONN-TH_MR60PW"):
        assert matinglib.family_of("x:" + name, table)["family"] == "xt_power"
    assert matinglib.family_of("x:CONN-TH_BNC-KWE-6", table)["family"] == "bnc_right_angle"
    assert matinglib.family_of("x:CONN-TH_3P-P3.81_KF2EDGR-3.81-3P", table)[
        "family"] == "pluggable_terminal"
    bad = _board(tmp_path, _xt60("J1", 20, 20, 90), w=60, h=60)
    kinds = {v["kind"] for v in _run(bad)[0]}
    assert "mating_faces_inward" in kinds
    good = _board(tmp_path, _xt60("J1", 13.2, 20), w=60, h=60)
    assert not _run(good)[0]


def test_4mm_jack_is_judged_with_its_mouth_from_the_table(tmp_path):
    """emc-lab LISN J2/J4 and emc-ref J5/J6: the 24.243 jack matched no family,
    so its mouth into the board passed. Its pads don't show the mouth: the model's
    bore is at local +x."""
    table = matinglib.load_table()
    for name in ("CONN-TH_24.243.1_RED", "CONN-TH_24.243.2"):
        assert matinglib.family_of("x:" + name, table)["family"] == "jack_4mm"
    tht = 'thru_hole circle'
    lay = '"*.Cu"'
    pads = (_pad("1", -3, 0, 3, 3, tht, lay).replace(" (layers", " (drill 2) (layers")
            + _pad("2", 3, 0, 3, 3, tht, lay).replace(" (layers", " (drill 2) (layers"))
    jack = lambda x, y, a: _fp("J1", "CONN-TH_24.243.1_RED", x, y, a, pads,
                               cy=(-20, -6, 6, 6))
    # rot 90 points the mouth at -y: nearest edge is +y, so it faces into the board
    inward = _board(tmp_path, jack(15, 60, 90), w=90, h=70)
    assert "mating_faces_inward" in {v["kind"] for v in _run(inward)[0]}
    # the bore is 7.5 mm up, so a nose a few mm behind the edge still mates
    good = _board(tmp_path, jack(15, 10, 90), w=90, h=70)
    assert not _run(good)[0]


def test_pluggable_cage_is_judged_with_its_mouth_from_the_table(tmp_path):
    """An optics tester's OSFP, QSFP-DD, QSFP28 and SFP cages matched no family,
    so the release check listed them as unjudged. Their pins ring the body, stop
    short of the board edge and make the pad rule read the mouth backwards."""
    table = matinglib.load_table()
    for name in ("OSFP_CAGE_RHS_1x1_PF", "QSFP-DD_CAGE_1x1_PF",
                 "QSFP28_CAGE_1x1_PF", "SFP_CAGE_1x1_TH"):
        assert matinglib.family_of("x:" + name, table)["family"] == "pluggable_cage"
    # a cage whose mouth nobody has read stays unjudged, not guessed
    assert matinglib.family_of("x:SFP_CAGE_2x4_ACME", table) is None
    tht = "thru_hole circle"
    pads = "".join(
        _pad(str(i), x, y, 1.6, 1.6, tht, '"*.Cu"').replace(
            " (layers", " (drill 1.05) (layers")
        for i, (x, y) in enumerate(
            [(sx * 7, y) for sx in (-1, 1) for y in (-7, 5, 15, 20, 25, 30)]))

    def cage(y, a):
        return _fp("J1", "SFP_CAGE_1x1_TH", 30, y, a, pads, cy=(-8, -8, 8, 31))

    # front to the +y edge with the last pins 3.5 mm behind it: as drawn
    good = _board(tmp_path, cage(45.5, 0), w=60, h=80)
    found, facts = _run(good)[:2]
    assert not found and facts[0]["mouth"] == "+y"
    # the bracket's screw beside the mouth is not in the module's way; a part
    # in front of the mouth is
    beside = _board(tmp_path, cage(45.5, 0) + small("H1", 39.5, 79.8), w=60, h=80)
    assert not _run(beside)[0]
    front = _board(tmp_path, cage(45.5, 0) + small("R1", 30, 79.8), w=60, h=80)
    assert "mating_zone_blocked" in {v["kind"] for v in _run(front)[0]}
    # turned round, its back to that edge
    turned = _board(tmp_path, cage(70, 180), w=60, h=80)
    assert "mating_faces_inward" in {v["kind"] for v in _run(turned)[0]}
    # the right way round, but too far in for a module to reach
    inset = _board(tmp_path, cage(40, 0), w=60, h=80)
    assert "mating_mouth_inset" in {v["kind"] for v in _run(inset)[0]}


def test_pcie_card_edge_has_to_end_the_board(tmp_path):
    """A PCI Express card's fingers matched no family, so the release check
    listed the one connector that has to reach the board edge as unjudged."""
    table = matinglib.load_table()
    name = "BUS_PCIexpress_x8"
    assert matinglib.family_of("x:" + name, table)["family"] == "pcie_card_edge"
    pads = "".join(_pad(f"{s}{i}", i, 0, 0.7, 4.3, "connect rect", f'"{l}.Cu"')
                   for s, l in (("B", "F"), ("A", "B")) for i in range(18))

    def card(y, a):
        return _fp("J1", name, 20, y, a, pads, cy=(-1.2, -5.5, 18, 3.5))

    good = _board(tmp_path, card(76.5, 0), w=60, h=80)
    found, facts = _run(good)[:2]
    assert not found and facts[0]["mouth"] == "+y"
    for y, a, kind in ((76.5, 180, "mating_faces_inward"),
                       (60, 0, "mating_mouth_inset")):
        bad = _board(tmp_path, card(y, a), w=60, h=80)
        assert kind in {v["kind"] for v in _run(bad)[0]}


def _props(**kv):
    return "".join(f'    (property "{k}" "{v}" (at 0 0 0))\n'
                   for k, v in kv.items())


def _plain(ref, x, y, angle=0.0, **props):
    """The USB-C-like copper under a name no family knows (an EasyEDA
    CONN-SMD_* name), with the given footprint properties."""
    return _fp(ref, "CONN-SMD_8P-TEST", x, y, angle, USBC_PADS, USBC_CY,
               extra=_props(**props))


def _parts_dir(tmp_path, rows=(), mech=None):
    d = tmp_path / "parts"
    d.mkdir(exist_ok=True)
    (d / "parts.json").write_text(json.dumps({"parts": list(rows)}),
                                  encoding="utf-8")
    for lcsc, m in (mech or {}).items():
        (d / f"{lcsc}.json").write_text(json.dumps(
            {"mpn": "X", "pinout": [], "mechanical": m}), encoding="utf-8")
    return d


def test_unnamed_connector_matched_on_value_mpn_and_category(tmp_path):
    """#953: the laptop hub's microSD sat under SIM-SMD_8P-1040310811, a name
    that says nothing. The value, MPN or LCSC category name the part; each is
    read only for a connector reference (an SMA diode is not a connector)."""
    pcb = _board(tmp_path, _plain("J1", 5, 4.5, Value="microSD")
                 + _plain("J2", 15, 4.5, MPN="TF-PUSH-01")
                 + _plain("J3", 25, 4.5)
                 + _plain("U1", 15, 14, Value="microSD")
                 + _plain("J4", 25, 14, Value="Conn_01x08"), w=30, h=20)
    parts = _parts_dir(tmp_path, [
        {"refdes": ["J3"], "lcsc": "C1", "value": "",
         "description": "Push-Push SMD SD Card / Memory Card Connector ROHS"},
        {"refdes": ["J4"], "lcsc": "C2", "description": "USB Connectors ROHS"}])
    vs, facts = matinglib.violations(placelib.PlaceModel(pcb), pcb, None,
                                     parts)
    by = {f["ref"]: f for f in facts}
    assert {r: (by[r]["family"], by[r]["matched_on"]) for r in by} == {
        "J1": ("card_slot", "value"), "J2": ("card_slot", "mpn"),
        "J3": ("card_slot", "category")}
    assert sorted(v["connector"] for v in vs
                  if v["kind"] == "mating_faces_inward") == ["J1", "J2", "J3"]
    # without the parts dir only the board's own properties are read
    _, facts = _run(pcb)
    assert sorted(f["ref"] for f in facts) == ["J1", "J2"]
    # and the footprint name still comes first
    t = matinglib.load_table()
    assert matinglib.classify("J9", "x:USB-C_X", {"Value": "microSD"}, None,
                              t)[0]["family"] == "usb_c"


def test_check_mating_reads_the_parts_dir_and_names_the_unjudged(tmp_path):
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    pcb = _board(ws / "kicad", _plain("J1", 15, 4.5, LCSC="C1"))
    _parts_dir(ws, [{"refdes": ["J1"], "lcsc": "C1",
                     "description": "SIM Card Connectors ROHS"}])
    rep, _ = check_mating.run(["--pcb", str(pcb)])
    assert rep["connectors"][0]["matched_on"] == "category"
    assert [v["kind"] for v in rep["violations"]] == ["mating_faces_inward"]
    rep, _ = check_mating.run(["--pcb", str(pcb),
                               "--parts", str(tmp_path / "none")])
    assert rep["not_judged"] == ["J1 (CONN-SMD_8P-TEST)"]


def test_extraction_contacts_at_the_mouth_turns_the_mouth(tmp_path):
    """#952: Molex 104031 (inner lead) has its signal tails at the card's
    mouth, the opposite of the pad rule. The part's own extraction says so
    (mechanical.entry.contacts_at) and wins over the pads and the yaml; a
    disagreement is a warning so the wrong one gets fixed."""
    pcb = _board(tmp_path, usbc("J1", 8, 17, 0).replace(
        '(attr smd)', '(attr smd)\n' + _props(LCSC="C9001").rstrip())
        + _fp("J2", "USB-C_TEST", 22, 17, 0, USBC_PADS, USBC_CY,
              extra=_props(LCSC="C9002")))
    parts = _parts_dir(tmp_path, mech={
        "C9001": {"entry": {"contacts_at": "mouth", "source": "p.3"}},
        "C9002": {"entry": {"contacts_at": "back"}}})
    m = placelib.PlaceModel(pcb)
    # pads alone: both face the bottom edge and pass
    assert not _run(pcb)[0]
    vs, facts = matinglib.violations(m, pcb, None, parts)
    by = {f["ref"]: f for f in facts}
    assert by["J1"]["mouth"] == "-y" and by["J1"]["mouth_from"] == "extraction"
    assert by["J2"]["mouth"] == "+y" and by["J2"]["mouth_from"] == "extraction"
    assert sorted((v["kind"], v["connector"]) for v in vs) == [
        ("mating_faces_inward", "J1"), ("mating_mouth_disagrees", "J1")]
    w = next(v for v in vs if v["kind"] == "mating_mouth_disagrees")
    assert w["severity"] == "warning" and w["table_from"] == "pads"
    assert w["mouth_local"] == "-y" and w["table_mouth_local"] == "+y"


def test_model_reversed_reads_the_other_way_with_contacts_at_the_mouth():
    # contacts at the back: the housing must reach ahead of them
    assert matinglib.model_reversed((-12.0, 0.5))
    assert not matinglib.model_reversed((-0.5, 12.0))
    # at the mouth: the housing lies behind them, so that is the right way
    assert not matinglib.model_reversed((-12.0, 0.5), "mouth")
    assert matinglib.model_reversed((-0.5, 12.0), "mouth")


def test_extraction_schema_takes_the_entry_block():
    import datasheet_extract
    import jsonschema
    ok = {"entry": {"contacts_at": "mouth", "source": "p.4 fig 2"}}
    jsonschema.validate(ok, datasheet_extract.MECHANICAL_SCHEMA)
    for bad in ({"entry": {"contacts_at": "front"}}, {"entry": {}}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, datasheet_extract.MECHANICAL_SCHEMA)


# --------------------- heights of the parts round a vertical connector (L24)

EURO = "Eurorack_Power_2x8_Shrouded_Lock"


def _euro(ref="J7", x=10, y=10):
    pads = "".join(_pad(str(i + 1), 2.54 * (i % 2), 2.54 * (i // 2), 1.7, 1.7,
                        "thru_hole circle", '"*.Cu"') for i in range(4))
    return _fp(ref, EURO, x, y, pads=pads, cy=(-3, -3, 5.5, 5.5))


def _near(ref, fpid, x=17.5, y=10, **kw):
    """A part 1 mm to the right of _euro()'s courtyard."""
    return _fp(ref, fpid, x, y, pads=_pad("1", 0, 0, 1, 1),
               extra=kw.pop("extra", "") + _props(**kw))


def _nearby(tmp_path, body, parts=None):
    pcb = _board(tmp_path, _euro() + body)
    vs, facts = matinglib.violations(placelib.PlaceModel(pcb), pcb, None,
                                     parts)
    f = next(f for f in facts if f["ref"] == "J7")
    return ([v for v in vs if v["kind"] == "mating_zone_blocked"],
            f["tall_nearby"], f["height_unknown"])


def test_shrouded_and_eurorack_power_headers_are_box_headers():
    for name in ("parts:" + EURO, "x:Eurorack_Power_2x5",
                 "x:PinHeader_2x05_Shrouded"):
        fam = matinglib.family_of(name)
        assert fam and (fam["family"], fam["entry"]) == (
            "box_header", "vertical"), name
    # lying down, not shrouded, or a power module and not its header
    for name in ("x:Eurorack_Power_2x8_Shrouded_Horizontal",
                 "x:Header_2x5_Shrouded_RightAngle", "x:Hdr_2x5_Unshrouded",
                 "x:Eurorack_Power_Supply_Module"):
        fam = matinglib.family_of(name)
        assert fam is None or fam["family"] != "box_header", name


def test_a_height_from_the_part_file_blocks_the_header(tmp_path):
    """The hit: a P78E12-1000 brick, 10.9 mm tall, 0.6 mm from a Eurorack
    power header. Its footprint has no model and no height in the name."""
    parts = _parts_dir(tmp_path, mech={
        "P78E12-1000": {"height": {"max_mm": 10.9, "source": "p.3"}},
        "C9": {"height": {"max_mm": 2.0}},
        "A-B-1.5": {"height": {"max_mm": 9.0}}})
    brick = _near("U3", "Converter_DCDC_THT", MPN="P78E12-1000")
    blocked, tall, unknown = _nearby(tmp_path, brick, parts)
    assert [(v["connector"], v["blocked_by"]) for v in blocked] == [
        ("J7", ["U3"])]
    assert "U3 (10.9 mm)" in blocked[0]["msg"]
    assert (tall, unknown) == (["U3"], [])
    # no part file: no height, and it says so
    assert _nearby(tmp_path, brick) == ([], [], ["U3"])
    # the LCSC code's file comes first, and a low part is no finding
    both = _near("U3", "Converter_DCDC_THT", LCSC="C9", MPN="P78E12-1000")
    assert _nearby(tmp_path, both, parts) == ([], [], [])
    # an MPN with a slash is looked up under its file-safe name
    slash = _near("U3", "Converter_DCDC_THT", MPN="A/B-1.5")
    assert _nearby(tmp_path, slash, parts)[1] == ["U3"]
    outside = _near("U3", "Converter_DCDC_THT", MPN="../parts/C9")
    assert _nearby(tmp_path, outside, parts) == ([], [], ["U3"])


def test_a_height_from_the_attributes_or_a_can_name(tmp_path):
    parts = _parts_dir(tmp_path, [
        {"refdes": ["L1"], "lcsc": "C5", "attributes": [
            {"name": "Height - Seated (Max)", "value": "4.2mm"}]}])
    assert _nearby(tmp_path, _near("L1", "IND_TEST"), parts)[1] == ["L1"]
    assert _nearby(tmp_path, _near("L1", "IND_TEST"))[2] == ["L1"]
    # KiCad's can names: diameter x height
    assert _nearby(tmp_path, _near("C1", "CP_Elec_6.3x5.4"))[1] == ["C1"]
    assert _nearby(tmp_path, _near("C1", "CP_Elec_4x3.0")) == ([], [], [])


def test_a_height_from_the_model_as_the_board_places_it(tmp_path):
    """The model's top is read after its scale, turn and offset: a 2 x 2 x 6
    mm box stands 6 mm tall, 2 mm once laid down, 4 mm sunk by 2."""
    _box_wrl(tmp_path / "m.wrl", -1, 1, -1, 1, 0, 6)

    def near(rot="0 0 0", off="0 0 0", scale="1 1 1", ext="wrl"):
        return _nearby(tmp_path, _near("U3", "BRICK", extra=(
            f'    (model "${{KIPRJMOD}}/m.{ext}" (offset (xyz {off}))'
            f' (scale (xyz {scale})) (rotate (xyz {rot})))\n')))
    assert "U3 (6.0 mm)" in near()[0][0]["msg"]
    assert near("90 0 0") == ([], [], [])
    assert "U3 (4.0 mm)" in near(off="0 0 -2")[0][0]["msg"]
    assert "U3 (12.0 mm)" in near(scale="1 1 2")[0][0]["msg"]
    assert "U3 (6.0 mm)" in near("0 0 45", ext="step")[0][0]["msg"]
    assert near("30 0 0") == ([], [], ["U3"])     # a tilt: not read


def test_parts_that_cannot_be_tall_are_not_listed(tmp_path):
    for name in ("R0603", "R2010", "C1206", "LED0805-R-RD", "R_0603_1608Metric",
                 "SOT-23-5_L3.0-W1.7", "TSOT-23-5_L2.9", "SOD-323_L1.7",
                 "SMA_L4.3-W2.6-LS5.2-RD", "ESSOP-10_L4.9-W3.9",
                 "MountingHole_3.2mm_M3", "TestPoint_Pad_D1.5mm"):
        assert _nearby(tmp_path, _near("X1", name)) == ([], [], []), name
    for name in ("SOT-227_L38", "C2220", "R06031_X", "HS2_HEATSINK_LAND",
                 "SMD_RH-5015", "LGA-8_BME280_BL", "L_1210"):
        assert _nearby(tmp_path, _near("X1", name))[2] == ["X1"], name


def test_check_mating_names_the_part_it_has_no_height_for(tmp_path):
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    pcb = _board(ws / "kicad", _euro() + _near(
        "U3", "Converter_DCDC_THT", MPN="P78E12-1000"))
    rep, _ = check_mating.run(["--pcb", str(pcb)])
    assert rep["violations"] == []
    assert len(rep["not_judged"]) == 1
    said = rep["not_judged"][0]
    assert said.startswith("U3 (Converter_DCDC_THT): no height")
    assert "J7" in said
    _parts_dir(ws, mech={"P78E12-1000": {"height": {"max_mm": 10.9}}})
    rep, _ = check_mating.run(["--pcb", str(pcb)])
    assert "not_judged" not in rep
    assert [v["refs"] for v in rep["violations"]] == [["J7", "U3"]]


def test_extraction_schema_takes_the_height_block():
    import datasheet_extract
    import jsonschema
    jsonschema.validate({"height": {"max_mm": 10.9, "source": "p.3"}},
                        datasheet_extract.MECHANICAL_SCHEMA)
    for bad in ({"height": {}}, {"height": {"max_mm": 0}}, {"height": 10.9}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, datasheet_extract.MECHANICAL_SCHEMA)


# WJ500V-5.08's wire entry is local -y, the face 5.5 mm from the pad row: a
# wire runs 8.4 mm in there and 0.8 mm in from +y (#2044). Its library
# footprint prints the silk entry arrows on -y too. Arrows as the library
# draws them, tips pointing in toward the pads:
WJ_ARROWS_LIB = (
    ((-3.0, -5.5), (-2.0, -5.5), (-2.0, -3.5), (-1.5, -3.5), (-2.5, -2.5),
     (-3.5, -3.5), (-3.0, -3.5), (-3.0, -5.5)),
    ((2.08, -5.5), (3.08, -5.5), (3.08, -3.5), (3.58, -3.5), (2.58, -2.5),
     (1.58, -3.5), (2.08, -3.5), (2.08, -5.5)),
)


def _poly(pts, fill="solid", layer="F.SilkS"):
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'    (fp_poly (pts {xy}) (stroke (width 0) (type solid))'
            f' (fill {fill}) (layer "{layer}"))\n')


def _flip_y(pts):
    return tuple((x, -y) for x, y in pts)


WJ_PADS = (_pad("1", -2.54, 0, 2.0, 2.0, "thru_hole circle", '"*.Cu" "*.Mask"')
           + _pad("2", 2.54, 0, 2.0, 2.0, "thru_hole circle",
                  '"*.Cu" "*.Mask"'))


def wj500v(ref, x, y, angle, arrows, fill="solid"):
    return _fp(ref, "CONN-TH_2P-P5.00_WJ500V-5.08-2P", x, y, angle, WJ_PADS,
               (-5.21, -5.5, 5.21, 4.5),
               extra="".join(_poly(a, fill) for a in arrows))


def test_arrow_tip_reads_head_and_tail():
    assert matinglib.arrow_tip(list(WJ_ARROWS_LIB[0][:-1])) == "+y"
    assert matinglib.arrow_tip(list(_flip_y(WJ_ARROWS_LIB[0])[:-1])) == "-y"
    # a square or a rectangle has no tip
    assert matinglib.arrow_tip([(0, 0), (1, 0), (1, 1), (0, 1)]) is None
    # a plain triangle is an arrow too: one vertex ahead, two behind
    assert matinglib.arrow_tip([(0, 0), (2, 0), (1, -1.5)]) == "-y"


def test_wj500v_mouth_is_minus_y_where_its_silk_arrows_are(tmp_path):
    """#2044: the row said +y, so a block placed right was warned about its
    arrows and one with its back to the edge passed."""
    # rot 90: local -y (the mouth) -> board -x, 1 mm from the left edge
    out, facts = _run(_board(tmp_path, wj500v("J1", 6.5, 10, 90,
                                              WJ_ARROWS_LIB)))
    assert out == []
    assert (facts[0]["mouth_from"], facts[0]["mouth"]) == ("override", "-x")
    assert facts[0]["silk_arrows"] == {"count": 2, "face_local": "-y"}
    back = tmp_path / "back"
    back.mkdir()
    out = _run(_board(back, wj500v("J1", 5.5, 10, -90, WJ_ARROWS_LIB)))[0]
    assert "mating_faces_inward" in {v["kind"] for v in out}


KF128_PADS = "".join(
    _pad(n, x, 0, 2.6, 2.6, "thru_hole circle", '"*.Cu" "*.Mask"')
    for n, x in (("1", -5.08), ("2", 0), ("3", 5.08)))


def test_kf128_funnels_are_plus_y_and_its_test_slots_are_the_back(tmp_path):
    """PCB-0024-A had both 8 A terminals with the slots at the edge and the
    wire funnels facing 84 mm of board: no family row, so only "unjudged"."""
    def at(ref, angle):
        return _fp(ref, "CONN-TH_3P-P5.08_KF128-5.08-3P", 20, 2.25, angle,
                   KF128_PADS, (-8.38, -5.4, 7.62, 5.3))
    # board top edge at y 0: rot 0 turns the funnels (+y) into the board
    out, facts = _run(_board(tmp_path, at("J1", 0)))
    assert "mating_faces_inward" in {v["kind"] for v in out}
    assert (facts[0]["family"], facts[0]["mouth"]) == \
        ("screw_terminal_side", "+y")
    front = tmp_path / "front"
    front.mkdir()
    out, facts = _run(_board(front, at("J1", 180)))
    assert out == []
    assert (facts[0]["mouth_from"], facts[0]["mouth"]) == ("override", "-y")


UCON_PADS = "".join(
    _pad(n, x, 0, 2.4, 2.4, "thru_hole circle", '"*.Cu" "*.Mask"')
    for n, x in (("1", 0), ("2", 3.5)))


def test_4ucon_horizontal_terminal_takes_its_wire_at_plus_y(tmp_path):
    """KiCad's own 3.5 mm terminal had no family row, so a board with four of
    them was told nobody knew which way they face."""
    def at(angle):
        return _fp("J1", "TerminalBlock_4UCON_1x02_P3.50mm_Horizontal", 20,
                   4.0, angle, UCON_PADS, (-2.25, -3.9, 5.75, 4.1))
    # board top edge at y 0: rot 0 turns the openings (+y) into the board
    out, facts = _run(_board(tmp_path, at(0)))
    assert "mating_faces_inward" in {v["kind"] for v in out}
    assert (facts[0]["family"], facts[0]["mouth"]) == \
        ("screw_terminal_side", "+y")
    front = tmp_path / "front"
    front.mkdir()
    out, facts = _run(_board(front, at(180)))
    assert out == []
    assert (facts[0]["mouth_from"], facts[0]["mouth"]) == ("override", "-y")


# Dorabo DB301V, 2026-12-27: the side a 0.6 mm wire gets in at, measured at
# every pin of each vendor model as its own footprint places it
DB301V_SIDE = {
    "CONN-TH_DB301V-3.5-2P-GN": "+y",               # C695629
    "CONN-TH_DB301V-3.5-3P-GN": "+y",               # C695630
    "CONN-TH_3P-P3.96_DB301V-3.96-3P-GN-S": "+y",   # C5176034
    "CONN-TH_2P-P5.00_DB301V-5.0-2P-GN-S": "+y",    # C5155539, C5143709
    "CONN-TH_3P-P5.00_DB301V-5.0-3P-GN-S": "+y",    # C5155540
    "CONN-TH_3P-P5.00_DB301V-5.0-3P-BK-S": "+y",    # C5143710
    "CONN-TH_4P-P5.00_DB301V-5.0-4P-BU-S": "+y",    # C3034542
    "CONN-TH_5P-P5.00_DB301V-5.0-5P-BU-S": "+y",    # C3034543
    "CONN-TH_DB301V-5.0-3P": "+y",                  # C395881
    "CONN-TH_DB301V-5.0-3P_C395881": "+y",          # as lib_pull splits it
    "CONN-TH_DB301V-3.81-2P-GN": "-y",              # C2826458
    "CONN-TH_DB301V-3.81-3P-GN": "-y",              # C2826459
    "CONN-TH_2P-P5.00_DB301V-5.0-2P-BU-P": "-y",    # C430621
    "CONN-TH_3P-P5.00_DB301V-5.0-3P-BU-P": "-y",    # C430620
}


def test_db301v_is_known_size_by_size_and_a_new_size_is_not_guessed():
    table = matinglib.load_table()

    def sides(name):
        return [d for rx, d in table["mouth"] if rx.search(name)]
    for name, side in DB301V_SIDE.items():
        fam = matinglib.family_of("aiee:" + name, table)
        assert fam and fam["family"] == "screw_terminal_side", name
        assert sides(name) == [side], name
    # no 3D model to measure (C5176033), and a size that was never looked at:
    # no family, so check_mating names them as unjudged
    for name in ("CONN-TH_2P-P3.96_DB301V-3.96-2P-GN-S",
                 "CONN-TH_4P-P5.00_DB301V-5.0-4P-GN-P"):
        assert matinglib.family_of("aiee:" + name, table) is None, name
        assert sides(name) == [], name


def _db301v(name, angle, cy, **props):
    pads = "".join(_pad(n, x, 0, 2.0, 2.0, "thru_hole circle", '"*.Cu" "*.Mask"')
                   for n, x in (("1", -2.5), ("2", 2.5)))
    return _fp("J1", name, 15, 4.4, angle, pads, cy, extra=_props(**props))


def test_two_db301v_sizes_at_one_spot_get_opposite_answers(tmp_path):
    """The green 2-pole opens at +y and the blue P type at -y, so the same
    place and angle is right for one and backwards for the other."""
    green = ("CONN-TH_2P-P5.00_DB301V-5.0-2P-GN-S", (-5, -4.2, 5, 3.5))
    blue = ("CONN-TH_2P-P5.00_DB301V-5.0-2P-BU-P", (-5, -3.53, 5, 4.33))
    # board top edge at y 0: rot 0 turns local -y to it, rot 180 local +y
    for i, ((name, cy), angle, ok) in enumerate((
            (green, 0, False), (green, 180, True),
            (blue, 0, True), (blue, 180, False))):
        d = tmp_path / str(i)
        d.mkdir()
        out, facts = _run(_board(d, _db301v(name, angle, cy)))
        assert facts[0]["mouth_from"] == "override", (name, angle)
        assert facts[0]["mouth"] == ("-y" if ok else "+y"), (name, angle)
        assert ("mating_faces_inward" in {v["kind"] for v in out}) is not ok, \
            (name, angle)
        assert not (ok and out), (name, angle, out)


def test_db301v_under_a_name_with_only_its_size_is_known_by_its_value(tmp_path):
    """C395882's footprint is CONN-TH_2P-P5.00_L7.6-W10.0."""
    out, facts = _run(_board(tmp_path, _db301v(
        "CONN-TH_2P-P5.00_L7.6-W10.0", 0, (-5, -4.0, 5, 3.5),
        Value="DB301V-5.0-2P")))
    assert "mating_faces_inward" in {v["kind"] for v in out}
    assert (facts[0]["family"], facts[0]["matched_on"], facts[0]["mouth_from"],
            facts[0]["mouth"]) == ("screw_terminal_side", "value", "override",
                                   "+y")


def test_a_terminal_the_layout_table_turns_is_judged_here_too():
    """layoutimpl.WIRE_ENTRY_FAMILIES has known KF128 opens to +Y since July;
    this table did not, and a board went by on it."""
    import layoutimpl
    for mpn in ("KF128-5.08-3P", "DB128L-5.08-2P", "DB301V-3.5-2P-GN",
                "DB301V-3.5-3P-GN", "DB301V-3.81-2P-GN", "DB301V-3.81-3P-GN",
                "DB301V-3.96-3P-GN-S", "DB301V-5.0-2P", "DB301V-5.0-3P",
                "DB301V-5.0-2P-GN-S", "DB301V-5.0-2P-BK-S",
                "DB301V-5.0-3P-GN-S", "DB301V-5.0-3P-BK-S",
                "DB301V-5.0-4P-BU-S", "DB301V-5.0-5P-BU-S",
                "DB301V-5.0-2P-BU-P", "DB301V-5.0-3P-BU-P"):
        said = layoutimpl.wire_entry(mpn, None)
        fam = matinglib.family_of(f"aiee:CONN-TH_P5.08_{mpn}")
        assert fam and fam["entry"] == "horizontal", mpn
        rule = [d for rx, d in matinglib.load_table()["mouth"]
                if rx.search(mpn)]
        assert [d.lower() for d in rule] == [said.lower()], mpn
    # one maker, two footprints: the V takes its wire at +Y, the L at -Y
    assert [layoutimpl.wire_entry(f"DB128{k}-5.08-2P", None) for k in "LV"] \
        == ["-Y", None]
    assert [d for rx, d in matinglib.load_table()["mouth"]
            if rx.search("DB128V-5.08-2P")] == ["+y"]
    # neither table guesses at the DB301V that has no 3D model
    assert layoutimpl.wire_entry("DB301V-3.96-2P-GN-S", None) is None
    assert len(layoutimpl.WIRE_ENTRY_FAMILIES) == 4, "add the new one above"


def test_molex_39_30_part_number_is_a_side_entry_header():
    fam = matinglib.family_of("aiee:CONN-TH_39301100")
    assert fam["family"] == "wire_to_board_side"
    # a longer number with those digits inside it is some other part
    assert matinglib.family_of("aiee:CONN-TH_1393011005") is None


def test_bb_adc_j1_has_its_back_to_the_edge():
    """The bb-adc fixture's J1 was turned to put +y at the -x edge and its
    arrows were moved to +y by hand: both are on the back (#2044)."""
    pcb = REPO / "tests" / "fixtures" / "bb_adc" / "bb-adc.kicad_pcb"
    out, facts = _run(pcb)
    assert {"mating_faces_inward", "mating_silk_arrow_face"} <= {
        v["kind"] for v in out if v["connector"] == "J1"}
    j1 = next(f for f in facts if f["ref"] == "J1")
    assert (j1["mouth_from"], j1["mouth"], j1["nearest_edge"]) == \
        ("override", "+x", "-x")
    assert j1["silk_arrows"] == {"count": 2, "face_local": "+y"}


def test_silk_arrows_off_the_mouth_face_warn(tmp_path):
    moved = [_flip_y(a) for a in WJ_ARROWS_LIB]
    out = _run(_board(tmp_path, wj500v("J1", 6.5, 10, 90, moved)))[0]
    assert [(v["kind"], v["severity"]) for v in out] == \
        [("mating_silk_arrow_face", "warning")]
    v = out[0]
    assert (v["connector"], v["arrow_face_local"], v["mouth_local"],
            v["mouth"]) == ("J1", "+y", "-y", "-x")


def test_silk_arrows_not_counted_unless_arrows_on_a_marked_family(tmp_path):
    # outline-only polygons are not printed arrows
    a = tmp_path / "a"
    a.mkdir()
    out, facts = _run(_board(a, wj500v("J1", 6.5, 10, 90,
                                       [_flip_y(p) for p in WJ_ARROWS_LIB],
                                       fill="none")))
    assert out == [] and facts[0]["silk_arrows"] is None
    # a triangle on the +y face pointing along it (a pin-1 mark) is not one
    b = tmp_path / "b"
    b.mkdir()
    side = ((-4.0, 4.0), (-4.0, 3.0), (-3.0, 3.5))
    out, facts = _run(_board(b, wj500v("J1", 6.5, 10, 90, [side])))
    assert out == [] and facts[0]["silk_arrows"] is None
    # a USB-C (no entry_arrows) with a triangle off its mouth is not judged
    c = tmp_path / "c"
    c.mkdir()
    pcb = _board(c, _fp("J1", "USB-C_TEST", 15, 15.5, 0, USBC_PADS, USBC_CY,
                        extra=_poly(((-1, -3.5), (1, -3.5), (0, -2.5)))))
    out, facts = _run(pcb)
    assert "mating_silk_arrow_face" not in {v["kind"] for v in out}
    assert "silk_arrows" not in facts[0]


def test_silk_arrow_warning_is_left_out_of_the_placement_score():
    """No move or turn clears a footprint's misprinted arrows, so the bench's
    legality count (place_metrics.illegal) leaves the kind out (#1591)."""
    import place_metrics
    vs = [{"kind": "mating_silk_arrow_face"}, {"kind": "mating_faces_inward"},
          {"kind": "mating_edge_unjudged"}]
    assert [v["kind"] for v in place_metrics.illegal(vs)] == [
        "mating_faces_inward"]
