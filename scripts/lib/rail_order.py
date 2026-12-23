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
belongs at the connector, after the fuse. So the port must show it is an
input. A CC pull-down settles it, and so does a USB type-A receptacle, which
only gives supply out (a type-A plug takes it in). A barrel jack or an input
rail's name does too, unless the name says OUT, a converter's output
inductor or another on-board source feeds the far side, or (for VBUS, which
a host port has too) the far side reaches another connector. An input named
only for its voltage (+12V) with neither jack nor pull-down isn't judged.
The fuse's far side must feed a part's supply pin, directly or through a
bead, diode or FET, and must not fan out to several fuses. A port with a
part fed ahead of the fuse, directly or through a dropper, or with an IC on
its CC pins is left alone (a USB PD controller must outlive an output
fault). Low-capacitance ESD arrays are left out: they take a strike, not a
sustained overvoltage, and belong at the connector.

Known misses, kept so that an output isn't flagged: a jack whose fuse feeds a
buck controller's external FET, or a FET or bead and then an LC filter with
no supply pin right behind it. Both look like an on-board converter's output.

cap_on_analog_pin judges a connector net that holds only passives, is fed
through a series resistor from another signal net, and whose connector also
carries a supply (the host's). A feed that ends at an input pin, or at no
driver while this board makes the connector's supply, is a sensor's signal
coming in and is left alone. The current is C x V / 1 ms, the host rail
falling in a millisecond, against the 5 mA a microcontroller pin commonly
allows as injected current. Both are typical values, not the host's own
datasheet, so the rule is a warning.
"""
from __future__ import annotations

import re

_CONN = re.compile(r"^(J|P|CN|X|CON|USB)\d", re.I)
_FUSE = re.compile(r"^F\d", re.I)
_TVS = re.compile(r"SMAJ|SMBJ|SMCJ|SMLJ|SMDJ|SMF\d|SM8S|1SMB|P[46]KE|"
                  r"P[46]SM|SM6T|SM15T|1\.5KE|1\.5SMC|TPSMA|TPSMB|TDS22|"
                  r"(?<![A-Z0-9])P?TVS", re.I)
_ESD = re.compile(r"ESD|USBLC|TPD\d|PRTR|RCLAMP|SRV05|IP4\d|SP0\d|NUP\d",
                  re.I)
_INPUT_NAME = re.compile(r"VBUS|VIN|V_IN|DC_?IN|VDC|ADAPTER|\bIN\b|_IN$|"
                         r"VSUP|VBAT|BATT", re.I)
_BARREL = re.compile(r"BARREL|DC[ _-]?JACK|DC-?00\d|PJ-?\d{3}", re.I)
_TYPE_A = re.compile(r"(USB[ _\-\d.]*(TYPE[ _-]?)?|TYPE[ _-]?)(?<!\d)A"
                     r"(F|(?![A-Z]))", re.I)
_PLUG = re.compile(r"PLUG|(?<!FE)MALE|A[ _/-]?M(?![A-Z])", re.I)
_CC = re.compile(r"^(USB_?)?CC[12]?$", re.I)
_CATHODE = re.compile(r"^(K|C|CATHODE)\d?$", re.I)
_GATE = re.compile(r"^(G|GATE)\d?$", re.I)
_BIAS = re.compile(r"BIAS", re.I)
_PASSIVE = re.compile(r"^(R|RN|RT|C|L|D|FB|TP|TH|NTC|F|JP|SW)\d", re.I)
_RAIL_FALL_S = 1e-3
_INJECT_A = 5e-3
_SERIES_MIN_OHM = 100.0


def _text(comp):
    """Value, MPN and symbol name; not the library's name, which says
    nothing about the part."""
    lib = comp.get("libsource") or ""
    if isinstance(lib, dict):
        lib = lib.get("part")
    elif isinstance(lib, (tuple, list)):
        lib = lib[-1] if lib else ""
    return " ".join(str(x) for x in (comp.get("value"), comp.get("mpn"),
                                     lib) if x)


def _far(ref, net, comp_pins):
    """The other net of a part with exactly two, else None."""
    nets = set(comp_pins.get(ref, {}).values())
    return (nets - {net}).pop() if len(nets) == 2 and net in nets else None


def _func(m):
    return str(m.get("pinfunction") or m.get("function") or "")


class _Board:
    """The netlist with the unfitted parts and flags taken out."""

    def __init__(self, nets, comps, comp_pins, h):
        self.nets, self.comps, self.pins, self.h = nets, comps, comp_pins, h

    def text(self, ref):
        return _text(self.comps.get(ref) or {})

    def fitted(self, net):
        return [m for m in self.nets.get(net, [])
                if not m["ref"].startswith("#")
                and not (self.comps.get(m["ref"]) or {}).get("dnp")]

    def types(self, net):
        """Pin types on the net, connectors and ESD parts left out."""
        return {self.h["base_type"](m.get("pintype"))
                for m in self.fitted(net) if not _CONN.match(m["ref"])
                and not _ESD.search(self.text(m["ref"]))}

    def value(self, ref):
        return self.h["parse_value"](
            str((self.comps.get(ref) or {}).get("value") or ""))

    def beyond(self, net, skip):
        """Nets one bead, diode or FET away from net: (all, those whose
        current could come this way)."""
        out, into = set(), set()
        for m in self.fitted(net):
            ref, up = m["ref"], m["ref"].upper()
            if ref in skip or _ESD.search(self.text(ref)):
                continue
            if up.startswith("FB") or re.match(r"D\d", up):
                far = _far(ref, net, self.pins)
                nets = {far} if far else set()
            elif re.match(r"Q\d", up):
                nets = {n for n in self.pins.get(ref, {}).values()
                        if n != net and not any(
                            g["ref"] == ref and _GATE.match(_func(g))
                            for g in self.nets.get(n, []))}
            else:
                continue
            nets = {n for n in nets if not self.h["is_ground"](n)}
            cathode = _CATHODE.match(self.h["norm_pin"](_func(m)))
            if not (up.startswith("D") and cathode):
                out |= nets
            if not up.startswith("D") or cathode:
                into |= nets
        return out, into


def _cc_nets(b, conns):
    return {n for j in conns for n in set(b.pins.get(j, {}).values())
            if any(m["ref"] == j and _CC.match(b.h["norm_pin"](_func(m)))
                   for m in b.nets.get(n, []))}


def _fed_ahead(b, net, conns):
    """A part runs from the connector side of the fuse, or an IC sits on
    the CC pins: a controller whose supply an output fault must not take
    (reference/interfaces/usbc-pd-sink.md, protection order)."""
    if "power_in" in b.types(net):
        return True
    for m in b.fitted(net):
        far = _far(m["ref"], net, b.pins)
        if b.h["part_kind"](m["ref"]) == "R" and far \
                and not b.h["is_ground"](far) and "power_in" in b.types(far):
            return True
    return any(re.match(r"(U|IC)\d", m["ref"], re.I)
               and not _ESD.search(b.text(m["ref"]))
               for n in _cc_nets(b, conns) for m in b.fitted(n))


def _made_here(b, load, fuse):
    """An on-board source feeds the fuse's far side, directly or through one
    bead, diode or FET: a driver, a boost's switch node, or a converter's
    output inductor. A boost's or a filter's inductor takes supply from this
    side instead: the part behind it has a supply pin here or on the
    inductor's far net."""
    into = b.beyond(load, {fuse})[1]
    fed = {m["ref"] for n in {load} | into for m in b.fitted(n)
           if b.h["base_type"](m.get("pintype")) == "power_in"}
    for n in sorted({load} | into):
        types, refs = b.types(n), {m["ref"] for m in b.fitted(n)}
        if n in into and types & {"power_out", "output"}:
            return True
        coils = [r for r in refs if b.h["part_kind"](r) == "L"
                 and not r.upper().startswith("FB")]
        if coils and n in into and "power_in" not in types \
                and any(re.match(r"(U|IC)\d", r, re.I) for r in refs):
            return True
        for ref in coils:
            far = _far(ref, n, b.pins)
            if far and "power_in" not in b.types(far) \
                    and not fed & {x["ref"] for x in b.fitted(far)}:
                return True
    return False


def _is_input(b, net, load, fuse, conns):
    """Does the port take supply in?"""
    for n in _cc_nets(b, conns):
        for m in b.fitted(n):
            far = _far(m["ref"], n, b.pins)
            if far and b.h["part_kind"](m["ref"]) == "R" \
                    and b.h["is_ground"](far):
                return True
    if any(_TYPE_A.search(b.text(j)) and not _PLUG.search(b.text(j))
           for j in conns):
        return False
    name = net.rsplit("/", 1)[-1]
    if "OUT" in name.upper() or _made_here(b, load, fuse):
        return False
    far = {m["ref"] for n in {load} | b.beyond(load, {fuse})[1]
           for m in b.fitted(n) if _CONN.match(m["ref"])} - set(conns)
    if any(_BARREL.search(b.text(j)) for j in conns):
        # a second jack behind the fuse may be the one that feeds this one
        return not any(_BARREL.search(b.text(j)) for j in far)
    return bool(_INPUT_NAME.search(name)) and not (
        "VBUS" in name.upper() and far)


def clamp_before_fuse(nets, comps, comp_pins, h):
    checked = 0
    b = _Board(nets, comps, comp_pins, h)
    for net in sorted(nets):
        refs = {m["ref"] for m in b.fitted(net)}
        conns = sorted(r for r in refs if _CONN.match(r))
        fuses = sorted(r for r in refs if _FUSE.match(r))
        if not conns or len(fuses) != 1 or h["is_ground"](net):
            continue
        fuse = fuses[0]
        load = _far(fuse, net, comp_pins)
        if not load or h["is_ground"](load) \
                or any(_FUSE.match(m["ref"]) and m["ref"] != fuse
                       for m in b.fitted(load)):
            continue
        # an on-board source on either side: the port is an output
        if (b.types(net) | b.types(load)) & {"power_out", "output"}:
            continue
        if not any("power_in" in b.types(n)
                   for n in {load} | b.beyond(load, {fuse})[0]) \
                or _fed_ahead(b, net, conns) \
                or not _is_input(b, net, load, fuse, conns):
            continue
        checked += 1
        for d in sorted(refs):
            gnd = _far(d, net, comp_pins)
            if gnd and h["is_ground"](gnd) and _TVS.search(b.text(d)) \
                    and not _ESD.search(b.text(d)):
                yield {"kind": "clamp_before_fuse", "net": net, "tvs": d,
                       "fuse": fuse, "conn": conns[0], "load": load}
    yield {"checked": checked}


def _feed(b, far, rails, near):
    """Where a feed resistor's far net gets its signal: 'driven', 'unsure'
    (no driver shows, so the signal could come either way), or '' for a
    signal coming in. A second series resistor is followed: a two-stage
    filter hides the pin that drives or reads the signal."""
    if _BIAS.search(far.rsplit("/", 1)[-1]):
        return ""
    nets = {far}
    if "output" not in b.types(far):
        for m in b.fitted(far):
            nxt = _far(m["ref"], far, b.pins)
            if b.h["part_kind"](m["ref"]) == "R" and nxt \
                    and nxt not in near and not b.h["is_ground"](nxt) \
                    and not b.h["supply"](nxt):
                nets.add(nxt)
    types = set().union(*(b.types(n) for n in nets))
    if "output" in types:
        return "driven"
    if "input" in types or any("power_out" in b.types(r) for r in rails):
        return ""
    ics = any(not _PASSIVE.match(m["ref"]) for n in nets for m in b.fitted(n))
    return "unsure" if ics else "driven"


def cap_on_analog_pin(nets, comps, comp_pins, h):
    checked = 0
    b = _Board(nets, comps, comp_pins, h)
    for net in sorted(nets):
        conns = sorted({m["ref"] for m in b.fitted(net)
                        if _CONN.match(m["ref"])})
        if len(conns) != 1 or h["is_ground"](net) or h["supply"](net) \
                or net.startswith("unconnected-"):
            continue
        conn = conns[0]
        # a resistor too small to limit the current doesn't part the
        # capacitor from the pin
        group, small = {net}, {}
        for m in b.fitted(net):
            far, ohm = _far(m["ref"], net, comp_pins), None
            if h["part_kind"](m["ref"]) == "R":
                ohm = b.value(m["ref"])
            if far and ohm is not None and ohm < _SERIES_MIN_OHM \
                    and not h["is_ground"](far) and not h["supply"](far):
                group.add(far)
                small[far] = m["ref"]
        rest = {(m["ref"], n) for n in group for m in b.fitted(n)
                if m["ref"] != conn and not re.match(r"TP\d", m["ref"], re.I)
                and not (re.match(r"D\d", m["ref"], re.I) and (
                    _ESD.search(b.text(m["ref"]))
                    or _TVS.search(b.text(m["ref"]))))}
        if any(h["part_kind"](r) not in ("R", "C") for r, _ in rest):
            continue
        rails = sorted((h["rail_volts"].get(n), n)
                       for n in set(comp_pins[conn].values())
                       if h["supply"](n) and (h["rail_volts"].get(n) or 0) > 0)
        if not rails:
            continue
        # fed through a resistor from another signal net, never from a rail
        feeds, caps, rail_pull = [], [], False
        for r, n in sorted(rest):
            far, val = _far(r, n, comp_pins), b.value(r)
            if not far or far in group:
                continue
            if h["part_kind"](r) == "C":
                if h["is_ground"](far) and val and val < 1:
                    caps.append((val, r, n))
            elif h["is_ground"](far):
                continue
            elif h["supply"](far):
                rail_pull = True
            elif val and val >= _SERIES_MIN_OHM:
                how = _feed(b, far, [x for _, x in rails], group)
                if how:
                    feeds.append((how, r))
        if not feeds or rail_pull:
            continue
        volts, rail = rails[0]
        checked += 1
        amps = sum(f for f, _, _ in caps) * volts / _RAIL_FALL_S
        if amps <= _INJECT_A:
            continue
        pin = next(str(m["pin"]) for m in nets[net] if m["ref"] == conn)
        yield {"kind": "cap_on_analog_pin", "net": net,
               "caps": [r for _, r, _ in sorted(caps,
                                                key=lambda c: (-c[0], c[1]))],
               # only when every capacitor is behind one of them
               "small": sorted({small.get(n, "") for _, _, n in caps})
               if net not in {n for _, _, n in caps} else [],
               "conn": conn, "pin": pin, "rail": rail, "volts": volts,
               "sure": any(how == "driven" for how, _ in feeds),
               "amps": amps, "limit_a": _INJECT_A}
    yield {"checked": checked}
