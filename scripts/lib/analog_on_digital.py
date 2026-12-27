"""analog_on_digital.py - an analog input wired onto a digital bus (#1662):
netlist_audit's analog_input_on_digital_net.

A label on the wrong net joined both ADCs' negative inputs to the SPI data
line of one board. The net is a legal one, so ERC, DRC and every gate passed.

An analog input is a pin of a chip that is no microcontroller, named the way
converters, amplifiers and comparators name theirs (INP, INM, IN+, VIN-,
AIN3). It is a fault when its net also has another chip's SPI, I2C or audio
data pin (BUS_PIN), or carries a bus's name (BUS_NET). A chip's own bus pin on
the net counts too: that is what the board above had. SDI and SDO count only
as pins, for a video input is called SDI as well. Not read: chip selects,
UARTs and clocks with no bus name, where a comparator may well listen, and a
motor driver's AIN1/BIN1, which are logic.
"""
from __future__ import annotations

import re

import pin_contracts as pc
import rail_faults

ANALOG = re.compile(r"V?IN[_]?[PMN+-]\d*|[+-]V?IN\d*|V?IN\d+[PMN+-]|"
                    r"AIN_?(?:\d+)?[PMN+-]?|AIN_?(?:COM|[PMN]\d*)")
BUS_PIN = re.compile(r"SDATA|SDI|SDO|SCLK|SCK|SCL|SDA|MOSI|MISO|BCLK|"
                     r"COPI|CIPO")
BUS_NET = re.compile(r"(?:^|[/_.\-])(?:SDATA|SCLK|SCK|SCL|SDA|MOSI|MISO|COPI|"
                     r"CIPO)\d?$", re.I)
DRIVER_PIN = re.compile(r"BIN_?\d")


def findings(nets: dict, comps: dict) -> tuple[list[dict], int]:
    """(hits, analog inputs looked at), one hit per net and chip."""
    pins = {}
    for net, nodes in nets.items():
        for m in nodes:
            if pc.is_ic(m["ref"]) and not comps.get(m["ref"], {}).get("dnp"):
                name = pc.pin_name(m.get("pinfunction"), m["pin"])[0]
                pins.setdefault(m["ref"], []).append((name, m["pin"], net))
    found, checked = {}, 0
    for ref, mine in sorted(pins.items()):
        c = comps.get(ref, {})
        text = f"{c.get('value') or ''} {c.get('mpn') or ''}"
        if rail_faults.MCU_RE.search(text) or \
                any(DRIVER_PIN.fullmatch(n) for n, _, _ in mine):
            continue
        for name, pin, net in mine:
            if not ANALOG.fullmatch(name) or net.startswith("unconnected-"):
                continue
            checked += 1
            bus = sorted(f"{r} {n}" for r, theirs in pins.items()
                         for n, _, at in theirs
                         if at == net and BUS_PIN.fullmatch(n))
            if bus or BUS_NET.search(net):
                h = found.setdefault((net, ref), {
                    "net": net, "ref": ref, "pins": [], "bus": bus})
                h["pins"].append((name, pin))
    return list(found.values()), checked


def message(h: dict, comps: dict) -> str:
    names = ", ".join(f"{n} (pin {p})" for n, p in sorted(h["pins"]))
    why = f"which also has {', '.join(h['bus'][:4])}" if h["bus"] else \
        "which is named for a digital bus"
    return (f"{h['ref']} ({comps.get(h['ref'], {}).get('value')})'s analog "
            f"input {names} is on '{h['net']}', {why}. A label on the wrong "
            f"net does this, and ERC passes it. Move the input to its "
            f"signal, or to its bias if it is the unused half of a pair")
