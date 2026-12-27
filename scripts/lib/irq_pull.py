"""irq_pull.py - netlist_audit's rule for an open-drain interrupt, alert or
fault line that nothing pulls up (#1639).

An open-drain output only pulls down. With no pull-up the line never goes
high again, or floats, and the reader sees interrupts that aren't there or
none at all. In sleep a floating input also draws current.

Judged: a net joining an IC's output pin named INT, IRQ, ALERT, WAKE, DRDY or
FAULT to another IC, a microcontroller say. The output counts as open-drain
when its symbol types it open_collector, or when its name is active low
(~{INT}, nALERT, FAULT_N) and the symbol gives it no direction (passive,
unspecified). DRDY counts only by its type: most converters drive it both
ways. A push-pull output is not judged.
Held means a resistor from the net, or from a net one resistor away, to a
supply. A microcontroller's own pull-up holds the line too, once firmware
turns it on, so the finding says that.
"""
from __future__ import annotations

import re

import pin_contracts

_LINE = re.compile(r"^(N|/)?(S?INT[AB]?\d?|IRQ\d?|INTERRUPT|INT_?OUT|"
                   r"ALERT\d?|ALRT|SMBALERT|WAKE\w*|DRDY\d?|FAULT\d?|FLT|"
                   r"OCW?|OTW?|THERM|TS_?INT|EVENT)(_?N|B|#)?$")
_LOW = re.compile(r"~|^(N|/)(S?INT|IRQ|ALERT|ALRT|FAULT|FLT|WAKE)|"
                  r"(_N|#)$")
_READ = ("input", "bidirectional", "unspecified", "passive", "tri_state")


def _type(m):
    return (m.get("pintype") or "").split("+")[0]


def findings(nets, comps, comp_pins, h):
    checked = 0

    def fitted(net):
        return [m for m in nets[net] if not m["ref"].startswith("#")
                and not (comps.get(m["ref"]) or {}).get("dnp")]

    def rail(n):
        return h["supply"](n) and not h["is_ground"](n)

    for net in sorted(nets):
        if net.startswith("unconnected-") or h["supply"](net) \
                or h["is_ground"](net):
            continue
        on = fitted(net)
        ics = [m for m in on if pin_contracts.is_ic(m["ref"])]
        outs = []
        for m in ics:
            raw = (m.get("pinfunction") or "").upper().strip()
            name = re.sub(r"[~{}]", "", raw)
            if not any(_LINE.match(t) for t in re.split(r"[/ ,(]", name)
                       if t):
                continue
            if _type(m) == "open_collector" or (
                    _type(m) in ("passive", "unspecified")
                    and _LOW.search(raw) and "DRDY" not in name):
                outs.append((m["ref"], m["pin"], name, _type(m)))
        readers = [m for m in ics if m["ref"] not in {o[0] for o in outs}
                   and _type(m) in _READ]
        if not outs or not readers:
            continue
        checked += 1
        reach = [net]
        for m in on:
            pins = comp_pins.get(m["ref"], {})
            if h["part_kind"](m["ref"]) in ("R", "D") and len(pins) == 2:
                reach += [n for p, n in pins.items() if p != m["pin"]]
        # any part of its own to a supply holds it: a resistor, an array, a
        # LED with its resistor, a connector's far side can't be read
        held = any(rail(n) for n in reach)
        for n in reach:
            if h["supply"](n) or h["is_ground"](n):
                continue
            for m in fitted(n):
                pins = comp_pins.get(m["ref"], {})
                if h["part_kind"](m["ref"]) in ("R", "RN", "D") \
                        and any(rail(x) for x in pins.values()):
                    held = True
                if re.match(r"(J|P|CN|CON|X|Q|RN|RP)\d", m["ref"]) \
                        or _type(m) in ("output", "power_out"):
                    held = True
        if held:
            continue
        o, r = outs[0], readers[0]
        yield {"net": net, "ref": o[0], "pin": o[1], "name": o[2],
               "sure": o[3] == "open_collector",
               "reader": (r["ref"], r["pin"], r.get("pinfunction") or "")}
    yield {"checked": checked}


def message(hit, comps):
    ref, (r, p, f) = hit["ref"], hit["reader"]
    is_od = ("an open-drain output" if hit["sure"]
             else "an active-low output, open-drain on most parts")
    return (f"'{hit['net']}' joins {ref} ({comps[ref].get('value')}) pin "
            f"{hit['pin']} ({hit['name']}), {is_od}, to {r} pin {p}"
            f"{f' ({f})' if f else ''} with no pull-up. The line can't go "
            f"high by itself, so {r} reads noise or a stuck interrupt. Fit "
            f"about 10k to {r}'s supply, or turn on {r}'s own pull-up in "
            f"firmware and say so in a waiver")
