"""diff_pins.py - netlist_audit's rule for two nets on a chip's differential
pin pair that nothing recognises as a pair (#1639).

check_diffpair, the router and the length checks find a pair from
constraints diff_pairs or from the two nets' names (USB_DP and USB_DM). Two
nets named for what they do, or left with KiCad's own names, are routed as
two loose wires and no check says so.

Judged: pins named as a pair for a fast link (D+/D-, DP/DM, TXP/TXN, TD+/TD-,
a lane of USB, HDMI, MIPI, LVDS, PCIe or Ethernet). An amplifier's IN+/IN-, a
Kelvin sense pair and CAN or RS-485 lines are not. A pin that is also plain
I/O (GPIO20/USB_D+) counts when another part on the two nets has a pair there
too. Each net must leave the chip. A pair split by series parts is judged at the chip.
"""
from __future__ import annotations

import re

import pin_contracts

# name with its polarity taken out -> the pair it belongs to
_PAIR = re.compile(
    r"^(?P<a>(?:[A-Z0-9]+_)*(?:US?B\d*_?|USBH?S_?|HS_?|FS_?|SS_?|"
    r"[UD]S?P?\d*_?)?"
    r"(?:D|TX|RX|TD|RD|SSTX|SSRX|TMDS|CLK|CK|D\d|DATA\d|TX\d|RX\d|TXD|RXD|"
    r"MDI\d?|TRD\d|BI_D[A-D]|PET\d?|PER\d?|REFCLK|ML\d|LANE\d)(?:\d*))"
    r"_?(?P<s>\+|-|P|N|M)(?P<z>\d*)$")
# a pin that is also plain I/O: only its wiring says whether it is a pair
_MUXED = re.compile(r"^(P[A-K]\d|GPIO|IO\d|GP\d|P\d)")
_POS = {"+", "P"}
_NOT = re.compile(r"(PWDN|EN|SDN)$")


def _names(func):
    f = re.sub(r"[~{}]", "", func or "").upper()
    return [t for t in re.split(r"[/, ()]+", f) if t]


def pair_of(func):
    """(stem, "+"|"-") of a pin that is half of a fast pair, else None."""
    for t in _names(func):
        m = _PAIR.match(t)
        if m and not _NOT.search(t):
            return (m.group("a") + "|" + m.group("z"),
                    "+" if m.group("s") in _POS else "-")
    return None


def findings(nets, comps, comp_pins, h, known):
    """KNOWN(a, b) is true when something already takes the two nets as a
    pair. Yield a hit per pair, then {"checked": pin pairs judged}."""
    checked, told = 0, set()
    for ref in sorted(comps):
        if not pin_contracts.is_ic(ref) or comps[ref].get("dnp"):
            continue
        half = {}
        for pin, net in sorted(comp_pins.get(ref, {}).items()):
            m = next(x for x in nets[net]
                     if x["ref"] == ref and x["pin"] == pin)
            got = pair_of(m.get("pinfunction"))
            if got and len({x["ref"] for x in nets[net]}) > 1 \
                    and not h["supply"](net) and not h["is_ground"](net):
                half.setdefault(got[0], {}).setdefault(got[1], (
                    pin, net, m["pinfunction"]))
        for stem, two in sorted(half.items()):
            if len(two) != 2 or two["+"][1] == two["-"][1]:
                continue
            a, b = two["+"][1], two["-"][1]
            if any(_MUXED.match(_names(x[2])[0]) for x in two.values()) \
                    and not all(any(pair_of(m.get("pinfunction"))
                                    for m in nets[n] if m["ref"] != ref)
                                for n in (a, b)):
                continue
            checked += 1
            if known(a, b) or frozenset((a, b)) in told:
                continue
            told.add(frozenset((a, b)))
            yield {"ref": ref, "p": two["+"], "n": two["-"]}
    yield {"checked": checked}


def message(hit, comps):
    ref, (pp, pn, pf), (np, nn, nf) = hit["ref"], hit["p"], hit["n"]
    return (f"'{pn}' and '{nn}' are on {ref} ({comps[ref].get('value')}) pins "
            f"{pp} ({pf}) and {np} ({nf}), a differential pair, but their "
            f"names don't match as one and constraints diff_pairs doesn't "
            f"list them. They'd be routed as two loose wires, and no pair "
            f"check would run. Name them with one stem and _P/_N, or add "
            f"them to diff_pairs")
