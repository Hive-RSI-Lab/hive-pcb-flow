"""check_route_style.py - routing style score: straight and 45-degree copper.

One concern: copper that works but is not routed the way the owner wants it -
"straight and 45-degree traces, no needless arcs" (owner, g0-sense render).
Deterministic geometry from the .kicad_pcb; the verify-reviewer looks at the
review renders (render.py --views review) for what this cannot see.

Styles counted per copper track (geom.load_board, every copper layer):
 - arc:   a track arc (geom samples it into a >2-point centreline) that is not
          a rounded corner. A rounded corner or a rounded length-tuning bump
          is welcome (owner, 2026-12-21): an arc of at most 180 degrees and a
          radius of at most max(CORNER_WIDTHS track widths, CORNER_MM), which
          meets a straight track (or one more such arc) tangentially at one
          end and a tangent track, a pad or a via at the other. Rounded corners
          that touch are still corners: a run of three or more arcs passes
          when each turns at most 90 degrees and the trace is on a 45 heading
          wherever two of them meet. Arcs round one centre (a corner cut in
          two at a width change) count as one arc. Any other run of three, a
          wide sweep and an arc with a loose or kinked end are curves the
          trace itself runs on, and are findings.
 - angle: a straight segment whose heading is more than ANGLE_TOL_DEG off a
          multiple of 45 degrees AND whose far end lands more than LATERAL_MM
          off that nearest 45 heading (so coordinate rounding on a short
          segment is not a finding). Segments shorter than MIN_LEN_MM skip.
          A bend or a taper drawn as short chords is a rounded corner too, and
          passes: BEND_CHORDS or more pieces, each turning at most CHORD_DEG
          from the last, on a corner's radius, bending one way or once each
          way, and starting and ending on a 45 heading, a pad or a via. A
          piece wholly inside one pad or via is not judged.
 - fold:  two straight pieces that leave one joint less than FOLD_DEG apart
          with bare board in the notch between them: the trace doubles back
          on itself. A branch off a trace that runs on is no fold, nor are two
          traces that fan out of one pad or via, nor a notch that other
          copper of the net covers.
 - square: (fast nets) a bare joint of exactly two straight pieces, each at
          least a track width long, that turn 90 degrees with bare board in
          the corner. Two 45-degree bends or a rounded corner pass.
 - neck:  (fast nets) a bare joint where the trace runs on, or bends by less
          than 50 degrees, and its width jumps by NECK_RATIO or more with a
          bare shoulder. A teardrop or other copper of the net over either
          shoulder passes.
 - jog:   segments s1, s2, s3 chained through two bare joints (exactly two
          tracks of the net meet there, no pad or via) where s3 resumes s1's
          heading and the sidestep between their lines is under
          max(track width, JOG_MM) - a kink too small to clear anything. A
          bump that comes straight back to its own line and is at least a
          track width high is length tuning, not two jogs.
 - split: two segments of one width that run on in one heading through a bare
          joint - one trace chopped into pieces.
 - width: a bare joint where the width changes by less than WIDTH_STEP_MM - a
          rounding remnant (0.2 into 0.201 mm), not a neck-down.

A fast net is one whose trace impedance matters: a differential pair
(check_diffpair.resolve_pairs: constraints.json diff_pairs; without that key, a
pair named after a fast interface, FAST_NAME, that is not poured: OPL_P/OPL_N is
as likely audio; never a sense pair), an rf net, or a high_speed net with an
impedance_ohm. On every other net a square corner and a bare neck
do no harm: they are only counted (`square_slow`, `necks_slow`).

Severity: `arc`, `angle`, `fold`, `square` and `neck` findings are ERRORS
(owner, 2026-10-08: straight and 45-degree copper is a rule, not a preference;
2026-12-25: no square corner or bare neck on a fast net), so they fail the
verify gate until they are fixed or waived. `jog`, `split` and `width` are warnings
up to FEW of them on one net and layer and an ERROR past it (owner,
2026-12-21: "lots of tiny zig zags and individual segments ... and weird
sizes" had only ever been warnings, so a board full of them passed). Many nets with
one or two each add up to the same board, so past BOARD_SHARE of all pieces
(and BOARD_MIN of them) one board-wide error is raised too, style `board`.
route_cleanup.py (run in the routing stage) snaps off-angle segments and, with
--dejog, slides jogs out and joins split pieces. One violation per
(net, layer, style) with every instance in `items` (pos, detail, and the
track `uuid` route_edit.py removes by), kind `route_style` (remediation: reference/remediations/route_style.md). The
violation carries the net, so a net that needs its geometry - an RF feed's
long curve, a diff-pair net's meander - is waived per net in
reports/verify-waivers.json ({"check": "check_route_style", "kind":
"route_style", "net": ..., "reason": ..., "approved": ...}).

Report facts: `style` = {segments, arcs, corners, off_angle, folds, squares,
necks, square_slow, necks_slow, jogs, splits, width_steps, flagged, score}; `arcs` counts every arc and `corners` the ones
let through; score = 1 - flagged / (segments + arcs), 1.0 on a board with no
tracks.

CLI: --pcb board.kicad_pcb [--constraints constraints.json]
[--out report.json]   exit 0/1/2 per SPEC section 6.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

from shapely.geometry import LineString, Point

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
from checklib import violation  # noqa: E402

SCRIPT = "check_route_style"
KIND = "route_style"
ANGLE_TOL_DEG = 1.0   # heading this far off a 45 multiple is off-angle ...
LATERAL_MM = 0.01     # ... when the end also lands this far off that heading
MIN_LEN_MM = 0.05     # shorter segments carry no heading worth judging
JOG_MM = 0.25         # sidestep floor under which a jog clears nothing
KEY_ND = 4            # joint matching resolution (mm decimals)

WIDTH_STEP_MM = 0.02  # a width change under this is a rounding remnant
CORNER_WIDTHS = 10.0  # a corner's radius: at most this many track widths ...
CORNER_MM = 2.0       # ... or this, whichever is larger
CORNER_SWEEP = 181.0  # degrees; a U-turn of a tuning bump is 180
RADIUS_SLACK = 1.01   # a radius read back from rounded points is this near
TANGENT_DEG = 5.0     # an arc end within this of its neighbour is tangent
UTURN_DEG = 170.0     # past this an arc's end tangents no longer meet nearby
CORNER_CHAIN = 2      # arcs in a row before it is a curve, not a corner
FOLD_DEG = 89.0       # two pieces closer than this turn back on themselves ...
FOLD_GAP_MM = 0.02    # ... if the board is bare this far past the inner corner
JOINT_45_DEG = 2.0    # touching corners meet this near a 45 heading
SAME_CENTRE_MM = 0.02  # two arcs round one centre are one corner
CHORD_DEG = 16.0      # a drawn-out bend turns at most this much per chord
BEND_CHORDS = 3       # chords it takes to be a bend, not a kink
SQUARE_TOL_DEG = 1.0  # a turn this near 90 degrees is a square corner
# a pair found by name only: its own name (no sheet path) says what it carries
FAST_NAME = re.compile(
    r"(?:^|_)(?:USB|SS[TR]X|ETH|MDI|TRD|LVDS|HDMI|TMDS|PCI|PE[TR]|SATA|MIPI|CSI|DSI"
    r"|[QR]?S?GMII|Q?SFP|XAUI|GT[HPXY]|MGT|SERDES|JESD|LANE|DQS|[TR]X|\w*CLK"
    r"|(?:CK|[TR]?D)\d*_?[PNM+-])", re.I)
NECK_RATIO = 1.5      # a trace this many times wider past a joint is a neck
NECK_BEND_DEG = 50.0  # ... where it bends by less than this
NECK_STEP_MM = 0.02   # look for a fillet this far past the wide one's round end
FEW = 2               # jogs, splits or width steps a net may keep per layer
BOARD_SHARE = 0.05    # of all pieces, across the board ...
BOARD_MIN = 10        # ... and at least this many

ALWAYS = ("arc", "angle", "fold", "square", "neck")   # an error at one
FAST = ("square", "neck")               # judged on fast nets only
COUNTED = ("jog", "split", "width")     # an error past FEW

MSG = {
    "arc": "curved track(s) that are not a rounded corner - traces run "
           "straight and at 45 degrees",
    "angle": "segment(s) off the 45-degree grid",
    "fold": "place(s) where a trace turns back on itself",
    "square": "square corner(s) on a fast net - turn in two 45-degree bends "
              "or a rounded corner",
    "neck": "sudden width change(s) on a fast net with no teardrop",
    "jog": "needless jog(s): a sidestep smaller than the track clears nothing",
    "split": "place(s) where one straight trace is chopped into pieces",
    "width": "width change(s) too small to be meant",
}


def severity(style: str, n: int) -> str:
    return "error" if style in ALWAYS or n > FEW else "warning"


def _heading(a, b) -> float:
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360.0


def _off45(deg: float) -> float:
    """Degrees from the nearest multiple of 45."""
    r = deg % 45.0
    return min(r, 45.0 - r)


def _key(p) -> tuple[float, float]:
    return (round(p[0], KEY_ND), round(p[1], KEY_ND))


def _same_heading(h1: float, h2: float) -> bool:
    d = abs(h1 - h2) % 360.0
    return min(d, 360.0 - d) <= ANGLE_TOL_DEG


def off_angle(a, b) -> bool:
    length = math.dist(a, b)
    if length < MIN_LEN_MM:
        return False
    err = _off45(_heading(a, b))
    return err > ANGLE_TOL_DEG and length * math.sin(math.radians(err)) > LATERAL_MM


def _blocked_points(bg, net: str, layer: str):
    """Pads and vias of the net on the layer: a joint on one is not bare."""
    polys = [v.poly for v in bg.vias_of(net=net, layer=layer)]
    polys += [p.poly for p in bg.pads_of(net=net, layer=layer)]
    return polys


class _Joints:
    """Where the straight segments of one net on one layer meet. `also` holds
    the end points of its arcs: a joint one of them shares is not bare."""

    def __init__(self, segs: list, blocked: list, also=()):
        self.segs, self.blocked = segs, blocked
        self.ends: dict[tuple, list[int]] = {}
        self.also = {_key(p) for p in also}
        for i, (a, b, _w, _u) in enumerate(segs):
            self.ends.setdefault(_key(a), []).append(i)
            self.ends.setdefault(_key(b), []).append(i)

    def bare(self, k) -> bool:
        if len(self.ends.get(k, ())) != 2 or k in self.also:
            return False
        pt = Point(k)
        return not any(p.covers(pt) for p in self.blocked)

    def other(self, k, i):
        """The segment that meets segment i at the bare joint k."""
        return next((j for j in self.ends[k] if j != i), None)

    def away(self, i, k):
        """Segment i as (start, end), starting at its joint k."""
        a, b = self.segs[i][:2]
        return (a, b) if _key(a) == k else (b, a)


def find_jogs(segs: list, blocked: list, also=()) -> list[tuple]:
    """segs: [(a, b, width, uuid)] straight segments of one net on one layer.
    Returns [(pos, sidestep, uuid of s2)] one per needless jog."""
    jt = _Joints(segs, blocked, also)
    jogs = {}     # mid -> (pos, signed sidestep, uuid, width, neighbours)
    for mid in range(len(segs)):
        a, b, w, uuid = segs[mid]
        ka, kb = _key(a), _key(b)
        if not (jt.bare(ka) and jt.bare(kb)):
            continue
        i1, i3 = jt.other(ka, mid), jt.other(kb, mid)
        if i1 is None or i3 is None or i1 == i3:
            continue
        p0, p1 = jt.away(i1, ka)[::-1]         # s1 runs into joint ka
        q0, q1 = jt.away(i3, kb)               # s3 runs out of joint kb
        if min(math.dist(p0, p1), math.dist(q0, q1)) < MIN_LEN_MM:
            continue
        h1, h2, h3 = _heading(p0, p1), _heading(*jt.away(mid, ka)), _heading(q0, q1)
        if not _same_heading(h1, h3) or _same_heading(h1, h2):
            continue
        # sidestep = distance of s3's start from s1's (infinite) line
        ux, uy = math.cos(math.radians(h1)), math.sin(math.radians(h1))
        side = (q0[0] - p1[0]) * uy - (q0[1] - p1[1]) * ux
        width = max(w, segs[i1][2], segs[i3][2])
        if abs(side) < max(width, JOG_MM):
            jogs[mid] = (((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), abs(side),
                         uuid, width, (i1, i3))
    # a bump: up, along, and back down to the line it left (length tuning)
    tuned = set()
    for m, (_p, side, _u, width, nbrs) in jogs.items():
        for n, (_p2, side2, _u2, _w2, nbrs2) in jogs.items():
            if n <= m or side < width - 1e-6 or abs(side - side2) > LATERAL_MM:
                continue
            top = set(nbrs) & set(nbrs2)
            if len(top) != 1:
                continue
            legs = [(set(x) - top) for x in (nbrs, nbrs2)]
            if not all(legs):
                continue
            (l1,), (l2,) = legs
            if _on_line(segs[l1], segs[l2]):
                tuned |= {m, n}
    return [j[:3] for m, j in jogs.items() if m not in tuned]


def _on_line(s1, s2) -> bool:
    """s2 lies on the line s1 runs along."""
    (ax, ay), b = s1[0], s1[1]
    h = math.radians(_heading(s1[0], b))
    return all(abs((x - ax) * math.sin(h) - (y - ay) * math.cos(h)) <= LATERAL_MM
               for x, y in s2[:2])


def find_splits(segs: list, blocked: list, also=()) -> tuple[list, list]:
    """The bare joints a straight trace is chopped at, and those where its
    width changes by a rounding remnant: ([(pos, detail, uuid)], [same]).
    The uuid is the shorter piece's."""
    jt = _Joints(segs, blocked, also)
    splits, steps = [], []
    for k, idx in jt.ends.items():
        if len(set(idx)) != 2 or not jt.bare(k):
            continue
        i, j = sorted(idx, key=lambda n: math.dist(*segs[n][:2]))
        wi, wj = segs[i][2], segs[j][2]
        step = abs(wi - wj)
        if 1e-6 < step < WIDTH_STEP_MM:
            steps.append((k, f"{wj:g} into {wi:g} mm", segs[i][3]))
        elif step <= 1e-6:
            (a, b), (c, d) = jt.away(i, k), jt.away(j, k)
            if min(math.dist(a, b), math.dist(c, d)) < 1e-6:
                continue
            if _same_heading(_heading(b, a), _heading(c, d)):
                splits.append((k, f"a {math.dist(a, b):.2f} mm piece",
                               segs[i][3]))
    return splits, steps


def _turn(h1: float, h2: float) -> float:
    """Degrees between two headings, 0 to 180."""
    return abs((h1 - h2 + 180.0) % 360.0 - 180.0)


def find_folds(segs: list, blocked: list, fills: list, also=(),
               bends: list = ()) -> list[tuple]:
    """Where a trace turns back on itself: two straight pieces that leave one
    joint less than FOLD_DEG apart, with bare board in the notch between them.
    [(pos, detail, uuid of the shorter piece)].

    A branch off a trace that runs on is no fold: some other piece leaves the
    joint FOLD_DEG or more from both. Nor are two traces that fan out of one
    pad or via. `fills` is the net's poured copper and `bends` the shapes
    of its arcs; a notch they cover is no notch."""
    jt = _Joints(segs, blocked, also)
    out = []
    for k, idx in jt.ends.items():
        legs = [(i, *jt.away(i, k)) for i in dict.fromkeys(idx)]
        legs = [(i, _heading(a, b), math.dist(a, b))
                for i, a, b in legs if math.dist(a, b) >= MIN_LEN_MM]
        if len(legs) < 2 or any(p.covers(Point(k)) for p in blocked):
            continue
        for m, (i, hi, li) in enumerate(legs):
            for j, hj, lj in legs[:m]:
                ang = _turn(hi, hj)
                if not ANGLE_TOL_DEG < ang < FOLD_DEG:
                    continue
                if any(_turn(h, hi) >= FOLD_DEG and _turn(h, hj) >= FOLD_DEG
                       for n, h, _l in legs if n not in (i, j)):
                    continue
                half = math.radians(ang / 2)
                w = max(segs[i][2], segs[j][2]) / 2
                d = w / math.sin(half) + FOLD_GAP_MM    # just past the corner
                if d * math.cos(half) > min(li, lj) + w:
                    continue        # one leg ends before the notch opens
                ui, uj = math.radians(hi), math.radians(hj)
                bx, by = math.cos(ui) + math.cos(uj), math.sin(ui) + math.sin(uj)
                n = math.hypot(bx, by)
                q = Point(k[0] + bx / n * d, k[1] + by / n * d)
                if (any(p.covers(q) for p in (*blocked, *fills, *bends))
                        or any(LineString(s[:2]).distance(q) <= s[2] / 2
                               for s in segs if s[0] != s[1])):
                    continue
                short = i if li <= lj else j
                out.append((k, f"turns back at {ang:.0f} deg", segs[short][3]))
    return out


def _bare_at(q: Point, segs: list, copper: list) -> bool:
    """No copper of the net at q: neither its tracks nor pads, vias, pours."""
    return not (any(p.covers(q) for p in copper)
                or any(LineString(s[:2]).distance(q) <= s[2] / 2
                       for s in segs if s[0] != s[1]))


def find_corners(segs: list, blocked: list, fills: list, also=(),
                 bends: list = ()) -> tuple[list, list]:
    """The square corners and the bare necks of one net on one layer:
    ([(pos, detail, uuid of the shorter piece)], [(pos, detail, uuid of the
    narrow piece)]). Arguments as for find_folds."""
    jt = _Joints(segs, blocked, also)
    copper = [*blocked, *fills, *bends]
    squares, necks = [], []
    for k, idx in jt.ends.items():
        if len(set(idx)) != 2 or not jt.bare(k):
            continue
        i, j = sorted(idx, key=lambda n: segs[n][2])        # narrow one first
        (a, b), (c, d) = jt.away(i, k), jt.away(j, k)
        wi, wj, li, lj = segs[i][2], segs[j][2], math.dist(a, b), math.dist(c, d)
        if min(li, lj) < MIN_LEN_MM:
            continue
        hi, hj = _heading(a, b), _heading(c, d)
        ang = _turn(hi, hj)
        ui, uj = math.radians(hi), math.radians(hj)
        if abs(ang - 90.0) <= SQUARE_TOL_DEG and min(li, lj) >= wj - 1e-6:
            q = Point(k[0] + (wj / 2 + FOLD_GAP_MM) * (math.cos(ui) + math.cos(uj)),
                      k[1] + (wj / 2 + FOLD_GAP_MM) * (math.sin(ui) + math.sin(uj)))
            if _bare_at(q, segs, copper):
                squares.append((k, "turns 90 deg in one step",
                                segs[i if li <= lj else j][3]))
        elif (ang > 180.0 - NECK_BEND_DEG and wi > 0
              and wj >= NECK_RATIO * wi - 1e-6):
            side = (wi + wj) / 4            # midway across the shoulder
            past = math.sqrt((wj / 2) ** 2 - side ** 2) + NECK_STEP_MM
            x, y = k[0] + past * math.cos(ui), k[1] + past * math.sin(ui)
            if all(_bare_at(Point(x - s * side * math.sin(ui),
                                  y + s * side * math.cos(ui)), segs, copper)
                   for s in (1, -1)):
                necks.append((k, f"{wi:g} into {wj:g} mm", segs[i][3]))
    return squares, necks


def fast_nets(bg, cons: dict) -> set[str]:
    """The nets whose trace impedance matters (module doc)."""
    import check_diffpair  # noqa: PLC0415 - lazy
    pairs = [s for s in check_diffpair.resolve_pairs(bg, cons)
             if not check_diffpair.is_sense(s)]
    if "diff_pairs" not in cons:        # OUT+ and OUT- may be a power output
        poured = {z.net for z in bg.zones_of() if z.net and not z.teardrop}
        pairs = [s for s in pairs if not {s["p"], s["n"]} & poured
                 and FAST_NAME.search(s["p"].rsplit("/", 1)[-1])]
    fast = {n for s in pairs for n in (s["p"], s["n"])}
    fast |= {r["net"] for r in cons.get("rf") or [] if r.get("net")}
    return fast | {h["net"] for h in cons.get("high_speed") or []
                   if h.get("net") and h.get("impedance_ohm")}


def _circle(p0, mid, p1):
    """(centre, radius, sweep in degrees, heading at p0 leaving it, heading at
    p1 arriving) of the arc p0 - mid - p1, or None when the three are in line."""
    (x1, y1), (x2, y2), (x3, y3) = p0, mid, p1
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return None
    s1, s2, s3 = x1**2 + y1**2, x2**2 + y2**2, x3**2 + y3**2
    cx = (s1 * (y2 - y3) + s2 * (y3 - y1) + s3 * (y1 - y2)) / d
    cy = (s1 * (x3 - x2) + s2 * (x1 - x3) + s3 * (x2 - x1)) / d
    a0, am, a1 = (math.degrees(math.atan2(y - cy, x - cx))
                  for x, y in (p0, mid, p1))
    ccw = (am - a0) % 360.0 < (a1 - a0) % 360.0
    sweep = (a1 - a0) % 360.0 if ccw else (a0 - a1) % 360.0
    turn = 90.0 if ccw else -90.0
    return ((cx, cy), math.hypot(x1 - cx, y1 - cy), sweep,
            (a0 + turn) % 360.0, (a1 + turn) % 360.0)


def _bend(h1: float, h2: float) -> float:
    """Signed degrees from heading h1 to heading h2, -180 to 180."""
    return (h2 - h1 + 180.0) % 360.0 - 180.0


def bend_chords(segs: list, blocked: list, also=()) -> set[int]:
    """Indexes of the off-angle segments that are the chords of a drawn-out
    bend or taper (see `angle` in the module docstring)."""
    jt = _Joints(segs, blocked, also)
    off = {i for i, s in enumerate(segs) if off_angle(s[0], s[1])}

    def step(i, k):
        """(next segment, signed turn) past joint k when the bend goes on."""
        j = jt.other(k, i) if jt.bare(k) else None
        if j is None:
            return None
        (far, _), (_, out) = jt.away(i, k)[::-1], jt.away(j, k)
        turn = _bend(_heading(far, k), _heading(k, out))
        ends = ((far, k), (k, out))
        if abs(turn) > CHORD_DEG or min(math.dist(*e) for e in ends) < 1e-6:
            return None
        if abs(turn) <= ANGLE_TOL_DEG:
            return j, turn      # the middle of an S; the run allows one
        # a chord is short for its turn; the straight a bend ends on is not
        chord = max((math.dist(*e) for e in ends
                     if _off45(_heading(*e)) > ANGLE_TOL_DEG), default=0.0)
        limit = max(CORNER_WIDTHS * min(segs[i][2], segs[j][2]), CORNER_MM)
        if chord > limit * RADIUS_SLACK * math.radians(abs(turn)):
            return None
        return j, turn

    def walk(i, k):
        """Chords and turns from segment i out through its joint k, and
        whether the bend ends well there."""
        ids, turns = [], []
        while True:
            on = step(i, k)
            if on is None:
                return ids, turns, any(p.covers(Point(k)) for p in blocked)
            i, turn = on
            turns.append(turn)
            if _off45(_heading(*segs[i][:2])) <= ANGLE_TOL_DEG:
                return ids, turns, True
            if i in ids:
                return ids, turns, False
            ids.append(i)
            k = _key(jt.away(i, k)[1])

    good, done = set(), set()
    for i in sorted(off):
        if i in done:
            continue
        a, b = _key(segs[i][0]), _key(segs[i][1])
        ids1, t1, ok1 = walk(i, a)
        ids2, t2, ok2 = walk(i, b)
        run = [*ids1[::-1], i, *ids2]
        done |= set(run)
        turns = [-t for t in t1[::-1]] + t2
        ways = [t > 0 for t in turns if abs(t) > ANGLE_TOL_DEG]
        flips = sum(x != y for x, y in zip(ways, ways[1:]))
        if (ok1 and ok2 and len(run) >= BEND_CHORDS and flips <= 1
                and len(turns) - len(ways) <= 1
                and max(sum(t for t in turns if t > 0),
                        -sum(t for t in turns if t < 0)) <= CORNER_SWEEP):
            good |= set(run)
    return good


def off_grid(segs: list, blocked: list, also=()) -> list[int]:
    """Indexes of the off-angle pieces that are findings: not one wholly
    inside a pad or via, which has no shape of its own, nor a bend's chord."""
    off = [n for n, s in enumerate(segs) if off_angle(s[0], s[1])
           and not any(p.covers(LineString(s[:2])) for p in blocked)]
    bend = bend_chords(segs, blocked, also) if off else set()
    return [n for n in off if n not in bend]


def square_corners(segs: list, arcs: list, blocked: list
                   ) -> tuple[list, list]:
    """The trace as drawn before its corners were rounded: each arc becomes
    the two straight legs that meet where its end tangents cross, and a leg
    runs into the straight piece it is tangent to. A sidestep keeps its size
    whether its corners are sharp or round, so find_jogs reads this. Returns
    (segments, end points of the arcs that have no such corner: U-turns)."""
    pieces = dict(enumerate(segs))
    also, joints = [], []
    for pts, w, u in arcs:
        p0, p1 = pts[0], pts[-1]
        g = _circle(p0, pts[len(pts) // 2], p1)
        if g is None or g[2] > UTURN_DEG:
            also += [p0, p1]
            continue
        _c, r, sweep, h0, _h1 = g
        leg, h = r * math.tan(math.radians(sweep / 2)), math.radians(h0)
        x = (p0[0] + leg * math.cos(h), p0[1] + leg * math.sin(h))
        for e in (p0, p1):
            pieces[len(pieces)] = (e, x, w, u)
            joints.append(_key(e))
    ends: dict[tuple, list] = {}
    for i, (a, b, _w, _u) in pieces.items():
        ends.setdefault(_key(a), []).append(i)
        ends.setdefault(_key(b), []).append(i)
    taken = {_key(p) for p in also}
    for k in dict.fromkeys(joints):
        ids = ends[k]
        if (len(ids) != 2 or ids[0] == ids[1] or k in taken
                or any(b.covers(Point(k)) for b in blocked)):
            continue
        i, j = sorted(ids)          # the board's own segment first: its uuid
        (a, b, wi, u), (c, d, wj, _u) = pieces[i], pieces[j]
        far_i, far_j = (b if _key(a) == k else a), (d if _key(c) == k else c)
        turn = abs((_heading(far_i, k) - _heading(k, far_j) + 180) % 360 - 180)
        if abs(wi - wj) > 1e-6 or turn > TANGENT_DEG:
            continue
        pieces[i] = (far_i, far_j, wi, u)
        del pieces[j]
        ends[_key(far_j)] = [i if n == j else n for n in ends[_key(far_j)]]
    return list(pieces.values()), also


def find_curves(arcs: list, segs: list, blocked: list) -> list[tuple]:
    """arcs: [(points, width, uuid)] of one net on one layer. Returns
    [(pos, detail, uuid)] for every arc that is not a rounded corner."""
    geo = [_circle(p[0], p[len(p) // 2], p[-1]) for p, _w, _u in arcs]
    ends: dict[tuple, list] = {}     # joint -> [(arc index or None, heading out)]
    for a, b, _w, _u in segs:
        if math.dist(a, b) > 1e-6:
            ends.setdefault(_key(a), []).append((None, _heading(a, b)))
            ends.setdefault(_key(b), []).append((None, _heading(b, a)))
    for i, (p, _w, _u) in enumerate(arcs):
        if geo[i]:
            ends.setdefault(_key(p[0]), []).append((i, geo[i][3]))
            ends.setdefault(_key(p[-1]), []).append((i, (geo[i][4] + 180) % 360))

    def tangent(i, k, out):
        """Tracks at joint k that carry on where arc i arrives, its own
        outward heading there being `out` (pointing back into the arc)."""
        want = (out + 180.0) % 360.0
        return [j for j, h in ends.get(k, ()) if j != i
                and abs((h - want + 180.0) % 360.0 - 180.0) <= TANGENT_DEG]

    joined = {i: set() for i in range(len(arcs))}
    why = {}
    for i, (p, w, _u) in enumerate(arcs):
        g = geo[i]
        if g is None:
            why[i] = "a flat arc"
            continue
        _c, r, sweep, h0, h1 = g
        if sweep > CORNER_SWEEP:
            why[i] = f"turns {sweep:.0f} deg"
            continue
        if r > max(CORNER_WIDTHS * w, CORNER_MM) * RADIUS_SLACK:
            why[i] = "too wide for a corner"
            continue
        straight = False
        for pt, out in ((p[0], h0), (p[-1], (h1 + 180.0) % 360.0)):
            k = _key(pt)
            on = tangent(i, k, out)
            joined[i] |= {j for j in on if j is not None}
            straight |= None in on
            # a pad or via under the end hides whatever meets it there
            if on or any(b.covers(Point(pt)) for b in blocked):
                continue
            why[i] = ("kinks where it meets the trace"
                      if any(j != i for j, _h in ends.get(k, ()))
                      else "has a loose end")
        if i not in why and not straight and not joined[i]:
            why[i] = "no straight trace on either end"

    def touching_corners(run) -> bool:
        """The run is rounded corners that touch, not a curve."""
        if any(geo[n] is None for n in run):
            return False
        corner = {n: n for n in run}     # arc -> the corner it is part of
        for n in run:
            for p, h in ((arcs[n][0][0], geo[n][3]), (arcs[n][0][-1], geo[n][4])):
                for m in joined[n] & run:
                    if _key(p) not in (_key(arcs[m][0][0]), _key(arcs[m][0][-1])):
                        continue
                    if math.dist(geo[n][0], geo[m][0]) <= SAME_CENTRE_MM:
                        old, new = corner[n], corner[m]
                        corner = {x: new if c == old else c
                                  for x, c in corner.items()}
                    elif _off45(h) > JOINT_45_DEG:
                        return False
        sweeps = [sum(geo[n][2] for n in run if corner[n] == c)
                  for c in set(corner.values())]
        most = 90.0 + JOINT_45_DEG if len(sweeps) > CORNER_CHAIN else CORNER_SWEEP
        return max(sweeps) <= most

    seen = set()
    for i in range(len(arcs)):       # runs of arcs joined end to end
        if i in seen:
            continue
        run, todo = set(), [i]
        while todo:
            n = todo.pop()
            if n not in run:
                run.add(n)
                todo += [m for m in range(len(arcs))
                         if m in joined[n] or n in joined[m]]
        seen |= run
        if len(run) > CORNER_CHAIN and not touching_corners(run):
            for n in run:
                why.setdefault(n, f"one of {len(run)} arcs in a row")
    out = []
    for i, reason in sorted(why.items()):
        p, _w, u = arcs[i]
        r = geo[i][1] if geo[i] else 0.0
        out.append((p[len(p) // 2], f"arc r~{r:.2f} mm: {reason}", u))
    return out


def score_board(bg, cons: dict | None = None) -> tuple[dict, list[dict]]:
    fast = fast_nets(bg, cons or {})
    slow = dict.fromkeys(FAST, 0)
    groups: dict[tuple, list] = {}   # (net, layer) -> [(a, b, width, uuid)]
    curved: dict[tuple, list] = {}   # (net, layer) -> [(points, width, uuid)]
    found: dict[tuple, list] = {}    # (net, layer, style) -> [(pos, detail, uuid)]
    segments = arcs = 0
    for t in bg.tracks_of():
        pts = list(t.shape.coords)
        if len(pts) > 2:
            arcs += 1
            curved.setdefault((t.net, t.layer), []).append((pts, t.width, t.uuid))
            continue
        segments += 1
        a, b = pts
        groups.setdefault((t.net, t.layer), []).append((a, b, t.width, t.uuid))
    for net, layer in sorted(set(groups) | set(curved)):
        segs, bends = groups.get((net, layer), []), curved.get((net, layer), [])
        blocked = _blocked_points(bg, net, layer)
        also = [p for pts, _w, _u in bends for p in (pts[0], pts[-1])]
        splits, steps = find_splits(segs, blocked, also)
        square, turns = square_corners(segs, bends, blocked)
        poured = [bg.zone_fill(net, layer)]
        off = off_grid(segs, blocked, also)
        round_ = [LineString(pts).buffer(w / 2) for pts, w, _u in bends]
        sharp = dict(zip(FAST, find_corners(segs, blocked, poured, also, round_)))
        if net not in fast:
            for style in FAST:
                slow[style] += len(sharp[style])
            sharp = {}
        for style, hits in (
                *sharp.items(),
                ("arc", find_curves(bends, segs, blocked)),
                ("angle", [(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2),
                            f"heading {_heading(a, b):.1f} deg", u)
                           for a, b, _w, u in (segs[n] for n in off)]),
                ("fold", find_folds(segs, blocked, poured, also, round_)),
                ("jog", [(p, f"sidestep {side:.3f} mm", u)
                         for p, side, u in find_jogs(square, blocked, turns)]),
                ("split", splits), ("width", steps)):
            if hits:
                found[(net, layer, style)] = hits

    violations = []
    for (net, layer, style), hits in sorted(found.items()):
        hits.sort(key=lambda h: (h[0], h[1]))
        msg = f"{len(hits)} {MSG[style]} on {net or '<no net>'} {layer}"
        v = violation(SCRIPT, severity(style, len(hits)), hits[0][0], layer,
                      net or None, [], msg, SCRIPT, kind=KIND, style=style)
        v["items"] = [{"msg": d, "pos": [checklib.rnd(p[0]), checklib.rnd(p[1])],
                       "uuid": u} for p, d, u in hits]
        violations.append(v)
    counts = {s: sum(len(h) for (_n, _l, st), h in found.items() if st == s)
              for s in ALWAYS + COUNTED}
    total = segments + arcs
    small = sum(counts[s] for s in COUNTED)
    if total and small >= BOARD_MIN and small / total > BOARD_SHARE:
        worst = max((h for h in found.items() if h[0][2] in COUNTED),
                    key=lambda h: (len(h[1]), h[0]))
        violations.append(violation(
            SCRIPT, "error", worst[1][0][0], worst[0][1], None, [],
            f"{small} needless steps, chopped pieces and odd widths over "
            f"{total} pieces of track ({100 * small / total:.0f} %, at most "
            f"{100 * BOARD_SHARE:.0f} %): {counts['jog']} jogs, "
            f"{counts['split']} splits, {counts['width']} width changes",
            SCRIPT, kind=KIND, style="board"))
    # a segment can be both off-angle and a jog's middle; count it once
    # (by uuid; a synthetic board without uuids falls back to position)
    flagged = len({u or p for hits in found.values() for p, _d, u in hits})
    style = {"segments": segments, "arcs": arcs,
             "corners": arcs - counts["arc"], "off_angle": counts["angle"],
             "folds": counts["fold"],
             "squares": counts["square"], "necks": counts["neck"],
             "square_slow": slow["square"], "necks_slow": slow["neck"],
             "jogs": counts["jog"], "splits": counts["split"],
             "width_steps": counts["width"], "flagged": flagged,
             "score": checklib.rnd(1.0 - flagged / total, 3) if total else 1.0}
    return style, violations


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--constraints", help="constraints.json (diff_pairs, rf, "
                    "high_speed); pairs are found by name without it")
    ap.add_argument("--out", help="write the report JSON here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.exists():
        raise checklib.CheckError(f"board not found: {pcb}")
    cons = checklib.load_json(args.constraints, "constraints") \
        if args.constraints else {}
    style, violations = score_board(geom.load_board(pcb), cons)
    return checklib.report(SCRIPT, pcb, violations, style=style,
                           nothing_to_judge=None
                           if style["segments"] + style["arcs"] else
                           "the board has no tracks"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
