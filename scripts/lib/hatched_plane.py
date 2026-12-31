"""hatched_plane.py - a plane drawn as a grid on a rigid board.

KiCad can fill a zone with a grid of lines in place of solid copper. With
0.25 mm lines and 1 mm gaps 36% of the copper is left: the return current's
path has more resistance and more loop, a hot part's heat spreads less, and a
fast line over it runs past gaps. That is the harm this rule warns of (L61,
layout-test). Fabs disagree about the bare board: PCB Power's DFM checklist asks
for "Full solid copper used in planes - not hatch" against voids in lamination,
NextPCB's (point 106) for grid copper on large outer areas. So it is a warning,
and a grid that is wanted takes a waiver.

Judged: a filled zone with a net, `(fill ... (mode hatch))`, whose outline
covers SHARE of the board or more. Smaller patches (under an antenna's feed, a
heater) are left alone. So is a board with polyimide in its stackup, since a
grid keeps a flex bendable, and a zone behind a touch pad, where solid copper
would take the finger's signal.

One `dfm_hatched_plane` warning per net and layer. dfm_check.py runs it as the
`hatched_plane` family. Millimetres, board frame.
"""
from __future__ import annotations

import re

from shapely.geometry import Polygon

import checklib
import fabmaterial

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "dfm_hatched_plane"
SHARE = 0.25
FLEX = re.compile(r"(?<![A-Z])(?:PI|POLY-?IMIDE|KAPTON|FLEX\w*)(?![A-Z])", re.I)
TOUCH = re.compile(r"TOUCH|CAP_?SENS|ELECTRODE", re.I)


def copper_share(line: float, gap: float) -> float:
    """What a square grid of lines leaves of solid copper."""
    return 1.0 - (gap / (gap + line)) ** 2


def check(bg) -> tuple[list[dict], dict]:
    """-> (violations, {"hatched_plane": {"zones": n, "left_out": why}})."""
    grids = [z for z in bg.zones_of() if z.hatch and z.net and z.filled
             and len(z.outline) >= 3 and not z.teardrop]
    fact = {"zones": len(grids)}
    if not grids or bg.outline is None or bg.outline.is_empty:
        return [], {"hatched_plane": fact}
    if any(FLEX.search(m) for m in fabmaterial.board_materials(bg.path)):
        fact["left_out"] = "a flex board"
        return [], {"hatched_plane": fact}
    touch = [p.poly for p in bg.pads_of() if TOUCH.search(
        str((bg.footprints.get(p.ref) or {}).get("lib") or ""))]
    vios, done = [], set()
    for z in grids:
        area = Polygon(z.outline).buffer(0).intersection(bg.outline)
        if area.area < SHARE * bg.outline.area:
            continue
        if any(area.intersects(t) for t in touch):
            fact["left_out"] = "behind a touch pad"
            continue
        line, gap = z.hatch
        for layer in z.fills:
            if (z.net, layer) in done:
                continue
            done.add((z.net, layer))
            c = area.representative_point()
            left = copper_share(line, gap)
            vios.append(checklib.violation(
                CHECK, "warning", (c.x, c.y), layer, z.net, [],
                f"the {z.net} plane on {layer} is a grid, not solid copper: "
                f"{line:g} mm lines with {gap:g} mm gaps leave {100 * left:.0f}% "
                "of it. It drops more voltage, spreads less heat and gives the "
                "current a worse way back. Set the zone's fill to solid",
                SOURCE, kind=KIND, line_mm=line, gap_mm=gap,
                copper_share=checklib.rnd(left, 2)))
    return vios, {"hatched_plane": fact}
