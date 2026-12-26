"""Port pins on the side facing away from their parts (issue #2103).

A 40-pin chip with ten port pins a side, its loads east of it, and an I/O
expander in the same row form. Each fault stands beside its quiet twin."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))

import geom  # noqa: E402
import pinsidelib  # noqa: E402
import place_metrics  # noqa: E402
from test_lane_order_2104 import _board, _pad  # noqa: E402
from test_place import _fp  # noqa: E402

LINES = ("LED_A", "RELAY", "FAN_EN", "MOD_RESET", "PG_CORE", "MOD_SEL")
WEST = {f"PA{i}": n for i, n in enumerate(LINES)}
EAST = {f"PB{i}": n for i, n in enumerate(LINES)}


def _chip(nets, ref="U1", at=(20, 30), angle=0.0, value="MCU-40"):
    """PA0..PA9 down the west side, PB0..PB9 down the east side."""
    pads = "".join(
        _pad(str(k + 10 * (port == "PB") + 1), x, -4.5 + k,
             nets.get(f"{port}{k}"), f"{port}{k}")
        for port, x in (("PA", -5.0), ("PB", 5.0)) for k in range(10))
    fp = _fp(ref, *at, angle=angle, pads=pads, cy=(-6, -6, 6, 6))
    return fp.replace(f'(property "Reference" "{ref}" (at 0 0 0))',
                      f'(property "Reference" "{ref}" (at 0 0 0))\n'
                      f'    (property "Value" "{value}" (at 0 0 0))')


def _load(ref, x, y, net, pin=""):
    """A three-pin part whose pad 1 takes the net."""
    return _fp(ref, x, y, pads=_pad("1", -0.5, 0, net, pin)
               + _pad("2", 0.5, 0, "GND") + _pad("3", 0.5, 1, "+3V3"))


def _loads(lines=LINES, x=45, first=0):
    return "".join(_load(f"Q{first + i + 1}", x, 25 + 2 * i, n)
                   for i, n in enumerate(lines))


def _run(tmp_path, body):
    payload, _ = place_metrics.run(["--pcb", str(_board(tmp_path, body, {}))])
    return ([v for v in payload["violations"]
             if v["kind"] in pinsidelib.KINDS],
            {f["ref"]: f for f in payload["metrics"]["port_pins"]}, payload)


def test_six_lines_leave_west_for_parts_in_the_east(tmp_path):
    vs, _, _ = _run(tmp_path, _chip(WEST) + _loads())
    (v,) = vs
    assert (v["kind"], v["severity"], v["refs"], v["count"]) == \
        ("pins_wrong_side", "warning", ["U1"], 6)
    assert {n["net"] for n in v["nets"]} == set(LINES)
    assert all(n["side"] == "west" and n["toward"] == "east"
               for n in v["nets"])
    # a free pin of the east side for each, no pin given twice
    to = [s["to"] for s in v["swaps"]]
    assert len(set(to)) == 6 and all(t.startswith("PB") for t in to)
    assert "firmware" in v["msg"]


def test_the_offered_swaps_clear_it(tmp_path):
    vs, _, _ = _run(tmp_path, _chip(WEST) + _loads())
    moved = {s["to"].split()[0]: s["net"] for s in vs[0]["swaps"]}
    assert _run(tmp_path, _chip(moved) + _loads())[0] == []


def test_the_east_pins_are_quiet(tmp_path):
    vs, facts, _ = _run(tmp_path, _chip(EAST) + _loads())
    assert vs == [] and facts["U1"]["wrong_side"] == []


def test_three_lines_are_under_the_limit(tmp_path):
    few = dict(list(WEST.items())[:3])
    vs, facts, _ = _run(tmp_path, _chip(few) + _loads(LINES[:3]))
    assert vs == [] and len(facts["U1"]["wrong_side"]) == 3


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_the_side_follows_a_turned_chip(tmp_path, angle):
    """Half a turn puts the west pins east; a quarter turn puts them north or
    south, across the chip from nothing."""
    vs, _, _ = _run(tmp_path, _chip(WEST, angle=angle) + _loads())
    assert vs == []
    if angle == 180:
        vs, _, _ = _run(tmp_path, _chip(EAST, angle=angle) + _loads())
        assert vs[0]["count"] == 6
        assert {n["side"] for n in vs[0]["nets"]} == {"west"}


@pytest.mark.parametrize("net,pin,why", [
    ("TEMP_ADC", "", "analog"), ("USB_DP", "", "USB"), ("SWDIO", "", "debug"),
    ("QSPI_D0", "", "flash"), ("I2C1_SDA", "", "I2C"), ("FAN_PWM", "", "timer"),
    ("BOOT0", "", "boot strap"), ("N12", "SCL", "I2C")])
def test_a_net_that_needs_its_pin_is_fixed(tmp_path, net, pin, why):
    vs, _, _ = _run(tmp_path, _chip({**WEST, "PA8": net}) + _loads()
                    + _load("U9", 45, 40, net, pin))
    (v,) = vs
    assert v["count"] == 6
    assert [(f["net"], f["why"]) for f in v["fixed"]] == [(net, why)]
    assert net not in {s["net"] for s in v["swaps"]}
    assert net not in {s.get("with") for s in v["swaps"]}


def test_crystal_and_divider_nets_are_fixed(tmp_path):
    def two(ref, x, y, a, b):
        return _fp(ref, x, y, pads=_pad("1", -0.5, 0, a) + _pad("2", 0.5, 0, b))
    body = (_chip({**WEST, "PA8": "N1", "PA9": "N2"}) + _loads()
            + two("Y1", 45, 38, "N1", "N3")
            + two("R1", 45, 40, "+5V", "N2") + two("R2", 45, 42, "N2", "GND"))
    (v,) = _run(tmp_path, body)[0]
    assert {f["net"]: f["why"] for f in v["fixed"]} == \
        {"N1": "clock", "N2": "analog"}


def test_with_no_free_pin_a_net_that_loses_nothing_trades(tmp_path):
    # the east side is full of lines to parts in the west
    back = [f"KEY{i}" for i in range(10)]
    nets = {**WEST, **{f"PB{i}": n for i, n in enumerate(back)}}
    vs, _, _ = _run(tmp_path, _chip(nets) + _loads()
                    + _loads(back, x=5, first=20))
    (v,) = vs
    assert v["count"] == 16
    to = {s["net"]: s["to"] for s in v["swaps"]}
    assert all(to[n].startswith("PB") for n in LINES)
    assert len(set(to.values())) == len(to)


def test_no_pin_to_offer_says_so(tmp_path):
    full = {**WEST, **{f"PB{i}": f"BUS{i}_SCL" for i in range(10)}}
    body = _chip(full) + _loads() + _loads(
        [f"BUS{i}_SCL" for i in range(10)], x=40, first=20)
    (v,) = _run(tmp_path, body)[0]
    assert v["swaps"] == [] and "No free or tradable pin" in v["msg"]


def _expander(nets, at):
    """TCA9539 form: P00..P07 west, P10..P17 east, the bus on pads 17, 18."""
    pads = "".join(
        _pad(str(k + 8 * port + 1), (-2.2, 2.2)[port], -2.4 + 0.6 * k,
             nets.get(f"P{port}{k}"), f"P{port}{k}")
        for port in (0, 1) for k in range(8))
    pads += (_pad("17", -1, 3.2, "I2C_SCL", "SCL")
             + _pad("18", 1, 3.2, "I2C_SDA", "SDA"))
    return _fp("U2", *at, pads=pads, cy=(-3, -3, 3, 4)).replace(
        '(property "Reference" "U2" (at 0 0 0))',
        '(property "Reference" "U2" (at 0 0 0))\n'
        '    (property "Value" "TCA9539PWR" (at 0 0 0))')


def _expander_board(at):
    bus = {"PA8": "I2C_SCL", "PA9": "I2C_SDA"}
    return (_chip(bus, at=(8, 30)) + _loads(x=52)
            + _expander({f"P1{i}": n for i, n in enumerate(LINES)}, at))


def test_an_expander_beside_the_processor_is_far(tmp_path):
    vs, facts, _ = _run(tmp_path, _expander_board((18, 30)))
    (v,) = [v for v in vs if v["kind"] == "expander_far"]
    assert v["refs"] == ["U2"] and v["long"] == v["lines"] == 6
    assert v["to"][0] > 45 and v["to_mm"] < 0.7 * v["mm"]
    # beside its parts it is quiet
    assert _run(tmp_path, _expander_board((46, 30)))[0] == []


def test_an_expander_has_no_fixed_pins(tmp_path):
    nets = {f"P0{i}": n for i, n in enumerate(
        ("A_TX", "B_ADC", "C_PWM", "D_SDA"))}
    vs, _, _ = _run(tmp_path, _expander(nets, (30, 30))
                    + _loads(list(nets.values())))
    (v,) = vs
    assert v["count"] == 4 and v["fixed"] == []


def test_a_stalled_router_names_the_chip(tmp_path):
    import route_close
    pcb = _board(tmp_path, _chip(WEST) + _loads(), {})
    bg = geom.load_board(pcb)
    note = pinsidelib.stall_note(bg, LINES[:4])
    assert "4 of the open nets leave U1" in note and "pin table" in note
    assert pinsidelib.stall_note(bg, LINES[:2]) == ""
    run = SimpleNamespace(pcb=pcb, runs={})
    say = route_close.Closer.pin_note
    assert say(run, "no_progress", list(LINES)) == \
        pinsidelib.stall_note(bg, LINES)
    assert say(run, "time_budget", list(LINES)) == ""
    run.runs["stalled"] = "stalled"
    assert "U1" in say(run, "time_budget", list(LINES))
