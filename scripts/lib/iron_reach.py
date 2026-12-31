"""iron_reach.py - can a soldering iron get to a pad past the tall parts round
it? (check_body_clash's body_blocks_iron)

check_iron_room measures pad to pad. A chip in the slot between a module and a
header passes that and still can't be soldered or replaced: "there isn't room
for a soldering iron to reach small parts like 0805 passive components if they
are between two tall components, such as tantalum capacitors or connectors"
https://vse.com/blog/the-top-3-pcb-layout-tips-and-tricks-to-reduce-the-pain-of-rework-after-assembly/

So an iron is tried on every pad soldered by hand. Its shape is Hakko's long
conical tip T12-BL as the maker draws it: a 0.2 mm radius at the point, 12 mm
long, on a 5.5 mm shank
https://media.onlinecomponents.com/productfiles/mf-hak/pgurl_series_t12l.pdf
(both read 2026-12-31). The point is put at spots round the pad's edge, from
all sides, from TILT_DEG[0] above the board to upright. A pad is out of reach
when every one of these touches the part's own body or comes nearer than ROOM_MM
to another. The point itself, the first POINT_MM, may touch the part: it heats
the pad and the part's end or lead together.

ROOM_MM is a judgement: a hand isn't steady, and 0.5 mm is the least that
NexPCB asks for between neighbouring parts anyway ("The distance between
adjacent components must be at least 0.5mm",
https://knowledgebase.nexpcb.com/articles/pcb-design-tips/, read 2026-12-31). It
grows from nothing at the point, which rests on the pad, to the whole SLIM_MM
up the tip, so a low part beside the pad doesn't count as a wall. SLIM_MM is a
judgement too, set on boards that were drawn and looked at: at 1 mm a pad with
low parts round it and an open side was named, at 6 mm a chip in a slot between
a module and a header was not.

The bodies are columns: what lies under an overhang is taken as filled, since
an iron can't come from there. A body's height comes from its 3D model, or for
a part with none from its record's `mechanical.height.max_mm` over the outline
on its Fab layer.

A tall and thin tip exists for this (Hakko draws T12-C08 "For narrow pitch with
tall chips around"), and so do hot air and soldering the chip before its
neighbours. So it is a warning.

The point isn't put under the part's own body. What stands no more than LEAD_MM
over a pad that shows is a lead, and the iron rests on it (a judgement: on the
boards looked at, leads stood 0 to 0.5 mm over their pads and bodies 1.6 mm or
more).

Not judged: a pad that its own part covers whole (a BGA's, an exposed pad, a
coil's: no iron solders those), a pad the own body covers from every side,
a neighbour with no model and no height in its record, the hand and the
iron's handle, and the space for tweezers.
"""
from __future__ import annotations

import math

import numpy as np

TIP_R = 0.2           # T12-BL, from the maker's drawing (see above)
TIP_MM = 12.0
SHANK_R = 2.75
REACH_MM = 30.0       # how much of tip and shank is tried
TILT_DEG = (30, 40, 50, 60, 70, 80, 90)
TURNS = 24
CELL = 0.1
ROOM_MM = 0.5         # free space round the iron, see above
POINT_MM = 1.0        # this much of the tip may touch the part itself
SLIM_MM = 3.0         # this far up the tip the free space is whole
LEAD_MM = 0.5         # what stands no higher over a pad is a lead, not a body

IRON_FROM = "https://media.onlinecomponents.com/productfiles/mf-hak/" \
            "pgurl_series_t12l.pdf"


def _iron(room: float = 0.0, start: float = 0.0) -> list[np.ndarray]:
    """One array of points (x, y, z from the tip's point) per way to hold it.
    `room`: free space round it; `start`: leave out this much of the point."""
    s = np.arange(start, REACH_MM + 1e-9, 0.25)
    r = np.where(s < TIP_MM, TIP_R + (SHANK_R - TIP_R) * s / TIP_MM, SHANK_R)
    r = r + room * np.minimum(s / SLIM_MM, 1.0)
    ring = np.linspace(0, 2 * math.pi, 16, endpoint=False)
    out = []
    for tilt in TILT_DEG:
        el = math.radians(tilt)
        for k in range(TURNS if tilt < 90 else 1):
            az = 2 * math.pi * k / TURNS
            axis = np.array([math.cos(el) * math.cos(az),
                             math.cos(el) * math.sin(az), math.sin(el)])
            side = np.array([-math.sin(az), math.cos(az), 0.0])
            up = np.cross(axis, side)
            skin = (s[:, None, None] * axis
                    + r[:, None, None] * (np.cos(ring)[None, :, None] * side
                                          + np.sin(ring)[None, :, None] * up))
            pts = np.concatenate([skin.reshape(-1, 3), s[:, None] * axis])
            pts = pts + (0, 0, TIP_R)
            pts[:, 2] = np.maximum(pts[:, 2], 0.0)     # the board is flat
            out.append(pts)
    return out


class Ground:
    """How high the bodies stand above one face of the board, and whose."""

    def __init__(self, columns: dict[str, tuple]):
        # ref -> (x0, y0, heights[ix, iy]) on the CELL lattice
        self.columns = columns
        lo = [min(c[k] for c in columns.values()) for k in (0, 1)]
        hi = [max(c[k] + c[2].shape[k] for c in columns.values())
              for k in (0, 1)]
        self.lo = lo
        self.high = np.zeros((hi[0] - lo[0] + 1, hi[1] - lo[1] + 1),
                             dtype=np.float32)
        self.who = np.full(self.high.shape, -1, dtype=np.int32)
        self.refs = sorted(columns)
        for n, ref in enumerate(self.refs):
            x, y, h = columns[ref]
            at = (slice(x - lo[0], x - lo[0] + h.shape[0]),
                  slice(y - lo[1], y - lo[1] + h.shape[1]))
            more = h > self.high[at]
            self.high[at][more] = h[more]
            self.who[at][more] = n

    def over(self, ref: str, x: float, y: float) -> float:
        """How high `ref` itself stands over (x, y); 0 where it doesn't."""
        if ref not in self.columns:
            return 0.0
        x0, y0, h = self.columns[ref]
        ix, iy = (math.floor(v / CELL) - o for v, o in ((x, x0), (y, y0)))
        inside = 0 <= ix < h.shape[0] and 0 <= iy < h.shape[1]
        return float(h[ix, iy]) if inside else 0.0

    def hits(self, pts: np.ndarray, x: float, y: float) -> set[str]:
        """The parts that an iron held at (x, y) touches."""
        ix = np.floor((pts[:, 0] + x) / CELL).astype(int) - self.lo[0]
        iy = np.floor((pts[:, 1] + y) / CELL).astype(int) - self.lo[1]
        on = (ix >= 0) & (iy >= 0) & (ix < self.high.shape[0]) \
            & (iy < self.high.shape[1])
        ix, iy, z = ix[on], iy[on], pts[on, 2]
        hit = self.high[ix, iy] > z
        return {self.refs[n] for n in np.unique(self.who[ix[hit], iy[hit]])}


def _spots(poly, step: float = 0.4) -> list[tuple[float, float]]:
    ring = poly.exterior
    n = max(8, math.ceil(ring.length / step))
    return [(p.x, p.y) for p in (ring.interpolate(k / n, normalized=True)
                                 for k in range(n))]


def shut_out(ground: Ground, ref: str, poly, iron, own: bool = True
             ) -> list[str] | None:
    """None when an iron gets to the pad `poly` of `ref`. Else the parts that
    are in its way; [] when the part's own body shuts it out by itself. With
    `own` False the part's own body isn't looked at: a lead's end comes through
    the middle of its pad, and the iron leans on it."""
    blame: dict[str, int] = {}
    free_of_own = False
    spots = _spots(poly)
    if own:
        over = [ground.over(ref, x, y) for x, y in spots]
        if all(over):
            return []
        spots = [at for at, h in zip(spots, over) if h <= LEAD_MM]
    for x, y in spots:
        for bare, roomy in reversed(iron):  # upright first: free most often
            hit = ground.hits(roomy, x, y)
            if ref in hit and not (own and ref in ground.hits(bare, x, y)):
                hit.discard(ref)
            if not hit:
                return None
            if ref not in hit:
                free_of_own = True
                for r in hit:
                    blame[r] = blame.get(r, 0) + 1
    if not free_of_own:
        return []
    return sorted(blame, key=lambda r: (-blame[r], r))


def near_enough(box, height: float, points: np.ndarray) -> bool:
    """Can a body with this box (x0, y0, x1, y1) and height touch an iron
    held at one of `points`?"""
    if height <= 0 or not len(points):
        return False
    dx = np.maximum(np.maximum(box[0] - points[:, 0], points[:, 0] - box[2]), 0)
    dy = np.maximum(np.maximum(box[1] - points[:, 1], points[:, 1] - box[3]), 0)
    reach = height / math.tan(math.radians(TILT_DEG[0])) + 2 * SHANK_R \
        + 2 * ROOM_MM
    return bool((np.hypot(dx, dy) < reach).any())


def judge(pads, grounds) -> tuple[list[dict], dict]:
    """`pads`: check_iron_room.iron_pads for the parts soldered by hand;
    `grounds`: side -> Ground or None. -> (one finding per part, facts)."""
    iron = list(zip(_iron(start=POINT_MM), _iron(ROOM_MM)))
    found: dict[tuple, dict] = {}
    tried = 0
    for ref, side, pad in pads:
        ground = grounds.get(side)
        if ground is None:
            continue
        tried += 1
        by = shut_out(ground, ref, pad.poly, iron, own=pad.kind == "smd")
        if not by:
            continue
        row = found.setdefault((ref, side), {
            "ref": ref, "side": side, "pads": [], "at": pad.center, "by": {}})
        row["pads"].append(str(pad.number))
        for n, r in enumerate(by):
            row["by"][r] = min(n, row["by"].get(r, n))
    out = []
    for row in found.values():
        row["by"] = sorted(row["by"], key=lambda r: (row["by"][r], r))
        out.append(row)
    return out, {"pads_tried": tried}
