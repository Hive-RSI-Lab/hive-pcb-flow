"""missing_pull.py - netlist_audit's rule for a line that needs a pull
resistor and has none.

ERC passes these: the pin is wired, to a button and a capacitor or to a
bidirectional MCU pin. Five cases, each a hit's "case":

- module_enable: an ESP32 or ESP8266's EN (CHIP_PU) reaches no other IC and no
  resistor. The chip has no pull of its own there.
- power_good: a regulator's power-good output is read by another IC and has no
  pull-up. Most are open-drain, so the line never goes high.
- buffer_enable: a 74-series buffer's output enable is set only by
  bidirectional pins, which float until firmware or an FPGA's bitstream
  sets them, so the buffer can drive its outputs before that.
- memory_select: a serial flash's or PSRAM's chip select is set only by an
  FPGA, whose pins float until its bitstream is in. The select has to follow
  the supply up. Octal and HyperBus RAM is not judged: boards ship without.
- gate: a transistor's gate is set only by port pins of an MCU, expander or
  FPGA. Most float until they are set up, so the switch can turn on by
  itself. Some have a pull of their own from power-up (_PULLS): one that holds
  the transistor off is quiet, one that turns it on is a hit.

A sleep, reset or chip-select line set only by an MCU is not judged: many of
those pins have a pull inside the part, and the netlist doesn't show it. A net
with a connector, a diode or any resistor on it is left alone, and so is one
with a transistor on it, unless only its gate is.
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
_FPGA = re.compile(r"XC[2-7][SVAKZ]|LFE\d|LCMXO|LIFCL|ICE40|10[CM]L?\d\d|"
                   r"EP[1-5]C|GW[125][AN]", re.I)
_MEMORY = re.compile(r"PSRAM|APS\d|(W25|GD25|IS25|MX25|S25F|AT25|EN25|"
                     r"SST2[56]|MT25)", re.I)
_OCTAL = re.compile(r"OPI|XCCELA|OCTAL|HYPER", re.I)
_SELECT = re.compile(r"/?N?(CS|CE|SS)#?N?$")
_GATE = re.compile(r"(G|GATE)\d?$")
# a pin named for its port: PA3, P13, GPIO4, IO45, GP2
_PORT = re.compile(r"(P[A-K]_?|P|GPIO|IO|GP)\d+(?!\d)")
# port pins with a weak pull on from power-up, each read from the maker's file:
# PADS_BANK0_GPIO0_PDE_RESET in the Pico SDK; the TCA9554, TCA9555, PCA9554,
# PCA9555 and PCF8574 datasheets (the 9534, 9535 and 9539 have none); "tri-
# stated with a weak pull-up" before configuration in the iCE40 LP/HX datasheet
_PULLS = ((re.compile(r"RP2040|RP235\d|(^|[ _])PICO(?![A-Z])", re.I), "low"),
          (re.compile(r"[PT]CA955[45]|PC[AF]857[45]|ICE40", re.I), "high"))
_P_CHANNEL = re.compile(r"PMOS|P-?CH|P-CHANNEL", re.I)
_N_CHANNEL = re.compile(r"NMOS|N-?CH|N-CHANNEL", re.I)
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
    if _MEMORY.search(text) and not _OCTAL.search(text) \
            and _SELECT.match(name) and others \
            and all(x["fpga"] for x in others):
        return "memory_select", (
            "has no pull-up, and only an FPGA sets it. The FPGA's pins float "
            "until it is configured, so the memory can be selected while the "
            "supply comes up. Add about 10k to the memory's supply")
    return None


def _floating(m):
    """A port pin of an MCU, expander or FPGA: an input until it is set up."""
    return _type(m) in _FLOATS | {"passive"} \
        and bool(m["fpga"] or _PORT.match(_name(m)))


def _held(ics, comps):
    """The level the pins' own pulls give the net: low, high, None when they
    all float, "both" when they disagree."""
    levels = {level for m in ics for rx, level in _PULLS
              if rx.search(_text(comps.get(m["ref"]) or {}))}
    return "both" if len(levels) > 1 else next(iter(levels), None)


def _on_level(ref, nets, comps, comp_pins, h):
    """The gate level that turns a transistor on: high for an N channel, low
    for a P channel, None when neither its symbol nor its source says."""
    text = _text(comps.get(ref) or {})
    if _P_CHANNEL.search(text):
        return "low"
    if _N_CHANNEL.search(text):
        return "high"
    for net in set(comp_pins.get(ref, {}).values()):
        if any(m["ref"] == ref and re.match(r"S(OURCE)?\d?$", _name(m))
               for m in nets.get(net, [])):
            if h["is_ground"](net):
                return "high"
            if h["supply"](net):
                return "low"
    return None


def _gate_why(gates, ics, nets, comps, comp_pins, h):
    """What is wrong with a gate that only ICS' port pins set, or None when a
    pull inside one of them holds the transistor off."""
    pins = ", ".join(f"{x['ref']} pin {x['pin']}" for x in ics)
    fix = "Add about 100k from the gate to the source"
    held = _held(ics, comps)
    if held is None:
        return (f"has no resistor to turn it off, and {pins} floats until it "
                f"is set up, so the transistor can turn on by itself. {fix}")
    if held in {_on_level(m["ref"], nets, comps, comp_pins, h)
                for m in gates}:
        return (f"has no resistor to turn it off, and a weak pull inside the "
                f"part holds {pins} {held} until it is set up, so the "
                f"transistor is on from power-up. {fix}, strong enough to "
                f"beat that pull")
    return None


def findings(nets, comps, comp_pins, h):
    """Yield a hit per pin that needs a pull and has none, then {"checked":
    the pins of these kinds on nets this rule can judge}."""
    checked = 0
    for net in sorted(nets):
        on = [m for m in nets[net]
              if not (comps.get(m["ref"]) or {}).get("dnp")]
        if len(on) < 2 or h["supply"](net) or h["is_ground"](net):
            continue
        ics = [{**m, "fpga": bool(_FPGA.search(
                    _text(comps.get(m["ref"]) or {})))}
               for m in on if pin_contracts.is_ic(m["ref"])]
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
        gates = [m for m in on if m["ref"].startswith("Q")
                 and _GATE.match(_name(m))]
        checked += bool(gates and ics)
        others = {m["ref"] for m in on if m not in gates} \
            - {m["ref"] for m in ics}
        if gates and ics and all(map(_floating, ics)) \
                and all(re.match(r"(C|TP)\d", r) for r in others):
            m = gates[0]
            why = _gate_why(gates, ics, nets, comps, comp_pins, h)
            if why:
                yield {"ref": m["ref"], "pin": m["pin"], "net": net,
                       "case": "gate", "name": _name(m), "why": why,
                       "at": [f"{x['ref']}.{x['pin']}" for x in gates + ics]}
    yield {"checked": checked}
