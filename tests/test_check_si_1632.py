"""check_si rules 9 and 10 (#1632): a dead-end branch too long for a fast
net's edge, and a class-D output beside its own amplifier's input.

Synthetic 4-layer boards from test_check_si; the two mutants come from
usbbuck4.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_check_si import GOLDEN, SCRIPTS, board, check_si, fp, seg  # noqa: E402

sys.path.insert(0, str(SCRIPTS / "lib"))
import classd  # noqa: E402

CLK = "/SPI_SCK"
OUT, INP = "/AMP_OUTP", "/AMP_LP"


def of(payload, kind):
    return [v for v in payload["violations"] if v["kind"] == kind]


# ------------------------------------------------------------ 9. branches

def tee(tip=30.0, pads=True, far=(), close=False, value="MCU"):
    """A 60 mm run U1 to U2 with a joint at x = 40 and a branch of `tip` mm
    off it, running down then right. `far` is the part at its end."""
    net = CLK
    body = (seg(5, 5, 40, 5, net) + seg(40, 5, 65, 5, net)
            + seg(40, 5, 40, 15, net) + seg(40, 15, 30 + tip, 15, net))
    if close:
        body += seg(30 + tip, 15, 65, 5, net)
    if pads:
        body += fp("U1", 5, 5, value, [("1", 0, net)])
        body += fp("U2", 65, 5, "ADC", [("1", 0, net)])
    return body + "".join(far)


def spec(t_rise):
    return {"si": {"nets": {CLK: {"class": "clock", "t_rise_ns": t_rise}}}}


def test_long_open_branch_warns(tmp_path):
    p = board(tmp_path, tee(50), spec(1.0))
    v, = of(p, "si_stub_long")
    assert v["net"] == CLK and v["severity"] == "warning"
    assert v["stub_mm"] == pytest.approx(50, abs=0.1)
    assert v["stub_ps"] > 1000 / 6
    assert v["pos"] == pytest.approx([40, 5]) and v["tip"] == pytest.approx([80, 15])
    assert "in open copper" in v["msg"]


def test_the_limit_moves_with_the_edge(tmp_path):
    assert of(board(tmp_path, tee(50), spec(1.0)), "si_stub_long")
    assert not of(board(tmp_path, tee(50), spec(5.0)), "si_stub_long")
    assert not of(board(tmp_path, tee(12), spec(1.0)), "si_stub_long")


def test_branch_to_a_pad_names_the_part(tmp_path):
    # shorter than the main run's far half, so the main run stays U1 to U2
    far = fp("U3", 54, 15, "DAC", [("1", 0, CLK)])
    v, = of(board(tmp_path, tee(24, far=[far]), spec(0.5)), "si_stub_long")
    assert v["refs"] == ["U3"] and "at U3" in v["msg"]


def test_a_branch_that_rejoins_is_not_a_stub(tmp_path):
    assert not of(board(tmp_path, tee(30, close=True), spec(0.5)), "si_stub_long")


@pytest.mark.parametrize("value,rail,fires", [
    ("50", "GND", False), ("50", "/ELSEWHERE", True), ("10k", "GND", True)])
def test_a_terminated_branch_is_not_a_stub(tmp_path, value, rail, fires):
    far = fp("R5", 54, 15, value, [("1", 0, CLK), ("2", 1.5, rail)])
    p = board(tmp_path, tee(24, far=[far]), spec(0.5))
    assert bool(of(p, "si_stub_long")) is fires


def test_one_finding_per_joint(tmp_path):
    more = seg(40, 15, 40, 38, CLK) + seg(40, 38, 90, 38, CLK)
    v, = of(board(tmp_path, tee(50) + more, spec(1.0)), "si_stub_long")
    assert v["stub_mm"] == pytest.approx(83, abs=0.1)


# ------------------------------------------------------------ 10. class-D

def part(ref, x, y, value, pads):
    """pads: [(number, dx, net, pin name)]"""
    text = fp(ref, x, y, value, [p[:3] for p in pads])
    for n, dx, net, name in pads:
        text = text.replace(f'(net "{net}"))\n',
                            f'(net "{net}") (pinfunction "{name}"))\n', 1)
    return text


def amp(ref="U1", supply="+12V", outs=("OUTPL", "OUTNL")):
    return part(ref, 5, 35, "AMP", [
        ("1", 0, supply, "PVCC"), ("2", 1, INP, "LINP"), ("3", 2, "GND", "GND"),
        ("4", 3, OUT, outs[0]), ("5", 4, "/AMP_OUTN", outs[1])])


def beside(gap=0.2, mm=20, inp=INP):
    return seg(20, 10, 20 + mm, 10, OUT) + seg(20, 10.2 + gap, 20 + mm, 10.2 + gap, inp)


def pour(net, x0, y0, x1, y1, layer="F.Cu"):
    pts = f"(xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})"
    return (f'  (zone (net "{net}") (layer "{layer}") (polygon (pts {pts}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {pts})))\n')


def test_output_beside_input_warns(tmp_path):
    p = board(tmp_path, amp() + beside())
    v, = of(p, "classd_aggressor")
    assert v["net"] == INP and v["aggressor"] == OUT and v["severity"] == "warning"
    assert v["noise_mv"] > v["budget_mv"] == pytest.approx(14.1, abs=0.1)
    assert v["min_gap_mm"] == pytest.approx(0.2, abs=0.01)
    assert v["coupled_mm"] == pytest.approx(20, abs=0.5)
    rec, = p["classd"]
    assert rec["supply_v"] == 12 and rec["inputs"][0]["net"] == INP


def test_far_away_or_on_another_layer_is_quiet(tmp_path):
    assert not of(board(tmp_path, amp() + beside(gap=5)), "classd_aggressor")
    apart = seg(20, 10, 40, 10, OUT) + seg(20, 10.4, 40, 10.4, INP, layer="B.Cu")
    assert not of(board(tmp_path, amp() + apart), "classd_aggressor")


def test_a_ground_pour_between_them_stops_it(tmp_path):
    wall = pour("GND", 15, 10.2, 45, 10.4)
    p = board(tmp_path, amp() + beside(gap=0.6) + wall)
    assert not of(p, "classd_aggressor")
    assert p["classd"][0]["inputs"][0]["noise_mv"] == 0


def test_a_poured_output_counts(tmp_path):
    body = pour(OUT, 20, 5, 40, 10) + seg(20, 10.3, 40, 10.3, INP)
    v, = of(board(tmp_path, amp() + body), "classd_aggressor")
    assert v["aggressor"] == OUT


def test_the_net_behind_the_coupling_capacitor_counts(tmp_path):
    cap = fp("C1", 60, 30, "1u", [("1", 0, INP), ("2", 1, "/LINE_L")])
    v, = of(board(tmp_path, amp() + cap + beside(inp="/LINE_L")), "classd_aggressor")
    assert v["net"] == "/LINE_L" and "LINP" in v["msg"]


def test_a_headphone_amplifier_is_not_class_d(tmp_path):
    p = board(tmp_path, amp(outs=("OUTL", "OUTR")) + beside())
    assert not of(p, "classd_aggressor") and p["classd"] == []


def test_a_block_names_a_part_its_pins_do_not(tmp_path):
    cons = {"blocks": [{"ref": "U1", "topology": "class-d-amp"}]}
    p = board(tmp_path, amp(outs=("OUTL", "OUTR")) + beside(), cons)
    assert of(p, "classd_aggressor")


def test_a_block_with_no_pin_names_is_not_judged(tmp_path):
    cons = {"blocks": [{"ref": "U1", "topology": "class-d-amp"}]}
    p = board(tmp_path, fp("U1", 5, 35, "AMP", [("1", 0, INP)]) + beside(), cons)
    assert any("U1" in n and "class-d-amp" in n for n in p["not_judged"])


def test_unknown_supply_is_not_judged(tmp_path):
    p = board(tmp_path, amp(supply="/VAMP") + beside())
    assert not of(p, "classd_aggressor")
    assert any("U1" in n and "volts" in n for n in p["not_judged"])
    p = board(tmp_path, amp(supply="/VAMP") + beside(),
              {"voltages": [{"net": "/VAMP", "voltage": 24}]})
    assert of(p, "classd_aggressor") and p["classd"][0]["supply_v"] == 24


def test_the_input_level_can_be_declared(tmp_path):
    p = board(tmp_path, amp() + beside(), {"si": {"classd_input_v": 100}})
    assert not of(p, "classd_aggressor")
    assert p["classd"][0]["budget_mv"] == 1000


@pytest.mark.parametrize("key", ["ignore", "victims"])
def test_ignored_nets_stay_out(tmp_path, key):
    si = {"ignore": [INP]} if key == "ignore" else {"victims": {INP: "ignore"}}
    p = board(tmp_path, amp() + beside(), {"si": si})
    assert not of(p, "classd_aggressor") and p["classd"][0]["inputs"] == []


@pytest.mark.parametrize("name,supply,boot,out,inp", [
    ("PVCC", 1, 0, 0, 0), ("PVDDL", 1, 0, 0, 0), ("BSPL", 0, 1, 0, 0),
    ("BST_A", 0, 1, 0, 0), ("OUTPL", 0, 0, 1, 0), ("OUT_A", 0, 0, 1, 0),
    ("SPK_OUTL+", 0, 0, 1, 0), ("LINP", 0, 0, 0, 1), ("INPUT_A", 0, 0, 0, 1),
    ("AVCC", 0, 0, 0, 0), ("INT", 0, 0, 0, 0), ("SDZ", 0, 0, 0, 0)])
def test_pin_names(name, supply, boot, out, inp):
    got = [bool(r.match(name)) for r in
           (classd.SUPPLY_RE, classd.BOOT_RE, classd.OUT_RE, classd.IN_RE)]
    assert got == [bool(x) for x in (supply, boot, out, inp)]


# ------------------------------------------------------------ mutants

@pytest.mark.parametrize("name,kind,net", [
    ("si-stub-clock", "si_stub_long", "/MCO"),
    ("classd-input-beside-output", "classd_aggressor", "/AMP_LP")])
def test_mutants_caught(name, kind, net):
    p, _ = check_si.run([
        "--pcb", str(GOLDEN / "mutants" / name / "usbbuck4.kicad_pcb"),
        "--constraints", str(GOLDEN / "usbbuck4" / "constraints.json"),
        "--xtalk-sim", "0"])
    assert [v["net"] for v in of(p, kind)] == [net]
