"""check_si: which nets need signal integrity, and what it asks of them.

Synthetic 4-layer boards (In1 GND, In2 GND) carry one fast net each; the
goldens must come out clean and the si-unterminated-clock mutant caught.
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
import check_si  # noqa: E402
import impedance  # noqa: E402

GOLDEN = REPO / "tests" / "golden"

PLANES = "".join(f"""  (zone (net "GND") (layer "{ly}")
    (polygon (pts (xy 0 0) (xy 120 0) (xy 120 40) (xy 0 40)))
    (filled_polygon (layer "{ly}")
      (pts (xy 0 0) (xy 120 0) (xy 120 40) (xy 0 40))))
""" for ly in ("In1.Cu", "In2.Cu"))


def seg(x0, y0, x1, y1, net, w=0.2, layer="F.Cu"):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width {w}) '
            f'(layer "{layer}") (net "{net}"))\n')


def fp(ref, x, y, value, pads):
    """pads: [(number, dx, net)]"""
    body = "".join(f'    (pad "{n}" smd rect (at {dx} 0) (size 0.6 0.6) '
                   f'(layers "F.Cu") (net "{net}"))\n' for n, dx, net in pads)
    return (f'  (footprint "t:{ref}" (at {x} {y}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'{body}  )\n')


def board(tmp_path, body, cons=None, planes=None):
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal)
    (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 120 40) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{PLANES if planes is None else planes}{body})
"""
    p = tmp_path / "b.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    argv = ["--pcb", str(p)]
    if cons is not None:
        c = tmp_path / "constraints.json"
        c.write_text(json.dumps(cons), encoding="utf-8")
        argv += ["--constraints", str(c)]
    payload, _ = check_si.run(argv)
    return payload


def kinds(payload):
    return sorted((v["kind"], v["net"]) for v in payload["violations"])


# ------------------------------------------------------------ classing

@pytest.mark.parametrize("net,cls", [
    ("/ETH_CLK", "osc_clock"), ("/dac/DAC_MCLK", "osc_clock"),
    ("/MCO", "osc_clock"), ("/I2S_BCK", "clock"), ("/LCD_SCLK", "clock"),
    ("/RMII_TXD0", "rmii"), ("/RMII_CRS_DV", "rmii"), ("/I2S_LRCK", "i2s"),
    ("/I2S_DOUT_MAIN", "i2s"), ("/LCD_MOSI", "spi"), ("/USB_DP", "usb_fs"),
    ("/ethernet/ETH_TXN", "eth_mdi"), ("/I2C_SCL", None), ("/MDC", None),
    ("/mcu/U0TXD", None), ("/DAC_EN", None), ("GND", None),
    # a port or role in a USB name (#1652)
    ("/usb/USB_UP_DP", "usb_fs"), ("/USB_DN_DM", "usb_fs"),
    ("/USB_OTG1_DN", "usb_fs"), ("/USBC_DP", "usb_fs"), ("/CTRL_USB_DN", "usb_fs"),
    ("/USB_FPGA_D+", "usb_fs"), ("/USB_DMINUS", "usb_fs"), ("/USB_DTR_N", None),
    ("/USB_VDDP", None), ("/USB_DN_EN", None), ("/USB_UP_N", None),
    ("/USB3_TX_D_P", None),
    # 1000BASE-T pairs A-D (#510), chip and line side
    ("/MDI1_A_P", "eth_mdi"), ("/MDI5_D_N", "eth_mdi"), ("/BI_DA+", "eth_mdi"),
    ("/BI_DD-", "eth_mdi"), ("/eth/TRD0_P", "eth_mdi"), ("/TRD3N", "eth_mdi"),
    ("/TXRX1P_A", "eth_mdi"), ("/TXRX4M_D", "eth_mdi"), ("/MDI0+", "eth_mdi"),
    ("/ports/L1_A_P", "eth_mdi"), ("/DAP", None), ("/L1_A", None),
    ("/MDI1_E_P", None), ("/MDIO", None)])
def test_classify_by_name(net, cls):
    assert check_si.classify(net) == cls


@pytest.mark.parametrize("value,ohm", [
    ("33R", 33.0), ("4R7", 4.7), ("1k", 1000.0), ("0R", 0.0), ("0", 0.0),
    ("22", 22.0), ("2k2", 2200.0), ("49.9", 49.9), (None, None), ("DNP", None)])
def test_ohms(value, ohm):
    assert check_si.ohms(value) == ohm


def test_dac_enable_is_not_an_analog_victim():
    assert check_si.victim_class("/DAC_EN", {}, set()) == "digital"
    assert check_si.victim_class("/dac/DACL_P", {}, set()) == "analog"
    assert check_si.victim_class("+3V3", {}, set()) == "ignore"


# ------------------------------------------------------------ coupling

def test_coupling_falls_with_gap_and_microstrip_fext_is_negative():
    kb = []
    for s in (0.1, 0.2, 0.4, 0.8):
        c = impedance.coupling(impedance.field_microstrip(0.2, 0.2, 0.035, 4.2, s, even=True))
        kb.append(c["kb"])
        assert c["kf"] < 0          # inductive coupling dominates in microstrip
    assert kb == sorted(kb, reverse=True)
    assert 0.05 < kb[1] < 0.2       # s = w: Bogatin's ~5-15% saturated NEXT


def test_coupling_homogeneous_stripline_has_no_fext():
    c = impedance.coupling(impedance.field_stripline(0.15, 0.3, 0.3, 0.0175, 4.2, 4.2,
                                                     0.15, even=True))
    assert abs(c["kC"] - c["kL"]) < 0.01
    assert abs(c["kf"]) < 0.005


# ------------------------------------------------------------ the rules

def clock_line(net, x0=5, x1=95, y=10):
    return seg(x0, y, x1, y, net)


def test_long_mcu_clock_without_series_r_warns(tmp_path):
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96))
    got = board(tmp_path, body)
    assert ("si_unterminated_clock", "/SPI_CLK") in kinds(got)
    net = next(n for n in got["nets"] if n["net"] == "/SPI_CLK")
    assert net["transmission_line"] and net["class"] == "clock"
    assert 40 < net["critical_mm"] < 80


def teardrop(net, x, y, layer="F.Cu"):
    """A KiCad teardrop zone: `(attr (teardrop ...))`, filled, on `net`."""
    pts = f"(xy {x} {y - 0.3}) (xy {x + 1} {y}) (xy {x} {y + 0.3})"
    return (f'  (zone (net "{net}") (layer "{layer}") (priority 30001)\n'
            f'    (attr (teardrop (type padvia)))\n'
            f'    (polygon (pts {pts}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {pts})))\n')


def test_teardropped_net_is_still_checked(tmp_path):
    """#633: a teardrop is a zone, and every zone's net was taken for a
    power net and skipped, so a board with teardrops went unchecked."""
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96)
            + teardrop("/SPI_CLK", 4, 10) + teardrop("/SPI_CLK", 95, 10))
    got = board(tmp_path, body)
    assert ("si_unterminated_clock", "/SPI_CLK") in kinds(got)
    # a real pour on the net still makes it a power net
    pour = ('  (zone (net "/SPI_CLK") (layer "B.Cu")\n'
            '    (polygon (pts (xy 10 20) (xy 20 20) (xy 20 30)))\n'
            '    (filled_polygon (layer "B.Cu")'
            ' (pts (xy 10 20) (xy 20 20) (xy 20 30))))\n')
    assert ("si_unterminated_clock", "/SPI_CLK") not in kinds(
        board(tmp_path, body + pour))


def test_geom_reads_teardrop_attr():
    import geom
    bg = geom.load_board(REPO / "tests" / "fixtures" / "teardrops"
                         / "led_dropped.kicad_pcb")
    drops = [z for z in bg.zones_of() if z.teardrop]
    assert {z.net for z in drops} == {"GND", "+5V"}
    assert len(drops) == 3
    assert len(drops) < len(bg.zones_of())    # the GND pour is not a drop


def test_short_clock_is_lumped(tmp_path):
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 30, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 30))
    got = board(tmp_path, body)
    assert got["violations"] == []
    assert got["nets"][0]["transmission_line"] is False


def test_series_r_terminates_and_its_value_is_judged(tmp_path):
    def body(value):
        return (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK_SRC")])
                + fp("R1", 6, 10, value, [("1", -0.5, "/SPI_CLK_SRC"), ("2", 0.5, "/SPI_CLK")])
                + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
                + seg(4, 10, 5.5, 10, "/SPI_CLK_SRC") + clock_line("/SPI_CLK", 6.5, 96))
    assert board(tmp_path, body("33R"))["violations"] == []
    got = board(tmp_path, body("0R"))      # a 0-ohm link is no termination
    assert ("si_unterminated_clock", "/SPI_CLK") in kinds(got)
    got = board(tmp_path, body("470R"))
    assert ("si_series_mismatch", "/SPI_CLK") in kinds(got)


def test_oscillator_driver_makes_a_faster_class(tmp_path):
    body = (fp("Y1", 4, 20, "50MHz", [("3", 0, "/X_FEED"), ("4", 1, "+3V3")])
            + fp("U2", 40, 20, "PHY", [("1", 0, "/X_FEED")])
            + seg(4, 20, 40, 20, "/X_FEED"))
    got = board(tmp_path, body, {"si": {"nets": {"/X_FEED": {}}}})
    # named nothing a rule knows, declared in si.nets: a plain declared net
    assert got["nets"][0]["class"] == "declared"
    body = body.replace("/X_FEED", "/REF_CLK")
    got = board(tmp_path, body)
    net = got["nets"][0]
    assert net["class"] == "osc_clock" and net["t_rise_ns"] == 1.0
    assert ("si_unterminated_clock", "/REF_CLK") in kinds(got)   # 36 mm > ~29 mm


def test_crystal_net_is_an_analog_victim_not_a_line(tmp_path):
    body = (fp("Y1", 10, 20, "8MHz", [("1", 0, "/OSC_IN"), ("2", 1, "GND")])
            + seg(10, 20, 60, 20, "/OSC_IN")
            + fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96) + seg(10, 10.35, 90, 10.35, "/OSC_IN"))
    got = board(tmp_path, body, {"si": {"nets": {"/SPI_CLK": {"driver_ohm": 20}}}})
    xtal = next(n for n in got["nets"] if n["net"] == "/OSC_IN")
    assert xtal["class"] == "crystal"
    hit = [v for v in got["violations"] if v["kind"] == "si_crosstalk"]
    assert hit and hit[0]["net"] == "/OSC_IN" and hit[0]["victim_class"] == "analog"
    assert hit[0]["aggressor"] == "/SPI_CLK"


def test_crosstalk_needs_coupling_past_the_budget(tmp_path):
    base = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96))
    # a digital neighbour 0.15 mm off for 80 mm: NEXT saturates past 5%
    got = board(tmp_path, base + seg(10, 10.35, 90, 10.35, "/GPIO5"),
                {"si": {"nets": {"/SPI_CLK": {"class": "spi"}}}})
    hit = [v for v in got["violations"] if v["kind"] == "si_crosstalk"]
    assert hit and hit[0]["net"] == "/GPIO5" and hit[0]["next_pct"] > 5
    # the same neighbour 2 mm off: well under
    got = board(tmp_path, base + seg(10, 12.2, 90, 12.2, "/GPIO5"),
                {"si": {"nets": {"/SPI_CLK": {"class": "spi"}}}})
    assert not [v for v in got["violations"] if v["kind"] == "si_crosstalk"]
    # crossing at right angles couples nothing
    got = board(tmp_path, base + seg(50, 5, 50, 15, "/GPIO5", layer="F.Cu"),
                {"si": {"nets": {"/SPI_CLK": {"class": "spi"}}}})
    assert not [v for v in got["violations"] if v["kind"] == "si_crosstalk"]


def plane(layer, x0=0, x1=120, net="GND", y0=0, y1=40):
    pts = f"(xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})"
    return (f'  (zone (net "{net}") (layer "{layer}") (polygon (pts {pts}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {pts})))\n')


SPI = {"si": {"nets": {"/SPI_CLK": {"class": "spi"}}}}


def two_layers(tmp_path, planes, y=10.0, victim_layer="In1.Cu", xs=(10, 90)):
    """A clock on F.Cu and a digital net under it on `victim_layer`."""
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96)
            + seg(xs[0], y, xs[1], y, "/GPIO5", layer=victim_layer))
    got = board(tmp_path, body, SPI, planes)
    hit = [v for v in got["violations"] if v["kind"] == "si_crosstalk"]
    rec = [x for n in got["nets"] for x in n.get("crosstalk") or [] if x["victim"] == "/GPIO5"]
    return got, hit, rec


def test_crosstalk_into_the_layer_below(tmp_path):
    got, hit, _ = two_layers(tmp_path, plane("In2.Cu"))
    assert hit and hit[0]["net"] == "/GPIO5"
    assert hit[0]["victim_layer"] == "In1.Cu" and hit[0]["layer"] == "F.Cu"
    assert hit[0]["min_gap_mm"] < 0 and hit[0]["next_pct"] > 10
    assert "one over the other" in hit[0]["msg"]
    assert hit[0]["coupled_mm"] == pytest.approx(80, abs=0.6)


def test_crosstalk_past_an_empty_layer(tmp_path):
    """In1 is in the way but has no pour there, so it hides nothing."""
    _, _, rec = two_layers(tmp_path, plane("B.Cu"), victim_layer="In2.Cu")
    assert rec and rec[0]["victim_layer"] == "In2.Cu" and rec[0]["next_pct"] > 1


@pytest.mark.parametrize("planes, victim", [
    (PLANES, "B.Cu"),                                           # planes between
    (plane("In1.Cu") + plane("B.Cu"), "In2.Cu"),                # one plane between
])
def test_a_plane_between_ends_it(tmp_path, planes, victim):
    _, hit, rec = two_layers(tmp_path, planes, victim_layer=victim)
    assert not hit and not rec


def test_a_plane_over_half_the_run_hides_that_half(tmp_path):
    """Read at the point, not by layer: a pour over 0-50 mm of In1 leaves 40 mm."""
    _, _, rec = two_layers(tmp_path, plane("In1.Cu", 0, 50) + plane("B.Cu"),
                           victim_layer="In2.Cu")
    assert rec and rec[0]["coupled_mm"] == pytest.approx(40, abs=0.6)


def test_layer_coupling_falls_as_one_moves_aside(tmp_path):
    pct = [two_layers(tmp_path, plane("In2.Cu"), y)[2][0]["next_pct"]
           for y in (10.0, 10.4, 10.8, 11.6)]
    assert pct == sorted(pct, reverse=True) and pct[-1] < pct[0] / 4


def test_a_pour_over_the_victim_screens_it(tmp_path):
    """Beside the clock, under a ground pour on the clock's own layer."""
    y = 11.0
    open_, _, a = two_layers(tmp_path, plane("In2.Cu"), y)
    _, _, b = two_layers(tmp_path, plane("In2.Cu") + plane("F.Cu", y0=10.4, y1=12), y)
    assert a and not b


def test_a_crossing_is_not_a_run(tmp_path):
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96)
            + "".join(seg(x, 2, x, 30, "/GPIO5", layer="In1.Cu") for x in (30, 40, 50)))
    got = board(tmp_path, body, SPI, plane("In2.Cu"))
    assert "si_crosstalk" not in kinds(got)


def test_no_plane_either_side_is_named(tmp_path):
    got, hit, _ = two_layers(tmp_path, "")
    assert not hit
    assert any("/GPIO5" in n and "no plane above or below" in n
               for n in got.get("not_judged", []))
    # 5 mm of it can't reach the budget whatever the coupling
    got, _, _ = two_layers(tmp_path, "", xs=(50, 55))
    assert not any("/GPIO5" in n for n in got.get("not_judged", []))


def beside(tmp_path, planes, gap=0.6, xs=(10, 90)):
    """A clock on F.Cu and a digital net beside it."""
    y = 10.2 + gap
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96) + seg(xs[0], y, xs[1], y, "/GPIO5"))
    got = board(tmp_path, body, SPI, planes)
    net = [n for n in got["nets"] if n["net"] == "/SPI_CLK"][0]
    return got, net, (net.get("crosstalk") or [None])[0]


def test_the_plane_is_where_the_pour_is(tmp_path):
    """In1 has no pour, so the line and its neighbour stand over In2 (#2484)."""
    _, near, a = beside(tmp_path, PLANES)
    got, far, b = beside(tmp_path, plane("In2.Cu"))
    assert [p["planes"] for p in near["parts"]] == [["In1.Cu"]]
    assert [p["planes"] for p in far["parts"]] == [["In2.Cu"]]
    assert far["z0_ohm"] > 1.5 * near["z0_ohm"]
    assert b["next_pct"] > 3 * a["next_pct"]
    assert ("si_crosstalk", "/GPIO5") in kinds(got)


def test_an_unpoured_layer_reads_as_a_board_without_it(tmp_path):
    """The deep section, solved another way: one dielectric of the same height."""
    _, far, _ = beside(tmp_path, plane("In2.Cu"))
    bg = check_si.geom.load_board(tmp_path / "b.kicad_pcb")
    h = bg.stackup.height_between("F.Cu", "In2.Cu")
    er = bg.stackup.epsilon_between("F.Cu", "In2.Cu")
    t = bg.stackup.copper_thickness.get("F.Cu", 0.035)
    want = impedance.field_microstrip(0.2, h, t, er)["z0"]
    assert far["z0_ohm"] == pytest.approx(want, rel=0.03)


def test_a_plane_under_half_the_run_makes_two_parts(tmp_path):
    _, net, _ = beside(tmp_path, plane("In1.Cu", 0, 50) + plane("In2.Cu"))
    mm = {tuple(p["planes"]): p["length_mm"] for p in net["parts"]}
    assert mm[("In1.Cu",)] == pytest.approx(46, abs=0.6)
    assert mm[("In2.Cu",)] == pytest.approx(46, abs=0.6)
    _, a, _ = beside(tmp_path, PLANES)
    _, b, _ = beside(tmp_path, plane("In2.Cu"))
    assert net["delay_ps"] == pytest.approx((a["delay_ps"] + b["delay_ps"]) / 2, rel=0.01)


def test_an_antipad_does_not_split_the_line(tmp_path):
    hole = plane("In1.Cu", 0, 50) + plane("In1.Cu", 51, 120) + plane("In2.Cu")
    _, net, _ = beside(tmp_path, hole)
    assert [p["planes"] for p in net["parts"]] == [["In1.Cu"]]


def test_no_plane_beside_is_named_and_kept_as_a_floor(tmp_path):
    """Nothing to solve against, but it can't be less than over In1."""
    _, _, a = beside(tmp_path, PLANES, gap=0.15)
    got, net, b = beside(tmp_path, "", gap=0.15)
    assert net["z0_ohm"] is None and [p["planes"] for p in net["parts"]] == [[]]
    assert b["no_plane_mm"] == b["coupled_mm"] == a["coupled_mm"] and "no_plane_mm" not in a
    assert b["next_pct"] == pytest.approx(a["next_pct"], rel=0.02)
    hit = [v for v in got["violations"] if v["kind"] == "si_crosstalk"]
    assert hit and "at least" in hit[0]["msg"] and "no plane above or below" in hit[0]["msg"]
    assert any("/GPIO5" in n and "higher than the figure" in n for n in got["not_judged"])


@pytest.mark.parametrize("runs, want", [
    ([], []),
    ([("a", 1.0)], [("a", 1.0)]),                                # alone: kept
    ([("a", 5.0), ("b", 1.0), ("a", 5.0)], [("a", 11.0)]),
    ([("a", 5.0), ("b", 2.0), ("a", 5.0)], [("a", 5.0), ("b", 2.0), ("a", 5.0)]),
    ([("a", 5.0), ("b", 1.0), ("c", 7.0)], [("a", 5.0), ("c", 8.0)]),
    ([("a", 1.0), ("b", 1.5), ("a", 1.0)], [("b", 3.5)]),
])
def test_bridge(runs, want):
    assert check_si.bridge(runs, 2.0) == want


def test_one_net_on_both_layers_adds_up(tmp_path):
    def pct(*tracks):
        body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
                + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
                + clock_line("/SPI_CLK", 4, 96) + "".join(tracks))
        got = board(tmp_path, body, SPI, plane("In2.Cu"))
        return [x for n in got["nets"] for x in n.get("crosstalk") or []][0]
    side, under = seg(10, 10.6, 90, 10.6, "/GPIO5"), seg(10, 10.5, 90, 10.5, "/GPIO5",
                                                        layer="In1.Cu")
    a, b, both = pct(side), pct(under), pct(side, under)
    assert both["next_pct"] == pytest.approx(a["next_pct"] + b["next_pct"], abs=0.05)
    assert both["coupled_mm"] == pytest.approx(a["coupled_mm"], abs=0.1)
    assert both["victim_layer"] == ("In1.Cu" if b["next_pct"] > a["next_pct"] else "F.Cu")


@pytest.mark.parametrize("net,mate", [
    ("/MDI1_A_P", "/MDI1_A_N"), ("/BI_DA+", "/BI_DA-"), ("/TRD0P", "/TRD0N"),
    ("/TXRX1P_A", "/TXRX1M_A"), ("/ETH_TXP", "/ETH_TXN"),
    ("/USB_DN_DP", "/USB_DN_DM"), ("/USB_DP_C", "/USB_DM_C"),
    ("/USB_DP_MCU", "/USB_DN_MCU"), ("/USB_DPLUS", "/USB_DMINUS"),
    ("/USB_UDP_I", "/USB_UDN_I"), ("/USB_DN_P", "/USB_DN_N"), ("/usb_dp_c", "/usb_dm_c")])
def test_pair_halves(net, mate):
    specs = {net: {}, mate: {}}
    assert check_si.pair_of(net, specs) == mate
    assert check_si.pair_of(mate, specs) == net


def _classes(tmp_path, nets, cons=None):
    got = board(tmp_path, "".join(seg(5, 5 + 3 * i, 25, 5 + 3 * i, n)
                                  for i, n in enumerate(nets)), cons)
    return {n["net"]: n["class"] for n in got["nets"]}, got.get("not_judged", [])


def test_usb_names_that_need_their_other_half(tmp_path):
    # a side after the polarity, and a hub's up/down port: a pair when both
    # halves are there, a slow signal when they aren't (#1652)
    both = ["/USB_DP_C", "/USB_DM_C", "/USB_UP_P", "/USB_UP_N"]
    assert _classes(tmp_path, both)[0] == dict.fromkeys(both, "usb_fs")
    assert _classes(tmp_path, ["/USB_DN_EN", "/USB_UP_N", "/USB_DP_C"])[0] == {}
    # SuperSpeed isn't full speed
    assert _classes(tmp_path, ["/USB_SSTX_P", "/USB_SSTX_N"])[0] == {}


def test_a_pair_no_class_fits_is_named_not_skipped(tmp_path):
    nets = ["/J1_DP", "/J1_DN", "/ISNS_P", "/ISNS_N", "/PHY_RST_N"]
    classes, left = _classes(tmp_path, nets)
    assert classes == {}
    assert len(left) == 1 and left[0].startswith("/J1_DN and /J1_DP:")
    for cons in ({"si": {"ignore": ["/J1_DP", "/J1_DN"]}},
                 {"diff_pairs": [{"p": "/J1_DP", "n": "/J1_DN"}]}):
        assert _classes(tmp_path, nets, cons)[1] == []


def _mdi_pair(p, n, w, gap):
    y2 = 10 + w + gap
    return (fp("U1", 4, 10, "PHY", [("1", 0, p), ("2", 0.8, n)])
            + fp("J1", 96, 10, "RJ45", [("1", 0, p), ("2", 0.8, n)])
            + seg(4, 10, 96, 10, p, w=w) + seg(4, y2, 96, y2, n, w=w))


@pytest.mark.parametrize("p,n", [("/MDI1_A_P", "/MDI1_A_N"),
                                 ("/TXRX1P_A", "/TXRX1M_A")])
def test_gigabit_mdi_pair_held_to_100_ohm(tmp_path, p, n):
    # planted: a Gigabit MDI pair split 2 mm apart is ~170 ohm; named for
    # 1000BASE-T it went unclassed and unchecked (#510)
    got = board(tmp_path, _mdi_pair(p, n, 0.1, 2.0))
    hit = [v for v in got["violations"] if v["kind"] == "si_impedance_target"]
    assert hit and hit[0]["target_ohm"] == 100.0 and hit[0]["zdiff_ohm"] > 150
    # quiet twin: the same pair coupled at 0.2/0.2 mm is classed and passes
    got = board(tmp_path, _mdi_pair(p, n, 0.2, 0.2))
    assert {x["net"]: x["class"] for x in got["nets"]}[p] == "eth_mdi"
    assert got["violations"] == []


def test_impedance_step_and_target(tmp_path):
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 116, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + seg(4, 10, 60, 10, "/SPI_CLK", w=0.1) + seg(60, 10, 116, 10, "/SPI_CLK", w=0.6))
    got = board(tmp_path, body, {"si": {"nets": {"/SPI_CLK": {"class": "spi", "z0_ohm": 30}}}})
    k = kinds(got)
    assert ("si_impedance_step", "/SPI_CLK") in k
    assert ("si_impedance_target", "/SPI_CLK") in k


def test_ignore_and_group_skew(tmp_path):
    body = (fp("U1", 4, 10, "MCU", [("1", 0, "/SPI_CLK")])
            + fp("U2", 96, 10, "FLASH", [("1", 0, "/SPI_CLK")])
            + clock_line("/SPI_CLK", 4, 96))
    assert board(tmp_path, body, {"si": {"ignore": ["/SPI_CLK"]}})["nets"] == []
    body += (fp("U3", 4, 30, "MCU", [("1", 0, "/SPI_MOSI")])
             + fp("U4", 10, 30, "FLASH", [("1", 0, "/SPI_MOSI")]) + seg(4, 30, 10, 30, "/SPI_MOSI"))
    got = board(tmp_path, body, {"si": {"groups": [
        {"name": "spi", "nets": ["/SPI_CLK", "/SPI_MOSI"], "ui_ns": 2.0}]}})
    assert ("si_skew", "/SPI_CLK") in kinds(got)
    assert got["groups"][0]["spread_ps"] > 200


# ------------------------------------------------------------ corpus

@pytest.mark.parametrize("name", ["usbbuck4", "blinky2", "rf4"])
def test_goldens_are_clean(name):
    payload, _ = check_si.run(["--pcb", str(GOLDEN / name / f"{name}.kicad_pcb"),
                               "--constraints", str(GOLDEN / name / "constraints.json")])
    assert payload["violations"] == []


def test_mutant_caught():
    payload, _ = check_si.run(
        ["--pcb", str(GOLDEN / "mutants" / "si-unterminated-clock" / "usbbuck4.kicad_pcb"),
         "--constraints", str(GOLDEN / "usbbuck4" / "constraints.json")])
    assert ("si_unterminated_clock", "/MCO") in kinds(payload)


# ------------------------------------------------------- an aggressor's pour

def _sw_pour(y0, filled=True, net="/SW"):
    ring = f"(pts (xy 20 {y0}) (xy 60 {y0}) (xy 60 30) (xy 20 30))"
    fill = f'\n    (filled_polygon (layer "F.Cu") {ring})' if filled else ""
    return (f'  (zone (net "{net}") (layer "F.Cu")\n'
            f'    (polygon {ring}){fill})\n')


SW_SI = {"si": {"victims": {"/CSA": "analog"},
                "nets": {"/SW": {"t_rise_ns": 5, "swing_v": 12}}}}


@pytest.mark.parametrize("stub", ["", seg(40, 25, 44, 25, "/SW")])
@pytest.mark.parametrize("filled", [True, False])
def test_a_pour_beside_an_analog_net_is_named(tmp_path, stub, filled):
    """The line model reads tracks, so a switch node's pour 0.2 mm from an
    amplifier's input passed with nothing said once it had one track."""
    body = seg(20, 20, 60, 20, "/CSA") + _sw_pour(20.3, filled) + stub
    said = [n for n in board(tmp_path, body, SW_SI)["not_judged"]
            if "pour" in n]
    assert len(said) == 1
    assert said[0].startswith("/SW (declared): its pour on F.Cu comes "
                              "within 0.20 mm of analog /CSA, 40.")


def test_a_pour_far_off_or_beside_a_digital_net_says_nothing(tmp_path):
    far = seg(20, 20, 60, 20, "/CSA") + _sw_pour(28)
    assert not any("pour" in n for n in
                   board(tmp_path, far, SW_SI)["not_judged"])
    near = seg(20, 20, 60, 20, "/LED") + _sw_pour(20.3)
    assert not any("pour" in n for n in
                   board(tmp_path, near, SW_SI)["not_judged"])
