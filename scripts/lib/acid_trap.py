"""acid_trap.py - sharp notches in the etched copper, and thin thermal reliefs.

Where two edges of one conductor meet at a sharp angle, the bare wedge
between them holds etchant after the rest of the layer has been rinsed. It
goes on eating the copper there and thins the narrower side, so a trace
that leaves a pad or another trace at 20 degrees can come back open. Only
the Gerber shows it: the notch is made by two shapes that are each fine
alone. A thermal spoke has the same trouble from its own width: one drawn
under the fab's minimum trace may be etched away, and the pad is then on
the pour in the layout and off it on the board.

Three faults, all warnings, all of kind `acid_trap`:

- `notch`: copper joined on one layer leaves a bare wedge under ANGLE_DEG.
  The wedge is measured twice, by the edges at its corner and by the points
  CHORD_MM along each, and both must be under it: a trace that runs into a
  round pad makes a tiny sharp corner that opens at once and traps nothing.
  A 45 degree branch is how boards are routed, and the round end of a track
  makes one read as low as 38, so the limit is 35, not the 70 that #1637
  started from (on 29 saved boards that named every 45 degree joint).
  Copper with no pad or via on it is lettering or a logo and is left out.
  One warning per layer.
- `spoke`: a zone joins its pads by thermal spokes narrower than the fab's
  minimum trace. One warning per net, layer and width. Whether the spokes
  carry the current is another check's.
- `gap`: the bare ring between a pad and the pour its spokes join is narrower
  than the clearance the board's copper is held to. The ring may not etch
  clear; the pad is then solid on the pour and takes the heat of the iron.
  Pad and pour are one net, so DRC and the Gerber clearance check say
  nothing. One warning per net, layer and gap. A thermal gap set by a
  .kicad_dru rule is not read.

dfm_check.py runs it as the `acid_trap` family. Millimetres, board frame.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

import checklib

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "acid_trap"
ANGLE_DEG = 35.0   # under a 45 degree branch with rounded track ends
CHORD_MM = 0.3     # how far along each edge the wedge is measured
TOL_MM = 0.0005    # a spoke this near the minimum meets it
SHOWN = 4          # places named in one finding


def _rf():
    scripts_dir = Path(__file__).resolve().parents[1]
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import route_finish  # noqa: PLC0415 - heavy, only where a board needs it
    return route_finish


def _ring_notches(ring, hole: bool) -> list[tuple]:
    c = np.asarray(ring.coords)[:-1, :2]
    if len(c) < 3 or ring.length < 4 * CHORD_MM:
        return []
    if ring.is_ccw == hole:      # walk with the copper on the left
        c = c[::-1]
    back, on = np.roll(c, 1, 0) - c, np.roll(c, -1, 0) - c
    copper = (np.arctan2(back[:, 1], back[:, 0])
              - np.arctan2(on[:, 1], on[:, 0])) % (2 * np.pi)
    bare = 360.0 - np.degrees(copper)
    idx = np.nonzero(bare < ANGLE_DEG)[0]
    if not len(idx):
        return []
    s = np.concatenate([[0.0], np.cumsum(np.hypot(on[:, 0], on[:, 1]))])
    loop = np.vstack([c, c[:1]])
    out = []
    for i in idx:
        a, b = (np.array([np.interp(t % s[-1], s, loop[:, k])
                          for k in (0, 1)]) - c[i]
                for t in (s[i] - CHORD_MM, s[i] + CHORD_MM))
        n = float(np.hypot(*a) * np.hypot(*b))
        if n <= 0:
            continue
        wide = float(np.degrees(np.arccos(np.clip(a @ b / n, -1.0, 1.0))))
        if wide < ANGLE_DEG:
            out.append((max(wide, float(bare[i])),
                        (float(c[i][0]), float(c[i][1]))))
    return out


def notches(poly) -> list[tuple]:
    """[(angle in degrees, (x, y))] of the bare wedges under ANGLE_DEG that
    one conductor's copper `poly` closes on itself."""
    out = _ring_notches(poly.exterior, False)
    for r in poly.interiors:
        out += _ring_notches(r, True)
    return out


def _notch_vios(fab) -> tuple[list[dict], int]:
    vios, layers = [], 0
    for layer in fab.copper_layer_names():
        lg = fab.copper(layer)
        if lg is None:
            continue
        layers += 1
        found = sorted(n for comp in lg.components()
                       if any(comp.intersects(p) for p in lg.pads)
                       for n in notches(comp))
        if not found:
            continue
        deg, at = found[0]
        rest = ", ".join(f"({x:.2f}, {y:.2f})" for _, (x, y)
                         in found[1:SHOWN])
        more = f"; also at {rest}" if rest else ""
        if len(found) > SHOWN:
            more += f" and {len(found) - SHOWN} more"
        vios.append(checklib.violation(
            CHECK, "warning", at, layer, None, [],
            f"{len(found)} sharp notch(es) in the copper of {layer}, the "
            f"sharpest {deg:.0f} degrees (here){more}: etchant stays in a "
            f"wedge under {ANGLE_DEG:.0f} degrees and thins the copper "
            "beside it. Bring the trace in at 45 degrees or more, or fill "
            "the notch with a teardrop",
            SOURCE, kind=KIND, what="notch", count=len(found),
            angle_deg=checklib.rnd(deg, 1)))
    return vios, layers


def _named(pads) -> str:
    names = list(dict.fromkeys(f"{p.ref}.{p.number}" for p in pads))
    more = f" and {len(names) - SHOWN} more" if len(names) > SHOWN else ""
    return ", ".join(names[:SHOWN]) + more


def _spoke_vios(bg, min_trace_mm: float,
                min_gap_mm: tuple[float, float]) -> tuple[list[dict], int]:
    thin: dict = {}
    tight: dict = {}
    seen = 0
    for pad, zone, layer, gap, width, _mt in _rf().thermal_pads(bg):
        seen += 1
        least = min_gap_mm[layer.startswith("In")]
        if gap < least - TOL_MM:
            tight.setdefault((zone.net, layer, round(gap, 4), least),
                             []).append(pad)
        if width < min_trace_mm - TOL_MM:
            thin.setdefault((zone.net, layer, round(width, 4)),
                            []).append(pad)
    vios = []
    for (net, layer, gap, least), pads in sorted(tight.items()):
        vios.append(checklib.violation(
            CHECK, "warning", pads[0].center, layer, net,
            sorted({p.ref for p in pads}),
            f"the thermal relief round {_named(pads)} in {net}'s pour on "
            f"{layer} has a gap of {gap:g} mm, under the {least:g} mm between "
            "copper that this board is held to: the gap may not etch clear, "
            "and the pad is then solid on the pour and hard to solder. Widen "
            "the zone's or the pad's thermal relief gap (0.25 mm or more is "
            "usual) and refill",
            SOURCE, kind=KIND, what="gap", gap_mm=gap, min_mm=least))
    for (net, layer, width), pads in sorted(thin.items()):
        vios.append(checklib.violation(
            CHECK, "warning", pads[0].center, layer, net,
            sorted({p.ref for p in pads}),
            f"{net}'s pour on {layer} joins {_named(pads)} "
            f"by thermal spokes {width:g} mm wide, under the fab's "
            f"{min_trace_mm:g} mm minimum trace: a spoke can be etched away "
            "and leave the pad off the pour. Widen the zone's or the pad's "
            "thermal spoke and refill",
            SOURCE, kind=KIND, what="spoke", spoke_mm=width,
            min_mm=min_trace_mm))
    return vios, seen


def check(bg, fab, min_trace_mm: float,
          min_gap_mm: tuple[float, float] = (0.0, 0.0)
          ) -> tuple[list[dict], dict]:
    """`min_gap_mm`: the least copper to copper on an outer and on an inner
    layer. -> (violations, {"acid_trap": {"layers": n, "thermal_pads": n}})."""
    vios, layers = _notch_vios(fab)
    more, pads = _spoke_vios(bg, min_trace_mm, min_gap_mm)
    return vios + more, {"acid_trap": {"layers": layers,
                                       "thermal_pads": pads}}
