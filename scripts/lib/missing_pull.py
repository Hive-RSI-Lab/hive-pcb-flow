"""missing_pull.py - netlist_audit's rule for a line that needs a pull
resistor and has none.

ERC passes these: the pin is wired, to a button and a capacitor or to a
bidirectional MCU pin. Three cases, each a hit's "case":

- module_enable: an ESP32 or ESP8266's EN (CHIP_PU) reaches no other IC and no
  resistor. The chip has no pull of its own there.
- power_good: a regulator's power-good output is read by another IC and has no
  pull-up. Most are open-drain, so the line never goes high.
- buffer_enable: a 74-series buffer's output enable is set only by
  bidirectional pins, which float until firmware or an FPGA's bitstream
  sets them, so the buffer can drive its outputs before that.

A sleep, reset or chip-select line set only by an MCU is not judged: many of
those pins have a pull inside the part, and the netlist doesn't show it. A net
with a connector, a transistor, a diode or any resistor on it is left alone.
"""
from __future__ import annotations

import re

import pin_contracts

_ESP = re.compile(r"ESP32|ESP8266|ESP8685|ESP-?12|ESP-?WROOM", re.I)
# a board that carries the chip has the pull-up on it
_DEV_BOARD = re.compile(r"DEV|NODEMCU|XIAO|FEATHER|QT.?PY|STAMP|D1.?MINI|CAM",
                        re.I)
_ESP_EN = {"EN", "CHIP_PU", "CHIP_EN", "CH_PD", "CH_PU"}
_GOOD = re.compile(r"N?(PG|PGOOD|PG_?\d|PGOOD_?\d|PWRGD|PWR_?OK|POK|"
                   r"POWER_?GOOD)$")
_PORT_G = re.compile(r"PG_?\d$")
_BUFFER = re.compile(r"74[A-Z]*\d*T?(125|126|24[0145]|54[01]|57[34]|595)"
                     r"(?!\d)", re.I)
_OE = re.compile(r"\d?(OE|CE|G)\d?$")
_FLOATS = {"bidirectional", "tri_state"}
_GOOD_TYPES = {"output", "open_collector", "passive"}


def _name(m):
    return re.sub(r"[~{}]", "", m.get("pinfunction") or "").upper().strip()


def _type(m):
    return (m.get("pintype") or "").split("+")[0]


def _text(comp):
    return " ".join(str(x) for x in (
        comp.get("value"), comp.get("mpn"), *(comp.get("libsource") or ()))
        if x)


def _plain(ref, comp):
    """A part that sets no level: a capacitor, a test point, a button."""
    if re.match(r"(J|P|X|CN|CON)\d", ref):
        return False
    return bool(re.match(r"(C|TP|SW|S|BTN|KEY)\d", ref)
                or re.search(r"(^|[ _])SW_|button|\btact", _text(comp), re.I))


def _has_ports(ref, nets, comp_pins):
    """True for an MCU whose pins are named by port, where PG1 is port G."""
    return any(m["ref"] == ref and re.match(r"P[AB]_?\d", _name(m))
               for n in set(comp_pins.get(ref, {}).values())
               for m in nets.get(n, []))


def _case(m, others, comp):
    """(case, why) for pin M with only the IC pins OTHERS on its net."""
    name, text = _name(m), _text(comp)
    if name in _ESP_EN and not others and _ESP.search(text) \
            and not _DEV_BOARD.search(text):
        return "module_enable", (
            "has no pull-up and nothing drives it. The chip has no pull of "
            "its own there, so it may not start. Add about 10k to its supply")
    if _GOOD.match(name) and _type(m) in _GOOD_TYPES and others:
        return "power_good", (
            "is a power-good output with no pull-up. If it is open-drain, as "
            "most are, the line never goes high. Add a pull-up to the "
            "reader's supply, or turn on the reader's own")
    if _BUFFER.search(text) and _OE.match(name) and others \
            and all(_type(x) in _FLOATS or _OE.match(_name(x))
                    for x in others) \
            and any(_type(x) in _FLOATS for x in others):
        return "buffer_enable", (
            "has no pull resistor, and the pins that set it float until they "
            "are configured, so the buffer can drive its outputs before "
            "that. Add a pull to the level that turns it off")
    return None


def findings(nets, comps, comp_pins, h):
    """Yield a hit per pin that needs a pull and has none, then {"checked":
    the pins of these three kinds on nets this rule can judge}."""
    checked = 0
    for net in sorted(nets):
        on = [m for m in nets[net]
              if not (comps.get(m["ref"]) or {}).get("dnp")]
        if len(on) < 2 or h["supply"](net) or h["is_ground"](net):
            continue
        ics = [m for m in on if pin_contracts.is_ic(m["ref"])]
        rest = {m["ref"] for m in on} - {m["ref"] for m in ics}
        # what the resistors on the net do is the other rules' to judge
        judged = all(_plain(r, comps.get(r) or {}) for r in rest)
        # a button to a supply sets the level by hand
        # (h["supply"] is true of ground too)
        tied = any(h["supply"](n) and not h["is_ground"](n)
                   for r in rest if not re.match(r"C\d", r)
                   for n in set(comp_pins.get(r, {}).values()) - {net})
        for m in ics:
            comp = comps.get(m["ref"]) or {}
            hit = _case(m, [x for x in ics if x["ref"] != m["ref"]], comp)
            if not hit or (_PORT_G.match(_name(m))
                           and _has_ports(m["ref"], nets, comp_pins)):
                continue
            checked += 1
            if judged and not tied:
                yield {"ref": m["ref"], "pin": m["pin"], "net": net,
                       "case": hit[0], "why": hit[1], "name": _name(m)}
    yield {"checked": checked}
