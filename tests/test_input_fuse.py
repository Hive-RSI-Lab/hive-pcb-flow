"""input_unfused (#1627): a power input or a battery that reaches a load with
no fuse, PTC, eFuse or current-limited switch in series. Each case is a small
netlist; the fault and its quiet twin differ by the one part that limits."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "lib")]

import input_fuse  # noqa: E402

GOLDEN = ROOT / "tests" / "golden"

BUCK = ("U1", "TPS54331", {"VIN": "VIN", "GND": "GND", "PH": "SW"})


def _net(tmp_path, *parts) -> Path:
    """A board name beside a netlist of (ref, value, {pin name: net})."""
    nets: dict = {}
    for ref, _, pins in parts:
        for i, (pin, net) in enumerate(pins.items(), 1):
            nets.setdefault(net, []).append(
                f'(node (ref "{ref}") (pin "{i}") (pinfunction "{pin}") '
                '(pintype "passive"))')
    text = '(export (version "E")\n(components\n' + "".join(
        f'(comp (ref "{r}") (value "{v}"))\n' for r, v, _ in parts
    ) + ")\n(nets\n" + "".join(
        f'(net (code "{i}") (name "{n}") {" ".join(x)})\n'
        for i, (n, x) in enumerate(nets.items(), 1)) + "))\n"
    (tmp_path / "b.net").write_text(text, encoding="utf-8")
    return tmp_path / "b.kicad_pcb"


def _jack(net, ref="J1"):
    return (ref, "screw terminal", {"1": net, "2": "GND"})


def _judge(tmp_path, *parts, cons=None):
    hits, facts = input_fuse.judge(_net(tmp_path, *parts), cons or {})
    return {h["net"]: h for h in hits}, facts


def test_a_bare_input_is_named_and_a_fuse_quiets_it(tmp_path):
    hits, _ = _judge(tmp_path, _jack("VIN"), BUCK)
    assert set(hits) == {"VIN"}
    assert hits["VIN"]["ref"] == "J1" and hits["VIN"]["first"][0] == "U1"
    hits, facts = _judge(tmp_path, _jack("VIN_RAW"), BUCK,
                         ("F1", "3A", {"1": "VIN_RAW", "2": "VIN"}))
    assert hits == {}
    assert facts["inputs"][0]["protectors"] == ["F1"]


@pytest.mark.parametrize("part", [
    ("U9", "TPS25942ARVC", {"IN": "RAW", "OUT": "VIN", "GND": "GND"}),
    ("U9", "TPS2553DBV", {"IN": "RAW", "OUT": "VIN", "GND": "GND"}),
    ("U9", "SOMEPART", {"IN": "RAW", "OUT": "VIN", "ILIM": "SET"}),
    ("R9", "PTC 1.1A", {"1": "RAW", "2": "VIN"}),
])
def test_what_limits(tmp_path, part):
    hits, facts = _judge(tmp_path, ("J1", "jack", {"1": "RAW", "2": "GND"}),
                         BUCK, part, cons={"power": [
                             {"net": "RAW", "source": "J1"}]})
    assert hits == {}
    assert facts["inputs"][0]["protectors"] == [part[0]]


@pytest.mark.parametrize("part", [
    ("Q1", "AO3401", {"D": "RAW", "S": "VIN", "G": "GND"}),   # reverse FET
    ("D1", "SS34", {"A": "RAW", "K": "VIN"}),
    ("FB1", "600R bead", {"1": "RAW", "2": "VIN"}),
    ("R9", "10m", {"1": "RAW", "2": "VIN"}),
])
def test_what_only_passes_the_current_on(tmp_path, part):
    hits, _ = _judge(tmp_path, _jack("RAW"), BUCK, part, cons={"power": [
        {"net": "RAW", "source": "J1"}]})
    assert hits["RAW"]["first"] == ("U1", "VIN", [part[0]])


def test_a_resistor_or_a_backward_diode_ends_the_walk(tmp_path):
    for part in (("R9", "10k", {"1": "RAW", "2": "VIN"}),
                 ("D1", "SS34", {"K": "RAW", "A": "VIN"})):
        hits, _ = _judge(tmp_path, _jack("RAW"), BUCK, part, cons={
            "power": [{"net": "RAW", "source": "J1"}]})
        assert hits == {}


@pytest.mark.parametrize("mpn", ["AP2112K-3.3", "MAX17550", "LTC4365",
                                 "FS8205A"])
def test_parts_that_do_not_limit(mpn):
    """An LDO, a buck, an over-voltage switch and a bare FET pair."""
    assert not input_fuse.LIMITER_RE.search(mpn)
    assert not input_fuse.PROTECTOR_RE.search(mpn)


def test_battery_and_its_protection_ic(tmp_path):
    cell = ("BT1", "18650", {"+": "CELL", "-": "GND"})
    boost = ("U1", "TPS61023", {"VIN": "CELL", "GND": "GND", "SW": "SW"})
    hits, _ = _judge(tmp_path, cell, boost)
    assert hits["CELL"]["why"] == "battery"
    hits, facts = _judge(tmp_path, cell, boost,
                         ("U2", "DW01A", {"VCC": "CELL", "GND": "GND"}))
    assert hits == {} and facts["inputs"][0]["protectors"] == ["U2"]


def test_an_output_connector_is_not_an_input(tmp_path):
    """Behind a fuse, or on a rail a regulator makes through its inductor."""
    hits, facts = _judge(
        tmp_path, _jack("VIN_RAW"), BUCK, _jack("VIN", "J2"),
        ("F1", "3A", {"1": "VIN_RAW", "2": "VIN"}),
        ("L1", "10uH", {"1": "SW", "2": "+5V"}), _jack("+5V", "J3"),
        ("U2", "MCU", {"VDD": "+5V", "GND": "GND"}))
    assert hits == {}
    assert "+5V" not in {r["net"] for r in facts["inputs"]}


def test_one_branch_fused_and_one_bare(tmp_path):
    hits, _ = _judge(tmp_path, _jack("VBUS"),
                     ("F1", "1A", {"1": "VBUS", "2": "VAUX"}),
                     _jack("VBUS", "J2"), _jack("VAUX", "J3"))
    assert hits["VBUS"]["protectors"] == ["F1"]
    assert hits["VBUS"]["unprotected"] == ["J2"]


def test_a_logic_rail_from_another_board_is_listed_not_judged(tmp_path):
    hits, facts = _judge(tmp_path, _jack("+3V3"),
                         ("U1", "MCU", {"VDD": "+3V3", "GND": "GND"}))
    assert hits == {}
    assert "3.6 V" in facts["inputs"][0]["not_judged"]


def test_clamps_and_pd_controllers_are_no_loads(tmp_path):
    hits, _ = _judge(tmp_path, _jack("VBUS"),
                     ("U5", "USBLC6-2SC6", {"VBUS": "VBUS", "GND": "GND"}),
                     ("U6", "CH224K", {"VDD": "VBUS", "GND": "GND"}))
    assert hits == {}


def test_no_netlist_is_said_not_guessed(tmp_path):
    hits, facts = input_fuse.judge(tmp_path / "b.kicad_pcb", {})
    assert hits == [] and "no netlist" in facts["not_judged"]


def _cli(tmp_path, pcb, *args):
    out = tmp_path / "r.json"
    subprocess.run([sys.executable, str(ROOT / "scripts/check_power_path.py"),
                    "--pcb", str(pcb), "--out", str(out), *args], check=False,
                   capture_output=True)
    return [v for v in json.loads(out.read_text("utf-8"))["violations"]
            if v["kind"] == "input_unfused"]


def test_usbbuck4_vbus_and_the_same_board_with_a_fuse(tmp_path):
    """The golden's own netlist: USB feeds U2 bare. The twin puts F1 between."""
    pcb = GOLDEN / "usbbuck4" / "usbbuck4.kicad_pcb"
    net = GOLDEN / "netlist" / "usbbuck4.net"
    (v,) = _cli(tmp_path, pcb, "--netlist", str(net))
    assert (v["severity"], v["net"], v["refs"]) == (
        "warning", "VBUS", ["J1", "U2"])
    text = net.read_text(encoding="utf-8")
    i = text.index('(name "VBUS")', text.index("\t(nets"))
    j = text.index('(ref "J1")', i)
    node = text.rindex("(node", i, j)
    end = text.index("(node", j)
    twin = (text[:node] + '(node (ref "F1") (pin "2") (pintype "passive"))'
            + text[end:]).replace(
        "\t(nets\n", '\t(nets\n(net (code "900") (name "VBUS_RAW") '
        '(node (ref "J1") (pin "1") (pinfunction "VBUS_1") '
        '(pintype "power_out")) (node (ref "F1") (pin "1") '
        '(pintype "passive")))\n', 1)
    (tmp_path / "twin.net").write_text(twin, encoding="utf-8")
    assert _cli(tmp_path, pcb, "--netlist", str(tmp_path / "twin.net")) == []
