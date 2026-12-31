"""check_esd (reference/ingest/emc-thermal.md ESD-1..5): an ESD clamp on
every external connector line, first on the line, short to ground, on
synthetic boards."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_esd  # noqa: E402


def _fp(ref: str, value: str, at: str, pads: list[tuple]) -> str:
    """pads: (number, x, y, net) in footprint-local mm, 1 x 1 mm SMD."""
    body = " ".join(
        f'(pad "{n}" smd rect (at {x} {y}) (size 1 1) (layers "F.Cu") '
        f'(net "{net}"))' for n, x, y, net in pads)
    return (f'  (footprint "t:{ref}" (at {at}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'    {body})\n')


def _seg(x0, y0, x1, y1, net="SIG", layer="F.Cu") -> str:
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width 0.2) '
            f'(layer "{layer}") (net "{net}"))\n')


def _via(x, y, net="GND") -> str:
    return (f'  (via (at {x} {y}) (size 0.6) (drill 0.3) '
            f'(layers "F.Cu" "B.Cu") (net "{net}"))\n')


def _pcb(tmp_path, body: str) -> Path:
    p = tmp_path / "esd.kicad_pcb"
    p.write_text(f"""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 60 40) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
""", encoding="utf-8")
    return p


def _run(pcb, constraints: dict | None = None, tmp_path=None):
    argv = ["--pcb", str(pcb)]
    if constraints is not None:
        c = pcb.parent / "constraints.json"
        c.write_text(json.dumps(constraints), encoding="utf-8")
        argv += ["--constraints", str(c)]
    payload, _ = check_esd.run(argv)
    return payload, {v["kind"] for v in payload["violations"]}


# J1 at (5, 10): pin 1 SIG at (5, 10), pin 2 GND at (5, 12)
J1 = _fp("J1", "USB-C", "5 10", [("1", 0, 0, "SIG"), ("2", 0, 2, "GND")])
U1 = _fp("U1", "MCU", "30 10", [("1", 0, 0, "SIG")])


def _clamp(x: float, value="PESD5V0S1BL") -> str:
    """D1 with its SIG pin at (x, 10) and its GND pin at (x, 12)."""
    return _fp("D1", value, f"{x} 10", [("1", 0, 0, "SIG"), ("2", 0, 2, "GND")])


def test_clamp_at_the_connector_passes(tmp_path):
    pcb = _pcb(tmp_path, J1 + U1 + _clamp(8) + _seg(5, 10, 8, 10)
               + _seg(8, 10, 30, 10) + _via(8, 13))
    payload, kinds = _run(pcb)
    assert payload["status"] == "pass", json.dumps(payload["violations"])
    line = payload["checked"][0]["lines"][0]
    assert line["clamp"] == "D1" and line["routed"]
    assert line["mm"] == pytest.approx(3.0) and line["vias"] == 0
    assert line["stub_mm"] == pytest.approx(0.0, abs=1e-6)


def test_no_clamp_is_an_error(tmp_path):
    pcb = _pcb(tmp_path, J1 + U1 + _seg(5, 10, 30, 10))
    payload, kinds = _run(pcb)
    assert kinds == {"esd_unclamped"}
    assert payload["violations"][0]["severity"] == "error"


def test_power_line_unclamped_is_a_warning(tmp_path):
    j = _fp("J1", "DC jack", "5 10", [("1", 0, 0, "+5V"), ("2", 0, 2, "GND")])
    u = _fp("U1", "LDO", "30 10", [("1", 0, 0, "+5V")])
    payload, kinds = _run(_pcb(tmp_path, j + u))
    assert kinds == {"esd_unclamped"}
    assert payload["violations"][0]["severity"] == "warning"


def test_ic_reached_before_the_clamp(tmp_path):
    """SLVA680 case 2: the line splits at a tee, one branch to the IC,
    the other on to the clamp."""
    u = _fp("U1", "MCU", "10 5", [("1", 0, 0, "SIG")])
    pcb = _pcb(tmp_path, J1 + u + _clamp(20) + _seg(5, 10, 10, 10)
               + _seg(10, 10, 10, 5) + _seg(10, 10, 20, 10) + _via(20, 13))
    payload, kinds = _run(pcb)
    assert "esd_branch_first" in kinds, kinds
    line = payload["checked"][0]["lines"][0]
    assert line["stub_mm"] == pytest.approx(10.0)
    # 10 mm of stub + 0.2 mm to the ground via at ~1 nH/mm, 3.75e10 A/s
    assert line["est_extra_nh"] == pytest.approx(10.2)
    assert line["est_extra_v"] == pytest.approx(382.5)


def test_via_before_the_clamp(tmp_path):
    pcb = _pcb(tmp_path, J1 + U1 + _clamp(8) + _seg(5, 10, 6, 10)
               + _via(6, 10, "SIG") + _seg(6, 10, 7, 10, layer="B.Cu")
               + _via(7, 10, "SIG") + _seg(7, 10, 8, 10)
               + _seg(8, 10, 30, 10) + _via(8, 13))
    payload, kinds = _run(pcb)
    assert kinds == {"esd_via_first"}
    assert payload["checked"][0]["lines"][0]["vias"] == 2


def test_far_clamp(tmp_path):
    pcb = _pcb(tmp_path, J1 + U1 + _clamp(25) + _seg(5, 10, 25, 10)
               + _seg(25, 10, 30, 10) + _via(25, 13))
    payload, kinds = _run(pcb)
    assert kinds == {"esd_clamp_far"}
    assert payload["violations"][0]["mm"] == pytest.approx(20.0)


def test_clamp_ground_far_from_a_via(tmp_path):
    pcb = _pcb(tmp_path, J1 + U1 + _clamp(8) + _seg(5, 10, 8, 10)
               + _seg(8, 10, 30, 10) + _via(8, 18))
    payload, kinds = _run(pcb)
    assert kinds == {"esd_ground_far"}
    v = payload["violations"][0]
    # pad edge (y 12.5) to via edge (y 17.7)
    assert v["ground_via_mm"] == pytest.approx(5.2, abs=0.05)


def test_clamp_behind_a_series_resistor(tmp_path):
    r = _fp("R1", "33", "10 10", [("1", 0, 0, "SIG"), ("2", 1, 0, "SIG2")])
    d = _fp("D1", "ESD9B5.0ST5G", "14 10",
            [("1", 0, 0, "SIG2"), ("2", 0, 2, "GND")])
    u = _fp("U1", "MCU", "30 10", [("1", 0, 0, "SIG2")])
    payload, kinds = _run(_pcb(tmp_path, J1 + r + d + u + _via(14, 13)))
    assert kinds == {"esd_behind_series"}


def test_pull_up_to_a_clamped_rail_is_no_clamp(tmp_path):
    """A line's 10k pull-up to +3V3, where a listed clamp (a BAV99's rail
    leg) also sits, leaves the line itself unclamped; the same resistor in
    line, with the clamp on the far signal, still counts behind series."""
    r = _fp("R1", "10k", "10 14", [("1", 0, 0, "SIG"), ("2", 1, 0, "+3V3")])
    d = _fp("D1", "BAV99", "20 20", [("1", 0, 0, "GND"), ("2", 1, 0, "+3V3"),
                                     ("3", 2, 0, "OTHER")])
    body = J1 + U1 + r + d + _seg(5, 10, 30, 10)
    payload, kinds = _run(_pcb(tmp_path, body), {"esd": {"clamps": ["D1"]}})
    assert "esd_unclamped" in kinds, json.dumps(payload["violations"])
    assert "esd_behind_series" not in kinds


def test_internal_connectors_are_skipped(tmp_path):
    ffc = _fp("J1", "FFC 20P", "5 10", [("1", 0, 0, "SIG"), ("2", 0, 2, "GND")])
    payload, kinds = _run(_pcb(tmp_path, ffc + U1))
    assert payload["status"] == "pass"
    assert payload["checked"][0]["internal_by_value"] == ["J1"]
    payload, kinds = _run(_pcb(tmp_path, J1 + U1), {"esd": {"internal": ["J1"]}})
    assert payload["status"] == "pass"
    payload, kinds = _run(_pcb(tmp_path, J1 + U1),
                          {"esd": {"exempt_nets": ["SIG"]}})
    assert payload["status"] == "pass"


def test_explicit_clamp_and_level(tmp_path):
    d = _clamp(8, value="XYZ123")
    body = J1 + U1 + d + _seg(5, 10, 8, 10) + _seg(8, 10, 30, 10) + _via(8, 13)
    payload, kinds = _run(_pcb(tmp_path, body))
    assert kinds == {"esd_unclamped"}
    payload, kinds = _run(_pcb(tmp_path, body),
                          {"esd": {"clamps": ["D1"], "level_kv": 4}})
    assert payload["status"] == "pass"
    assert payload["checked"][0]["di_dt_a_per_s"] == pytest.approx(1.875e10)


def test_iec_level4_di_dt():
    # IEC 61000-4-2:2008 Table 3: 30 A first peak at 8 kV, 0.8 ns rise
    assert check_esd.dI_dt(8) == pytest.approx(3.75e10)


# ------------------------------------------------- the corridor (ESD-9, #494)

import emsolve  # noqa: E402


def test_filament_mutual_is_grover():
    """Equal spans: Grover's mu0 l/2pi (asinh(l/d) - sqrt(1 + d^2/l^2) + d/l);
    swapping the filaments or sliding both changes nothing."""
    l, d = 10.0, 0.4
    want = 2e-7 * l * 1e-3 * (math.asinh(l / d) - math.sqrt(1 + (d / l) ** 2)
                              + d / l)
    assert emsolve.filament_mutual(0, l, 0, l, d) == pytest.approx(want, rel=1e-12)
    a = emsolve.filament_mutual(0, 10, 3, 7, 0.5)
    assert emsolve.filament_mutual(3, 7, 0, 10, 0.5) == pytest.approx(a)
    assert emsolve.filament_mutual(5, 15, 8, 12, 0.5) == pytest.approx(a)
    # two halves of a filament add up to the whole
    whole = emsolve.filament_mutual(0, 10, 0, 10, 0.5)
    halves = (emsolve.filament_mutual(0, 10, 0, 5, 0.5)
              + emsolve.filament_mutual(0, 10, 5, 10, 0.5))
    assert halves == pytest.approx(whole)


def test_bar_pair_mutual_known_answer():
    """Issue #494 known answer: two parallel 10 x 0.2 mm traces 0.2 mm apart.
    FastHenry (sim_solve validate's fasthenry_pair, nwinc 5) reads M = 5.937
    nH; Grover at the GMD must sit within 5 % (it is within 0.2 %)."""
    m = emsolve.bar_pair_mutual(10, 0.2, 0.035, 0.2)
    assert m == pytest.approx(5.937e-9, rel=0.05)
    assert m == pytest.approx(5.937e-9, rel=0.005)


def test_read_zc_matrix():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "Zc.mat"
        p.write_text("Row 1:  n1  to  n2\nImpedance matrix for frequency = "
                     "1000 2 x 2\n     0.0246305  +6.21501e-05j  -2.00528e-11"
                     "  +3.73053e-05j \n -1.97591e-11  +3.73192e-05j     "
                     "0.0246305  +6.21251e-05j\n")
        f, z = emsolve.read_zc_matrix(p)
    assert f == 1000 and len(z) == 2
    assert z[0][1] == complex(-2.00528e-11, 3.73053e-05)


def _gnd_plane(layer="B.Cu") -> str:
    return (f'  (zone (net "GND") (layer "{layer}") (hatch edge 0.5)\n'
            '    (polygon (pts (xy 0 0) (xy 60 0) (xy 60 40) (xy 0 40)))\n'
            f'    (filled_polygon (layer "{layer}") (pts (xy 0 0) (xy 60 0) '
            '(xy 60 40) (xy 0 40))))\n')


def _usb_stretch(gpio_y: float | None) -> str:
    """J1 pin 1 (USB_DP) runs 23 mm on F.Cu to the clamp D1 at x = 28,
    then on to the MCU; GPIO1 (when given) runs beside it at y = gpio_y."""
    j = _fp("J1", "USB-C", "5 10", [("1", 0, 0, "USB_DP"), ("2", 0, 2, "GND")])
    d = _fp("D1", "USBLC6-2SC6", "28 10", [("1", 0, 0, "USB_DP"),
                                            ("2", 0, 2, "GND")])
    u = _fp("U1", "MCU", "40 10", [("1", 0, 0, "USB_DP"),
                                    ("2", 0, 20, "GPIO1")])
    body = j + d + u + _gnd_plane() + _via(28, 12.8)
    body += _seg(5, 10, 28, 10, net="USB_DP") + _seg(28, 10, 40, 10, net="USB_DP")
    if gpio_y is not None:
        body += (_seg(8, gpio_y, 26, gpio_y, net="GPIO1")
                 + _seg(26, gpio_y, 26, 30, net="GPIO1")
                 + _seg(26, 30, 40, 30, net="GPIO1"))
    return body


def test_gpio_beside_the_usb_stretch_is_flagged(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _usb_stretch(10.4)))
    assert "esd_corridor_coupled" in kinds, kinds
    v = next(v for v in payload["violations"]
             if v["kind"] == "esd_corridor_coupled")
    assert v["victim"] == "GPIO1" and v["severity"] == "warning"
    assert v["parallel_mm"] == pytest.approx(18.0, abs=0.5)
    assert v["gap_mm"] == pytest.approx(0.2, abs=1e-3)
    # loop mutual over the B.Cu plane (h 1.6 mm assumed): Grover at d = GMD
    # less the image at sqrt(d^2 + (2h)^2), times 3.75e10 A/s
    line = payload["checked"][0]["lines"][0]
    cf = line["corridor"]
    assert cf["model"] == "loop_over_plane" and cf["plane"] == "B.Cu"
    h = cf["plane_h_mm"]
    gmd = emsolve.rect_gmd(0.2, 0.035, 0.4, n=4)
    m = (emsolve.filament_mutual(0, 23, 3, 21, gmd)
         - emsolve.filament_mutual(0, 23, 3, 21, math.hypot(0.4, 2 * h)))
    assert v["m_nh"] == pytest.approx(m * 1e9, rel=0.01)
    assert v["coupled_v"] == pytest.approx(m * 3.75e10, rel=0.01)
    assert v["coupled_v"] > 100


def test_gpio_moved_out_of_the_corridor_is_clean(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _usb_stretch(22.0)))
    assert "esd_corridor_coupled" not in kinds, payload["violations"]
    cf = payload["checked"][0]["lines"][0]["corridor"]
    assert cf["corridor_mm"] < 12.0
    assert not [n for n in cf["neighbours"] if n["net"] == "GPIO1"]


def test_corridor_width_from_the_coupled_volts(tmp_path):
    """The default corridor is where a full-length neighbour gets
    CORRIDOR_V: a thinner dielectric to the plane narrows it."""
    w16 = check_esd.corridor_width(23, 1.6, 3.75e10, 3.6)
    w02 = check_esd.corridor_width(23, 0.2, 3.75e10, 3.6)
    assert w02 < w16
    m = (emsolve.filament_mutual(0, 23, 0, 23, w02)
         - emsolve.filament_mutual(0, 23, 0, 23, math.hypot(w02, 0.4)))
    assert m * 3.75e10 == pytest.approx(3.6, rel=1e-3)
    assert check_esd.corridor_width(23, None, 3.75e10, 3.6) == \
        check_esd.CORRIDOR_MAX_MM


def test_corridor_victim_limits_and_partners(tmp_path):
    """A higher abs max from the constraints clears it; a clamped partner
    line and a power rail are listed, not judged."""
    payload, kinds = _run(_pcb(tmp_path, _usb_stretch(10.4)),
                          {"esd": {"victim_abs_max_v": {"GPIO*": 1000}}})
    assert "esd_corridor_coupled" not in kinds
    body = _usb_stretch(None).replace('"GPIO1"', '"+3V3"')
    body += _seg(8, 10.4, 26, 10.4, net="+3V3")
    payload, kinds = _run(_pcb(tmp_path, body))
    assert "esd_corridor_coupled" not in kinds
    nb = payload["checked"][0]["lines"][0]["corridor"]["neighbours"]
    assert nb and nb[0]["judged"] is False and "power" in nb[0]["why_not"]



# ------------------------------- a capacitor at the victim's pin (#1655)

EN_7V = {"esd": {"victim_abs_max_v": {"EN": 7}}}


def _en_line(cap_x=38.0, value="1nF 50V X7R", other="GND", attr="",
             gap=2.4, extra="") -> str:
    """A load switch's enable: a divider at (10.4, 30), 2.4 mm beside the USB
    stretch `gap` mm away, on to U2 at (40, 30); C6 on it at cap_x with its
    ground via 1 mm past the ground pad."""
    y = 10 + gap
    c = _fp("C6", value, f"{cap_x} 30", [("1", 0, 0, "EN"),
                                         ("2", 0, 1.6, other)])
    if attr:
        c = c.replace("    (pad", f"    (attr smd {attr})\n    (pad", 1)
        assert attr in c
    return (_usb_stretch(None)
            + _fp("R8", "10k", "12.4 34", [("1", 0, 0, "EN"),
                                           ("2", 0, 2, "GND")])
            + _fp("U2", "SWITCH", "40 30", [("3", 0, 0, "EN")]) + c
            + _seg(10, y, 12.4, y, net="EN") + _seg(12.4, y, 12.4, 30, net="EN")
            + _seg(10, y, 10, 34, net="EN") + _seg(10, 34, 12.4, 34, net="EN")
            + _seg(12.4, 30, cap_x, 30, net="EN")
            + _seg(cap_x, 30, 40, 30, net="EN")
            + _via(cap_x, 33.1) + extra)


def _en(tmp_path, constraints=EN_7V, **kw):
    """(the corridor finding on EN or None, its neighbour fact)."""
    payload, _ = _run(_pcb(tmp_path, _en_line(**kw)), constraints)
    v = [v for v in payload["violations"]
         if v["kind"] == "esd_corridor_coupled"]
    nb = payload["checked"][0]["lines"][0]["corridor"]["neighbours"]
    assert [n["net"] for n in nb] == ["EN"]
    return (v[0] if v else None), nb[0]


def test_a_capacitor_at_the_victim_pin_clears_the_corridor(tmp_path):
    """#1655: 1 nF at the enable pin of a 7 V part. The open-circuit volts
    are over 7 V; with the capacitor the pin stays under, and the fact says
    which capacitor and how many volts. Planted fault: no value on it."""
    v, nb = _en(tmp_path)
    assert v is None, v["msg"]
    assert nb["v"] > 7.0 and nb["judged"]
    t = nb["terminated"]
    assert (t["ref"], t["pin"], t["mm"]) == ("C6", "U2.3", 2.0)
    assert 0 < t["v"] < 7.0
    # 2 mm of track, 1.1 mm pad edge to via copper or less, one via, the body
    assert 2.0 + 1.2 + 0.3 < t["shunt_nh"] < 2.0 + 1.6 + 1.2 + 1.0
    v, nb = _en(tmp_path, value="DNF")
    assert v is not None and nb["terminated"] is None


@pytest.mark.parametrize("why, kw", [
    ("past TERM_MM", {"cap_x": 34.0}),
    ("not to ground", {"other": "VSENSE"}),
    ("not fitted", {"attr": "dnp"}),
    ("a second pin with no capacitor", {"extra": _fp(
        "U7", "MCU", "12.4 20", [("1", 0, 0, "EN")])}),
])
def test_a_capacitor_that_does_not_hold_the_pin_gets_no_credit(
        tmp_path, why, kw):
    v, nb = _en(tmp_path, **kw)
    assert v is not None and nb["terminated"] is None, why
    assert "capacitor to ground right at its pin" in v["msg"]


def _named_pin(fp: str, name: str) -> str:
    """`fp` with its first pad's pin function set."""
    return fp.replace('(net "EN"))', f'(net "EN") (pinfunction "{name}"))', 1)


@pytest.mark.parametrize("ref, pin, judged", [
    ("SW1", "", False),      # a push-button to ground
    ("SW1", "1", False),
    ("BTN2", "A", False),
    ("SW1", "VIN", True),    # a load switch given an SW ref is a chip
])
def test_a_button_on_the_line_is_no_victim_pin(tmp_path, ref, pin, judged):
    """A reset line's button, 10 mm from its capacitor: contacts can't be
    hurt, so C6 at the chip's pin still clears the corridor (PCB-0015-B)."""
    sw = _fp(ref, "Tactile", "12.4 20", [("1", 0, 0, "EN"), ("2", 2, 0, "GND")])
    v, nb = _en(tmp_path, extra=_named_pin(sw, pin) if pin else sw)
    assert (v is not None) is judged
    assert (nb["terminated"] is None) is judged


@pytest.mark.parametrize("far, judged", [
    ("EN_S", True),          # on to a chip: a slide switch in the line
    ("NC_S", False),         # on to nothing
    ("+3V3", False),         # a button that pulls the line high
])
def test_a_closed_switch_is_walked_to_the_chip_behind_it(tmp_path, far, judged):
    sw = _fp("SW1", "Slide", "12.4 20", [("1", 0, 0, "EN"), ("2", 2, 0, far)])
    ic = _fp("U7", "MCU", "20 20", [("1", 0, 0, "EN_S"), ("2", 0, 3, "+3V3")])
    v, nb = _en(tmp_path, extra=sw + ic)
    assert (v is not None) is judged and (nb["terminated"] is None) is judged


def test_a_switch_between_two_lines_reaches_the_chip(tmp_path):
    sw = _fp("SW1", "Slide", "20 20", [("1", 0, 0, "A"), ("2", 2, 0, "B")])
    ic = _fp("U7", "MCU", "30 20", [("1", 0, 0, "B")])
    bg = check_esd.geom.load_board(_pcb(tmp_path, sw + ic))
    assert check_esd.reaches_ic(bg, "A") is True


def test_a_line_with_only_a_button_on_it_reaches_no_chip(tmp_path):
    sw = _fp("SW1", "Tactile", "20 20", [("1", 0, 0, "KEY"), ("2", 2, 0, "GND")])
    bg = check_esd.geom.load_board(_pcb(tmp_path, sw))
    assert check_esd.reaches_ic(bg, "KEY") is False


def test_a_capacitor_too_small_still_warns_with_both_figures(tmp_path):
    v, nb = _en(tmp_path, value="10pF")
    assert v is not None and v["terminated"]["ref"] == "C6"
    assert v["terminated"]["v"] > 7.0
    assert f"~{v['terminated']['v']:.1f} V at U2.3 with C6, 0.01 nF" \
        in v["msg"]


def test_coupling_between_the_capacitor_and_the_pin_is_not_held(tmp_path):
    """The capacitor sits before the coupled piece: the pin's end of the
    line keeps its open-circuit volts."""
    body = (_usb_stretch(None)
            + _fp("U2", "SWITCH", "14 12.4", [("3", 0, 0, "EN")])
            + _fp("C6", "1nF", "11 12.4", [("1", 0, 0, "EN"),
                                           ("2", 0, 1.6, "GND")])
            + _seg(11, 12.4, 14, 12.4, net="EN") + _via(11, 15.5))
    payload, kinds = _run(_pcb(tmp_path, body), EN_7V)
    assert "esd_corridor_coupled" in kinds, kinds
    nb = payload["checked"][0]["lines"][0]["corridor"]["neighbours"][0]
    assert nb["terminated"]["v"] == pytest.approx(nb["v"], abs=0.11)


def test_a_series_part_to_an_ic_is_a_victim_pin(tmp_path):
    """The IC behind a series resistor: the resistor's near pad is the pin
    the capacitor must sit at."""
    far = _fp("R9", "100", "12.4 20", [("1", 0, 0, "EN"), ("2", 1.6, 0, "EN_R")])
    v, nb = _en(tmp_path, extra=far)
    assert v is None and nb["terminated"]["ref"] == "C6"   # leads nowhere
    ic = _fp("U7", "MCU", "20 20", [("1", 0, 0, "EN_R")])
    v, nb = _en(tmp_path, extra=far + ic)
    assert v is not None and nb["terminated"] is None


@pytest.mark.parametrize("l_line, l_sh, c", [
    (4e-9, 5e-9, 1e-9), (15e-9, 3e-9, 1e-9), (2e-9, 1e-9, 5e-12),
    (30e-9, 2e-9, 22e-12), (1e-9, 0.5e-9, 2e-12)])
def test_lc_peak_against_a_time_step(l_line, l_sh, c):
    """The closed form against the circuit stepped in time: a 10 V, 0.8 ns
    pulse into l_line + l_sh + c, the volts across l_sh + c."""
    T, n = check_esd.RISE_S, 4000
    dt = T / n
    i = q = peak = 0.0
    for k in range(n * 40):
        e = 10.0 if k < n else 0.0
        di = (e - q / c) / (l_line + l_sh)
        peak = max(peak, abs(l_sh * di + q / c))
        i += di * dt
        q += i * dt
        if k > 2 * n and k * dt > 8 * math.sqrt((l_line + l_sh) * c):
            break
    got = check_esd.lc_peak(10.0, l_line, l_sh, c)
    # past half a period inside the pulse the form is a bound, not equal
    assert got >= peak * 0.995
    if T / math.sqrt((l_line + l_sh) * c) <= math.pi:
        assert got == pytest.approx(peak, rel=0.01)
    assert check_esd.worst_lc_peak(10.0, l_line, l_sh, c) >= got


def test_cc_line_with_no_ic_is_listed_not_judged(tmp_path):
    """#1581 item 2: a CC line beside the USB stretch that reaches only the
    connector and its 5.1k pull-down (across a series 0R onto CC_R) has no
    IC pin to hurt: listed, not judged. Planted fault: the same line on to
    a PD controller's pin is judged and flagged."""
    body = _usb_stretch(None)
    body += (_fp("J2", "USB-C", "5 30", [("1", 0, 0, "CC2")])
             + _fp("R7", "0R", "20 30", [("1", 0, 0, "CC2"),
                                         ("2", 2, 0, "CC_R")])
             + _fp("R5", "5.1k", "30 30", [("1", 0, 0, "CC_R"),
                                           ("2", 0, 2, "GND")])
             + _seg(8, 10.4, 26, 10.4, net="CC2"))
    payload, kinds = _run(_pcb(tmp_path, body))
    assert "esd_corridor_coupled" not in kinds, payload["violations"]
    nb = payload["checked"][0]["lines"][0]["corridor"]["neighbours"]
    assert nb and nb[0]["net"] == "CC2" and nb[0]["judged"] is False
    assert nb[0]["why_not"] == "reaches no IC pin"
    body += _fp("U5", "FUSB302", "40 30", [("1", 0, 0, "CC_R"),
                                           ("2", 0, 2, "SDA")])
    payload, kinds = _run(_pcb(tmp_path, body))
    assert "esd_corridor_coupled" in kinds, kinds
    v = next(v for v in payload["violations"]
             if v["kind"] == "esd_corridor_coupled")
    assert v["victim"] == "CC2"


CORE = REPO / "pinned" / "core" / "kicad" / "core.kicad_pcb"


def _plant_on_core(tmp_path, dx: float, side: float = 0.4) -> Path:
    """pinned core with a planted net /PLANT_GPIO following J1's USB_DP
    stretch `side` mm off it (shifted dx mm in x), on F.Cu."""
    from shapely.geometry import LineString
    bg = check_esd.geom.load_board(CORE)
    net = next(n for n in bg.nets if n.endswith("USB_DP"))
    g = check_esd.NetGraph(bg, net)
    j = next(p for p in bg.pads_of(net) if p.ref == "J1")
    u = next(p for p in bg.pads_of(net) if p.ref == "U2")
    best = g.paths_from(check_esd._pad_node(j))
    path = check_esd.NetGraph.walk(best, check_esd._pad_node(u))
    tracks = check_esd.stretch_tracks(g, path)
    longest = max(tracks, key=lambda t: t.length)
    assert longest.layer == "F.Cu"
    # the stretch's longest straight runs, each offset to one side
    segs = []
    for t in tracks:
        if t.length < 2.0:
            continue
        o = LineString(t.shape.coords).offset_curve(side)
        c = list(o.coords)
        segs.append(f'  (segment (start {c[0][0] + dx} {c[0][1]}) '
                    f'(end {c[-1][0] + dx} {c[-1][1]}) (width 0.2) '
                    '(layer "F.Cu") (net "/PLANT_GPIO"))\n')
    assert len(segs) >= 4
    text = CORE.read_text(encoding="utf-8").rstrip()
    assert text.endswith(")")
    out = tmp_path / "core.kicad_pcb"
    out.write_text(text[:-1] + "".join(segs) + ")\n", encoding="utf-8")
    return out


def test_planted_gpio_on_pinned_core(tmp_path):
    """#494 planted fault: a GPIO beside USB D+'s connector-to-clamp stretch
    on a pinned board gets a finding with its volts; moved out, none."""
    payload, _ = check_esd.run(["--pcb", str(_plant_on_core(tmp_path, 0.0))])
    hit = [v for v in payload["violations"]
           if v["kind"] == "esd_corridor_coupled"
           and v["victim"] == "/PLANT_GPIO"]
    assert hit, [v["kind"] for v in payload["violations"]]
    assert hit[0]["coupled_v"] > 3.6
    assert hit[0]["parallel_mm"] > 8
    assert hit[0]["corridor_mm"] == pytest.approx(2.2, abs=0.1)
    payload, _ = check_esd.run(["--pcb", str(_plant_on_core(tmp_path, 40.0))])
    assert not [v for v in payload["violations"]
                if v.get("victim") == "/PLANT_GPIO"]


def test_victim_limit_order():
    """Constraints beat the pin ratings, which beat the default."""
    rated = {"N": (5.5, "U1 pin 2: x")}
    assert check_esd.victim_limit({}, "N", rated) == rated["N"]
    assert check_esd.victim_limit({}, "M", rated)[0] == check_esd.VICTIM_ABS_MAX_V
    assert check_esd.victim_limit({"victim_abs_max_v": 12}, "N", rated)[0] == 12
    assert check_esd.victim_limit({"victim_abs_max_v": {"N*": 9}}, "N", rated)[0] == 9


def test_victim_abs_max_read_from_pin_ratings(tmp_path, monkeypatch):
    """A rated IC pin on the victim sets its limit, and names the source."""
    import re as _re
    import sim_board
    monkeypatch.setattr(sim_board, "load_pin_ratings", lambda *a: [{
        "match": "^AMP1", "pins": "^IN[+-]$", "abs_max_v": 26.0, "source": "ds",
        "_m": _re.compile("^AMP1", _re.I), "_p": _re.compile("^IN[+-]$")}])
    pad = ('(pad "2" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
           '(net "VICT") (pinfunction "IN+"))')
    fp = ('  (footprint "t:U3" (at 40 30) (layer "F.Cu")\n'
          '    (property "Reference" "U3" (at 0 0 0) (layer "F.SilkS"))\n'
          '    (property "Value" "AMP1" (at 0 0 0) (layer "F.Fab"))\n'
          f'    {pad})\n')
    bg = check_esd.geom.load_board(_pcb(tmp_path, fp))
    got = check_esd.rated_pins(bg, None, {"VICT"})
    assert got["VICT"][0] == 26.0 and "pin_ratings" in got["VICT"][1]


def test_loop_mutual_over_a_plane_closed_form():
    """Long lines over a plane: M(d) - M(image) tends to the textbook
    microstrip mutual mu0/4pi ln(1 + (2h/d)^2) per length."""
    l, d, h = 1000.0, 0.4, 0.2
    m = (emsolve.filament_mutual(0, l, 0, l, d)
         - emsolve.filament_mutual(0, l, 0, l, math.hypot(d, 2 * h)))
    want = 1e-7 * math.log(1 + (2 * h / d) ** 2) * l * 1e-3
    assert m == pytest.approx(want, rel=0.002)


# ---- clamp ratings (#310): reference/esd_clamps.yaml against the line

def _clamp_p(ref: str, net: str, y: float, props: dict) -> str:
    """A clamp at x = 8 with its line pad at (8, y), GND pad at (8, y + 2)
    and the given datasheet properties (MPN, LCSC)."""
    fp = _fp(ref, props.pop("Value", "ESD"), f"8 {y}",
             [("1", 0, 0, net), ("2", 0, 2, "GND")])
    extra = "".join(f'    (property "{k}" "{v}" (at 0 0 0) (layer "F.Fab"))\n'
                    for k, v in props.items())
    head, tail = fp.split("    (pad", 1)
    return head + extra + "    (pad" + tail


def _usb_pair(tmp_path, dp: dict, dn: dict) -> Path:
    """J1 D+/D- at (5, 10) / (5, 14), clamps D1 / D2 straight on them,
    on to U1; a ground via by each clamp."""
    j = _fp("J1", "USB-C", "5 10", [("1", 0, 0, "/USB_D+"),
                                    ("2", 0, 4, "/USB_D-"), ("3", 0, 8, "GND")])
    u = _fp("U1", "MCU", "30 10", [("1", 0, 0, "/USB_D+"), ("2", 0, 4, "/USB_D-")])
    body = (j + u + _clamp_p("D1", "/USB_D+", 10, dict(dp))
            + _clamp_p("D2", "/USB_D-", 14, dict(dn))
            + _seg(5, 10, 8, 10, "/USB_D+") + _seg(8, 10, 30, 10, "/USB_D+")
            + _seg(5, 14, 8, 14, "/USB_D-") + _seg(8, 14, 30, 14, "/USB_D-")
            + _via(8, 13) + _via(8, 17))
    return _pcb(tmp_path, body)


def _ratings(payload) -> dict:
    return {ln["net"]: ln.get("rating") for c in payload["checked"]
            for ln in c["lines"] if ln.get("clamp")}


ESD321 = {"MPN": "ESD321DPYR"}


def test_rated_clamp_on_usb_fs_passes(tmp_path):
    payload, kinds = _run(_usb_pair(tmp_path, ESD321, ESD321))
    assert not kinds & {"esd_clamp_cap", "esd_clamp_vrwm", "esd_pair_mismatch"}
    r = _ratings(payload)["/USB_D+"]
    assert r["interface"] == "usb_fs" and r["cap_pf"] == 1.1 and r["cap_kind"] == "max"
    assert r["cap"] == "pass" and r["budget_pf"] == 50.0
    assert r["hs_cap"] == "pass"    # 1.1 pF is under the HS budget too: a fact
    assert r["vrwm"] == 3.6 and r["working_v"] == 3.6 and r["vrwm_check"] == "pass"
    assert r["pair"] == "pass"


def test_clamp_over_the_hs_budget_is_an_error(tmp_path):
    srv = {"Value": "SRV05-4", "LCSC": "C85364"}
    pcb = _usb_pair(tmp_path, srv, srv)
    payload, kinds = _run(pcb, {"esd": {"interfaces": {"/USB_D*": "usb_hs"}}})
    caps = [v for v in payload["violations"] if v["kind"] == "esd_clamp_cap"]
    assert len(caps) == 2 and all(v["severity"] == "error" for v in caps)
    assert caps[0]["budget_pf"] == 4.0 and caps[0]["cap_pf"] == 5.0
    # at full speed (the default) the same part passes, the HS figure a fact
    payload, kinds = _run(pcb)
    assert "esd_clamp_cap" not in kinds
    r = _ratings(payload)["/USB_D-"]
    assert r["cap"] == "pass" and r["hs_cap"] == "fail"


def test_typical_only_capacitance_over_budget_is_a_warning(tmp_path):
    z = {"MPN": "ESD5Z5.0T1G"}
    payload, _ = _run(_usb_pair(tmp_path, z, z))
    caps = [v for v in payload["violations"] if v["kind"] == "esd_clamp_cap"]
    assert caps and all(v["severity"] == "warning" and v["cap_kind"] == "typ"
                        for v in caps)


def test_vrwm_below_the_line_voltage_is_an_error(tmp_path):
    payload, kinds = _run(_usb_pair(tmp_path, ESD321, ESD321),
                          {"esd": {"line_v": {"/USB_D*": 5}}})
    v = [x for x in payload["violations"] if x["kind"] == "esd_clamp_vrwm"]
    assert len(v) == 2 and v[0]["severity"] == "error"
    assert v[0]["vrwm"] == 3.6 and v[0]["working_v"] == 5


def test_mismatched_pair_is_a_warning(tmp_path):
    payload, kinds = _run(_usb_pair(tmp_path, ESD321, {"MPN": "TPD1E04U04DPLR"}))
    assert "esd_pair_mismatch" in kinds
    assert _ratings(payload)["/USB_D+"]["pair"] == "fail"


def test_clamp_with_no_row_is_not_judged(tmp_path):
    payload, kinds = _run(_usb_pair(tmp_path, {"MPN": "XYZ123"}, {"MPN": "XYZ123"}))
    assert not kinds & {"esd_clamp_cap", "esd_clamp_vrwm", "esd_pair_mismatch"}
    r = _ratings(payload)["/USB_D+"]
    assert r["row"] is None and r["cap"] == "not_judged"
    assert r["vrwm_check"] == "not_judged"
    assert any("no row" in w for w in r["why_not"])


def test_second_source_without_its_own_row_is_not_judged(tmp_path):
    # MCC's TPD1E04U04DPLR-TP has its own sheet: TI's row does not hold
    mcc = {"MPN": "TPD1E04U04DPLR-TP", "LCSC": "C41408060"}
    payload, _ = _run(_usb_pair(tmp_path, mcc, mcc))
    assert _ratings(payload)["/USB_D+"]["row"] is None
    payload, _ = _run(_usb_pair(tmp_path, {"MPN": "TPD1E04U04DPLR"},
                                {"MPN": "TPD1E04U04DPLR"}))
    assert "TPD1E04U04" in _ratings(payload)["/USB_D+"]["row"]
    # USBLC6-2 is rated only for the LCSC code whose sheet was read
    usb = {"Value": "USBLC6-2SC6"}
    payload, _ = _run(_usb_pair(tmp_path, usb, usb))
    assert _ratings(payload)["/USB_D+"]["row"] is None
    usb = {"Value": "USBLC6-2SC6", "LCSC": "C2827654"}
    payload, _ = _run(_usb_pair(tmp_path, usb, usb))
    assert _ratings(payload)["/USB_D+"]["cap_pf"] == 1.0


def test_unknown_interface_kind_is_not_judged(tmp_path):
    payload, kinds = _run(_usb_pair(tmp_path, ESD321, ESD321),
                          {"esd": {"interfaces": {"/USB_D*": "hdmi"}}})
    r = _ratings(payload)["/USB_D+"]
    assert r["interface"] is None and r["cap"] == "not_judged"
    assert "not one of" in r["interface_from"]


def test_usb_names_pair_up():
    for p, n in (("/USB_D+", "/USB_D-"), ("D_USB_P", "D_USB_N"),
                 ("/USB/DP", "/USB/DM")):
        a, b = check_esd.usb_data_pol(p), check_esd.usb_data_pol(n)
        assert a and b and a[0] == b[0] and {a[1], b[1]} == {"P", "N"}, (p, n)
    assert check_esd.usb_data_pol("/FPGA/TDI") is None


# ---- bipolar lines: the clamp's polarity against a line that swings both
# sides of ground (esd.bipolar_v)

def _two_lines(tmp_path, part: dict, gnd_b: str = "GND", net_a="/E1_RX",
               net_b="/LINE_B") -> Path:
    """J1 pins 1 / 2 on net_a / net_b, the same clamp part D1 / D2 straight
    on each, on to U1; D2's ground pin on gnd_b."""
    j = _fp("J1", "RJ45", "5 10", [("1", 0, 0, net_a), ("2", 0, 4, net_b),
                                   ("3", 0, 8, "GND")])
    u = _fp("U1", "LIU", "30 10", [("1", 0, 0, net_a), ("2", 0, 4, net_b)])
    d2 = _fp("D2", part.get("Value", "ESD"), "8 14",
             [("1", 0, 0, net_b), ("2", 0, 2, gnd_b)])
    extra = "".join(f'    (property "{k}" "{v}" (at 0 0 0) (layer "F.Fab"))\n'
                    for k, v in part.items() if k != "Value")
    head, tail = d2.split("    (pad", 1)
    body = (j + u + _clamp_p("D1", net_a, 10, dict(part))
            + head + extra + "    (pad" + tail
            + _seg(5, 10, 8, 10, net_a) + _seg(8, 10, 30, 10, net_a)
            + _seg(5, 14, 8, 14, net_b) + _seg(8, 14, 30, 14, net_b)
            + _via(8, 13) + _via(8, 17))
    return _pcb(tmp_path, body)


IP4220 = {"Value": "IP4220CZ6"}


def test_one_way_clamp_to_ground_on_a_bipolar_line_is_an_error(tmp_path):
    """The planted fault: a steering array (IP4220CZ6, one way, VF 0.7 V)
    with its ground pin on GND on an E1 line swinging +/-3.3 V; its twin on
    a line not marked bipolar is quiet."""
    payload, kinds = _run(_two_lines(tmp_path, IP4220),
                          {"esd": {"bipolar_v": {"/E1_*": 3.3}}})
    bad = [v for v in payload["violations"] if v["kind"] == "esd_clamp_bipolar"]
    assert len(bad) == 1, json.dumps(bad)
    v = bad[0]
    assert v["severity"] == "error" and v["net"] == "/E1_RX"
    assert v["vf"] == 0.7 and v["bipolar_v"] == 3.3 and v["polarity"] == "uni"
    assert v["ground_pins_on"] == ["GND"] and "ground-side diode" in v["msg"]
    r = _ratings(payload)
    assert r["/E1_RX"]["bipolar_check"] == "fail"
    assert r["/LINE_B"]["bipolar_check"] is None    # the quiet twin
    assert r["/LINE_B"]["bipolar_v"] is None


def test_peak_under_the_forward_drop_passes(tmp_path):
    payload, kinds = _run(_two_lines(tmp_path, IP4220),
                          {"esd": {"bipolar_v": {"/E1_*": 0.5}}})
    assert "esd_clamp_bipolar" not in kinds
    assert _ratings(payload)["/E1_RX"]["bipolar_check"] == "pass"


def test_one_way_clamp_with_no_ground_pin_is_not_judged(tmp_path):
    """A transformer's line side: the array's GND pin left floating, so
    it clamps only line to line (as ice1usb's U7 / U12)."""
    payload, kinds = _run(_two_lines(tmp_path, IP4220, gnd_b="unconnected-(D2-Pad2)",
                                     net_a="/LINE_A", net_b="/E1_TIP"),
                          {"esd": {"bipolar_v": {"/E1_*": 3.3}}})
    assert "esd_clamp_bipolar" not in kinds
    r = _ratings(payload)["/E1_TIP"]
    assert r["bipolar_check"] == "not_judged" and r["ground_pins_on"] == []
    assert any("line to line" in w for w in r["why_not"])


def test_two_way_clamp_is_judged_on_its_stand_off(tmp_path):
    pesd = {"Value": "PESD0402-140"}
    pcb = _two_lines(tmp_path, pesd)
    payload, kinds = _run(pcb, {"esd": {"bipolar_v": {"/E1_*": 12}}})
    assert "esd_clamp_bipolar" not in kinds
    assert _ratings(payload)["/E1_RX"]["bipolar_check"] == "pass"
    payload, kinds = _run(pcb, {"esd": {"bipolar_v": {"/E1_*": 15}}})
    v = [x for x in payload["violations"] if x["kind"] == "esd_clamp_bipolar"]
    assert len(v) == 1 and v[0]["polarity"] == "bi" and v[0]["vrwm"] == 14


def test_bipolar_line_without_polarity_or_vf_is_not_judged(tmp_path):
    # ESD441: one way, but its sheet gives no forward drop
    payload, kinds = _run(_two_lines(tmp_path, {"MPN": "ESD441DPLR"}),
                          {"esd": {"bipolar_v": 3.3}})
    assert "esd_clamp_bipolar" not in kinds
    r = _ratings(payload)["/E1_RX"]
    assert r["bipolar_check"] == "not_judged"
    assert any("forward drop" in w for w in r["why_not"])
    # USBLC6-2 (Msksemi): the row carries no polarity
    usb = {"Value": "USBLC6-2SC6", "LCSC": "C2827654"}
    payload, kinds = _run(_two_lines(tmp_path, usb), {"esd": {"bipolar_v": 3.3}})
    r = _ratings(payload)["/LINE_B"]
    assert r["bipolar_check"] == "not_judged"
    assert any("no polarity" in w for w in r["why_not"])


# #312: the goldens' esd blocks exempt two true findings so their verify runs
# stay clean. Drop the exemptions and the check must still find them.
@pytest.mark.parametrize("board,nets", [
    ("rf4", {"/RF_FEED"}),
    ("usbbuck4", {"/USB_DP", "/USB_DM"}),
])
def test_golden_exempt_nets_are_true_findings(tmp_path, board, nets):
    src = REPO / "tests" / "golden" / board
    cons = json.loads((src / "constraints.json").read_text(encoding="utf-8"))
    assert set(cons["esd"]["exempt_nets"]) == nets
    del cons["esd"]["exempt_nets"]
    c = tmp_path / "constraints.json"
    c.write_text(json.dumps(cons), encoding="utf-8")
    payload, _ = check_esd.run(["--pcb", str(src / f"{board}.kicad_pcb"),
                                "--constraints", str(c),
                                "--out", str(tmp_path / "esd.json")])
    hit = {v["net"] for v in payload["violations"]
           if v["kind"] == "esd_unclamped" and v["severity"] == "error"}
    assert hit == nets


# #1496: the five false groups the pinned boards' triage found (83 of 114
# hits false). Each group has a planted line it clears and a twin with the
# protection taken away that must fire again.
def _fp_lib(ref: str, value: str, at: str, pads: list[tuple], lib: str,
            props: dict | None = None) -> str:
    """_fp with the footprint's library name and extra properties."""
    body = " ".join(
        f'(pad "{n}" smd rect (at {x} {y}) (size 1 1) (layers "F.Cu") '
        f'(net "{net}"))' for n, x, y, net in pads)
    extra = "".join(f'    (property "{k}" "{v}" (at 0 0 0) (layer "F.Fab"))\n'
                    for k, v in (props or {}).items())
    return (f'  (footprint "{lib}" (at {at}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'{extra}    {body})\n')


J_PADS = [("1", 0, 0, "SIG"), ("2", 0, 2, "GND")]


@pytest.mark.parametrize("lib", [
    "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
    "Connector_PinSocket_2.54mm:PinSocket_1x02_P2.54mm_Vertical",
    "Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
    "Connector_JST:JST_SH_SM02B-SRSS-TB_1x02-1MP_P1.00mm_Horizontal",
    "Connector_JST:JST_ZH_B2B-ZR_1x02_P1.50mm_Vertical",
    "aiee:HDR-TH_2P-P2.54-V-M",
    # #1548: EasyEDA names a JST part by its part number
    "aiee:CONN-SMD_2P-P1.00_SM02B-SRSS-TB-LF-SN",
    "aiee:CONN-TH_2P-P2.00_S2B-PH-K-S",
    "aiee:CONN-SMD_4P-P1.50_SM04B-ZESS-TB",
    "aiee:CONN-TH_4P-P1.50_B4B-ZR",
])
def test_header_footprint_is_internal_and_external_brings_it_back(tmp_path, lib):
    j = _fp_lib("J1", "Conn_01x02", "5 10", J_PADS, lib)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    # not judged pin by pin as a port; one warning for the header (#1659)
    assert kinds == {"esd_header_unclamped"}
    assert payload["checked"][0]["internal_by_footprint"] == ["J1"]
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)),
                          {"esd": {"external": ["J1"]}})
    assert kinds == {"esd_unclamped"}


@pytest.mark.parametrize("lib", [
    "Connector_JST:JST_VH_B2P-VH_1x02_P3.96mm_Vertical",
    "Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical",
    "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm",
    "Connector_USB:USB_C_Receptacle_GCT_USB4105",
])
def test_field_wiring_footprints_stay_judged(tmp_path, lib):
    j = _fp_lib("J1", "Conn_01x02", "5 10", J_PADS, lib)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}


@pytest.mark.parametrize("lib,value", [
    ("aiee:CONN-TH_2P-P2.50_B2B-XH-A", "B2B-XH-A(LF)(SN)"),
    ("Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical", "B2B-XH-A"),
])
def test_jst_b2b_part_number_is_not_board_to_board(tmp_path, lib, value):
    """#1548: a JST XH's part number B2B-XH-A was read as "board-to-board"
    by its Value and skipped; XH is field wiring and stays judged."""
    j = _fp_lib("J1", value, "5 10", J_PADS, lib)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["internal_by_value"] == []


@pytest.mark.parametrize("value", ["B2B-Conn_01x10", "B2B_40P", "B2B"])
def test_generic_b2b_value_stays_internal(tmp_path, value):
    """#1856 review: only B2B plus a two-letter JST family is a part
    number; a generic B2B Value is still board-to-board."""
    j = _fp_lib("J1", value, "5 10", J_PADS, "cards:CONN_10P")
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert payload["status"] == "pass", kinds
    assert payload["checked"][0]["internal_by_value"] == ["J1"]


# k2293 (G6): connectors that mate with another board or a part inside the
# same product, by footprint or Value. esd.external keeps a ref judged.
DF12 = "Connector_Hirose:Hirose_DF12_DF12C3.0-60DS-0.5V_2x30_P0.50mm_Vertical"


@pytest.mark.parametrize("lib,value", [
    (DF12, "Conn_02x30"),
    ("Connector_Hirose:Hirose_DF40C-30DS-0.4V_2x15_P0.40mm_Vertical",
     "Conn_02x15"),
    ("Connector_Hirose:Hirose_DF14A-4P-1.25H_1x04_P1.25mm_Horizontal",
     "Conn_01x04"),
    ("Connector_FFC-FPC:Hirose_FH12-24S-0.5SH_1x24-1MP_P0.50mm_Horizontal",
     "Conn_01x24"),
    ("Connector_FFC-FPC:Hirose_FH34SRJ-8S-0.5SH_1x08-1MP_P0.50mm_Horizontal",
     "FH34SRJ-8S"),
    ("Connector_DIN:DIN41612_C_3x32_Male_Horizontal_THT", "Backplane"),
    ("gcm:EUROCARD_96", "Conn_03x32"),
    ("gcm:MODULE_RECEPTACLE", "5530843-4"),
    ("cards:FPC-20P_0.5mm", "Conn_01x20"),
    # #1548: the EasyEDA FH34 with the bare maker part number as Value
    ("aiee:FFC-SMD_12P-P0.50_FH34SRJ-12S-0.5SH", "FH34SRJ-12S-0.5SH(50)"),
])
def test_board_to_board_family_is_internal(tmp_path, lib, value):
    j = _fp_lib("J1", value, "5 10", J_PADS, lib)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert payload["status"] == "pass", kinds
    assert payload["checked"][0]["internal_board_to_board"] == ["J1"]


def test_df12_named_external_stays_judged(tmp_path):
    """The planted fault: a DF12 the designer lists in esd.external is a
    cable to the outside after all, and its unclamped line fires."""
    j = _fp_lib("J1", "Conn_02x30", "5 10", J_PADS, DF12)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)),
                          {"esd": {"external": ["J1"]}})
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["internal_board_to_board"] == []


@pytest.mark.parametrize("lib,value", [
    ("Connector_IDC:IDC-Header_2x05_P2.54mm_Vertical", "EXTERNAL I/O"),
    ("Connector_PCBEdge:BUS_PCIexpress_x1", "Card edge"),
    ("Connector_Hirose:Hirose_DF13-02P-1.25DSA_1x02_P1.25mm_Vertical",
     "Conn_01x02"),
    ("Connector_Generic:XFFCX_1x02", "Conn_01x02"),
])
def test_idc_card_edge_and_lookalikes_stay_judged(tmp_path, lib, value):
    j = _fp_lib("J1", value, "5 10", J_PADS, lib)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}


# G13: a connector whose name says nothing reaches the flat-flex class from
# its listing (footprint Description / Datasheet, or the parts.json row).
MAKER_FP = "maker:CONN-20P-BOTTOM"


@pytest.mark.parametrize("props", [
    {"Description": "FFC/FPC connector, 0.5 mm pitch, 20 pins, ZIF, bottom"},
    {"Description": "Flat flex cable connector, 20 positions"},
    {"Datasheet": "https://example.com/datasheets/fpc_zif_0.5mm.pdf"},
])
def test_unnamed_connector_with_ffc_listing_is_flat_flex(tmp_path, props):
    """The planted pair, first half: Conn_01x20 on a maker footprint whose
    listing says FFC / FPC is a flat-flex connector, not a cable outward."""
    j = _fp_lib("J1", "Conn_01x20", "5 10", J_PADS, MAKER_FP,
                {"MPN": "X1234-20", **props})
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert payload["status"] == "pass", kinds
    ck = payload["checked"][0]
    assert ck["internal_board_to_board"] == ["J1"]
    assert list(ck["flat_flex_by_listing"]) == ["J1"]


@pytest.mark.parametrize("props", [
    {"Description": "Board to board connector, 0.5 mm pitch, 20 pins"},
    {"Description": "Pin header, 1x20, 2.54 mm, vertical"},
    {"Description": "Generic connector, single row, 01x20", "Datasheet": "~"},
])
def test_same_part_with_header_or_b2b_listing_stays_judged(tmp_path, props):
    """The planted pair, second half: the same part with a board-to-board or
    header listing is no flat-flex by its listing, and its line fires."""
    j = _fp_lib("J1", "Conn_01x20", "5 10", J_PADS, MAKER_FP,
                {"MPN": "X1234-20", **props})
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["flat_flex_by_listing"] == {}


@pytest.mark.parametrize("row,cleared", [
    ({"description": "FPC connector 0.5mm 20P bottom contact ZIF"}, True),
    ({"category": "FFC, FPC (Flat Flexible) Connector Assemblies"}, True),
    ({"attributes": [{"name": "Type", "value": "FPC"}]}, True),
    ({"description": "Board to board connector 0.5mm 20P"}, False),
    ({"description": "Pin header 2.54mm 1x20"}, False),
])
def test_ffc_listing_from_the_parts_row(tmp_path, row, cleared):
    """The board says nothing; the maker / LCSC listing in parts.json does."""
    j = _fp_lib("J1", "Conn_01x20", "5 10", J_PADS, MAKER_FP)
    pcb = _pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10))
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "parts.json").write_text(json.dumps(
        {"parts": [{"refdes": ["J1"], "mpn": "X1234-20", **row}]}))
    payload, _ = check_esd.run(["--pcb", str(pcb), "--parts", str(parts)])
    kinds = {v["kind"] for v in payload["violations"]}
    if cleared:
        assert payload["status"] == "pass", kinds
        assert payload["checked"][0]["flat_flex_by_listing"]["J1"].startswith(
            "parts.json")
    else:
        assert kinds == {"esd_unclamped"}


@pytest.mark.parametrize("props", [
    {"MPN": "FPC-05F-20PH20"},
    {"LCSC Part": "FPC-05F-20PH20"},
    {"Manufacturer Part Number": "FFC2B28-20-G"},
    {"Mfr. #": "FPC-05F-20PH20"},
    {"Digikey": "FPC-20-ND"},
])
def test_part_number_field_never_says_ffc(tmp_path, props):
    """G13 review: a part-number field (MPN, LCSC, maker or distributor
    number) is the part number's own text, so FPC in it clears nothing."""
    j = _fp_lib("J1", "Conn_01x20", "5 10", J_PADS, MAKER_FP, props)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["flat_flex_by_listing"] == {}


def test_part_number_attribute_in_parts_row_never_says_ffc(tmp_path):
    j = _fp_lib("J1", "Conn_01x20", "5 10", J_PADS, MAKER_FP)
    pcb = _pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10))
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "parts.json").write_text(json.dumps({"parts": [{
        "refdes": ["J1"], "mpn": "FPC-05F-20PH20",
        "attributes": [{"name": "Manufacturer Part", "value": "FPC-05F-20PH20"}]}]}))
    payload, _ = check_esd.run(["--pcb", str(pcb), "--parts", str(parts)])
    assert {v["kind"] for v in payload["violations"]} == {"esd_unclamped"}


def test_ffc_listing_named_external_stays_judged(tmp_path):
    j = _fp_lib("J1", "Conn_01x20", "5 10", J_PADS, MAKER_FP,
                {"Description": "FFC/FPC connector, ZIF"})
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)),
                          {"esd": {"external": ["J1"]}})
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["flat_flex_by_listing"] == {}


# k2293 follow-up: a line that reaches no part it could damage (only other
# connectors' pads, series passives and LEDs) is not judged as unclamped.
def _no_ic(tail: str) -> str:
    j2 = _fp("J2", "Conn_02x04", "40 10", [("1", 0, 0, "SIG2")])
    r = _fp("R1", "330", "20 10", [("1", 0, 0, "SIG"), ("2", 1, 0, "SIG2")])
    return J1 + r + j2 + tail + _seg(5, 10, 20, 10)


def test_line_to_another_connector_only_has_no_victim(tmp_path):
    led = _fp_lib("D1", "LED", "30 12",
                  [("1", 0, 0, "SIG2"), ("2", 0, 1, "GND")],
                  "LED_SMD:LED_0603_1608Metric")
    payload, kinds = _run(_pcb(tmp_path, _no_ic(led)))
    assert payload["status"] == "pass", kinds
    line = payload["checked"][0]["lines"][0]
    assert line["no_victim"] and line["clamp"] is None


def test_pull_down_to_ground_alone_stays_judged(tmp_path):
    """A CC-style line: a resistor to ground and nothing onward (no other
    connector, no LED) is not a no-victim line; #1496 called these real."""
    r = _fp("R1", "5.1k", "20 10", [("1", 0, 0, "SIG"), ("2", 1, 0, "GND")])
    payload, kinds = _run(_pcb(tmp_path, J1 + r + _seg(5, 10, 20, 10)))
    assert kinds == {"esd_unclamped"}


@pytest.mark.parametrize("ref,value,pads", [
    # the quiet twin: an IC pin behind the resistor
    ("U2", "MCU", [("1", 0, 0, "SIG2")]),
    # a capacitor or a resistor network is a part the strike can hurt
    ("C2", "100nF", [("1", 0, 0, "SIG2"), ("2", 0, 2, "GND")]),
    ("RN1", "4x10k", [("1", 0, 0, "SIG2"), ("8", 0, 2, "X")]),
    # a diode that is no LED is a part too
    ("D1", "1N4148", [("1", 0, 0, "SIG2"), ("2", 0, 2, "GND")]),
])
def test_line_that_reaches_a_part_is_still_unclamped(tmp_path, ref, value,
                                                     pads):
    payload, kinds = _run(_pcb(tmp_path, _no_ic(_fp(ref, value, "45 10",
                                                    pads))))
    assert kinds == {"esd_unclamped"}
    assert "no_victim" not in payload["checked"][0]["lines"][0]


def _shunt(value: str, x: float = 8) -> str:
    return _fp("C1", value, f"{x} 10", [("1", 0, 0, "SIG"), ("2", 0, 2, "GND")])


def test_shunt_cap_at_the_pin_soaks_the_strike(tmp_path):
    pcb = _pcb(tmp_path, J1 + U1 + _shunt("2.2uF") + _seg(5, 10, 8, 10)
               + _seg(8, 10, 30, 10))
    payload, kinds = _run(pcb)
    assert payload["status"] == "pass", kinds
    sc = payload["checked"][0]["lines"][0]["shunt_c"]
    assert sc["ref"] == "C1" and sc["routed"] and sc["mm"] == pytest.approx(3.0)
    # 150 pF at 8 kV is 1.2 uC: 0.545 V on 2.2 uF
    assert sc["est_v"] == pytest.approx(150e-12 * 8e3 / 2.2e-6, abs=1e-3)


@pytest.mark.parametrize("value,x", [("100nF", 8), ("2.2uF", 40)])
def test_small_or_late_shunt_cap_is_no_clamp(tmp_path, value, x):
    """A 100 nF cap is no charge sink; a 2.2 uF one the strike meets only
    after the IC pin does not protect the pin."""
    pcb = _pcb(tmp_path, J1 + U1 + _shunt(value, x) + _seg(5, 10, 40, 10))
    payload, kinds = _run(pcb)
    assert kinds == {"esd_unclamped"}


def _ac_coupled(value: str, ic_first: bool = False, net="IN", **kw) -> str:
    """J1 -- C1 -- far net with the TVS D1 and U1, as an SMA input has it."""
    far = kw.get("far", "SIG")
    j = _fp("J1", "SMA", "5 10", [("1", 0, 0, net), ("2", 0, 2, "GND")])
    c = _fp("C1", value, "10 10", [("1", 0, 0, net), ("2", 2, 0, far)])
    d = _fp("D1", "PESD5V0S1BL", "15 10", [("1", 0, 0, far),
                                           ("2", 0, 2, "GND")])
    u2 = _fp("U2", "LNA", "8 10", [("1", 0, 0, net)]) if ic_first else ""
    return (j + c + d + u2 + U1 + _seg(5, 10, 10, 10, net)
            + _seg(12, 10, 30, 10, far) + _via(15, 13))


def _j1(payload) -> dict:
    return payload["checked"][0]["lines"][0]


def test_clamp_behind_a_series_capacitor_that_takes_the_charge(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _ac_coupled("100nF 50V")))
    assert payload["status"] == "pass", kinds
    # 150 pF at 8 kV is 1.2 uC: 12 V on 100 nF
    assert _j1(payload)["series_c"] == {
        "ref": "C1", "clamp": "D1", "nf": 100, "est_v": 12.0, "rated_v": 50}
    assert _j1(payload)["clamp"] == "D1"
    assert "not_judged" not in payload


def test_series_capacitor_with_no_rating_is_not_judged(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _ac_coupled("100nF")))
    assert payload["status"] == "pass", kinds
    assert payload["not_judged"] == [
        "J1 pin 1 (IN): clamp D1 behind series capacitor C1, which takes "
        "12 V of the strike, rating unknown"]


def test_small_series_capacitor_breaks_so_the_line_is_unclamped(tmp_path):
    # 1.2 uC on 1 nF is 1.2 kV: a 50 V part fails, a 2000 V one holds
    payload, kinds = _run(_pcb(tmp_path, _ac_coupled("1nF 50V")))
    assert kinds == {"esd_unclamped"}
    assert "would take 1200 V of the strike and is rated 50 V" in (
        payload["violations"][0]["msg"])
    # with no rating given, 1.2 kV is still too much
    payload, kinds = _run(_pcb(tmp_path, _ac_coupled("1nF")))
    assert kinds == {"esd_unclamped"}
    assert "has no rating given" in payload["violations"][0]["msg"]
    payload, kinds = _run(_pcb(tmp_path, _ac_coupled("1nF 2000V")))
    assert payload["status"] == "pass", kinds


def test_ic_ahead_of_the_series_capacitor_is_struck_first(tmp_path):
    _, kinds = _run(_pcb(tmp_path, _ac_coupled("100nF 50V", ic_first=True)))
    assert kinds == {"esd_behind_series"}


def test_capacitor_to_a_clamped_rail_is_no_series_clamp(tmp_path):
    _, kinds = _run(_pcb(tmp_path, _ac_coupled("100nF 50V", ic_first=True,
                                               far="+5V")))
    assert kinds == {"esd_unclamped"}


@pytest.mark.parametrize("fp,row,volts", [
    ({"value": "100nF", "props": {"Voltage": "16V"}}, None, 16),
    ({"value": "100nF"}, {"attributes": [
        {"name": "Voltage Rating", "value": "25V"}]}, 25),
    ({"value": "100nF"}, {"description": "50V 100nF X7R 0402"}, 50),
    ({"value": "100nF"}, {}, None)])
def test_cap_rated_v_reads_field_then_row(fp, row, volts):
    assert check_esd.cap_rated_v(fp, row) == volts


def _magjack(value: str, props: dict | None = None) -> str:
    return _fp_lib("J1", value, "5 10", J_PADS,
                   "Connector_RJ:RJ45_Hanrun_HR911105A_Horizontal"
                   if "HR911105" in value else "Connector_RJ:RJ45_Amphenol",
                   props)


PAIR = {"diff_pairs": [{"p": "SIG", "n": "SIG_N"}]}


def test_magjack_lines_sit_behind_the_transformer(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _magjack("HR911105A") + U1), PAIR)
    assert payload["status"] == "pass", kinds
    c = payload["checked"][0]
    assert c["barriers"] == ["J1"] and c["lines"][0]["barrier"] == "J1"
    # a plain RJ45 has no transformer in it: back to unclamped
    payload, kinds = _run(_pcb(tmp_path, _magjack("RJ45") + U1), PAIR)
    assert kinds == {"esd_unclamped"}
    # named in the constraints instead
    payload, kinds = _run(_pcb(tmp_path, _magjack("RJ45") + U1),
                          {**PAIR, "esd": {"barriers": ["J1"]}})
    assert payload["status"] == "pass"


# #1587: a barrier connector's pin that is not a declared transformer line
# (a magjack's LED lead) goes straight to the board

def _led_jack(extra: str = "", at: float | None = None) -> str:
    """Magjack J1 at (5, 10): pin 1 /LED_LINK on to U1 at (30, 10), the
    track broken at x = at (where a part's pad sits on it)."""
    j = _fp_lib("J1", "HR911105A", "5 10",
                [("1", 0, 0, "/LED_LINK"), ("2", 0, 2, "GND")],
                "Connector_RJ:RJ45_Hanrun_HR911105A_Horizontal")
    u = _fp("U1", "PHY", "30 10", [("1", 0, 0, "/LED_LINK")])
    track = (_seg(5, 10, 30, 10, "/LED_LINK") if at is None else
             _seg(5, 10, at, 10, "/LED_LINK") + _seg(at, 10, 30, 10, "/LED_LINK"))
    return j + u + track + extra


def _led_shunt(value: str, x: float) -> str:
    return _fp("C1", value, f"{x} 10",
               [("1", 0, 0, "/LED_LINK"), ("2", 0, 2, "GND")])


def test_magjack_led_with_no_guard_warns(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _led_jack()))
    assert kinds == {"magjack_led_unprotected"}
    v = payload["violations"][0]
    assert v["severity"] == "warning" and v["refs"] == ["J1"]
    line = payload["checked"][0]["lines"][0]
    assert line["barrier"] == "J1" and line["barrier_unprotected"]


@pytest.mark.parametrize("cons", [
    {"diff_pairs": [{"p": "/LED_LINK", "n": "/LED_ACT"}]},
    {"diff_pairs": [["/LED_LINK", "/LED_ACT"]]},
    {"voltages": [{"net": "/LED_LINK", "voltage": 3.3}]},
    {"nets": [{"net": "/LED_LINK", "voltage": 3.3}]}])
def test_magjack_declared_line_is_not_judged(tmp_path, cons):
    payload, kinds = _run(_pcb(tmp_path, _led_jack()), cons)
    assert "magjack_led_unprotected" not in kinds, kinds


def test_magjack_pair_by_name_is_not_judged(tmp_path):
    """TXP / TXN on the same jack pair by name; a lone TXP does not."""
    j = _fp_lib("J1", "HR911105A", "5 10",
                [("1", 0, 0, "/ETH_TXP"), ("2", 0, 2, "/ETH_TXN"),
                 ("3", 0, 4, "GND")],
                "Connector_RJ:RJ45_Hanrun_HR911105A_Horizontal")
    u = _fp("U1", "PHY", "30 10", [("1", 0, 0, "/ETH_TXP"),
                                   ("2", 0, 2, "/ETH_TXN")])
    payload, kinds = _run(_pcb(tmp_path, j + u))
    assert "magjack_led_unprotected" not in kinds, kinds
    assert all(x["barrier_pair_by_name"]
               for x in payload["checked"][0]["lines"])
    lone = (j + u).replace("/ETH_TXN", "/ETH_RX")
    payload, kinds = _run(_pcb(tmp_path, lone))
    v = [x for x in payload["violations"]
         if x["kind"] == "magjack_led_unprotected"]
    assert len(v) == 2


def test_magjack_supply_pin_is_not_judged(tmp_path):
    body = _led_jack().replace("/LED_LINK", "+3V3")
    payload, kinds = _run(_pcb(tmp_path, body))
    assert "magjack_led_unprotected" not in kinds, kinds


@pytest.mark.parametrize("value,x,ok", [
    ("100pF", 8, True), ("1nF", 14, True), ("47pF", 8, False),
    ("100pF", 20, False)])
def test_magjack_led_shunt_cap_near_the_pin(tmp_path, value, x, ok):
    """100 pF or more to ground within 10 mm of track covers the pin; a
    smaller or farther C does not."""
    payload, kinds = _run(_pcb(tmp_path, _led_jack(_led_shunt(value, x), x)))
    assert ("magjack_led_unprotected" not in kinds) == ok, kinds
    g = payload["checked"][0]["lines"][0].get("barrier_guard")
    if ok:
        assert g["ref"] == "C1" and g["by"] == "shunt_c" and g["routed"]
        assert g["mm"] == pytest.approx(x - 5)


@pytest.mark.parametrize("x,ok", [(8, True), (25, False)])
def test_magjack_led_clamp_near_the_pin(tmp_path, x, ok):
    d = _fp("D1", "PESD5V0S1BL", f"{x} 10",
            [("1", 0, 0, "/LED_LINK"), ("2", 0, 2, "GND")])
    payload, kinds = _run(_pcb(tmp_path, _led_jack(d, x)))
    assert ("magjack_led_unprotected" not in kinds) == ok, kinds
    if ok:
        g = payload["checked"][0]["lines"][0]["barrier_guard"]
        assert g["ref"] == "D1" and g["by"] == "clamp"


def test_magjack_led_unrouted_uses_the_straight_line(tmp_path):
    body = _led_jack(_led_shunt("100pF", 9)).replace(
        _seg(5, 10, 30, 10, "/LED_LINK"), "")
    payload, kinds = _run(_pcb(tmp_path, body))
    assert "magjack_led_unprotected" not in kinds
    g = payload["checked"][0]["lines"][0]["barrier_guard"]
    assert not g["routed"] and g["mm"] == pytest.approx(4.0)


# #1587: VBUS with no PD contract stands at the USB 2.0 maximum, 5.25 V

def _vbus(value: str) -> str:
    j = _fp("J1", "USB-C", "5 10", [("1", 0, 0, "VBUS"), ("2", 0, 2, "GND")])
    d = _fp("D1", value, "8 10", [("1", 0, 0, "VBUS"), ("2", 0, 2, "GND")])
    u = _fp("U1", "LDO", "30 10", [("1", 0, 0, "VBUS")])
    return (j + d + u + _seg(5, 10, 8, 10, "VBUS") + _seg(8, 10, 30, 10, "VBUS")
            + _via(8, 13))


def test_vbus_without_contract_is_rated_at_5v25(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _vbus("ESD5Z5.0T1G")))
    v = [x for x in payload["violations"] if x["kind"] == "esd_clamp_vrwm"]
    assert len(v) == 1 and v[0]["severity"] == "error"
    assert v[0]["vrwm"] == 5.0 and v[0]["working_v"] == 5.25
    r = payload["checked"][0]["lines"][0]["rating"]
    assert "Table 7-7" in r["working_v_from"]
    # a 5.5 V stand-off clears the maximum
    payload, kinds = _run(_pcb(tmp_path, _vbus("ESD441")))
    assert "esd_clamp_vrwm" not in kinds


@pytest.mark.parametrize("contract,fails", [(5.0, False), (9.0, True)])
def test_vbus_declared_contract_is_used(tmp_path, contract, fails):
    payload, kinds = _run(_pcb(tmp_path, _vbus("ESD5Z5.0T1G")),
                          {"pd_source": {"contract_v": contract}})
    assert ("esd_clamp_vrwm" in kinds) == fails, kinds
    r = payload["checked"][0]["lines"][0]["rating"]
    assert r["working_v"] == contract
    assert r["working_v_from"] == "pd_source.contract_v"


def _rail_behind(series: str, net: str = "+12V") -> Path:
    j = _fp("J1", "DC jack", "5 10", [("1", 0, 0, net), ("2", 0, 2, "GND")])
    s = _fp(series, "PPTC", "10 10", [("1", 0, 0, net), ("2", 1, 0, net + "_F")])
    d = _fp("D1", "SMBJ15A", "14 10", [("1", 0, 0, net + "_F"), ("2", 0, 2, "GND")])
    u = _fp("U1", "BUCK", "30 10", [("1", 0, 0, net + "_F")])
    return j + s + d + u + _via(14, 13)


def test_rail_tvs_behind_its_input_fuse_is_the_usual_order(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _rail_behind("F1")))
    assert payload["status"] == "pass", kinds
    line = payload["checked"][0]["lines"][0]
    assert line["series"] == "F1" and line["series_fuse"]
    # a sheet's /12V_IN is a rail by its leaf name
    payload, kinds = _run(_pcb(tmp_path, _rail_behind("F1", "/12V_IN")))
    assert payload["status"] == "pass", kinds
    # a resistor or ferrite ahead of the TVS still crosses the strike first
    payload, kinds = _run(_pcb(tmp_path, _rail_behind("R1")))
    assert kinds == {"esd_behind_series"}
    # and a signal line behind a fuse still warns
    payload, kinds = _run(_pcb(tmp_path, _rail_behind("F1", "SIG")))
    assert kinds == {"esd_behind_series"}


def test_abs_max_from_the_library_extraction_counts_part_wide_rows(tmp_path):
    """INA186A1 (C2058311): IN+/IN- are rated -0.3..42 V part-wide in hwde's
    library extraction; a board whose parts/ has no copy reads it there, and
    without the library it is unrated."""
    import sim_inrush
    fp = _fp_lib("U3", "INA186A1", "40 30",
                 [("4", 0, 0, "VICT"), ("3", 1, 0, "+3V3")], "t:U3")
    bg = check_esd.geom.load_board(_pcb(tmp_path, fp))
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "parts.json").write_text(json.dumps(
        {"parts": [{"refdes": ["U3"], "lcsc": "C2058311", "mpn": "INA186A1"}]}))
    got = check_esd.rated_pins(bg, parts, {"VICT"})
    assert got["VICT"][0] == pytest.approx(42.0), got
    comps = {"U3": {"ref": "U3", "kind": "U", "value": "INA186A1",
                    "pins": {"4": {"net": "VICT", "fn": "4"}}}}
    raw = {"U3": {"refdes": ["U3"], "lcsc": "C2058311"}}
    rated, unrated = sim_inrush.pin_abs_max({"comps": comps}, raw, parts,
                                            {"VICT"})
    assert not any(r["net"] == "VICT" and r["max_v"] == 42.0 for r in rated)


PINNED_ESD = {
    "core": "pinned/core/kicad/core.kicad_pcb",
    "digits-v1": "pinned/digits-v1/kicad/digits-pcb.kicad_pcb",
    "lite-main": "pinned/lite-main/kicad/lite-main.kicad_pcb",
    "minuet-v3": "pinned/minuet-v3/kicad/minuet.kicad_pcb",
    "oasis-v0-2": "pinned/oasis-v0-2/kicad/pcb.kicad_pcb",
    "hwde-led-test": "boards/hwde-led-test/kicad/hwde-led-test.kicad_pcb",
}


def test_pinned_boards_keep_every_real_esd_hit():
    """#1496 bar: all 32 hits triaged real stay found, and what is left
    beyond them is the known false ones with a stated reason."""
    real, false, got = set(), set(), set()
    for board, rel in PINNED_ESD.items():
        pcb = REPO / rel
        known = json.loads((REPO / "pinned" / "known" / f"{board}.json")
                           .read_text(encoding="utf-8"))["known"]
        for k in known:
            if k.get("check") == "check_esd":
                (real if k["verdict"] == "real" else false).add(
                    (board, k["kind"], k["net"], tuple(k["refs"])))
        cdir = pcb.parent.parent
        cons = cdir / "constraints.json"
        viols, _ = check_esd.check(
            pcb, json.loads(cons.read_text()) if cons.is_file() else None,
            cdir / "parts" if (cdir / "parts").is_dir() else None)
        got |= {(board, v["kind"], v["net"], tuple(v["refs"])) for v in viols}
    assert len(real) == 32
    assert real <= got, sorted(real - got)
    assert got - real <= false, sorted(got - real - false)


# G7 (k2307): old header names, module pinouts, jack LED leads, crystals on
# X refs and the shield pin. Each has a planted fault and a quiet twin.
def _fp_pins(ref: str, value: str, at: str, pads: list[tuple],
             lib: str) -> str:
    """_fp_lib with pin names: pads (number, x, y, net, pinfunction)."""
    body = " ".join(
        f'(pad "{n}" smd rect (at {x} {y}) (size 1 1) (layers "F.Cu") '
        f'(net "{net}")' + (f' (pinfunction "{fn}")' if fn else "") + ")"
        for n, x, y, net, fn in pads)
    return (f'  (footprint "{lib}" (at {at}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'    {body})\n')


R_SIG = _fp("R1", "1k", "15 10", [("1", 0, 0, "SIG"), ("2", 1, 0, "SIG_R")])
U_SIG_R = _fp("U1", "MCU", "30 10", [("1", 0, 0, "SIG_R")])


@pytest.mark.parametrize("lib", [
    "Pin_Headers:Pin_Header_Straight_1x02",
    "Connect:PINHEAD1-6",
    "lab11-connectors:PINHEAD2-4",
])
def test_old_header_name_is_internal_unless_wired_to_an_ic(tmp_path, lib):
    j = _fp_lib("P1", "HEADER", "5 10", J_PADS, lib)
    # quiet twin: the line reaches the MCU through a resistor
    payload, kinds = _run(_pcb(tmp_path, j + R_SIG + U_SIG_R))
    assert payload["status"] == "pass", kinds
    c = payload["checked"][0]
    assert c["old_header_names"] == ["P1"]
    assert c["lines"][0]["internal_header"]
    # planted: the pin wires straight to an MCU pin, so it stays judged
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}
    # and esd.external keeps it judged all the same
    payload, kinds = _run(_pcb(tmp_path, j + R_SIG + U_SIG_R),
                          {"esd": {"external": ["P1"]}})
    assert kinds == {"esd_unclamped"}


def test_new_style_name_that_only_looks_old_stays_judged(tmp_path):
    j = _fp_lib("P1", "HEADER", "5 10", J_PADS, "myparts:PIN_HEAD_JACK")
    payload, kinds = _run(_pcb(tmp_path, j + R_SIG + U_SIG_R))
    assert kinds == {"esd_unclamped"}


@pytest.mark.parametrize("lib", [
    "MDBTMicro_library:ProMicro",
    "lab11-connectors:SIGNPOST_MODULE_GENERIC",
])
def test_module_pinout_is_internal_by_footprint(tmp_path, lib):
    j = _fp_lib("J1", "ProMicro board pinout", "5 10", J_PADS, lib)
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert payload["status"] == "pass", kinds
    assert payload["checked"][0]["internal_module"] == ["J1"]
    # planted: the same ref and Value on a plain footprint stays judged
    j = _fp_lib("J1", "ProMicro board pinout", "5 10", J_PADS,
                "Connector_USB:USB_Micro-B")
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}


def test_a_library_named_after_a_module_hides_no_connector(tmp_path):
    """The Pro Micro's own board: its library carries the module's name, and
    its USB-C socket is still a socket."""
    j = _fp_lib("J5", "USB-C 16P", "5 10", J_PADS,
                "SparkFun_ProMicro-RP2040:USB-C-16P_4LAYER-PADS")
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["internal_module"] == []


def test_a_castellated_row_is_the_modules_own_pins(tmp_path):
    j = _fp_lib("J3", "1X02_CASTELLATED", "5 10", J_PADS, "lib:EDGE_1X02")
    line = U1 + _seg(5, 10, 30, 10)
    payload, kinds = _run(_pcb(tmp_path, j.replace(
        '(size 1 1)', '(size 1 1) (property pad_prop_castellated)') + line))
    assert payload["status"] == "pass", kinds
    assert payload["checked"][0]["internal_module"] == ["J3"]
    # planted: the same row with plain pads is a connector
    payload, kinds = _run(_pcb(tmp_path, j + line))
    assert kinds == {"esd_unclamped"}


RJ_LIB = "Connector_RJ:RJ45_Amphenol_RJHSE538X-02"


def _jack(led_pad: str, sig_net="TIP", fn=None, lib=RJ_LIB) -> str:
    """X5: one RJ signal pin (pad 1) and one LED lead on `led_pad`, which
    runs through RN1 (a 4-resistor array, element 1: pads 1 and 8) to
    U3's LED driver pin."""
    x = _fp_pins("X5", "RJ45_2x", "5 10",
                 [("1", 0, 0, sig_net, None), (led_pad, 0, 2, "LEDK", fn),
                  ("SH", 0, 4, "GND", None)], lib)
    rn = _fp_lib("RN1", "33R", "15 10",
                 [(str(i), i, 0, {1: "LEDK", 8: "LEDDRV"}.get(i, f"N{i}"))
                  for i in range(1, 9)], "Resistor_SMD:R_Array_Convex_4x0603")
    u3 = _fp("U3", "LED driver", "30 12", [("4", 0, 0, "LEDDRV")])
    u4 = _fp("U4", "PHY", "30 10", [("1", 0, 0, sig_net)])
    return x + rn + u3 + u4


def test_jack_led_lead_by_pad_map_is_cleared_signal_pin_stays(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _jack("9")))
    nets = {v["net"] for v in payload["violations"]}
    # quiet twin: the LED lead (pad 9 in the RJHSE538X pad map) is cleared
    assert "LEDK" not in nets
    led = next(l for l in payload["checked"][0]["lines"] if l["net"] == "LEDK")
    assert led["jack_led"]
    # planted: the signal pin on the same part stays judged
    assert nets == {"TIP"} and kinds == {"esd_unclamped"}
    # planted: pad 7 is a signal pad in that map, so it stays judged too
    payload, _ = _run(_pcb(tmp_path, _jack("7")))
    assert {v["net"] for v in payload["violations"]} == {"TIP", "LEDK"}
    # planted: on another footprint pad 9 means nothing
    payload, _ = _run(_pcb(tmp_path, _jack("9", lib="Connector_RJ:RJ45_x")))
    assert {v["net"] for v in payload["violations"]} == {"TIP", "LEDK"}


def test_jack_led_lead_by_pin_name_needs_a_resistor_to_a_driver(tmp_path):
    lib = "Connector_RJ:RJ45_x"
    payload, _ = _run(_pcb(tmp_path, _jack("11", fn="LED_K", lib=lib)))
    assert {v["net"] for v in payload["violations"]} == {"TIP"}
    # planted: an LED-named pin wired straight to the driver stays judged
    x = _fp_pins("X5", "RJ45", "5 10", [("11", 0, 2, "LEDK", "LED_K")], lib)
    u = _fp("U3", "LED driver", "30 12", [("4", 0, 0, "LEDK")])
    payload, kinds = _run(_pcb(tmp_path, x + u))
    assert kinds == {"esd_unclamped"}


@pytest.mark.parametrize("lib,value", [
    ("Crystal:Crystal_SMD_MicroCrystal_CM9V-T1A-2Pin_1.6x1.0mm", "32.768kHz"),
    ("Oscillator:Oscillator_DIP-8", "ECS-2200BX-500"),
    ("t:X1", "16MHz"),
])
def test_crystal_on_an_x_ref_is_no_connector(tmp_path, lib, value):
    x = _fp_lib("X1", value, "5 10", [("1", 0, 0, "XIN"), ("2", 2, 0, "XOUT")],
                lib)
    u = _fp("U1", "MCU", "30 10", [("1", 0, 0, "XIN"), ("2", 0, 2, "XOUT")])
    payload, kinds = _run(_pcb(tmp_path, x + u))
    assert not payload["violations"], kinds
    c = payload["checked"][0]
    assert c["crystals"] == ["X1"] and c["connectors"] == []


def test_x_jack_stays_a_connector_and_a_crystal_is_a_victim(tmp_path):
    # planted: an RJ45 / USB-C on an X ref is still a connector
    x3 = _fp_lib("X3", "GPIO", "5 10", J_PADS,
                 "Connector_RJ:RJ45_Amphenol_RJHSE5380")
    payload, kinds = _run(_pcb(tmp_path, x3 + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}
    # a jack line that only reaches a crystal hits a victim now, where an
    # X ref used to count as another connector
    xt = _fp_lib("X1", "16MHz", "20 10", [("1", 0, 0, "SIG"), ("2", 2, 0, "XO")],
                 "Crystal:Crystal_HC49")
    payload, kinds = _run(_pcb(tmp_path, J1 + xt))
    assert kinds == {"esd_unclamped"}


def _usbc_shield(fn: str, to: str, r2: str = "1M") -> Path:
    j = _fp_pins("J1", "USB-C", "5 10",
                 [("A5", 0, 0, "CC1", "CC1"), ("S1", 0, 4, "SHLD", fn)],
                 "Connector_USB:USB_C_Receptacle")
    r = _fp("R1", "5k1", "10 10", [("1", 0, 0, "CC1"), ("2", 1, 0, "GND")])
    c = _fp("C1", "100n", "10 14", [("1", 0, 0, "GND"), ("2", 1, 0, "SHLD")])
    r2 = _fp("R2", r2, "12 14", [("1", 0, 0, "SHLD"), ("2", 1, 0, to)])
    u = _fp("U1", "MCU", "30 14", [("1", 0, 0, "OTHER")])
    return j + r + c + r2 + u


def test_shield_pin_with_rc_to_ground_is_recorded(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _usbc_shield("SHIELD", "GND")))
    nets = {v["net"] for v in payload["violations"]}
    assert "SHLD" not in nets and "CC1" in nets
    sh = next(l for l in payload["checked"][0]["lines"] if l["net"] == "SHLD")
    assert sh["shield_rc"]
    # planted: the RC's resistor goes to a signal, not ground
    payload, _ = _run(_pcb(tmp_path, _usbc_shield("SHIELD", "OTHER", "1k")))
    assert "SHLD" in {v["net"] for v in payload["violations"]}
    # a 1M to a signal is a high series R, unrated (G8): not judged
    payload, _ = _run(_pcb(tmp_path, _usbc_shield("SHIELD", "OTHER")))
    assert "SHLD" not in {v["net"] for v in payload["violations"]}
    assert any("SHLD" in n and "rating unknown" in n
               for n in payload["not_judged"])
    # planted: the same net on a pin not named for the shield stays judged
    payload, _ = _run(_pcb(tmp_path, _usbc_shield("SBU1", "GND")))
    assert "SHLD" in {v["net"] for v in payload["violations"]}


# G8: a Tag-Connect programming footprint, by footprint / library name
@pytest.mark.parametrize("lib", [
    "lab11-connectors:TC2030-IDC",
    "Connector:Tag-Connect_TC2050-IDC-NL_2x05_P1.27mm_Vertical",
])
def test_tag_connect_pad_to_mcu_is_not_judged(tmp_path, lib):
    j = _fp_lib("P4", "JLINK-TC", "5 10", J_PADS, lib)
    # planted: the pad wires straight to an MCU pin: recorded not judged,
    # not cleared
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert payload["status"] == "pass", kinds
    c = payload["checked"][0]
    assert c["tag_connect"] == ["P4"]
    assert c["lines"][0]["not_judged"] == "programming header"
    assert payload["not_judged"] == ["P4 pin 1 (SIG): programming header"]
    # quiet twin: through a resistor, no IC pin on the net: internal
    payload, kinds = _run(_pcb(tmp_path, j + R_SIG + U_SIG_R))
    assert payload["status"] == "pass", kinds
    assert payload["checked"][0]["lines"][0]["internal_header"]
    assert "not_judged" not in payload
    # esd.external keeps it judged all the same
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)),
                          {"esd": {"external": ["P4"]}})
    assert kinds == {"esd_unclamped"}


def test_tag_connect_matched_on_footprint_not_ref_or_value(tmp_path):
    # planted: TC2030 in the Value only, on a plain footprint, stays judged
    j = _fp_lib("P4", "TC2030", "5 10", J_PADS, "Connector_USB:USB_Micro-B")
    payload, kinds = _run(_pcb(tmp_path, j + U1 + _seg(5, 10, 30, 10)))
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["tag_connect"] == []


def _lead(r_value: str, r2_value: str | None = None,
          pull: str | None = "10M") -> str:
    """J1 pin 1 (LEAD) -> R1 (r_value) -> [R2 (r2_value) ->] INP at U1, and
    an optional pull-down R9 from LEAD to GND."""
    j = _fp("J1", "ELECTRODE", "5 10", [("1", 0, 0, "LEAD"), ("2", 0, 2, "GND")])
    mid = "MID" if r2_value else "INP"
    body = j + _fp("R1", r_value, "12 10", [("1", 0, 0, "LEAD"), ("2", 1, 0, mid)])
    if r2_value:
        body += _fp("R2", r2_value, "16 10", [("1", 0, 0, "MID"), ("2", 1, 0, "INP")])
    if pull:
        body += _fp("R9", pull, "12 14", [("1", 0, 0, "LEAD"), ("2", 1, 0, "GND")])
    return body + _fp("U1", "AFE", "30 10", [("1", 0, 0, "INP")])


def test_high_series_r_rated_chain_clears(tmp_path):
    # two 10M 6KV in series: 12 kV >= the 8 kV level, cited from the Value
    payload, kinds = _run(_pcb(tmp_path, _lead("10M 6KV", "10M 6KV")))
    assert payload["status"] == "pass", kinds
    line = payload["checked"][0]["lines"][0]
    assert line["series_r"] == [["R1", "R2"]] and line["series_r_kv"] == 12
    assert line["series_r_rated"] and "not_judged" not in payload
    # one 10M 6KV: rated below the level, not judged and says so
    payload, kinds = _run(_pcb(tmp_path, _lead("10M 6KV")))
    assert payload["status"] == "pass", kinds
    assert payload["not_judged"] == [
        "J1 pin 1 (LEAD): high series R, rated 6 kV, below the 8 kV level"]
    # and clears at a 6 kV level asked
    payload, kinds = _run(_pcb(tmp_path, _lead("10M 6KV")),
                          {"esd": {"level_kv": 6}})
    assert payload["checked"][0]["lines"][0]["series_r_rated"]


def test_high_series_r_unrated_is_not_judged(tmp_path):
    # the ECG lead case: 180k with no rating, a 10M bias to ground
    payload, kinds = _run(_pcb(tmp_path, _lead("180k")))
    assert payload["status"] == "pass", kinds
    line = payload["checked"][0]["lines"][0]
    assert line["not_judged"] == "high series R, rating unknown"
    assert line["series_r_kv"] is None and not line.get("series_r_rated")
    assert payload["not_judged"] == [
        "J1 pin 1 (LEAD): high series R, rating unknown"]


@pytest.mark.parametrize("r_value", ["47k", "1k", "0R"])
def test_low_series_r_stays_judged(tmp_path, r_value):
    # planted: below 100 k the line stays an unclamped error
    payload, kinds = _run(_pcb(tmp_path, _lead(r_value)))
    assert kinds == {"esd_unclamped"}
    assert "not_judged" not in payload


def test_high_series_r_with_another_part_on_the_pin_stays_judged(tmp_path):
    # planted: an IC pin sits on the connector's own net beside the 180k
    body = _lead("180k") + _fp("U2", "MCU", "30 20", [("1", 0, 0, "LEAD")])
    payload, kinds = _run(_pcb(tmp_path, body))
    assert kinds == {"esd_unclamped"}


def _supply(net: str, cap: str | None = "100n") -> str:
    """J1 pin 1 on `net` to U1's supply pin, and C1 (cap) from `net` to GND
    beside U1 (past the IC, so no shunt C clears the line)."""
    j = _fp("J1", "CONN", "5 10", [("1", 0, 0, net), ("2", 0, 2, "GND")])
    u = _fp("U1", "MCU", "30 10", [("1", 0, 0, net)])
    c = (_fp("C1", cap, "34 10", [("1", 0, 0, net), ("2", 1, 0, "GND")])
         if cap else "")
    return j + u + c + _seg(5, 10, 30, 10, net) + _seg(30, 10, 34, 10, net)


def test_decoupled_rail_pin_is_a_supply_pin_not_judged(tmp_path):
    # quiet twin (G9): +3V3 with 100n to ground is no signal victim
    payload, kinds = _run(_pcb(tmp_path, _supply("+3V3")))
    assert payload["status"] == "pass", kinds
    line = payload["checked"][0]["lines"][0]
    assert line["supply_pin"] == "C1"
    assert payload["not_judged"] == [
        "J1 pin 1 (+3V3): supply pin, decoupled by C1"]
    # bulk C counts too, and the sheet leaf name
    payload, kinds = _run(_pcb(tmp_path, _supply("/power/3V3_MCU", "10u")))
    assert payload["status"] == "pass", kinds


@pytest.mark.parametrize("net,cap", [
    ("+3V3", None),          # a rail name with no C to ground
    ("VCC_SENSE", None),     # a signal named like a rail, no C
    ("VDD_IO", "1n"),        # an RC filter's 1 nF is no decoupling
])
def test_rail_name_without_decoupling_stays_judged(tmp_path, net, cap):
    payload, kinds = _run(_pcb(tmp_path, _supply(net, cap)))
    assert kinds == {"esd_unclamped"}
    assert "not_judged" not in payload


def test_signal_with_c_to_ground_stays_judged(tmp_path):
    # planted: a signal name with 100n to ground is still a signal
    payload, kinds = _run(_pcb(tmp_path, _supply("LOGIC_IN")))
    assert kinds == {"esd_unclamped"}
    assert [v["severity"] for v in payload["violations"]] == ["error"]


def test_rail_by_netclass_or_constraints_not_by_name(tmp_path):
    # a rail the name does not show: a Pwr_* netclass, or constraints power
    pcb = _pcb(tmp_path, _supply("MAIN_SUPPLY"))
    payload, kinds = _run(pcb)
    assert kinds == {"esd_unclamped"}
    pcb.with_suffix(".kicad_pro").write_text(json.dumps({"net_settings": {
        "netclass_patterns": [{"pattern": "MAIN_*", "netclass": "Pwr_3V3"}]}}),
        encoding="utf-8")
    payload, kinds = _run(pcb)
    assert payload["status"] == "pass", kinds
    pcb.with_suffix(".kicad_pro").unlink()
    payload, kinds = _run(pcb, {"power": [{"net": "MAIN_SUPPLY"}]})
    assert payload["status"] == "pass", kinds


def test_rail_decoupled_only_at_the_floor_says_so(tmp_path):
    # G9 follow-up: a lone 10 nF is the weakest decoupling that clears
    payload, kinds = _run(_pcb(tmp_path, _supply("+12V", "10n")))
    assert payload["status"] == "pass", kinds
    assert payload["not_judged"] == [
        "J1 pin 1 (+12V): supply pin, decoupled by C1 10n, at the 10 nF floor"]


# G10: a two-way TVS (KiCad D_TVS: pins A1 / A2, no K) is a clamp when one
# pin is on ground and a voltage in its Value or its listing shows a TVS.
SOD = "Diode_SMD:D_SOD-323"


def _two_way(value: str, a1_net="GND", props: dict | None = None) -> str:
    """D18 at x = 8: A2 on SIG at (8, 10), A1 on `a1_net` at (8, 12)."""
    body = (f'(pad "1" smd rect (at 0 2) (size 1 1) (layers "F.Cu") '
            f'(net "{a1_net}") (pinfunction "A1_1")) '
            f'(pad "2" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
            f'(net "SIG") (pinfunction "A2_2"))')
    extra = "".join(f'    (property "{k}" "{v}" (at 0 0 0) (layer "F.Fab"))\n'
                    for k, v in (props or {}).items())
    return (f'  (footprint "{SOD}" (at 8 10) (layer "F.Cu")\n'
            f'    (property "Reference" "D18" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'{extra}    {body})\n')


def _tvs_board(tmp_path, d: str) -> Path:
    return _pcb(tmp_path, J1 + U1 + d + _seg(5, 10, 8, 10)
                + _seg(8, 10, 30, 10) + _via(8, 13))


@pytest.mark.parametrize("value", ["20V", "5V0", "3.3V"])
def test_two_way_tvs_to_ground_is_a_clamp(tmp_path, value):
    payload, kinds = _run(_tvs_board(tmp_path, _two_way(value)))
    assert payload["status"] == "pass", kinds
    c = payload["checked"][0]
    assert c["two_way_tvs"] == ["D18"]
    line = c["lines"][0]
    assert line["clamp"] == "D18"
    assert line["clamp_two_way"] == "A1/A2 pins and a voltage in the Value"


def test_two_way_tvs_by_its_listing_is_a_clamp(tmp_path):
    d = _two_way("SD20", props={
        "Description": "Bidirectional transient-voltage-suppression diode"})
    payload, kinds = _run(_tvs_board(tmp_path, d))
    assert payload["status"] == "pass", kinds
    assert payload["checked"][0]["lines"][0]["clamp_two_way"] == (
        "the part listing says bidirectional TVS")


def test_two_way_tvs_between_two_signals_stays_judged(tmp_path):
    # planted twin: the same A1/A2 part from SIG to SIG2, not to ground
    payload, kinds = _run(_tvs_board(tmp_path, _two_way("20V", "SIG2")))
    assert kinds == {"esd_unclamped"}
    assert payload["checked"][0]["two_way_tvs"] == []
    assert "not_judged" not in payload


@pytest.mark.parametrize("value", ["D", "BAV99", "1N4148"])
def test_a1_a2_diode_with_no_tvs_sign_is_not_judged(tmp_path, value):
    # a plain A1/A2 diode to ground is no proof of a clamp: not cleared
    payload, kinds = _run(_tvs_board(tmp_path, _two_way(value)))
    assert "esd_unclamped" not in kinds
    assert payload["checked"][0]["two_way_tvs"] == []
    assert payload["not_judged"] == [
        "J1 pin 1 (SIG): two-way diode D18 to ground, not shown to be a TVS"]


# G11: a solder jumper open by default ends the no-victim walk; a bridged or
# closed one stays in the line, so the MCU behind it is still a victim.
SJ_OPEN = "Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm"
SJ_SHUT = "Jumper:SolderJumper-2_P1.3mm_Bridged_RoundedPad1.0x1.5mm"


def _behind_jumper(tmp_path, lib: str, value: str, direct: bool = False):
    """J1 SIG -> JP1 -> SIG_B -> U1, and with `direct` SIG also to U2."""
    jp = _fp_lib("JP1", value, "15 10",
                 [("1", 0, 0, "SIG"), ("2", 1.3, 0, "SIG_B")], lib)
    u = _fp("U1", "MCU", "30 10", [("1", 0, 0, "SIG_B")])
    body = J1 + jp + u + _seg(5, 10, 15, 10) + _seg(16.3, 10, 30, 10, "SIG_B")
    if direct:
        body += _fp("U2", "MCU", "30 20", [("1", 0, 0, "SIG")])
    return _pcb(tmp_path, body)


@pytest.mark.parametrize("lib,value", [
    (SJ_OPEN, "SolderJumper_2_Open"),
    (SJ_OPEN, "JP"),                                    # footprint marks it
    ("Resistor_SMD:R_1206_3216Metric", "SolderJumper_2_Open"),  # Value does
    ("t:pad2", "Open"),
])
def test_open_jumper_ends_the_walk(tmp_path, lib, value):
    payload, kinds = _run(_behind_jumper(tmp_path, lib, value))
    assert payload["status"] == "pass", kinds
    assert payload["checked"][0]["lines"][0]["no_victim"]


@pytest.mark.parametrize("lib,value", [
    (SJ_SHUT, "SolderJumper_2_Bridged"),
    (SJ_OPEN, "SolderJumper_2_Bridged"),     # the Value says it is closed
    ("Jumper:SolderJumper-3_P1.3mm_Bridged12_RoundedPad1.0x1.5mm", "JP"),
    ("Connector_PinHeader_2.54mm:PinHeader_1x02", "Jumper"),  # no marking
    ("t:pad2", "OPEN_DRAIN"),                # a word, not the jumper's state
])
def test_closed_or_unmarked_jumper_stays_judged(tmp_path, lib, value):
    payload, kinds = _run(_behind_jumper(tmp_path, lib, value))
    assert kinds == {"esd_unclamped"}


def test_open_jumper_does_not_hide_a_direct_victim(tmp_path):
    # SIG also wires straight to U2: the open jumper clears nothing
    payload, kinds = _run(_behind_jumper(tmp_path, SJ_OPEN,
                                         "SolderJumper_2_Open", direct=True))
    assert kinds == {"esd_unclamped"}


# G12: a supply pin with no C on its own net is decoupled one hop away,
# across a two-pin jumper marked Bridged, Closed or Shorted, onto a rail.
def _across(tmp_path, lib: str, value: str, ref: str = "JP1",
            far: str = "+3V3", cap: str | None = "100n",
            pintype: str | None = None) -> Path:
    """J1 pin 1 on 3V3_MCU to U2; `ref` (lib, value) from 3V3_MCU to `far`,
    where U1 and C1 (cap) to GND sit; `pintype` on U1's pin if given."""
    j = _fp("J1", "CONN", "5 10", [("1", 0, 0, "3V3_MCU"), ("2", 0, 2, "GND")])
    u2 = _fp("U2", "MCU", "12 20", [("1", 0, 0, "3V3_MCU")])
    jp = _fp_lib(ref, value, "15 10",
                 [("1", 0, 0, "3V3_MCU"), ("2", 1.3, 0, far)], lib)
    pt = f' (pintype "{pintype}")' if pintype else ""
    u1 = (f'  (footprint "t:U1" (at 30 10) (layer "F.Cu")\n'
          f'    (property "Reference" "U1" (at 0 0 0) (layer "F.SilkS"))\n'
          f'    (property "Value" "MCU" (at 0 0 0) (layer "F.Fab"))\n'
          f'    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
          f'(net "{far}"){pt}))\n')
    c = (_fp("C1", cap, "34 10", [("1", 0, 0, far), ("2", 1, 0, "GND")])
         if cap else "")
    return _pcb(tmp_path, j + u2 + jp + u1 + c + _seg(5, 10, 15, 10, "3V3_MCU")
                + _seg(5, 10, 12, 20, "3V3_MCU")
                + _seg(16.3, 10, 30, 10, far) + _seg(30, 10, 34, 10, far))


def test_bridged_jumper_onto_decoupled_rail_clears(tmp_path):
    # planted: J1 -> JP1 (bridged) -> +3V3 with 100 nF is a supply pin
    payload, kinds = _run(_across(tmp_path, SJ_SHUT, "SolderJumper_2_Bridged"))
    assert payload["status"] == "pass", kinds
    line = payload["checked"][0]["lines"][0]
    assert line["supply_pin"] == "C1"
    assert line["supply_via"] == ["JP1", "+3V3"]
    assert payload["not_judged"] == [
        "J1 pin 1 (3V3_MCU): supply pin, decoupled by C1, "
        "across closed JP1 on +3V3"]


@pytest.mark.parametrize("lib,value", [
    (SJ_SHUT, "JP"),                            # the footprint says bridged
    ("t:pad2", "Jumper_Closed"),
    ("t:pad2", "SolderJumper_2_Shorted"),
])
def test_closed_jumper_marked_any_way_clears(tmp_path, lib, value):
    payload, kinds = _run(_across(tmp_path, lib, value))
    assert payload["status"] == "pass", kinds


@pytest.mark.parametrize("lib,value,ref", [
    (SJ_OPEN, "SolderJumper_2_Open", "JP1"),               # open jumper
    ("Resistor_SMD:R_0603_1608Metric", "0R", "R1"),        # a resistor
    ("Inductor_SMD:L_0603_1608Metric", "FB 600R", "FB1"),  # a ferrite
    ("Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
     "Conn_01x02", "J5"),                                  # a plain header
    ("Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
     "Jumper", "JP1"),                                     # no closed mark
])
def test_not_crossed_unless_marked_closed(tmp_path, lib, value, ref):
    # the same board with JP1 open, or a part in its place, stays judged
    payload, kinds = _run(_across(tmp_path, lib, value, ref=ref))
    assert kinds == {"esd_unclamped"}
    assert "not_judged" not in payload


@pytest.mark.parametrize("far,cap,pintype", [
    ("LOGIC_IN", "100n", None),         # bridged onto a signal, not a rail
    ("+3V3", "1n", None),               # the far C is below the floor
    ("+3V3", None, None),               # no C across the jumper either
    ("GND", "100n", None),              # ground is no rail to cross onto
])
def test_across_jumper_needs_a_decoupled_rail(tmp_path, far, cap, pintype):
    payload, kinds = _run(_across(tmp_path, SJ_SHUT, "SolderJumper_2_Bridged",
                                  far=far, cap=cap, pintype=pintype))
    assert kinds == {"esd_unclamped"}


def test_far_rail_by_its_supply_pin_and_the_floor(tmp_path):
    # a far net named like a signal is a rail when a power_in pin is on it
    payload, kinds = _run(_across(tmp_path, SJ_SHUT, "SolderJumper_2_Bridged",
                                  far="MCU_SUPPLY", pintype="power_in"))
    assert payload["status"] == "pass", kinds
    payload, kinds = _run(_across(tmp_path, SJ_SHUT, "SolderJumper_2_Bridged",
                                  far="MCU_SUPPLY"))
    assert kinds == {"esd_unclamped"}
    payload, kinds = _run(_across(tmp_path, SJ_SHUT, "SolderJumper_2_Bridged",
                                  cap="10n"))
    assert payload["not_judged"] == [
        "J1 pin 1 (3V3_MCU): supply pin, decoupled by C1 10n, at the 10 nF "
        "floor, across closed JP1 on +3V3"]


def test_one_hop_only(tmp_path):
    # JP1 bridged onto +3V3 with no C, JP2 bridged on to +3V3_B with 100 nF:
    # the second hop is not taken
    body = (_fp("J1", "CONN", "5 10", [("1", 0, 0, "3V3_MCU"),
                                       ("2", 0, 2, "GND")])
            + _fp("U2", "MCU", "12 20", [("1", 0, 0, "3V3_MCU")])
            + _fp_lib("JP1", "SolderJumper_2_Bridged", "15 10",
                      [("1", 0, 0, "3V3_MCU"), ("2", 1.3, 0, "+3V3")], SJ_SHUT)
            + _fp_lib("JP2", "SolderJumper_2_Bridged", "20 10",
                      [("1", 0, 0, "+3V3"), ("2", 1.3, 0, "+3V3_B")], SJ_SHUT)
            + _fp("C1", "100n", "34 10", [("1", 0, 0, "+3V3_B"),
                                          ("2", 1, 0, "GND")])
            + _seg(5, 10, 15, 10, "3V3_MCU") + _seg(5, 10, 12, 20, "3V3_MCU")
            + _seg(16.3, 10, 20, 10, "+3V3") + _seg(21.3, 10, 34, 10, "+3V3_B"))
    payload, kinds = _run(_pcb(tmp_path, body))
    assert kinds == {"esd_unclamped"}


def _blocked_input(anode_pad: str = "2", fuse: bool = True,
                   net: str = "/12V_IN") -> Path:
    """#1578: J1 -> F1 -> D1 (series reverse-polarity Schottky) -> /VIN,
    where D3 (SMBJ33A) clamps to ground."""
    cathode_pad = "1" if anode_pad == "2" else "2"
    mid = net + "_F" if fuse else net
    j = _fp("J1", "Screw terminal", "5 10",
            [("1", 0, 0, net), ("2", 0, 2, "GND")])
    f = (_fp("F1", "Fuse 2A", "10 10", [("1", 0, 0, net), ("2", 1, 0, mid)])
         if fuse else "")
    d = _fp("D1", "SS310", "14 10", [(anode_pad, 0, 0, mid),
                                     (cathode_pad, 1, 0, "/VIN")])
    t = _fp("D3", "SMBJ33A", "18 10", [("1", 0, 0, "/VIN"), ("2", 0, 2, "GND")])
    u = _fp("U1", "BUCK", "30 10", [("1", 0, 0, "/VIN")])
    return j + f + d + t + u + _via(18, 13)


@pytest.mark.parametrize("fuse", [True, False])
def test_tvs_behind_a_blocking_diode_is_behind_series_not_unclamped(
        tmp_path, fuse):
    payload, kinds = _run(_pcb(tmp_path, _blocked_input(fuse=fuse)))
    assert kinds == {"esd_behind_series"}
    line = payload["checked"][0]["lines"][0]
    assert line["clamp"] == "D3"
    assert line["series_chain"] == (["F1", "D1"] if fuse else ["D1"])
    v = next(v for v in payload["violations"]
             if v["kind"] == "esd_behind_series")
    assert v["severity"] == "warning"
    assert "F1 (fuse)" in v["msg"] or not fuse
    assert "D1 (blocking diode)" in v["msg"]


def test_a_diode_whose_cathode_faces_the_connector_is_not_walked(tmp_path):
    payload, kinds = _run(_pcb(tmp_path, _blocked_input(anode_pad="1")))
    assert kinds == {"esd_unclamped"}


def test_blocking_diode_pin_names_beat_pad_order(tmp_path):
    """Pads named A / K say which side is the anode, whatever the pad
    numbers: here pad 1 is the anode, on the connector side."""
    body = _blocked_input(anode_pad="1").replace(
        '(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
        '(net "/12V_IN_F"))',
        '(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
        '(net "/12V_IN_F") (pinfunction "A"))').replace(
        '(pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu") '
        '(net "/VIN"))',
        '(pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu") '
        '(net "/VIN") (pinfunction "K"))')
    assert body.count("pinfunction") == 2
    payload, kinds = _run(_pcb(tmp_path, body))
    assert kinds == {"esd_behind_series"}
    assert payload["checked"][0]["lines"][0]["series_chain"] == ["F1", "D1"]


def test_a_sheet_rail_is_power_by_its_leaf_name(tmp_path):
    """k4356: /12V_IN is a power line by its leaf name, so its clamp is
    rated against the rail's 12 V; an unclamped one is a warning."""
    payload, kinds = _run(_pcb(tmp_path, _blocked_input()))
    line = payload["checked"][0]["lines"][0]
    assert line["power"] is True
    r = line["rating"]
    assert r["working_v"] == 12 and r["working_v_from"] == "the rail's name"
    assert r["vrwm"] == 33 and r["vrwm_check"] == "pass"
    # a stand-off below the rail's 12 V is caught now
    low = _blocked_input().replace('"SMBJ33A"', '"SMBJ5.0A"')
    payload, kinds = _run(_pcb(tmp_path, low))
    assert "esd_clamp_vrwm" in kinds
    # and an unclamped sheet rail warns, as a top-level +12V does
    j = _fp("J1", "Screw terminal", "5 10",
            [("1", 0, 0, "/12V_IN"), ("2", 0, 2, "GND")])
    u = _fp("U1", "BUCK", "30 10", [("1", 0, 0, "/12V_IN")])
    payload, kinds = _run(_pcb(tmp_path, j + u))
    v = [v for v in payload["violations"] if v["kind"] == "esd_unclamped"]
    assert v and all(x["severity"] == "warning" for x in v)


def test_a_rail_by_the_constraints_power_list_is_power(tmp_path):
    """A net the constraints `power` list names is a rail whatever its
    name: unclamped, it warns as a named rail does."""
    j = _fp("J1", "Screw terminal", "5 10",
            [("1", 0, 0, "MOTOR"), ("2", 0, 2, "GND")])
    u = _fp("U1", "DRIVER", "30 10", [("1", 0, 0, "MOTOR")])
    pcb = _pcb(tmp_path, j + u)
    payload, kinds = _run(pcb)
    assert payload["checked"][0]["lines"][0]["power"] is False
    payload, kinds = _run(pcb, {"power": [{"net": "MOTOR"}]})
    assert payload["checked"][0]["lines"][0]["power"] is True
    v = [v for v in payload["violations"] if v["kind"] == "esd_unclamped"]
    assert v and all(x["severity"] == "warning" for x in v)


# ----------------------------- a header with bare signal pins (#1659, item 1)

HDR = "Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical"


def _header(nets, lib=HDR):
    """J1, a header with one pin per net, 2 mm apart from (5, 5)."""
    return _fp_lib("J1", "Conn_01x05", "5 5",
                   [(str(k + 1), 0, 2 * k, n) for k, n in enumerate(nets)],
                   lib)


def _ic(nets, ref="U1"):
    return _fp(ref, "TMP117", "30 5",
               [(str(k + 1), 0, 2 * k, n) for k, n in enumerate(nets)])


I2C = ["+3V3", "GND", "SDA", "SCL", "ALERT"]


def test_a_sensor_header_with_no_clamp_is_one_warning(tmp_path):
    payload, _ = _run(_pcb(tmp_path, _header(I2C) + _ic(I2C)))
    (v,) = payload["violations"]
    assert (v["kind"], v["severity"]) == ("esd_header_unclamped", "warning")
    assert v["nets"] == ["SDA", "SCL", "ALERT"]      # not the supply pins
    assert v["refs"] == ["J1", "U1"]


def test_a_clamped_sensor_header_is_quiet_and_counts_as_judged(tmp_path):
    d = _fp("D1", "PESD3V3L4UG", "9 5",
            [(str(k + 1), 0, 2 * k, n)
             for k, n in enumerate(["GND", "SDA", "SCL", "ALERT"])])
    payload, kinds = _run(_pcb(tmp_path, _header(I2C) + d + _ic(I2C)))
    assert kinds == set()
    assert not payload.get("nothing_to_judge")
    assert payload["checked"][0]["headers"]["J1"]["unclamped"] == []


def test_one_clamped_line_does_not_clear_the_others(tmp_path):
    payload, _ = _run(_pcb(tmp_path, _header(I2C) + _ic(I2C) + _fp(
        "D1", "PESD5V0S1BL", "9 9", [("1", 0, 0, "SDA"), ("2", 0, 2, "GND")])))
    (v,) = payload["violations"]
    assert v["nets"] == ["SCL", "ALERT"]


@pytest.mark.parametrize("cons", [
    {"esd": {"internal": ["J1"]}},
    {"esd": {"exempt_nets": ["SDA", "SCL", "ALERT"]}},
])
def test_constraints_clear_a_header(tmp_path, cons):
    assert _run(_pcb(tmp_path, _header(I2C) + _ic(I2C)), cons)[1] == set()


@pytest.mark.parametrize("nets,judged", [
    (["+3V3", "GND", "SWCLK", "SWDIO", "NRST"], False),
    (["+3V3", "GND", "/SWCLK", "/UART_TX", "/UART_RX"], False),
    (["+3V3", "GND", "TCK", "TMS", "TDI"], False),
    (["+3V3", "GND", "UART_TX", "UART_RX", "N1"], True),  # a data cable
    (["+3V3", "GND", "SWCLK", "SWDIO", "SDA"], True),     # a bus on it too
])
def test_a_programming_header_is_named_not_judged(tmp_path, nets, judged):
    payload, kinds = _run(_pcb(tmp_path, _header(nets) + _ic(nets)))
    assert kinds == ({"esd_header_unclamped"} if judged else set())
    assert payload["checked"][0]["headers_not_judged"] == (
        {} if judged else {"J1": "programming header"})


@pytest.mark.parametrize("pins,judged", [(10, True), (11, False)])
def test_a_big_header_is_read_as_board_to_board(tmp_path, pins, judged):
    nets = [f"IO{k}" for k in range(pins)]
    payload, kinds = _run(_pcb(tmp_path, _header(nets) + _ic(nets)))
    assert kinds == ({"esd_header_unclamped"} if judged else set())
    assert ("J1" in payload["checked"][0]["headers_not_judged"]) != judged


def test_a_header_with_nothing_straight_on_an_ic_is_quiet(tmp_path):
    r = _fp("R1", "1k", "10 9", [("1", 0, 0, "SDA"), ("2", 1, 0, "SDA_IC")])
    body = _header(["+3V3", "GND", "SDA"]) + r + _ic(["+3V3", "GND", "SDA_IC"])
    assert _run(_pcb(tmp_path, body))[1] == set()


@pytest.mark.parametrize("nets,debug", [
    (["/BOOT", "/EN", "/RXD0", "/TXD0"], True),   # an ESP32's own
    (["/SWDIO", "/SWCLK"], True),
    (["/RXD0", "/TXD0"], False),                  # a cable to another board
    (["/EN"], False),
    (["/LBO", "/EN"], False),
    (["/EN", "/NRST", "/SDA"], False)])
def test_debug_only_needs_a_debug_line_and_nothing_else(nets, debug):
    assert check_esd.debug_only(nets) is debug


@pytest.mark.parametrize("value, behind", [
    ("10k", False), ("1k", False), ("1", True), ("0", True), ("", True)])
def test_a_rails_pull_up_does_not_lead_to_the_signals_clamp(
        tmp_path, value, behind):
    """A connector's +3V3 pin with a pull-up to SDA, whose clamp is D1: the
    strike on the rail doesn't cross 10 k to a clamp, so the rail has none
    (PCB-0015-B's J3). A small series resistor does lead to it."""
    j = _fp("J1", "USB-C", "5 10", [("1", 0, 0, "+3V3"), ("2", 0, 2, "GND")])
    u = _fp("U1", "MCU", "30 10", [("1", 0, 0, "+3V3"), ("2", 0, 4, "SDA")])
    r = _fp("R1", value, "8 10", [("1", 0, 0, "+3V3"), ("2", 0, 4, "SDA")])
    d = _fp("D1", "PESD5V0S1BL", "12 14", [("1", 0, 0, "SDA"),
                                          ("2", 0, 2, "GND")])
    _, kinds = _run(_pcb(tmp_path, j + u + r + d))
    assert ("esd_behind_series" in kinds) is behind, kinds
    assert ("esd_unclamped" in kinds) is not behind, kinds


# ------------------------------------------------ the clamp on a supply, L60

def _fed(tmp_path, clamp_x, *, clamp="SMAJ16A", j2="", f1=True, extra="",
            u_x=30):
    """J1 -> F1 -> +12V along y 10: F1 comes out at x 12, U1 at u_x, the clamp
    at clamp_x. GND is a pour on the back."""
    first = "VIN" if f1 else "+12V"
    body = _fp("J1", "DC jack", "5 10", [("1", 0, 0, first),
                                         ("2", 0, 3, "GND")])
    if f1:
        body += _fp("F1", "2A", "10 10", [("1", 0, 0, "VIN"),
                                          ("2", 2, 0, "+12V")])
        body += _seg(5, 10, 10, 10, "VIN") + _seg(12, 10, 50, 10, "+12V")
    else:
        body += _seg(5, 10, 50, 10, "+12V")
    body += _fp("U1", "buck", f"{u_x} 10", [("1", 0, 0, "+12V"),
                                            ("2", 0, 3, "GND")])
    body += _fp("D1", clamp, f"{clamp_x} 10", [("1", 0, 0, "+12V"),
                                               ("2", 0, 2, "GND")])
    body += _via(clamp_x, 13) + _seg(clamp_x, 12, clamp_x, 13, "GND")
    pcb = _pcb(tmp_path, body + j2 + extra + _gnd_plane())
    payload, kinds = _run(pcb)
    return ([v for v in payload["violations"]
             if v["kind"] == "esd_clamp_after_load"],
            {f["net"]: f for f in payload["checked"][0]["supply_order"]})


def test_supply_clamp_behind_the_fuse_and_the_converter(tmp_path):
    late, order = _fed(tmp_path, 45)
    assert len(late) == 1
    v = late[0]
    assert (v["severity"], v["net"]) == ("warning", "+12V")
    assert v["refs"] == ["D1", "F1", "U1"]
    assert v["clamp_mm"] == pytest.approx(33, abs=1.1)
    assert v["ics_mm"]["U1"] == pytest.approx(18, abs=1.1)
    assert order["+12V"]["via"] == ["J1", "F1"]


@pytest.mark.parametrize("x, found", [(16, 0), (31, 0), (34, 1)])
def test_supply_clamp_ahead_or_level_is_quiet(tmp_path, x, found):
    """Ahead of U1 (at 30), a tie within 2 mm, and just behind."""
    late, order = _fed(tmp_path, x)
    assert len(late) == found
    assert order["+12V"]["clamp"] == "D1"


def test_a_second_clamp_ahead_settles_it(tmp_path):
    front = _fp("D2", "SMAJ16A", "15 10", [("1", 0, 0, "+12V"),
                                           ("2", 0, 2, "GND")])
    late, order = _fed(tmp_path, 45, extra=front)
    assert late == [] and order["+12V"]["clamp"] == "D2"


def test_an_array_for_data_lines_is_not_the_one_to_move(tmp_path):
    """Its supply pin is on +12V too, but it stands by its own connector."""
    line = _fp("U9", "sensor", "55 20", [("1", 0, 0, "DATA")])
    pcb_extra = line + _seg(45, 20, 55, 20, "DATA")
    late, order = _fed(tmp_path, 50, extra=pcb_extra)
    assert len(late) == 1       # a plain clamp there is flagged
    array = _fp("D3", "USBLC6-2", "45 10", [
        ("1", 0, 0, "+12V"), ("2", 0, 2, "GND"), ("3", 0, 10, "DATA")])
    late, order = _fed(tmp_path, 16, extra=pcb_extra + array)
    assert late == []


def test_a_supply_made_on_the_board_is_passed_over(tmp_path):
    """L1 from U1's switching node makes +12V, which leaves by J1: the clamp by
    the converter is no fault."""
    sw = (_fp("L1", "10uH", "40 20", [("1", 0, 0, "SW"), ("2", 5, 0, "+12V")])
          + _fp("U2", "boost", "35 20", [("1", 0, 0, "SW")])
          + _seg(35, 20, 40, 20, "SW") + _seg(45, 20, 45, 10, "+12V"))
    late, order = _fed(tmp_path, 45, extra=sw)
    assert late == []
    assert order["+12V"]["not_judged"] == "made on the board (L1)"


def test_supply_that_feeds_a_filter_coil_is_not_made_by_it(tmp_path):
    """A coil with a capacitor behind it filters +12V for U2: U2 sits on its
    far side like a converter would, and +12V still comes in at J1."""
    flt = (_fp("L1", "10uH", "40 20", [("1", 0, 0, "VF"), ("2", 5, 0, "+12V")])
           + _fp("U2", "module", "35 20", [("1", 0, 0, "VF"),
                                           ("2", 0, 3, "GND")])
           + _fp("C1", "10uF", "37 23", [("1", 0, 0, "VF"),
                                         ("2", 2, 0, "GND")])
           + _seg(35, 20, 40, 20, "VF") + _seg(45, 20, 45, 10, "+12V"))
    late, order = _fed(tmp_path, 45, extra=flt)
    assert len(late) == 1, order
