"""charge_amp.py - netlist_audit's rule for a high-permittivity ceramic
capacitor on a charge amplifier's input (#2099).

A class 2 or 3 ceramic (X7R, Y5P, Z5U, ...) is mostly barium titanate, which
is piezoelectric: vibration or a flexed board makes charge in it. A charge
amplifier turns charge into signal, so it can't tell the two apart. C0G and
film capacitors don't do this.

A charge amplifier here is an op-amp whose inverting input has
- a capacitor to its own output,
- resistors of 1 M or more only, and
- a capacitor in series with the signal, straight onto the input or through a
  small resistor.
With a series resistor the stage counts only while Rf x Cf is longer than
Rin x Cin. Otherwise the resistors set its gain, as in an AC-coupled audio
stage, and the charge from the capacitor is too small to matter.

Every capacitor on that input is judged, the feedback one too. One that names
no dielectric is left alone. So are comparators, integrators (no series
capacitor) and front ends built round a discrete transistor.
"""
from __future__ import annotations

import re

import opamp_feedback

# EIA codes of class 2 and 3 ceramics, alone or inside a part number
HIGH_K = re.compile(r"X[4-9][RSTL]|Y5[PRSTUV]|Z5[PUV]", re.I)
BIG_OHMS = 1e6
_CAP = re.compile(r"C\d", re.I)
_RES = re.compile(r"R\d", re.I)
# what may share the input net: clamps, test points, a connector
_BYSTANDER = re.compile(r"(D|TP|J|P|CN|Q)\d", re.I)


def dielectric(comp):
    """The class 2 or 3 code a capacitor names, or None."""
    lib = comp.get("libsource") or ("", "")
    for text in (comp.get("value"), comp.get("mpn"), comp.get("libdesc"),
                 lib[1]):
        hit = HIGH_K.search(str(text or ""))
        if hit:
            return hit.group(0).upper()
    return None


def _far(ref, net, comp_pins):
    """The other net of a two-pin part, or None."""
    ends = list(comp_pins.get(ref, {}).values())
    if len(ends) != 2 or ends[0] == ends[1]:
        return None
    return ends[1] if ends[0] == net else ends[0]


def _on(net, nets, comps, rx):
    return sorted({m["ref"] for m in nets[net] if rx.match(m["ref"])
                   and not (comps.get(m["ref"]) or {}).get("dnp")})


def _stage(amp, inv, out, nets, comps, comp_pins, h):
    """The capacitors on a charge amplifier's input, or None when the stage
    is something else."""
    others = {m["ref"] for m in nets[inv]
              if not (comps.get(m["ref"]) or {}).get("dnp")} - {amp}
    caps, res = (_on(inv, nets, comps, rx) for rx in (_CAP, _RES))
    if any(not _BYSTANDER.match(r) for r in others - {*caps, *res}):
        return None
    feedback = [c for c in caps if _far(c, inv, comp_pins) == out]
    big = [h["ohms"](r) for r in res if (h["ohms"](r) or 0) >= BIG_OHMS]
    if not feedback or not big:
        return None

    def carries(net):
        return net is not None and net != out and not h["supply"](net) \
            and not h["is_ground"](net)
    series = [c for c in caps if carries(_far(c, inv, comp_pins))]
    for r in res:
        ohms, mid = h["ohms"](r), _far(r, inv, comp_pins)
        if ohms is None:
            return None
        if ohms >= BIG_OHMS:
            continue
        behind = [c for c in _on(mid, nets, comps, _CAP)
                  if carries(_far(c, mid, comp_pins))] \
            if carries(mid) else []
        farads = [h["farads"](c) for c in behind]
        fb_farads = [h["farads"](c) for c in feedback]
        if not behind or None in farads or None in fb_farads \
                or ohms * sum(farads) >= min(big) * sum(fb_farads):
            return None
        series += behind
    return sorted({*caps, *series}) if series else None


def findings(nets, comps, comp_pins, h, is_amp, loops):
    """Yield a hit per capacitor, then {"checked": charge amplifiers read}.
    LOOPS gives a part's (inverting input, output) pin pairs."""
    checked = 0
    for ref in sorted(comps):
        comp = comps[ref]
        lib = comp.get("libsource") or ("", "")
        names = [str(x or "").strip() for x in
                 (comp.get("value"), comp.get("mpn"), lib[1])]
        if comp.get("dnp") or not is_amp(comp) \
                or opamp_feedback.is_comparator(names, lib[0]):
            continue
        pins = comp_pins.get(ref, {})
        types = {m["pin"]: m for net in set(pins.values())
                 for m in nets[net] if m["ref"] == ref}
        for inv, out in loops(types):
            net, out_net = pins[inv], pins[out]
            if net == out_net or h["supply"](net) or h["is_ground"](net):
                continue
            caps = _stage(ref, net, out_net, nets, comps, comp_pins, h)
            if caps is None:
                continue
            checked += 1
            for cap in caps:
                code = dielectric(comps[cap])
                if code:
                    yield {"ref": cap, "amp": ref, "pin": inv, "net": net,
                           "dielectric": code}
    yield {"checked": checked}
