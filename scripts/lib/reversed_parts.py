"""reversed_parts.py - netlist_audit's rule for a diode or a polarized
capacitor drawn backwards.

ERC passes it: both pins are on nets. The parts around it show which way the
current has to go. LEDs, zeners, TVS and bridges are left out, and so is a
diode whose pins aren't named A and K (or C).

Ten cases, each a hit's "case":

- cap_plus_on_ground: a capacitor's + is on ground and its - on a net that
  is plainly positive, though nothing says how many volts.
- cap_plus_on_connector: a coupling capacitor's - is on an output pin of an
  IC with no negative supply, and its + goes only to a connector or ground.
- switch_node_to_ground: the anode is on a converter's switch node and the
  cathode on ground, so each pulse is shorted.
- switch_node_from_output: the cathode is on a switch node and the anode on a
  net that isn't ground. An inductor that ends on ground is left alone: that
  is an inverting converter. So is an anode with a small resistor to ground:
  that is a current sense.
- boot_from_anode: the anode is on a driver's bootstrap pin and its
  capacitor, which then never charges. Some drivers give the supply out on a
  pin of that name, with the capacitor on another.
- usb_supply_from_cathode: the cathode is on the VBUS of a USB device's
  connector and the anode on a supply of the board, so the cable powers
  nothing.
- signal_to_ground: a lone Schottky has its anode on a signal and its cathode
  on ground, so the signal can't rise.
- rail_from_anode: an IC's supply net has the anode of a diode and no source.
- odd_one_out: three or more like diodes meet at a net with one end, and one
  more of the same value with the other.
- clamp: a signal has one diode to a supply and one to ground, and this one
  points the wrong way.
"""
from __future__ import annotations

import re

import vbus_bulk

_SKIP = re.compile(r"LED|ZENER|TVS|ESD|BRIDGE|BZ[TXV]|MMSZ|SM[ABCF]J|"
                   r"SMF\d|P6KE|1\.5KE|1N47\d\d|DIAC|LASER|PHOTO|VARICAP",
                   re.I)
_NEG = re.compile(r"^-|NEG|MINUS|MIN\d|VEE|VSS|V-$|-$|[-_ ]N$|RTN|RETURN|"
                  r"COM$", re.I)
_PLUS = re.compile(r"^\+\w|^V?BATT?\+?$|BATT?\+$", re.I)
_CONN = re.compile(r"^(J|P|CN|CON|X|USB|BT|BAT)\d", re.I)
_FREE = re.compile(r"^(TP|MH|FID)\d", re.I)
_THROUGH = re.compile(r"^(F|FB|NT|JP|SB)\d", re.I)
_IC = re.compile(r"^(U|IC)\d", re.I)
_VIN = re.compile(r"^(P|A|D)?V(IN|CC|DD|SYS|BAT|M|S)\w?\d?$|^IN$", re.I)
_SCHOTTKY = re.compile(r"SCHOTTKY|BAT\d\d|1N58\d\d|PMEG|MBR|B5819|\bSS\d\d",
                       re.I)
_BOOT = re.compile(r"^(C?BOOT|BST|CB|VBST|HB|VB)_?\w?\d?$", re.I)
_NEG_PIN = re.compile(r"^(VEE|VSS|V-|VS-|VCC-|-V\w*|AVSS|HPVSS|CPVSS|VNEG|"
                      r"PVSS)\d?$", re.I)
_SW_PIN = re.compile(r"^(SW|LX|PH|PHASE|OUT|VSW|DRAIN|D)\d?$", re.I)


def _last(net):
    return net.rsplit("/", 1)[-1]


class _Board:
    def __init__(self, nets, comps, comp_pins, h):
        self.nets, self.comps, self.pins, self.h = nets, comps, comp_pins, h
        self.diodes = {}  # ref: (anode net, cathode net)
        for ref, c in comps.items():
            if re.match(r"D\d", ref) and not c.get("dnp") \
                    and not _SKIP.search(self.text(ref)) \
                    and len(comp_pins.get(ref, {})) == 2:
                ends = {}
                for net in set(comp_pins[ref].values()):
                    for m in nets.get(net, []):
                        name = (m.get("pinfunction") or "").upper()
                        if m["ref"] == ref and name in ("A", "K", "C", "ANODE",
                                                        "CATHODE"):
                            ends[name[0].replace("C", "K")] = net
                if len(ends) == 2 and ends["A"] != ends["K"]:
                    self.diodes[ref] = (ends["A"], ends["K"])

    def text(self, ref):
        c = self.comps.get(ref) or {}
        return " ".join(str(x) for x in (c.get("value"), c.get("mpn"),
                                         *(c.get("libsource") or ())) if x)

    def on(self, net, but=()):
        return [m for m in self.nets.get(net, []) if m["ref"] not in but
                and not m["ref"].startswith("#")
                and not _FREE.match(m["ref"])
                and not (self.comps.get(m["ref"]) or {}).get("dnp")]

    def far(self, ref, net):
        out = set(self.pins.get(ref, {}).values()) - {net}
        return out.pop() if len(out) == 1 else None

    def ground(self, net):
        return self.h["is_ground"](net)

    def supply(self, net):
        return self.h["supply"](net) and not self.ground(net) \
            and not _NEG.search(_last(net))

    def ptype(self, m):
        return self.h["base_type"](m.get("pintype"))

    def feeds_ic(self, net):
        """An IC takes its supply from NET."""
        return any(_IC.match(m["ref"]) and (
            self.ptype(m) == "power_in"
            or _VIN.match(m.get("pinfunction") or ""))
            and not _NEG_PIN.match(m.get("pinfunction") or "")
            for m in self.on(net))

    def positive(self, net, own):
        """NET is plainly above ground."""
        if self.ground(net) or _NEG.search(_last(net)):
            return False
        for d, (a, k) in self.diodes.items():
            if d != own and a == net:
                return False  # a charge pump's negative output
        return self.supply(net) or bool(_PLUS.search(_last(net))) \
            or self.feeds_ic(net) or any(
            d != own and k == net and not self.ground(a)
            for d, (a, k) in self.diodes.items())

    def inductors(self, net):
        """The far nets of the inductors on NET."""
        return [f for m in self.on(net)
                if re.match(r"L\d", m["ref"]) and (f := self.far(m["ref"],
                                                                 net))]

    def switch_node(self, net):
        """An inductor and a converter's switch pin or a transistor."""
        if self.ground(net) or self.supply(net):
            return False
        return bool(self.inductors(net)) and any(
            (_IC.match(m["ref"]) and _SW_PIN.match(m.get("pinfunction") or "")
             and self.ptype(m) != "power_in")
            or re.match(r"(Q|T)\d", m["ref"]) for m in self.on(net))

    def fed(self, net, own, seen=()):
        """Something on NET other than OWN could supply it. Fuses, beads,
        net ties and small resistors are followed."""
        for m in self.on(net, (own,)):
            ref = m["ref"]
            if ref in self.diodes:
                if self.diodes[ref][1] == net:
                    return True
                continue
            kind = self.h["part_kind"](ref)
            if kind == "C":
                continue
            if kind == "R":
                ohm = self.h["ohms"](ref)
                if ohm is not None and ohm >= 100:
                    continue
            far = self.far(ref, net)
            if far and (kind == "R" or _THROUGH.match(ref)):
                if far not in seen and not self.ground(far) \
                        and self.fed(far, own, (*seen, net)):
                    return True
            elif not _IC.match(ref) or not (
                    self.ptype(m) in ("power_in", "input")
                    or _VIN.match(m.get("pinfunction") or "")):
                return True
        return False

    def usb_in(self, net):
        """The USB device connector that brings NET in, or None."""
        for m in self.on(net):
            if _CONN.match(m["ref"]) and vbus_bulk._VBUS.match(
                    m.get("pinfunction") or "") and vbus_bulk._device(
                    m["ref"], self.text(m["ref"]), self.nets, self.pins,
                    self.h):
                return m["ref"]
        return None

    def signal(self, net):
        """An IC's pin that isn't a supply is on NET, or one resistor away.
        A load fed through a diode, with a second diode to ground against
        reverse voltage, has the same two diodes as a clamp and no such
        pin."""
        near = [net] + [f for m in self.on(net)
                        if self.h["part_kind"](m["ref"]) == "R"
                        and (f := self.far(m["ref"], net))
                        and not self.ground(f) and not self.supply(f)]
        return any(_IC.match(m["ref"]) and self.ptype(m) != "power_in"
                   and not _VIN.match(m.get("pinfunction") or "")
                   for n in near for m in self.on(n))

    def sense(self, net):
        """A small resistor joins NET to ground."""
        return any(self.h["part_kind"](m["ref"]) == "R"
                   and (self.h["ohms"](m["ref"]) or 0) < 10
                   and self.ground(self.far(m["ref"], net) or "")
                   for m in self.on(net))

    def rail(self, net):
        """NET supplies ICs on this board: it has a capacitor, or feeds two.
        A single supply pin with neither may be where power comes in (a
        socket's or a plug-in module's)."""
        on = self.on(net)
        return self.feeds_ic(net) and (
            any(self.h["part_kind"](m["ref"]) == "C" for m in on)
            or len({m["ref"] for m in on if _IC.match(m["ref"])}) > 1)


def _cap(b, ref, plus, minus):
    if b.ground(plus):
        if not b.positive(minus, ref):
            return "", "", ""
        return "cap_plus_on_ground", plus, \
            f"its + is on '{plus}' and its - on '{minus}', a positive net"
    if b.ground(minus) or b.supply(plus) or b.supply(minus):
        return "", "", ""
    outs = [m for m in b.on(minus, (ref,))
            if _IC.match(m["ref"]) and b.ptype(m) == "output"]
    ends, todo = [], [plus]
    seen = {plus, minus}
    while todo:
        for m in b.on(net := todo.pop(), (ref,)):
            if b.h["part_kind"](m["ref"]) == "R":
                far = b.far(m["ref"], net)
                if far and far not in seen:
                    seen.add(far)
                    if b.ground(far):
                        continue
                    if b.supply(far) or len(seen) > 6:
                        return "", "", ""
                    todo.append(far)
            elif _CONN.match(m["ref"]):
                ends.append(m["ref"])
            elif not re.match(r"[CD]\d", m["ref"]):
                return "", "", ""
    if len(outs) != 1 or not ends:
        return "", "", ""
    u = outs[0]["ref"]
    for net in set(b.pins.get(u, {}).values()):
        if any(m["ref"] == u and _NEG_PIN.match(m.get("pinfunction") or "")
               for m in b.nets[net]) and not b.ground(net):
            return "", "", ""
    return "cap_plus_on_connector", plus, \
        f"its - is on {u}'s output ('{minus}'), which rests above ground, " \
        f"and its + goes only to {ends[0]}"


def _diode(b, ref, a, k):
    if b.ground(k) and b.switch_node(a):
        return "switch_node_to_ground", a, \
            f"its anode is on the switch node '{a}' and its cathode on " \
            f"'{k}', so it shorts every pulse"
    if b.switch_node(k) and not b.ground(a) and not _NEG.search(_last(a)) \
            and not any(b.ground(f) or f == a for f in b.inductors(k)) \
            and not b.sense(a):
        return "switch_node_from_output", k, \
            f"its cathode is on the switch node '{k}' and its anode on " \
            f"'{a}', so no current reaches '{a}'"
    boot = [m["ref"] for m in b.on(a) if _IC.match(m["ref"])
            and _BOOT.match(m.get("pinfunction") or "")]
    if boot and not b.ground(k) and any(
            b.h["part_kind"](m["ref"]) == "C" for m in b.on(a)):
        return "boot_from_anode", a, \
            f"its anode is on {boot[0]}'s bootstrap pin ('{a}'), so the " \
            f"capacitor there never charges"
    if not b.ground(k) and not b.ground(a) and b.rail(a) \
            and not b.fed(a, ref):
        return "rail_from_anode", a, \
            f"its anode is on '{a}', which supplies an IC and has no " \
            f"other source, so nothing powers it"
    if b.usb_in(k) and b.positive(a, ref):
        return "usb_supply_from_cathode", k, \
            f"its cathode is on {b.usb_in(k)}'s VBUS ('{k}') and its anode " \
            f"on '{a}', so the USB cable powers nothing"
    if b.ground(k) and _SCHOTTKY.search(b.text(ref)) and not b.supply(a) \
            and not _NEG.search(_last(a)) \
            and not any(d != ref and a in e for d, e in b.diodes.items()) \
            and any(_IC.match(m["ref"]) or re.match(r"Q\d", m["ref"])
                    for m in b.on(a)) \
            and any(_CONN.match(m["ref"]) for m in b.on(a)):
        return "signal_to_ground", a, \
            f"its anode is on '{a}' and its cathode on '{k}', so it holds " \
            f"'{a}' within half a volt of ground"
    val = (b.comps[ref].get("value") or "").strip()
    for net, end in ((a, 1), (k, 0)):
        if b.ground(net):
            continue
        like = [d for d, e in b.diodes.items() if net in e and d != ref
                and (b.comps[d].get("value") or "").strip() == val]
        if len(like) >= 3 and all(b.diodes[d][end] == net for d in like):
            here, there = ("anode", "cathode") if end else ("cathode",
                                                            "anode")
            return "odd_one_out", net, \
                f"its {here} is on '{net}', where the {len(like)} other " \
                f"{val} diodes ({', '.join(sorted(like)[:3])}, ...) have " \
                f"their {there}"
    for sig, far, bad in ((a, k, b.ground), (k, a, b.supply)):
        if b.ground(sig) or b.supply(sig) or not bad(far):
            continue
        if sig == k and not b.signal(sig):
            continue  # a supply feeds it through this diode
        for d, e in b.diodes.items():
            if d == ref or sig not in e:
                continue
            other = e[0] if e[1] == sig else e[1]
            if b.supply(other) if b.ground(far) else b.ground(other):
                return "clamp", sig, \
                    f"with {d} it clamps '{sig}' between '{other}' and " \
                    f"'{far}', but its {'cathode' if sig == a else 'anode'}" \
                    f" is on '{far}', so it conducts all the time"
    return "", "", ""


def findings(nets, comps, comp_pins, h):
    """Yield a hit per part that looks drawn backwards, then {"checked":
    diodes and polarized capacitors read}."""
    b = _Board(nets, comps, comp_pins, h)
    checked = 0
    for ref in sorted(comps):
        if comps[ref].get("dnp"):
            continue
        cap = h["polcap"](ref)
        if cap:
            checked += 1
            case, net, why = _cap(b, ref, *cap)
        elif ref in b.diodes:
            checked += 1
            case, net, why = _diode(b, ref, *b.diodes[ref])
        else:
            continue
        if why:
            yield {"ref": ref, "case": case, "net": net, "why": why}
    yield {"checked": checked}
