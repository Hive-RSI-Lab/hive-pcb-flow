"""match_caps.py - netlist_audit's rule for an X5R, X7R or Y5V capacitor
where its value sets a frequency (#1639).

These dielectrics change with temperature, voltage and age, up to 15% (X5R,
X7R) or 82% (Y5V) over temperature alone. A crystal's load capacitors set its
frequency and its start-up, and a matching network's parts set the
impedance. Both want C0G.

Judged: a capacitor whose value or part number names its dielectric, with a
pin on a crystal's net or a chip's crystal pin and the other on ground, or
under 100 pF on a net between a radio's RF pin and its antenna. A capacitor
that names none is counted as unread.
"""
from __future__ import annotations

import re

import mlcc

_XTAL = re.compile(r"^(XTAL\w*|XIN\d*|XOUT\d*|X[IO]|XTI|XTO|OSC_?IN\w*|"
                   r"OSC_?OUT\w*|OSC\d?|OSC32_?(IN|OUT)|XC[12]|X[12]|"
                   r"XL[12]|HSE_?(IN|OUT)|LSE_?(IN|OUT))$")
_RF = re.compile(r"^(RF\w*|ANT\w*|LNA_?IN|PA_?OUT|RFIO\w*|RF_?IN|RF_?OUT)$")
_RF_NOT = re.compile(r"(SW|CTRL|EN|SEL|DET|GND|VDD|VCC)")
_CRYSTAL = re.compile(r"^(Y|XTAL|X)\d", re.I)
_SMALL_F = 100e-12


def _names(m):
    f = re.sub(r"[~{}]", "", m.get("pinfunction") or "").upper()
    return [t for t in re.split(r"[/ ,()\-]+", f) if t]


def _text(comp):
    return " ".join(str(x) for x in (comp.get("value"), comp.get("mpn")) if x)


def findings(nets, comps, comp_pins, h):
    checked, unread = 0, []

    def pins_named(net, rx, not_rx=None):
        return next(((m["ref"], m["pin"], t) for m in nets[net]
                     for t in _names(m) if re.match(r"(U|IC)\d", m["ref"])
                     and rx.match(t) and not (not_rx and not_rx.search(t))),
                    None)

    for ref in sorted(comps):
        pins = comp_pins.get(ref, {})
        if h["part_kind"](ref) != "C" or len(pins) != 2 \
                or comps[ref].get("dnp"):
            continue
        ends = list(dict.fromkeys(pins.values()))
        hit = None
        for net in ends:
            far = next((n for n in ends if n != net), None)
            if h["is_ground"](net) or h["supply"](net) or far is None:
                continue
            crystal = next((m["ref"] for m in nets[net]
                            if _CRYSTAL.match(m["ref"])
                            and len(comp_pins.get(m["ref"], {})) in (2, 3, 4)
                            ), None)
            at = pins_named(net, _XTAL)
            f = h["farads"](ref)
            if h["is_ground"](far) and crystal and (at or f is None
                                                    or f < _SMALL_F):
                hit = ("crystal", net, at, crystal)
                break
            at = pins_named(net, _RF, _RF_NOT)
            if at and f is not None and f <= _SMALL_F:
                hit = ("rf", net, at, None)
                break
        if not hit:
            continue
        got = mlcc.classify(_text(comps[ref]))
        if got["assumed"]:
            unread.append(ref)
            continue
        checked += 1
        if got["kind"] == "class2":
            yield {"ref": ref, "net": hit[1], "case": hit[0], "at": hit[2],
                   "crystal": hit[3], "dielectric": got["dielectric"]}
    yield {"checked": checked, "unread": unread}


def message(hit, comps):
    ref = hit["ref"]
    if hit["case"] == "crystal":
        what = (f"on '{hit['net']}', a load capacitor of crystal "
                f"{hit['crystal']}. Its value drifts with temperature and "
                f"age, and the clock drifts with it")
    else:
        r, p, n = hit["at"]
        what = (f"on '{hit['net']}', in the RF match at {r} pin {p} ({n}). "
                f"Its value drifts with temperature and bias, and it is "
                f"lossy at RF")
    return (f"{ref} ({comps[ref].get('value')}) is {hit['dielectric']} "
            f"{what}. Use C0G (NP0) of the same value")
