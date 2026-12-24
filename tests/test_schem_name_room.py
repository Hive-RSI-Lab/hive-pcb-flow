"""A name leaves the room the pin next door needs for its own name."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import schem_layout as sl  # noqa: E402

PORT = "hierarchical_label"


def _pin(at: tuple, out: tuple) -> tuple:
    """A part of one pin, at this cell, leaving that way."""
    s = SimpleNamespace(ref="U1", key=lambda: "U1", pin_out=lambda p: out, pin_page=lambda p: sl.pos(at))
    return s, SimpleNamespace(num="1")


def _end(dr: sl.Drawing, at: tuple) -> tuple:
    """Where UART_TX's stub ends, off a pin that leaves to the right."""
    s, p = _pin(at, (1, 0))
    return sl._plan_stub(dr, sl.Net(1), s, p, PORT, "UART_TX")[2]


def _next_row(row: int) -> sl.Drawing:
    """A long name on the pin one pitch below, its box rounded a row up."""
    dr = sl.Drawing(None, 0)
    dr.label(PORT, "U" * 20, sl.pos((2, row + 2)), (1, 0))
    dr.block_box((*sl.pos((4, row + 1)), *sl.pos((14, row + 1))), "text")
    return dr


@pytest.mark.parametrize("row", [66, 67, 68, 69, 80, 81])
def test_a_port_stays_by_its_pin_when_only_the_next_row_is_taken(row):
    # bldc-drive: on some rows a line of text rounds to three rows of cells,
    # so UART_TX counted UART_RX's box below it and went out 14 cells, into
    # the room R603 needed for LED_STATUS
    dr = _next_row(row)
    for x in range(14, 30):
        dr.rooms[(x, row)] = {("R603", "1")}
    assert _end(dr, (0, row)) == (2, row)


def test_a_port_still_leaves_text_on_its_own_row():
    dr = sl.Drawing(None, 0)
    dr.block_box((*sl.pos((3, 67)), *sl.pos((9, 67))), "text")
    for x in range(14, 30):
        dr.rooms[(x, 67)] = {("R603", "1")}
    x, y = _end(dr, (0, 67))
    assert y != 67 or x > 9


def _spot(front_net: int | None, wired: bool = False) -> tuple:
    """Where BSTB's label goes on a wire from column 10 to 30, with the room
    of the pin above it over the first cells."""
    dr = sl.Drawing(None, 0)
    dr.add_path(sl.Net(1), [(x, 44) for x in range(10, 31)])
    for x in range(8, 18):
        if front_net:
            dr.fronts[(x, 42)], dr.front_level[(x, 42)] = front_net, True
    if wired:
        dr.add_path(sl.Net(2), [(0, 0), (1, 0)])
    return sl._label_spot(dr, sl.Net(1), "BSTB")


def test_a_wires_label_leaves_the_room_of_a_pin_not_named_yet():
    # bldc-drive: BSTB sat under PHASE_A's name with clear wire further along
    assert _spot(None) == (10, 44)
    assert _spot(2) == (18, 44)
    # its own net's room is no bar, nor that of a net already wired
    assert _spot(1) == (10, 44)
    assert _spot(2, wired=True) == (10, 44)


def _row(width: int) -> tuple[sl.Drawing, sl.Net]:
    """A pin at column 10 of row 44 and its wire, that many cells long."""
    dr = sl.Drawing(None, 0)
    net = sl.Net(1)
    dr.add_path(net, [(x, 44) for x in range(10, 11 + width)])
    for i in range(4):
        dr.pin_cells[(10 + i, 44)] = 1
        dr.stub_cells[(10 + i, 44)] = i
    return dr, net


def test_a_wires_label_leaves_the_room_of_an_upright_pin():
    # hdi-bga dut: F411_VCAP's stub went up through the end of LF_PA0_PA1
    dr = sl.Drawing(None, 0)
    dr.add_path(sl.Net(1), [(x, 44) for x in range(10, 31)])
    for i, y in enumerate((43, 42)):
        dr.pin_cells[(12, y)], dr.stub_cells[(12, y)] = 2, i
    assert sl._label_spot(dr, sl.Net(1), "BSTB")[0] > 12


def test_a_wire_counts_as_through_a_name_only_where_it_meets_its_letters():
    # core mcu: a wire just short of DJ_DIRECT's D counted as one through it,
    # so its stub ended sooner and the wire went through the C
    dr = sl.Drawing(None, 0)
    dr.add_path(sl.Net(2), [(20, y) for y in range(30, 50)])
    x, y = sl.pos((20, 40))
    for off, hit in ((0.3, 0), (-0.3, 1)):
        assert sl._wire_in_name(dr, sl.Net(1), (x + off, y - 0.5, x + 9, y + 0.5)) == hit


def test_of_two_crowded_stubs_the_one_with_no_wire_through_its_name_wins():
    # linux-computer storage: SD2_D7 stopped a cell short, a wire through its 7
    dr = sl.Drawing(None, 0)
    dr.add_path(sl.Net(2), [(153, y) for y in range(120, 140)])
    s, p = _pin((157, 128), (-1, 0))
    # no way up or down off the row, and one cell taken at the far end of the
    # longer stub's name, so the two count the same
    for x in (155, 156):
        dr.blocked[(x, 127)] = dr.blocked[(x, 129)] = "text"
    far = sl._name_box(PORT, "SD2_D7", sl.pos((154, 128)), (-1, 0))
    dr.blocked[(sl.cell(far[:2])[0], 128)] = "text"
    assert sl._plan_stub(dr, sl.Net(1), s, p, PORT, "SD2_D7")[1] == 3


def test_a_label_by_a_pin_stays_off_the_next_parts_pin():
    # LED_A ran past its four cells of wire onto D1's pin (blinky2)
    dr, net = _row(4)
    dr.stub_cells[(14, 44)] = 0
    assert sl._label_spot(dr, net, "LED_A") is None
    # but D1 hangs down from the wire: the room above its pin is free, and a
    # name on a second row there left its own wire (a motor driver's LEDs)
    dr.stub_cells[(14, 43)] = 1
    assert sl._label_spot(dr, net, "LED_A") is not None


def test_a_ports_letters_start_where_they_are_drawn():
    # measured off 38 drawn ports: ink from 1.48 mm past the tip, not 2.5
    box = sl._name_box(PORT, "HALL_C", (0.0, 0.0), (1, 0))
    assert 1.4 < box[0] < 1.6
    box = sl._name_box(PORT, "HALL_C", (0.0, 0.0), (-1, 0))
    assert -1.6 < box[2] < -1.4


def test_a_label_takes_its_pins_stub_only_when_the_open_wire_is_worse():
    dr, net = _row(20)
    assert sl._label_spot(dr, net, "SW") == (14, 44)
    # rounded cells alone don't count: BLEED_X moved to its pin for them, and
    # the bridge's wire then went all the way round it (mains-psu)
    for x in range(14, 32):
        dr.blocked[(x, 43)] = "text"
    assert sl._label_spot(dr, net, "SW") == (14, 44)
    dr.fixed_text.append((*sl.pos((14, 43)), *sl.pos((32, 44))))
    assert sl._label_spot(dr, net, "SW")[0] < 14


def test_a_label_keeps_off_a_port_a_pitch_above():
    # bldc-drive mcu: LED_STATUS ran under the H of the next pin's HALL_C
    dr, net = _row(16)
    dr.labels.append({"kind": PORT, "name": "HALL_C", "at": sl.pos((18, 42)), "ang": 0,
                      "just": "left", "shape": "input"})
    spot = sl._label_spot(dr, net, "LED_STATUS")
    lb = sl._seat_name(dr, net, "LED_STATUS", spot)
    d = (1, 0) if lb["ang"] == 0 else (-1, 0)
    assert not sl._meets_name(dr, sl._name_box("label", "LED_STATUS", lb["at"], d))


def test_a_label_at_a_pins_tip_starts_clear_of_the_pins_number():
    dr, net = _row(16)
    tip = sl.pos((10, 44))[0]
    lb = sl._seat_name(dr, net, "LED_STATUS", (10, 44))
    assert lb["just"] == "right"
    left = sl._name_box("label", "LED_STATUS", lb["at"], (-1, 0))[0]
    assert tip < left < tip + sl.G
    # past the tip, or on a wire too short to end it on, it stays as it was
    assert sl._seat_name(dr, net, "LED_STATUS", (14, 44))["just"] == "left"
    dr, net = _row(3)
    assert sl._seat_name(dr, net, "LED_STATUS", (10, 44))["just"] == "left"
    # and the tip is no spot for it there: NB started on R1's pin number
    assert sl._label_spot(dr, net, "LED_STATUS") != (10, 44)
