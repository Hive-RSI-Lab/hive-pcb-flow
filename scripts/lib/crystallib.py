"""crystallib - does a crystal sit close to the chip it clocks?

Shared by the P6 place gate (place_metrics.py, family "crystal"), where moving
the part is still cheap, and the P8 verify suite (check_crystal.py).

A crystal swings a few picofarads through two lines to its chip. A longer line
adds stray capacitance, which pulls the frequency, and picks up more noise; far
enough, the clock starts late or not at all (ANA-10). Microchip gives a number:
the oscillator circuit goes "close to the respective oscillator pins, not
exceeding one-half inch (12 mm) distance between them", on the chip's side of
the board (dsPIC33AK512MPS512 Family Data Sheet, 2.7 External Oscillator Layout
Guidance). ST (AN2867) says as close as possible and gives none.

A crystal is a part whose two lines (the nets of its pads that aren't ground)
both reach one U or IC part. A line with no chip on it is followed through one
series resistor, which is where a drive limiter sits. Each line is measured in a
straight line between pad centres, so its track is usually longer still.

 - crystal_far (warning): the crystal's longest line is over LIMIT_MM.

An oscillator is left alone: it drives a logic level, which carries further
(check_si judges that line). Its supply pin gives it away.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import checklib

_SCRIPTS = Path(__file__).resolve().parents[1]   # check_esd
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
from check_esd import CRYSTAL_RE, is_ground, is_power  # noqa: E402

SOURCE = "crystallib"
KINDS = ("crystal_far",)
LIMIT_MM = 12.0

REF_RE = re.compile(r"^(Y|XO|XTAL|OSC)\d", re.I)
CHIP_RE = re.compile(r"^(U|IC)\d", re.I)
RES_RE = re.compile(r"^R\d", re.I)
SUPPLY_RE = re.compile(r"(?:^|[/_])V(?:DD|CC)", re.I)   # VDD, /rf/OSC_VDD


def is_crystal(ref: str, fp: dict) -> bool:
    """A crystal or an oscillator. An X part may be a connector, so its value
    or its footprint has to say which."""
    return bool(REF_RE.match(ref)) or bool(
        re.match(r"^X\d", ref, re.I)
        and any(CRYSTAL_RE.search(str(fp.get(k) or ""))
                for k in ("value", "lib")))


def _supplied(pads) -> bool:
    return any(p.pintype == "power_in" or is_power(p.net.rsplit("/", 1)[-1])
               or SUPPLY_RE.search(p.net) or SUPPLY_RE.search(p.pinfunction)
               for p in pads)


def _chip_pads(net: str, by_net: dict, by_ref: dict) -> list:
    """The chip pads on a line, or past one series resistor when it has none."""
    direct = [p for p in by_net[net] if CHIP_RE.match(p.ref)]
    if direct:
        return direct
    far = {q.net for r in by_net[net]
           if RES_RE.match(r.ref) and len(by_ref[r.ref]) == 2
           for q in by_ref[r.ref]
           if q.net and q.net != net and not is_ground(q.net)}
    return [p for n in sorted(far) for p in by_net[n] if CHIP_RE.match(p.ref)]


def _lines(pads, by_net: dict, by_ref: dict) -> list[tuple]:
    """(gap, own pad, chip pad) of each line, to the nearest chip that both
    lines reach, or [] when there is none."""
    nets = sorted({p.net for p in pads})
    ends = {n: _chip_pads(n, by_net, by_ref) for n in nets}
    if len(nets) != 2:
        return []
    shared = set.intersection(*({p.ref for p in e} for e in ends.values()))
    return min(([min(((math.dist(a.center, b.center), a, b)
                      for a in pads if a.net == n
                      for b in ends[n] if b.ref == chip),
                     key=lambda t: (t[0], t[2].number)) for n in nets]
                for chip in sorted(shared)),
               key=lambda lines: max(t[0] for t in lines), default=[])


def judge(bg) -> tuple[list[dict], list[dict], list[str]]:
    """(violations, a fact per crystal measured, the crystals it could not
    measure and why)."""
    by_net: dict[str, list] = {}
    by_ref: dict[str, list] = {}
    for p in bg.pads_of():
        by_ref.setdefault(p.ref, []).append(p)
        if p.net:
            by_net.setdefault(p.net, []).append(p)
    side = {p["ref"]: p["side"] for p in bg.placements}
    violations, facts, not_judged = [], [], []
    for ref, fp in sorted(bg.footprints.items()):
        if not is_crystal(ref, fp) or "dnp" in (fp.get("attrs") or ()):
            continue
        if ref in bg.dup_refs:
            not_judged.append(f"{ref}: more than one part has this name")
            continue
        pads = [p for p in by_ref.get(ref, ())
                if p.net and not is_ground(p.net)]
        if _supplied(pads):
            continue
        lines = _lines(pads, by_net, by_ref)
        if not lines:
            not_judged.append(f"{ref}: its lines don't both reach one chip")
            continue
        gap, own, pin = max(lines, key=lambda t: t[0])
        same = side.get(ref) == side.get(pin.ref)
        facts.append({
            "ref": ref, "chip": pin.ref, "gap_mm": checklib.rnd(gap, 2),
            "limit_mm": LIMIT_MM, "same_side": same,
            "lines": [{"net": a.net, "pin": f"{b.ref}.{b.number}",
                       "gap_mm": checklib.rnd(d, 2)} for d, a, b in lines]})
        if gap <= LIMIT_MM:
            continue
        violations.append(checklib.violation(
            "place", "warning", own.center, own.layers[0], own.net,
            [ref, pin.ref],
            f"{ref} is {gap:.1f} mm from {pin.ref} pin {pin.number}, which it "
            f"clocks (limit {LIMIT_MM:g} mm). A longer line adds capacitance "
            f"and picks up noise, so the clock can run off frequency or not "
            f"start. Move {ref} and its load capacitors close to the pins, on "
            f"{pin.ref}'s side of the board", SOURCE, kind="crystal_far",
            pin=f"{pin.ref}.{pin.number}", dist_mm=checklib.rnd(gap, 2),
            limit_mm=LIMIT_MM))
    return violations, facts, not_judged
