"""bus_lines.py - netlist_audit's rule for a chip that is on part of a serial
bus and not on the rest of it.

ERC passes it when the open pin carries a no-connect mark, and other chips on
the line keep it from reading as a dangling net. Five cases, each a hit's
"case":

- i2c_half: an IC is on a bus's SCL net and not on the SDA net of the same
  name, or the other way round.
- i2c_pin_open: an IC's pin named SDA is on a line with another IC and its
  pin named SCL is open, or the other way round.
- spi_no_clock: an IC is on both data nets of an SPI bus and not on its clock.
- memory_data_open: an SPI flash has its clock and its select wired, and its
  data input or output goes nowhere.
- data_one_end: the same flash's data line reaches a pull resistor and no
  other part.

i2c_half and spi_no_clock pair the nets by name (X_SCL with X_SDA), so they
don't read a bus whose nets have other names. A small series resistor or a
ferrite is followed. They leave out a part that has no pin for the other line: a
one-line level translator, a gate, a comparator or a clamp diode, whose pins are
called A, Y, OUT or nothing at all.
"""
from __future__ import annotations

import re

import pin_contracts

_I2C = re.compile(r"(?<![A-Z])(SCL|SDA)(?![A-Z])")
_CLOCK = re.compile(r"(?<![A-Z])(SCLK|SCK)(?![A-Z])")
_DATA = (("MOSI", "MISO"), ("COPI", "CIPO"), ("SDO", "SDI"))
_FLASH = re.compile(r"(W25[QNXR]|GD25|MX25|AT25[SQ]F|IS25[LW]|S25F|SST2[56]|"
                    r"MT25Q|N25Q|EN25|XT25|ZD25|BY25|P25Q|M25P)", re.I)
_PIN = {
    "clock": re.compile(r"(^|/)(SCLK|SCK|CLK|C)($|/)"),
    "select": re.compile(r"(^|/)(CS|SS|CE|S)($|/)"),
    "in": re.compile(r"(^|/)(MOSI|SDI|DI|SI|D)($|/)"),
    "out": re.compile(r"(^|/)(MISO|SDO|DO|SO|Q)($|/)"),
}
_SERIES_OHMS = 1000
# a pin whose name says nothing about a bus: A, 1A, B2, Y, OUT, IO1, 3, none
_PLAIN = re.compile(r"(\d?(A|B|Y|I|O|IN|OUT|IO|I/O|K|D|Q|COM|NO|NC)\d?[+-]?"
                    r"|\d*|~)$")


def _tail(net):
    """NET's own name, upper case, and what comes before it (the sheet)."""
    head, _, tail = net.rpartition("/")
    return head, tail.upper()


def _named(net):
    return not net.startswith(("Net-(", "unconnected-"))


class _Bus:
    def __init__(self, nets, comps, comp_pins, h):
        self.nets, self.comps, self.pins, self.h = nets, comps, comp_pins, h
        self.by_name = {}
        for net in nets:
            if _named(net):
                self.by_name.setdefault(_tail(net), net)

    def ics(self, net):
        return {m["ref"] for m in self.nets.get(net, [])
                if pin_contracts.is_ic(m["ref"])
                and not (self.comps.get(m["ref"]) or {}).get("dnp")}

    def reach(self, net):
        """The ICs on NET, or behind one small series resistor."""
        out = self.ics(net)
        for m in self.nets.get(net, []):
            ref = m["ref"]
            if not re.match(r"(R|FB|L)\d", ref):
                continue
            ohms = self.h["ohms"](ref) if ref[0] == "R" else 0
            far = set(self.pins.get(ref, {}).values()) - {net}
            if ohms is not None and ohms <= _SERIES_OHMS and len(far) == 1:
                out |= self.ics(far.pop())
        return out

    def one_line(self, ref, net):
        """True when REF's pins on NET have plain names and it has no open pin
        of that sort, so no pin of it was left off the other line."""
        def plain(n):
            return [_PLAIN.match((m.get("pinfunction") or "").upper())
                    for m in self.nets.get(n, []) if m["ref"] == ref]
        return all(plain(net)) and not any(
            any(plain(n)) for n in set(self.pins.get(ref, {}).values())
            if len(self.nets.get(n, [])) == 1)

    def sibling(self, net, m, word):
        """The net named like NET with WORD where M matched."""
        head, tail = _tail(net)
        return self.by_name.get(
            (head, tail[:m.start(1)] + word + tail[m.end(1):]))

    def value(self, ref):
        return (self.comps.get(ref) or {}).get("value")


def _i2c(b):
    for net in sorted(b.nets):
        m = _named(net) and _I2C.search(_tail(net)[1])
        if not m or len(_I2C.findall(_tail(net)[1])) != 1:
            continue
        other = b.sibling(net, m, "SDA" if m[1] == "SCL" else "SCL")
        if not other:
            continue
        there = b.reach(other)
        # the other line must be a bus itself, or the pair is only a name
        for ref in sorted(b.ics(net) - there) if there else ():
            if b.one_line(ref, net):
                continue
            yield {"ref": ref, "case": "i2c_half", "net": other, "on": net,
                   "why": f"it is on '{net}' and not on '{other}'"}


def _i2c_pins(b, ref):
    at = {}
    for pin, net in b.pins.get(ref, {}).items():
        for m in b.nets.get(net, []):
            name = (m.get("pinfunction") or "").upper()
            if m["ref"] == ref and m["pin"] == pin and name in ("SCL", "SDA"):
                at.setdefault(name, []).append((pin, net))
    if len(at) != 2 or any(len(x) != 1 for x in at.values()):
        return
    for name, other in (("SCL", "SDA"), ("SDA", "SCL")):
        (pin, net), (_, far) = at[name][0], at[other][0]
        if len(b.nets.get(net, [])) == 1 and b.reach(far) - {ref}:
            yield {"ref": ref, "case": "i2c_pin_open", "net": net, "pin": pin,
                   "why": f"its {name} (pin {pin}) is open, though its "
                          f"{other} is on '{far}'"}


def _spi_clock(b):
    for net in sorted(b.nets):
        m = _named(net) and _CLOCK.search(_tail(net)[1])
        if not m:
            continue
        for pair in _DATA:
            data = [b.sibling(net, m, w) for w in pair]
            if not all(data):
                continue
            both = b.ics(data[0]) & b.ics(data[1])
            for ref in sorted(both - b.reach(net)) if b.ics(net) else ():
                if b.one_line(ref, data[0]) and b.one_line(ref, data[1]):
                    continue
                yield {"ref": ref, "case": "spi_no_clock", "net": net,
                       "on": data[0],
                       "why": f"it is on '{data[0]}' and '{data[1]}' and not "
                              f"on their clock '{net}'"}


def _flash(b, ref):
    text = " ".join(str(x) for x in (
        b.value(ref), b.comps[ref].get("mpn"),
        *(b.comps[ref].get("libsource") or ())) if x)
    if not _FLASH.search(text):
        return
    at = {}
    for pin, net in b.pins.get(ref, {}).items():
        for m in b.nets.get(net, []):
            if m["ref"] == ref and m["pin"] == pin:
                name = re.sub(r"[~{}#]", "", m.get("pinfunction") or "")
                name = re.sub(r"[(_ ]", "/", name.upper()).replace(")", "")
                for role, rx in _PIN.items():
                    if rx.search(name):
                        at.setdefault(role, (pin, net))
    if len(at) != 4 or not all(b.reach(at[r][1]) - {ref}
                               for r in ("clock", "select")):
        return
    for role in ("in", "out"):
        pin, net = at[role]
        rest = [m for m in b.nets.get(net, []) if m["ref"] != ref]
        what = f"its data {role}put (pin {pin})"
        if not rest:
            yield {"ref": ref, "case": "memory_data_open", "net": net,
                   "pin": pin, "why": f"{what} is open, though its clock and "
                                      f"select are wired"}
        elif not b.reach(net) - {ref} and all(
                re.match(r"R\d", m["ref"]) and all(
                    b.h["supply"](n) or b.h["is_ground"](n)
                    for n in set(b.pins.get(m["ref"], {}).values()) - {net})
                for m in rest):
            yield {"ref": ref, "case": "data_one_end", "net": net, "pin": pin,
                   "why": f"{what} reaches only a pull resistor on '{net}'"}


def findings(nets, comps, comp_pins, h):
    """Yield a hit per IC missing from a line of its bus, then {"checked":
    the bus lines read}."""
    b = _Bus(nets, comps, comp_pins, h)
    seen = set()
    for hit in (*_i2c(b), *_spi_clock(b),
                *(x for r in sorted(comps) if pin_contracts.is_ic(r)
                  and not comps[r].get("dnp")
                  for x in (*_i2c_pins(b, r), *_flash(b, r)))):
        key = hit["ref"], hit["case"].split("_")[0], hit.get("pin")
        # i2c_half already names a part whose SCL or SDA pin is open
        if hit["case"] == "i2c_pin_open" and (hit["ref"], "i2c") in seen:
            continue
        if key not in seen:
            seen |= {key, key[:2]}
            yield hit
    yield {"checked": sum(
        1 for n in nets if _named(n)
        and (_I2C.search(_tail(n)[1]) or _CLOCK.search(_tail(n)[1])))}
