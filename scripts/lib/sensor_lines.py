"""sensor_lines.py - netlist_audit's rule for an encoder, Hall or tachometer
line that comes in on a connector with nothing to hold it (#1611).

These sensors often have open-collector outputs, and the cable is often
unplugged. With no resistor to a supply or ground the input floats, and the
firmware counts noise as motion.

A line is judged when its net, or the net one series resistor away, is on a
connector and is read by an IC pin, and the net's name or the connector pin's
name has ENC, QEI, HALL or TACH in it. Held means a resistor from any net of
the line to a supply or ground, a transistor, or an IC output that drives it.
An ESD diode or a filter capacitor holds nothing. The pull-up inside a
microcontroller does hold the line, but only once firmware turns it on, so the
finding says that.
"""
from __future__ import annotations

import re

_LINE = re.compile(r"(?<![A-Z])(ENC(ODER)?\d*|QEI\d*|HALL\d*|TACH(O|OMETER)?"
                   r"\d*|H[UVW])(?![A-Z])", re.I)
_CONN = re.compile(r"^(J|P|CN|X|CON)\d", re.I)
_IC = re.compile(r"^(U|IC|MCU|A|MOD|M)\d", re.I)
_DRIVE = ("output", "tri_state", "open_collector", "open_emitter",
          "power_out")
_READ = ("input", "bidirectional", "unspecified", "passive")
_DIFF = re.compile(r"([+\-]|_[PN])$")


def findings(nets, comps, comp_pins, h):
    """Yield a hit per floating line, then {"checked": lines judged}."""
    checked, done = 0, set()

    def fitted(n):
        return [m for m in nets[n] if not m["ref"].startswith("#")
                and not (comps.get(m["ref"]) or {}).get("dnp")]

    def base(m):
        return (m.get("pintype") or "").split("+")[0]

    def rail(n):
        return h["is_ground"](n) or h["supply"](n)

    for net in sorted(nets):
        if net in done or net.startswith("unconnected-") or rail(net):
            continue
        conns = [m for m in fitted(net) if _CONN.match(m["ref"])]
        if not conns:
            continue
        reach, held = {net}, False
        for m in fitted(net):
            pins = comp_pins.get(m["ref"], {})
            if h["part_kind"](m["ref"]) == "R" and len(pins) == 2:
                far = next(n for p, n in pins.items() if p != m["pin"])
                if rail(far):
                    held = True
                else:
                    reach.add(far)
        for n in reach - {net}:
            for m in fitted(n):
                pins = comp_pins.get(m["ref"], {})
                if h["part_kind"](m["ref"]) == "R" and len(pins) == 2 and \
                        any(rail(x) for x in pins.values()):
                    held = True
        members = [m for n in reach for m in fitted(n)]
        label = next((s for s in (
            *sorted(n.rsplit("/", 1)[-1] for n in reach),
            *(m.get("pinfunction") or "" for m in conns))
            if _LINE.search(s)), None)
        readers = [m for m in members if _IC.match(m["ref"])
                   and base(m) in _READ]
        if label is None or not readers or _DIFF.search(label):
            continue
        done |= reach
        checked += 1
        if held or any(re.match(r"^Q\d", m["ref"]) or (
                base(m) in _DRIVE and not _CONN.match(m["ref"]))
                for m in members):
            continue
        yield {"net": net, "as": "" if _LINE.search(net) else f" ({label})",
               "conns": sorted({f"{m['ref']}.{m['pin']}"
                                            for m in conns}),
               "readers": sorted({(m["ref"], m["pin"],
                                   m.get("pinfunction") or m["pin"])
                                  for m in readers})}
    yield {"checked": checked}
