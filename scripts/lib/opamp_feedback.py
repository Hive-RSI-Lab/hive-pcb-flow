"""opamp_feedback.py - netlist_audit's rule for an op-amp whose feedback
goes to the wrong input.

An amplifier's resistor from the output belongs on the inverting input. With
the two inputs swapped it lands on the non-inverting one and the output
sticks at a rail. The rule reports an op-amp whose output reaches + through
resistors, or by a wire (a buffer with its inputs swapped), while nothing at
all leads from the output back to -.

An op-amp used as a comparator with hysteresis has those resistors too, so
the finding is a warning that names both readings. Comparators are left out.
So is an amplifier whose - connects to its output in any way (a wire, a
capacitor, a diode, a transistor, another stage): its loop may close there.
Walks stop at supplies, ground, connectors and parts of over 16 pins (a
microcontroller that reads the output and drives - is no analog loop).
"""
from __future__ import annotations

import re

_COMPARATOR = re.compile(
    r"^(LM|LMC|LMV|TL|TLC|KA|UA|NJM|TS)?(111|211|311|119|219|319|193|293|393|"
    r"139|239|339|290[13]|397|331|391|37[24])(?!\d)|^LMV72\d\d|"
    r"^TLV(17|18|30|32|34|35|36|37|70|72)\d\d(?!\d)|^TLV90[2-4]\d|"
    r"^TLC(352|354|370\d)|^MCP65([46]\d|R4)|^ADCMP|^TS(3011|30[2-9]\d)|"
    r"^LT(C14[45]\d|C1540|1011|1016|17[12]\d)|^AD(790|8561|861[124])", re.I)
_INV = re.compile(r"^(?:-|-IN_?([A-D1-4])?|IN_?([A-D1-4])?-|INV|"
                  r"([A-D1-4])IN-|VIN_?([A-D1-4])?-)$")
_NON = re.compile(r"^(?:\+|\+IN_?([A-D1-4])?|IN_?([A-D1-4])?\+|NONINV|"
                  r"([A-D1-4])IN\+|VIN_?([A-D1-4])?\+)$")
_OUT = re.compile(r"^(?:V?OUT_?([A-D1-4])?|VO_?([A-D1-4])?|([A-D1-4])OUT)$")
# (output, +, -) of the standard single, dual and quad pinouts
_STD = ([("6", "3", "2")],
        [("1", "3", "2"), ("7", "5", "6")],
        [("1", "3", "2"), ("7", "5", "6"), ("8", "10", "9"),
         ("14", "12", "13")])
_RES = re.compile(r"^(R|RV|VR|RN|JP|SB)\d", re.I)
_CONN = re.compile(r"^(J|P|CN|X|CON)\d", re.I)


def is_comparator(names, lib):
    return bool(re.match(r"Comparator", lib or "", re.I)
                or any(_COMPARATOR.search(n or "") for n in names))


def units(pins):
    """(output, +, -) pin numbers of each amplifier. PINS: {number: (name,
    type)}. By the unit letter in the names, by the only one of each, else
    by the standard pinout when it fits every input."""
    def tag(rx, name):
        m = rx.match(name)
        return next((g for g in m.groups() if g), "") if m else None
    inv, non, out = {}, {}, {}
    for num, (name, kind) in pins.items():
        name = name.upper()
        for rx, into in ((_INV, inv), (_NON, non), (_OUT, out)):
            if tag(rx, name) is not None:
                into[num] = tag(rx, name)
        if kind in ("output", "open_collector") and num not in out \
                and name in ("", "~"):
            out[num] = ""
    if len(inv) == len(non) == len(out) == 1:
        return [(*out, *non, *inv)]
    if inv and all(inv.values()):
        got = [(o, p, n) for n, t in inv.items() for p, tp in non.items()
               for o, to in out.items() if t == tp == to]
        if len(got) == len(inv):
            return sorted(got)
    for std in _STD:
        if {n for _, _, n in std} == set(inv) \
                and {p for _, p, _ in std} == set(non) \
                and {o for o, _, _ in std} <= set(out):
            return list(std)
    return []


def _walk(start, goal, nets, comp_pins, stop, rx):
    """The parts on the shortest way from net START to net GOAL through
    parts RX names, [] when they're one net, None with no way."""
    if start == goal:
        return []
    seen, todo = {start}, [(start, [])]
    while todo:
        net, way = todo.pop(0)
        for m in nets[net]:
            if not rx(m["ref"]):
                continue
            for far in sorted(set(comp_pins.get(m["ref"], {}).values())):
                if far == goal:
                    return [*way, m["ref"]]
                if far in seen or stop(far):
                    continue
                seen.add(far)
                todo.append((far, [*way, m["ref"]]))
    return None


def findings(nets, comps, comp_pins, h, is_amp):
    """Yield a hit per amplifier, then {"checked": amplifiers read}. A hit's
    `way` is empty when a wire joins the output to +."""
    checked = 0

    def stop(net):
        return h["is_ground"](net) or h["supply"](net)

    for ref in sorted(comps):
        comp = comps[ref]
        lib = comp.get("libsource") or ("", "")
        names = [str(x or "").strip() for x in
                 (comp.get("value"), comp.get("mpn"), lib[1])]
        if comp.get("dnp") or not is_amp(comp) \
                or re.search(r"Instrumentation|Difference|Current|Audio",
                             lib[0] or "", re.I) \
                or is_comparator(names, lib[0]):
            continue
        pins = {}
        for num, net in comp_pins.get(ref, {}).items():
            for m in nets[net]:
                if m["ref"] == ref and m["pin"] == num:
                    pins[num] = (m.get("pinfunction") or "",
                                 (m.get("pintype") or "").split("+")[0])
        for out, non, inv in units(pins):
            nout, nnon, ninv = (comp_pins[ref][p] for p in (out, non, inv))
            if stop(nout) or nout.startswith("unconnected-"):
                continue
            checked += 1

            def fitted(r):
                return bool(_RES.match(r)) \
                    and not comps.get(r, {}).get("dnp")

            if nnon == ninv or stop(nnon):
                continue
            way = _walk(nout, nnon, nets, comp_pins, stop, fitted)
            if way is None:
                continue
            # any part but this amplifier may close the loop to -
            if _walk(nout, ninv, nets, comp_pins, stop,
                     lambda r, w=way: r != ref and r not in w
                     and not _CONN.match(r)
                     and len(comp_pins.get(r, {})) <= 16
                     and not comps.get(r, {}).get("dnp")) is not None:
                continue
            if set(way) & {m["ref"] for m in nets[ninv]}:
                continue
            yield {"kind": "opamp_feedback_to_plus", "ref": ref,
                   "out": out, "plus": non, "minus": inv, "net": nnon,
                   "out_net": nout, "minus_net": ninv, "way": way}
    yield {"checked": checked}
