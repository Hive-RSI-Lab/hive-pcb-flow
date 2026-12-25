"""transistor_pins.py - netlist_audit's rule for a transistor with two of
its pins swapped.

A slip in the schematic puts the gate where the source was, or the collector
where the base was. ERC passes it: every pin is on a net. The circuit around
the part still shows which net was meant for which pin, and that is what is
read here.

Five cases, each a hit's "case":

- control_on_rail: an N-FET's gate or an NPN's base straight on ground while
  its source or emitter is on a signal, so it can never turn on. For a P part
  the gate is on a supply and nothing on the source's net reaches above it.
- output_on_rail: an NPN's collector, or an N-FET's drain, on ground with the
  emitter or source on the load. The PNP twin has its collector on a supply.
- follower_reversed: an NPN's emitter on a supply, or a PNP's on ground (an
  emitter follower turned round).
- base_on_rail: an NPN's base straight on a supply, its collector on nothing
  but resistors, none of them to a supply.
- control_and_output: the gate's net has the load and nothing to drive it,
  and the drain's net has the drive: an LED, coil or supply pin on the gate,
  a pull from drain to source and none from gate to source, or an IC output
  that feeds nothing but the drain.

Not judged: a part with no N or P in its value, library name or part number,
a JFET or depletion part, an array, a part whose pins have no names, and a
source on another ground or a negative rail. Quiet by design: a gate on a
rail that can be unplugged (VBUS, a battery), a reverse-protection FET, a
level shifter, a follower the right way round, a transistor with a fixed bias.
It reads pin names, so a symbol whose names are right and numbers wrong for
the package isn't seen here; symbol_pinmap compares those.
"""
from __future__ import annotations

import re

_ROLE = {"G": "ctl", "GATE": "ctl", "B": "ctl", "BASE": "ctl",
         "D": "out", "DRAIN": "out", "C": "out", "COLLECTOR": "out",
         "S": "ref", "SOURCE": "ref", "E": "ref", "EMITTER": "ref"}
_NPN = re.compile(r"NPN|3904|2222|BC54[6-9]|BC81[78]|BC84[6-9]|S8050|"
                  r"SS8050|MMBT4401|2N4401", re.I)
_PNP = re.compile(r"PNP|3906|2907|BC55[6-9]|BC80[78]|BC85[6-9]|S8550|"
                  r"SS8550|MMBT4403|2N4403", re.I)
_ODD = re.compile(r"JFET|NJF|PJF|depletion|IGBT|MMBFJ|\bJ1[01]\d\b|BF24[45]|"
                  r"DN25|LND150|BSS126|BSS139|BSS159|photo|digital", re.I)
_NEG = re.compile(r"^-|NEG|VEE|VSS|V-$|BAT(T)?-|B-$|P-$|PACK-|RTN|RETURN|"
                  r"GND|GROUND|COM$", re.I)
_UNPLUGS = re.compile(r"VBUS|USB|BAT|VIN|DC_?IN|ADAPT|CHG|CHARGE|SOLAR|EXT",
                      re.I)
_LOAD_REF = re.compile(r"^(BZ|LS|SP|K|RL|RLY|M|MOT|FAN|LED)\d", re.I)
_CONN_REF = re.compile(r"^(J|P|CN|CON|X|USB|H|BT|BAT)\d", re.I)
_FREE = re.compile(r"^(TP|MH|FID|C)\d", re.I)
_DRIVES = ("output", "bidirectional", "tri_state", "open_collector",
           "open_emitter", "unspecified", "passive")


def _name(m):
    return (m.get("pinfunction") or "").strip().upper()


def _last(net):
    return net.rsplit("/", 1)[-1]


class _Board:
    def __init__(self, nets, comps, comp_pins, h):
        self.nets, self.comps, self.pins, self.h = nets, comps, comp_pins, h

    def on(self, net, but=()):
        """The fitted parts' pins on NET, test points left out."""
        return [m for m in self.nets.get(net, []) if m["ref"] not in but
                and not m["ref"].startswith("#")
                and not re.match(r"(TP|MH|FID)\d", m["ref"], re.I)
                and not (self.comps.get(m["ref"]) or {}).get("dnp")]

    def far(self, ref, net):
        """The other net of a two-net part, else None."""
        out = set(self.pins.get(ref, {}).values()) - {net}
        return out.pop() if len(out) == 1 else None

    def ground(self, net):
        return self.h["is_ground"](net)

    def supply(self, net):
        return self.h["supply"](net) and not self.ground(net)

    def text(self, ref):
        c = self.comps.get(ref) or {}
        return " ".join(str(x) for x in (c.get("value"), c.get("mpn"),
                                         *(c.get("libsource") or ())) if x)

    def polarity(self, ref):
        """('N' or 'P', is a MOSFET), or None when the part doesn't say."""
        text = self.text(ref)
        if _ODD.search(text):
            return None
        ch = self.h["fet_channel"](self.comps.get(ref) or {})
        if ch:
            return ch, True
        n, p = bool(_NPN.search(text)), bool(_PNP.search(text))
        return ("N" if n else "P", False) if n != p else None

    def roles(self, ref):
        """{'ctl', 'out', 'ref': net}, or None unless each role has one net
        and the three differ."""
        got = {}
        for net in set(self.pins.get(ref, {}).values()):
            for m in self.nets.get(net, []):
                if m["ref"] == ref:
                    role = _ROLE.get(_name(m))
                    if not role:
                        return None
                    got.setdefault(role, set()).add(net)
        if len(got) != 3 or any(len(v) != 1 for v in got.values()):
            return None
        out = {k: next(iter(v)) for k, v in got.items()}
        return out if len(set(out.values())) == 3 else None

    def resistors(self, net, but=()):
        """[(resistor, far net)] on NET."""
        return [(m["ref"], f) for m in self.on(net, but)
                if self.h["part_kind"](m["ref"]) == "R"
                and (f := self.far(m["ref"], net))]

    def is_ic_drive(self, m):
        return bool(re.match(r"(U|IC|MAX|A|Z)\d", m["ref"], re.I)) \
            and self.h["base_type"](m.get("pintype")) in _DRIVES

    def plugged(self, net):
        """A connector is on NET, so what it carries isn't known here."""
        return any(_CONN_REF.match(m["ref"]) for m in self.on(net))

    def reach(self, net, own):
        """NET and the signal nets one resistor away."""
        return [net] + [f for _, f in self.resistors(net, (own,))
                        if not self.ground(f) and not self.supply(f)]

    def driven(self, net, own, conns=True):
        """Something on NET, or one resistor away, can drive it."""
        for n in self.reach(net, own):
            for m in self.on(n, (own,)):
                if self.is_ic_drive(m) or re.match(r"(SW|S|OK)\d", m["ref"]) \
                        or (conns and _CONN_REF.match(m["ref"])) \
                        or (re.match(r"(Q|T)\d", m["ref"])
                            and _ROLE.get(_name(m)) != "ctl"):
                    return True
        return False

    def loads(self, net, own, pol):
        """The parts on NET that a switch drives and a gate has no use for:
        an LED or diode to the other rail, a buzzer or coil, an IC's supply
        pin on a net nothing feeds."""
        out = []
        for m in self.on(net, (own,)):
            ref = m["ref"]
            if _LOAD_REF.match(ref):
                out.append(ref)
            elif re.match(r"D\d", ref):
                far = self.far(ref, net)
                if not far:
                    continue
                led = self.h["led"](ref)
                a_here = _name(m) in ("A", "ANODE")
                k_here = _name(m) in ("K", "C", "CATHODE")
                # an LED the switch sinks (N) or sources (P)
                if (k_here if pol == "N" else a_here) \
                        and not self.ground(far) and not self.supply(far):
                    if led or self._led_chain(ref):
                        out.append(ref)
                elif (k_here if pol == "N" else a_here) and led \
                        and (self.supply(far) if pol == "N"
                             else self.ground(far)):
                    out.append(ref)
                # a flyback diode to the load's other end
                elif (a_here if pol == "N" else k_here) and not led \
                        and (self.supply(far) if pol == "N"
                             else self.ground(far)):
                    out.append(ref)
            elif self.h["base_type"](m.get("pintype")) == "power_in" \
                    and not self.h["sourced"](net, own):
                out.append(ref)
        return sorted(set(out))

    def _led_chain(self, ref):
        return bool(re.search(r"LED|19-2\d\d", self.text(ref), re.I))

    def ties(self, a, b, own, zeners=False):
        """The resistors (and zeners) straight from net A to net B."""
        out = [r for r, f in self.resistors(a, (own,)) if f == b]
        if zeners:
            out += [m["ref"] for m in self.on(a, (own,))
                    if re.match(r"D\d", m["ref"]) and self.far(m["ref"], a) == b
                    and self.zener(m["ref"])]
        return sorted(set(out))

    def zener(self, ref):
        return bool(re.search(r"zener|BZT|BZX|MMSZ", self.text(ref), re.I))


def _control_on_rail(b, q, pol, r):
    ctl, ref = r["ctl"], r["ref"]
    if pol == "N":
        return b.ground(ctl) and not b.supply(ref)
    if not b.supply(ctl) or _UNPLUGS.search(_last(ctl)) or b.supply(ref) \
            or b.ground(ref):
        return False
    # what sits on the source must not reach above the gate's rail
    held = False
    for m in b.on(ref, (q,)):
        far = b.far(m["ref"], ref)
        if _FREE.match(m["ref"]):
            continue
        if far == ctl:
            held = True
        elif far and b.ground(far):
            continue
        elif far and b.h["part_kind"](m["ref"]) == "R" \
                and not b.supply(far) and not b.plugged(far):
            held = True
        elif not b.is_ic_drive(m):
            return False
    return held


def _back_to_back(b, q, pol, r):
    """Another FET of the same type has its source on this source net and its
    drain elsewhere: an AC switch (an audio mute), where the grounded drain
    is what blocks the other half of the signal."""
    for m in b.on(r["ref"], (q,)):
        if b.polarity(m["ref"]) != (pol, True):
            continue
        o = b.roles(m["ref"])
        if o and o["ref"] == r["ref"] and o["out"] != r["out"]:
            return True
    return False


def _output_on_rail(b, q, pol, fet, r):
    if pol == "N":
        if not b.ground(r["out"]):
            return False
        if fet and _back_to_back(b, q, pol, r):
            return False
        # a FET turned round on purpose blocks a reversed supply: its source
        # is then on a connector, a pack's minus or the load's ground pins
        return not fet or bool(b.loads(r["ref"], q, pol)) or not (
            b.supply(r["ref"]) or b.plugged(r["ref"])
            or any(b.h["base_type"](m.get("pintype")) == "power_in"
                   for m in b.on(r["ref"], (q,))))
    return not fet and b.supply(r["out"]) and not b.supply(r["ref"]) \
        and not any(b.supply(f) for _, f in b.resistors(r["ref"], (q,)))


def _follower_reversed(b, pol, fet, r):
    """A bipolar's emitter on the rail its collector belongs on."""
    if fet:
        return False
    if pol == "N":
        return b.supply(r["ref"]) and not b.supply(r["out"])
    return b.ground(r["ref"])


def _base_on_rail(b, q, pol, fet, r):
    """An NPN's base straight on a supply while its collector has only
    resistors, none to a supply: a follower with base and collector
    exchanged. A cascode's collector has a load to a supply."""
    if fet or pol != "N" or not b.supply(r["ctl"]) or b.ground(r["ref"]):
        return False
    on = [m for m in b.on(r["out"], (q,)) if not _FREE.match(m["ref"])]
    res = b.resistors(r["out"], (q,))
    return bool(on) and len(res) == len(on) \
        and not any(b.supply(f) for _, f in res)


def _control_and_output(b, q, pol, r):
    """Why the gate and drain look exchanged, else ''."""
    ctl, out, ref = r["ctl"], r["out"], r["ref"]
    if not (b.ground(ref) if pol == "N" else b.supply(ref)):
        return ""
    if b.supply(ctl) and not b.loads(ctl, q, pol):
        return ""
    other = b.ground if pol == "P" else b.supply
    if other(out) or any(other(f) for _, f in b.resistors(out, (q,))):
        pulled = True
    else:
        pulled = False
    ds = b.ties(out, ref, q, zeners=True)
    gs = b.ties(ctl, ref, q, zeners=True)
    loads = b.loads(ctl, q, pol)
    if ds and not gs:
        if not b.driven(ctl, q, conns=not loads) \
                and (b.driven(out, q) or any(b.zener(x) for x in ds)):
            return f"{' and '.join(ds)} ties the {{out}} to the {{ref}}, " \
                   f"which is where a {{ctl}}'s pull goes"
    if pulled:
        return ""
    if loads and not b.driven(ctl, q) and b.driven(out, q):
        return f"the load ({', '.join(loads[:3])}) is on the {{ctl}} and " \
               f"the drive is on the {{out}}"
    # an IC's push-pull output that feeds nothing but the drain
    for n in b.reach(out, q):
        ms = [m for m in b.on(n, (q,)) if not _FREE.match(m["ref"])]
        ics = [m for m in ms if re.match(r"(U|IC)\d", m["ref"])]
        rest = [m for m in ms if m not in ics
                and b.h["part_kind"](m["ref"]) != "R"]
        if len(ics) == 1 and not rest \
                and b.h["base_type"](ics[0].get("pintype")) == "output" \
                and not any(b.is_ic_drive(m) for x in b.reach(ctl, q)
                            for m in b.on(x, (q,))):
            return f"{ics[0]['ref']}'s output drives only the {{out}}, and " \
                   f"no IC drives the {{ctl}}"
    return ""


def findings(nets, comps, comp_pins, h):
    """Yield a hit per transistor whose pins look swapped, then {"checked":
    transistors whose type and three pins could be read}."""
    b = _Board(nets, comps, comp_pins, h)
    checked = 0
    for q in sorted(comps):
        if not re.match(r"(Q|T|TR)\d", q) or comps[q].get("dnp"):
            continue
        kind, r = b.polarity(q), b.roles(q)
        if not kind or not r:
            continue
        pol, fet = kind
        if _NEG.search(_last(r["ref"])) and not b.ground(r["ref"]):
            continue
        if b.ground(r["ref"]) and (b.ground(r["out"]) or b.ground(r["ctl"])):
            continue
        checked += 1
        why = ""
        if _control_on_rail(b, q, pol, r):
            case = "control_on_rail"
        elif _output_on_rail(b, q, pol, fet, r):
            case = "output_on_rail"
        elif _follower_reversed(b, pol, fet, r):
            case = "follower_reversed"
        elif _base_on_rail(b, q, pol, fet, r):
            case = "base_on_rail"
        else:
            case, why = "control_and_output", _control_and_output(b, q, pol, r)
            if not why:
                continue
        names = {"ctl": "gate", "out": "drain", "ref": "source"} if fet \
            else {"ctl": "base", "out": "collector", "ref": "emitter"}
        on = {k: f"its {names[k]} is on '{r[k]}'" for k in names}
        if case == "control_on_rail":
            net = r["ctl"]
            why = f"{on['ctl']} and {on['ref']}, so it can never turn on"
        elif case == "output_on_rail":
            net = r["out"]
            why = f"{on['out']} and {on['ref']}, the wrong way round for " \
                  f"{'an N-channel FET' if fet else 'an NPN' if pol == 'N' else 'a PNP'}"
        elif case == "follower_reversed":
            net = r["ref"]
            why = f"{on['ref']} and {on['out']}: " \
                  f"{'an NPN' if pol == 'N' else 'a PNP'} has its " \
                  f"collector there, not its emitter"
        elif case == "base_on_rail":
            net = r["ctl"]
            why = f"{on['ctl']} with no resistor and {on['out']}, which " \
                  f"has no path to a supply"
        else:
            net = r["ctl"]
            why = f"{on['ctl']} and {on['out']}, but {why.format(**names)}"
        yield {"ref": q, "case": case, "net": net, "why": why}
    yield {"checked": checked}
