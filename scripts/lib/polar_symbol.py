"""polar_symbol.py - netlist_audit's rule for a tantalum, polymer or
electrolytic capacitor drawn with KiCad's plain capacitor symbol (#1611).

The drawing then shows no + end, so nobody reading it can see the part is
backwards, and the rules that check polarity (part_backwards,
polarized_cap_reverse) have no + pin to go by. The kind is read from the
value, part number, description and footprint; a bipolar part is left alone.

A netlist holds no drawing. Only a symbol whose name is known to be the plain
one is judged: a maker's own symbol (TAJA106K016RNJ) may well show the +.
"""
from __future__ import annotations

import re

_POLAR = re.compile(r"tantal|polymer|electrolytic|niobium|\bOS-?CON\b|"
                    r"\bPOSCAP\b|(?<![A-Z])CP_(Elec|Radial|Axial|EIA)", re.I)
# series that are only ever polarized: AVX TAJ/TPS/TCJ, Kemet T49x/T52x,
# Panasonic EEE/EEH/EEU, Nichicon UWT/UVR, Vishay 293D/TMCM
_SERIES = re.compile(r"(?<![A-Z0-9])(TAJ[A-EPRSTVWY]\d{3}|TPS[A-EV]\d{3}|"
                     r"TCJ[A-Z]\d{3}|T49\d[A-EVX]\d|T5[2-4]\d[A-EVXTUB]\d|"
                     r"EE[EHU][-A-Z]|UWT\d|UVR\d|293D\d|TMCM[A-E])", re.I)
_BIPOLAR = re.compile(r"bi-?polar|non-?polar|unpolar|MLCC|ceramic|X[57][RST]"
                      r"|C0G|NP0", re.I)
_PLAIN = re.compile(r"^(C|CAP|CAPACITOR|C_Feedthrough|GENERIC_C)"
                    r"(_(US|Small|Small_US|US_Small|\d{4}))*$", re.I)


def findings(nets, comps, comp_pins, h):
    """Yield {"ref", "why", "symbol"} per capacitor, then {"checked": n}."""
    checked = 0
    for ref in sorted(comps):
        comp = comps[ref]
        if h["part_kind"](ref) != "C" or len(comp_pins.get(ref, {})) != 2:
            continue
        sym = (comp.get("libsource") or ("", ""))[1]
        said = " ".join(str(x) for x in (
            comp.get("value"), comp.get("mpn"), comp.get("libdesc"), sym,
            str(comp.get("footprint") or "").split(":")[-1]) if x)
        why = _POLAR.search(said) or _SERIES.search(said)
        if not why or _BIPOLAR.search(said):
            continue
        checked += 1
        names = {m.get("pinfunction") or "" for n in set(
            comp_pins[ref].values()) for m in nets[n] if m["ref"] == ref}
        if _PLAIN.match(sym) and not names & {"+", "-"}:
            yield {"ref": ref, "why": why.group(0), "symbol": sym}
    yield {"checked": checked}
