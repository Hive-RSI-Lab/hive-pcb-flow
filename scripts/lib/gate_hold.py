"""gate_hold.py - netlist_audit's rule for a transistor gate set only by a
gate-driver chip, with no resistor to its source (#1639).

A gate driver holds its output low only while it has supply. Before that, or
with its cable or solder joint open, the gate floats and the leakage from the
drain can turn the transistor on, with the bus voltage already there. A
resistor from gate to source keeps it off: TI's UCC21520 datasheet, 9.2.2.4,
recommends one "to pull down the gate to the source voltage when the gate
driver is unpowered". Holding the output low below the undervoltage lockout,
as most datasheets promise, still needs some supply.

Judged: a transistor's gate that reaches an output of a chip in _DRIVER,
straight or through resistors and diodes. Held means a resistor of 100k or
less from the gate net, or from the driver's side of the gate resistor, to
the source. A switching converter's controller is left alone: its makers show
none. One finding covers all the gates one driver leaves open.
A gate set by a microcontroller's pin is missing_pull's.
"""
from __future__ import annotations

import re

import pin_contracts

# plain gate-driver chips by part number
_DRIVER = re.compile(
    r"^(IRS?2[0-9]\d\d|IRS?21\d+|IRS?44\d\d|UCC2[17]\d{3}|UCC2[17]\d{4}|"
    r"UCC5\d{3,4}|LM510\d|LM5109|LM5113|TC4[4-6]\d\d|TC1[45]\d\d|"
    r"MCP14[01]\d|MCP14A\d+|MCP14E\d+|MIC44\d\d|MIC46\d\d|FAN73\d+|"
    r"FAN3\d{3}|DGD\d+|EG2\d{3}|EG3\d{3}|FD6288|2ED[A-Z0-9]+|1ED[A-Z0-9]+|"
    r"IXD[A-Z]\d+|NCP5\d{3}|NCP51\d+|L638\d|L649\d|SI82\d\d|SI827\d|"
    r"ADUM4\d{3}|ADUM3\d{3}|HIP40\d\d|HIP21\d\d|ISL211\d|TLP25\d|HCPL-?3\d+|"
    r"ACPL-?3\d+|MAX150\d\d|LTC44\d\d|STGAP\w+)", re.I)
_LIMIT = 100e3 * 1.05
_GATE = re.compile(r"(G|GATE)\d?$")
_SOURCE = re.compile(r"S(OURCE)?\d?$")


def _name(m):
    return re.sub(r"[~{}]", "", m.get("pinfunction") or "").upper().strip()


def is_driver(comp):
    lib = comp.get("libsource") or ("", "")
    return any(_DRIVER.match(str(t or "").strip())
               for t in (comp.get("mpn"), comp.get("value"), lib[1]))


def _digit(name):
    m = re.search(r"\d$", name)
    return m.group() if m else ""


def findings(nets, comps, comp_pins, h):
    """Yield a hit per gate, then {"checked": gates a driver sets}."""
    checked, bare = 0, {}

    def two_pin(m, kinds):
        pins = comp_pins.get(m["ref"], {})
        if h["part_kind"](m["ref"]) in kinds and len(pins) == 2 \
                and not (comps.get(m["ref"]) or {}).get("dnp"):
            return next(n for p, n in pins.items() if p != m["pin"])
        return None

    def rail(n):
        return h["is_ground"](n) or h["supply"](n)

    for ref in sorted(comps):
        if not re.match(r"Q\d", ref) or comps[ref].get("dnp"):
            continue
        mine = {p: next(m for m in nets[n] if m["ref"] == ref
                        and m["pin"] == p)
                for p, n in comp_pins.get(ref, {}).items()}
        for pin, m in sorted(mine.items()):
            if not _GATE.match(_name(m)):
                continue
            gate, ch = comp_pins[ref][pin], _digit(_name(m))
            sources = {comp_pins[ref][p] for p, x in mine.items()
                       if _SOURCE.match(_name(x)) and _digit(_name(x)) == ch}
            if not sources or rail(gate):
                continue
            reach = {gate} | {far for x in nets[gate]
                              for far in [two_pin(x, ("R", "D"))]
                              if far and not rail(far)
                              and far not in sources}
            drv = sorted({(x["ref"], x["pin"], _name(x)) for n in reach
                          for x in nets[n] if pin_contracts.is_ic(x["ref"])
                          and not (comps.get(x["ref"]) or {}).get("dnp")
                          and is_driver(comps.get(x["ref"]) or {})})
            if not drv:
                continue
            checked += 1
            low = [(h["ohms"](x["ref"]), x["ref"]) for n in reach
                   for x in nets[n] if two_pin(x, ("R",)) in sources]
            if any(o is None or o <= _LIMIT for o, _ in low):
                continue
            bare.setdefault(drv[0][0], []).append(
                {"ref": ref, "pin": pin, "net": gate, "driver": drv[0],
                 "source": sorted(sources)[0],
                 "weak": sorted(r for _, r in low)})
    for _, hits in sorted(bare.items()):
        yield {**hits[0], "gates": hits}
    yield {"checked": checked}


def message(hit, comps):
    ref, (drv, dpin, dname) = hit["ref"], hit["driver"]
    has = (f"only {', '.join(hit['weak'])}, over 100k," if hit["weak"]
           else "no resistor")
    more = ", ".join(f"{g['ref']} pin {g['pin']}" for g in hit["gates"][1:])
    return (f"{ref} ({comps[ref].get('value')}) has its gate on "
            f"'{hit['net']}', set by {drv} ({comps[drv].get('value')}) pin "
            f"{dpin}{f' ({dname})' if dname else ''}, with {has} from the "
            f"gate to its source '{hit['source']}'"
            f"{f'. The same goes for {more}' if more else ''}. While {drv} "
            f"has no supply the gate floats, and {ref} can turn on if its "
            f"drain is already live. Fit 10k to 100k from gate to source, "
            f"unless {drv}'s datasheet says its output is clamped with no "
            f"supply")
