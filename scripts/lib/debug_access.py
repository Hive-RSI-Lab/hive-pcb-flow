"""debug_access.py - netlist_audit's rule for a microcontroller nobody can
attach a debugger to (#1639, failure mode TEST-02).

An Arm part's SWDIO and SWCLK are left open, or reach nothing a probe can
touch: no connector, no test point and no Tag-Connect pads within one
resistor. The first firmware can then only go in over a boot loader, and a
crash can't be looked at. Pins wired to other parts are debug_pins_reused.

SWDIO and SWCLK are found by the pin's own name, or by the port the part's
mcu_pins.yaml debug row or, for an STM32, its stock KiCad symbol gives. A
part with none of these is not judged, nor is a
module or board that has debug pads of its own, or a USB debug adapter chip.
"""
from __future__ import annotations

import re

import pin_contracts
import pin_functions

_SIG = {"SWDIO": re.compile(r"(^|_)(SWDIO|SWD_?IO|SWDAT)$"),
        "SWCLK": re.compile(r"(^|_)(SWCLK|SWD_?CLK|SWDCK|SWCK)$")}
_OWN = re.compile(r"(^|[ _-])PICO|CH347|NUCLEO|DISCOVERY|BLUE.?PILL|"
                  r"BLACK.?PILL|DEV.?(KIT|BOARD)|XIAO|FEATHER|TEENSY", re.I)
_REACH = re.compile(r"^(J|P|CN|CON|X|TP|TC|H)\d")


def _tokens(func):
    f = re.sub(r"[~{}]", "", func or "").upper()
    return {t for t in re.split(r"[-/() ,]+", f) if t}


def stock_row(comp, symdir):
    """{"debug": {signal: port}} of an STM32 from the alternate functions its
    stock KiCad symbol lists, None for any other part."""
    lib = comp.get("libsource") or ("", "")
    got = pin_functions.part_functions(
        [comp.get("value"), comp.get("mpn"), lib[1]], symdir)
    debug = {sig: port for port, alts in (got[1] if got else {}).items()
             for a in alts for sig in _SIG
             if re.search(rf"[_-]{sig}$", a.upper())}
    return {"debug": debug} if len(debug) == 2 else None


def findings(nets, comps, comp_pins, h, row_of):
    """ROW_OF(comp) is the part's mcu_pins.yaml row with a debug table, or
    None. Yield a hit per part, then {"checked": parts judged}."""
    checked = 0

    def reach(net):
        out = [net]
        for m in nets[net]:
            pins = comp_pins.get(m["ref"], {})
            if h["part_kind"](m["ref"]) == "R" and len(pins) == 2:
                out += [n for p, n in pins.items() if p != m["pin"]
                        and not h["supply"](n) and not h["is_ground"](n)]
        return out

    for ref in sorted(comps):
        if not pin_contracts.is_ic(ref) or comps[ref].get("dnp"):
            continue
        lib = comps[ref].get("libsource") or ("", "")
        if any(_OWN.search(str(t or "")) for t in (
                comps[ref].get("value"), comps[ref].get("mpn"), lib[1])):
            continue
        row = row_of(comps[ref])
        want = {s.upper(): p.upper()
                for s, p in ((row or {}).get("debug") or {}).items()}
        at = {}
        for pin, net in sorted(comp_pins.get(ref, {}).items()):
            m = next(x for x in nets[net]
                     if x["ref"] == ref and x["pin"] == pin)
            for t in _tokens(m.get("pinfunction")):
                for sig, rx in _SIG.items():
                    if rx.search(t) or want.get(sig) == t:
                        at.setdefault(sig, (pin, m["pinfunction"], net))
        if len(at) != 2:
            continue
        checked += 1
        open_, shut = [], []
        for sig, (pin, func, net) in sorted(at.items()):
            ways = reach(net)
            others = [m for n in ways for m in nets[n] if m["ref"] != ref]
            if any(_REACH.match(m["ref"]) for m in others):
                continue
            ics = [m for m in others if pin_contracts.is_ic(m["ref"])
                   or re.match(r"[QDK]\d", m["ref"])]
            (shut if ics else open_).append((sig, pin, func, net))
        if open_:
            yield {"ref": ref, "open": open_}
    yield {"checked": checked}


def message(hit, comps):
    ref = hit["ref"]
    pins = " and ".join(f"{s} (pin {p})" for s, p, _, _ in hit["open"])
    verb = "reach" if len(hit["open"]) > 1 else "reaches"
    return (f"{ref} ({comps[ref].get('value')}): {pins} {verb} no "
            f"connector, test point or debug pads, so no debugger can attach. "
            f"New firmware goes in only over a boot loader or a USB port, and "
            f"a board that hangs can't be looked at. Bring SWDIO, SWCLK, "
            f"reset and ground to test points or a debug footprint")
