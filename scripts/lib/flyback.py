"""flyback.py - netlist_audit's rule for a coil switched with nothing to
take its current.

A relay, solenoid or motor winding keeps its current flowing when the
transistor that switches it turns off. With no diode across the winding the
drain or collector rises until the transistor breaks down, on every switch.

Judged: a relay, solenoid or motor on this board, one end on a supply
or ground, the other on a net only discrete transistors switch, all on the
same side. Anything that can take the current makes the rule quiet: a diode,
TVS or zener on the switched net, a capacitor or an RC on it, an IC pin (a
ULN2003's COM diodes, a motor driver), a second transistor to the other rail
(a half bridge: its body diode), a transistor whose datasheet has the clamp
inside (the smart low-side switches named in _CLAMPED), a relay with its own
diode. Coils on a connector aren't judged: the diode may sit at the load. A
fan isn't either: its own electronics sit between the pins and the winding.
"""
from __future__ import annotations

import re

_COIL = re.compile(r"relay|solenoid|electromagnet|(?<![a-z])(dc[ _-]?)?motor"
                   r"(?!ola|[ _-]?driver)", re.I)
_COIL_LIB = re.compile(r"^(Relay|Motor)$", re.I)
_NOT_COIL = re.compile(r"solid[ _-]?state|opto|photo|\bSSR|driver|\bAQ[VYW]|"
                       r"\bTLP\d|\bCPC\d|servo|ultrasonic|header|conn|"
                       r"(?<![a-z])fan(?![a-z])", re.I)
_COIL_REF = re.compile(r"^(K|RL|RLY|REL|RELAY|M|MOT|SOL|L|U|LS)\d", re.I)
# relays with a diode or transistor on the coil inside
_OWN_DIODE = re.compile(r"diode|suppress|^DIP\w\w-\w+-\d+x?[DQF]$|"
                        r"^(G5V-1|G6[A-Z]?)-?\w*-?D$", re.I)
_CLAMPED = re.compile(r"NUD31|VN[BDLNPS]\d|VND?\d+N|BTS\d|BSP7[4-8]|ZXMS|"
                      r"IPS\d{3,4}|NCV84|NID\d|TPIC|ITS\d", re.I)
_SWITCH = re.compile(r"^(D|DRAIN|C|COLLECTOR)\d?$", re.I)
_RETURN = re.compile(r"^(S|SOURCE|E|EMITTER)\d?$", re.I)
_FREE = re.compile(r"^(TP|TH|JP|MH|H)\d", re.I)


def _name(m):
    return m.get("pinfunction") or ""


def _is_coil(ref, comp):
    lib = comp.get("libsource") or ("", "")
    text = " ".join(str(x) for x in (comp.get("value"), comp.get("mpn"),
                                     lib[1]) if x)
    if not _COIL_REF.match(ref) or _NOT_COIL.search(text) \
            or _NOT_COIL.search(lib[0] or "") or _OWN_DIODE.search(text):
        return False
    return bool(_COIL_LIB.match(lib[0] or "") or _COIL.search(text))


def _side(q, nets, comp_pins, h):
    """'low' for a transistor whose source or emitter is on ground, 'high'
    for one on a supply, else ''. A small sense resistor is followed."""
    out = set()
    for net in set(comp_pins.get(q, {}).values()):
        if not any(m["ref"] == q and _RETURN.match(_name(m))
                   for m in nets[net]):
            continue
        near = {net} | {n for m in nets[net]
                        if h["part_kind"](m["ref"]) == "R"
                        for n in comp_pins.get(m["ref"], {}).values()}
        if any(h["is_ground"](n) for n in near):
            out.add("low")
        elif h["supply"](net):
            out.add("high")
    return out.pop() if len(out) == 1 else ""


def findings(nets, comps, comp_pins, h):
    """Yield a hit per unprotected winding, then {"checked": windings a
    discrete transistor switches}."""
    checked = 0

    def fitted(net):
        return [m for m in nets[net] if not m["ref"].startswith("#")
                and not (comps.get(m["ref"]) or {}).get("dnp")]

    for ref in sorted(comps):
        comp = comps[ref]
        if comp.get("dnp") or not _is_coil(ref, comp):
            continue
        mine = comp_pins.get(ref, {})
        supplies = {n for n in mine.values()
                    if h["supply"](n) and not h["is_ground"](n)}
        grounds = {n for n in mine.values() if h["is_ground"](n)}
        for pin, net in sorted(mine.items()):
            if net in supplies or net in grounds:
                continue
            others = [m for m in fitted(net) if m["ref"] != ref]
            fets = sorted({m["ref"] for m in others
                           if re.match(r"(Q|T|M)\d", m["ref"], re.I)
                           and _SWITCH.match(_name(m))})
            if not fets:
                continue
            sides = {_side(q, nets, comp_pins, h) for q in fets}
            if sides == {"low"} and supplies:
                rail = sorted(supplies)[0]
            elif sides == {"high"} and grounds:
                rail = sorted(grounds)[0]
            else:
                continue
            checked += 1
            takers = [m["ref"] for m in others if m["ref"] not in fets
                      and not _FREE.match(m["ref"])
                      and not _bleeds(m["ref"], net, nets, comp_pins, h)]
            text = " ".join(str(comps[q].get(k) or "") for q in fets
                            for k in ("value", "mpn"))
            if takers or _CLAMPED.search(text):
                continue
            yield {"kind": "flyback_missing", "ref": ref, "pin": pin,
                   "net": net, "fets": fets, "rail": rail,
                   "side": sides.pop()}
    yield {"checked": checked}


def _bleeds(ref, net, nets, comp_pins, h):
    """A resistor that takes no coil current worth the name: an indicator
    LED's, a pull or a sense tap. One with a capacitor or a diode behind it
    may be a snubber or a clamp, so it isn't one."""
    if h["part_kind"](ref) != "R":
        return False
    for far in set(comp_pins.get(ref, {}).values()) - {net}:
        if h["is_ground"](far) or h["supply"](far):
            continue
        for m in nets[far]:
            if m["ref"] != ref and not re.match(r"(LED|R|TP)\d", m["ref"],
                                                re.I) \
                    and not h["led"](m["ref"]):
                return False
    ohm = h["ohms"](ref)
    return ohm is not None and ohm >= 220
