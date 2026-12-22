"""rail_order.py - netlist_audit's two part-order rules at a connector.

 - clamp_before_fuse: on a supply input, a power TVS sits on the connector
   side of the input fuse. A supply that stays above the TVS's breakdown
   (the wrong adapter) drives current through the TVS that never passes the
   fuse, so the fuse can't open and the TVS burns. With the fuse first, the
   TVS's current opens it.
 - cap_on_analog_pin: an off-board analog output carries a filter capacitor
   straight on the connector pin. When the host powers down, its rail falls
   and the capacitor discharges through the host pin's clamp diode with
   nothing to limit the current. A series resistor between the capacitor
   and the pin limits it.

clamp_before_fuse needs the direction of the port: on an output the TVS
belongs at the connector, after the fuse. The fuse's far side must feed a
part's supply pin and hold no regulator output or inductor, and must not
fan out to several fuses. When the far side also reaches a connector the
near side must itself look like an input (a CC pull-down or an input rail's
name). A port with a part fed ahead of the fuse is left alone (a USB PD
controller must outlive an output fault). Low-capacitance ESD arrays are
left out: they take a strike, not a sustained overvoltage, and belong at
the connector.

cap_on_analog_pin judges a connector net that holds only passives, is fed
through a series resistor from another signal net, and whose connector also
carries a supply (the host's). The current is C x V / 1 ms, the host rail
falling in a millisecond, against the 5 mA a microcontroller pin commonly
allows as injected current. Both are typical values, not the host's own
datasheet, so the rule is a warning.
"""
from __future__ import annotations

import re

_CONN = re.compile(r"^(J|P|CN|X|CON|USB)\d", re.I)
_FUSE = re.compile(r"^F\d", re.I)
_TVS = re.compile(r"SMAJ|SMBJ|SMCJ|SMF\d|SMDJ|P[46]KE|P6SMB|1\.5KE|1\.5SMC|"
                  r"TPSMA|TPSMB|\bTVS\b", re.I)
_ESD = re.compile(r"ESD|USBLC|TPD\d|PRTR|RCLAMP|SRV05|IP4\d|SP0\d|NUP\d",
                  re.I)
_INPUT_NAME = re.compile(r"VBUS|VIN|V_IN|DC_?IN|VDC|ADAPTER|\bIN\b|_IN$|"
                         r"VSUP|VBAT|BATT", re.I)
_CC = re.compile(r"^(USB_?)?CC[12]?$", re.I)
_RAIL_FALL_S = 1e-3
_INJECT_A = 5e-3
_SERIES_MIN_OHM = 100.0


def _text(comp):
    lib = comp.get("libsource") or {}
    part = lib.get("part") if isinstance(lib, dict) else lib
    return " ".join(str(x) for x in (comp.get("value"), comp.get("mpn"),
                                     part) if x)


def _two(ref, comp_pins):
    """The part's two nets when it has exactly two, else None."""
    nets = sorted(set(comp_pins.get(ref, {}).values()))
    return nets if len(nets) == 2 else None


def _far(ref, net, comp_pins):
    two = _two(ref, comp_pins)
    if not two or net not in two:
        return None
    return two[0] if two[1] == net else two[1]


def _func(m):
    return str(m.get("pinfunction") or m.get("function") or "")


def _is_input(net, conns, nets, comps, comp_pins, h):
    """Why the connector net is a supply input, or ''."""
    for j in conns:
        for n in set(comp_pins.get(j, {}).values()):
            if not any(m["ref"] == j and _CC.match(h["norm_pin"](_func(m)))
                       for m in nets.get(n, [])):
                continue
            for m in nets.get(n, []):
                far = _far(m["ref"], n, comp_pins)
                if far and h["part_kind"](m["ref"]) == "R" \
                        and h["is_ground"](far):
                    return f"{m['ref']} pulls {j}'s CC pin down"
    return "its name" if _INPUT_NAME.search(net.rsplit("/", 1)[-1]) else ""


def clamp_before_fuse(nets, comps, comp_pins, h):
    checked = 0
    for net, ms in sorted(nets.items()):
        refs = {m["ref"] for m in ms if not (comps.get(m["ref"]) or {})
                .get("dnp")}
        conns = sorted(r for r in refs if _CONN.match(r))
        fuses = sorted(r for r in refs if _FUSE.match(r))
        if not conns or len(fuses) != 1 or h["is_ground"](net):
            continue
        load = _far(fuses[0], net, comp_pins)
        if not load or h["is_ground"](load):
            continue
        lms = [m for m in nets.get(load, []) if m["ref"] != fuses[0]]
        types = {h["base_type"](m.get("pintype")) for m in lms
                 if not _CONN.match(m["ref"])}
        if "power_in" not in types or "power_out" in types \
                or any(h["part_kind"](m["ref"]) == "L"
                       and not m["ref"].upper().startswith("FB")
                       for m in lms) \
                or any(_FUSE.match(m["ref"]) for m in lms):
            continue
        # an on-board source on the connector side: the port is an output
        if any(h["base_type"](m.get("pintype")) == "power_out"
               and not _CONN.match(m["ref"])
               and not m["ref"].startswith("#") for m in ms):
            continue
        # a part fed ahead of the fuse (a USB PD controller) must outlive an
        # output fault, so its clamp stays on that side
        # (reference/interfaces/usbc-pd-sink.md, protection order)
        if any(h["base_type"](m.get("pintype")) == "power_in"
               and not _CONN.match(m["ref"])
               and not m["ref"].startswith("#")
               and not _ESD.search(_text(comps.get(m["ref"]) or {}))
               for m in ms):
            continue
        if any(_CONN.match(m["ref"]) for m in lms) and \
                not _is_input(net, conns, nets, comps, comp_pins, h):
            continue
        checked += 1
        for d in sorted(refs):
            text = _text(comps.get(d) or {})
            gnd = _far(d, net, comp_pins)
            if gnd and h["is_ground"](gnd) and _TVS.search(text) \
                    and not _ESD.search(text):
                yield {"kind": "clamp_before_fuse", "net": net, "tvs": d,
                       "fuse": fuses[0], "conn": conns[0], "load": load}
    yield {"checked": checked}


def cap_on_analog_pin(nets, comps, comp_pins, h):
    checked = 0
    for net, ms in sorted(nets.items()):
        refs = {m["ref"] for m in ms if not (comps.get(m["ref"]) or {})
                .get("dnp")}
        conns = sorted(r for r in refs if _CONN.match(r))
        if len(conns) != 1 or h["is_ground"](net) or h["supply"](net) \
                or net.startswith("unconnected-"):
            continue
        rest = refs - set(conns)
        if any(h["part_kind"](r) not in ("R", "C") for r in rest):
            continue
        # fed through a resistor from another signal net, never from a rail
        feeds, rail_pull = [], False
        for r in sorted(rest):
            far = _far(r, net, comp_pins)
            if h["part_kind"](r) != "R" or not far or h["is_ground"](far):
                continue
            if h["supply"](far):
                rail_pull = True
                continue
            ohm = h["parse_value"](str(comps[r].get("value") or ""))
            if ohm and ohm >= _SERIES_MIN_OHM:
                feeds.append(r)
        if not feeds or rail_pull:
            continue
        rails = sorted((h["rail_volts"].get(n), n)
                       for n in set(comp_pins[conns[0]].values())
                       if h["supply"](n) and h["rail_volts"].get(n))
        if not rails:
            continue
        volts, rail = rails[0]
        checked += 1
        for c in sorted(rest):
            far = _far(c, net, comp_pins)
            if h["part_kind"](c) != "C" or not far \
                    or not h["is_ground"](far):
                continue
            farad = h["parse_value"](str(comps[c].get("value") or ""))
            if not farad or farad >= 1:
                continue
            amps = farad * volts / _RAIL_FALL_S
            if amps <= _INJECT_A:
                continue
            pin = next(str(m["pin"]) for m in ms if m["ref"] == conns[0])
            yield {"kind": "cap_on_analog_pin", "net": net, "cap": c,
                   "conn": conns[0], "pin": pin, "feed": feeds[0],
                   "rail": rail, "volts": volts, "amps": amps,
                   "limit_a": _INJECT_A}
    yield {"checked": checked}
