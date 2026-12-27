"""reset_cap.py - netlist_audit's rule for the capacitor on a microcontroller's
reset pin.

ST's hardware notes and Microchip's SAM schematic checklists draw 100 nF from
the reset pin to ground. The pin has only a weak pull-up inside, so without
the capacitor a noise pulse, or a finger on a debug cable, resets the board.
A reset line that reaches a connector is the worst case, and the finding
names that connector.

Judged: the families in _FAMILIES. ESP32 (enable_held_off, #1571), RP2040 and
nRF have their own reset circuits. MSP430 (at most 2.2 nF with Spy-Bi-Wire)
and AVR with debugWIRE need a small capacitor or none, so they are left out.
The capacitor may sit behind one resistor of up to 1 kohm. A reset pin that
another IC drives with an output (a supervisor, a gate) isn't judged.
"""
from __future__ import annotations

import re

LOW_F, HIGH_F = 4.7e-9, 2.2e-6  # 10-100 nF, and a step or so either side
_FAMILIES = re.compile(r"(STM32|GD32|AT32F|APM32|CH32[FV][23]|N32G|"
                       r"SAM(?:D|C|E|L|G|S|V)\d|SAM4|SAM3)", re.I)
_RESET = re.compile(r"(^|[-/_])(N?_?RE?SE?T_?N?|NRESET)$", re.I)
# families whose KiCad symbol may name only the port that is also NRST
_PORT = ((re.compile(r"STM32[GC]0", re.I), "PF2"),
         (re.compile(r"STM32G4", re.I), "PG10"))
_NET_RESET = re.compile(r"RE?SE?T", re.I)
_CONN = re.compile(r"^(J|P|CN|X|CON|TP)\d", re.I)
_DRIVE = ("output", "open_collector", "open_emitter", "tri_state")


def findings(nets, comps, comp_pins, h):
    """Yield a hit per reset pin with no capacitor, then {"checked": n}."""
    checked = 0
    for ref in sorted(comps):
        comp = comps[ref]
        names = [str(x) for x in (comp.get("value"), comp.get("mpn"),
                                  (comp.get("libsource") or ("", ""))[1])
                 if x]
        fam = next((n for n in names if _FAMILIES.search(n)), None)
        if fam is None or comp.get("dnp") or len(comp_pins.get(ref, {})) < 8:
            continue
        for pin, net in sorted(comp_pins[ref].items()):
            name = next(((m.get("pinfunction") or "") for m in nets[net]
                         if m["ref"] == ref and m["pin"] == pin), "")
            name = re.sub(r"[~{}]", "", name)
            port = any(rx.search(fam) and name.upper() == p
                       for rx, p in _PORT) and _NET_RESET.search(net)
            if not (_RESET.search(name) or port):
                continue
            checked += 1
            hit = _judge(ref, pin, name, net, nets, comps, comp_pins, h)
            if hit:
                yield hit
    yield {"checked": checked}


def _judge(ref, pin, name, net, nets, comps, comp_pins, h):
    def fitted(n):
        return [m for m in nets[n] if not (comps.get(m["ref"]) or {}).get(
            "dnp") and m["ref"] != ref]
    reach = {net}
    if not net.startswith("unconnected-"):
        for m in fitted(net):
            pins = comp_pins.get(m["ref"], {})
            if h["part_kind"](m["ref"]) != "R" or len(pins) != 2:
                continue
            ohm = h["ohms"](m["ref"])
            far = next(n for p, n in pins.items() if p != m["pin"])
            if ohm is not None and ohm <= 1000 and not h["is_ground"](far) \
                    and not h["supply"](far):
                reach.add(far)
    small = []
    for n in sorted(reach):
        for m in fitted(n):
            other = m["ref"]
            if (m.get("pintype") or "").split("+")[0] in _DRIVE and \
                    not _CONN.match(other):
                return None
            pins = comp_pins.get(other, {})
            if h["part_kind"](other) != "C" or len(pins) != 2 or not any(
                    h["is_ground"](x) for x in pins.values()):
                continue
            c = h["farads"](other)
            if c is None or LOW_F <= c <= HIGH_F:
                return None     # a value it can't read is not a missing part
            small.append(other)
    conns = sorted({m["ref"] for n in reach for m in fitted(n)
                    if _CONN.match(m["ref"])})
    return {"ref": ref, "pin": pin, "name": name, "net": net,
            "conns": conns, "off": sorted(small)}


def message(hit, comps):
    off = ", ".join(f"{r} ({comps[r].get('value')})" for r in hit["off"])
    where = (f" The line runs to {', '.join(hit['conns'])}, where a cable or "
             f"a finger can pick up noise." if hit["conns"] else "")
    has = f"has only {off} to ground" if off else "has no capacitor to ground"
    return (f"{hit['ref']} ({comps[hit['ref']].get('value')}) reset pin "
            f"{hit['pin']} ({hit['name']}) on '{hit['net']}' {has}. The "
            f"pull-up inside is weak, so a noise pulse can reset the board."
            f"{where} Put 100 nF from the pin to ground, close to the pin")
