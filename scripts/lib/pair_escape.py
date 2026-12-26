"""pair_escape - can each differential pair get out of its ball grid? (#1775)

An FPGA board had ten pairs that could not leave the ball field together:
seven found no free side, three came out on two layers. It showed after two
routing passes, and the cure, other pins, meant a new schematic and a new
placement. The pins and the parts' places are known as soon as the board is
placed. For each pair with both halves on one ball grid (lib/bgalib.py):

  pair_balls_apart    the two balls are not neighbours, straight or diagonal,
                      so another ball or its via sits between the halves.
  pair_sides_apart    the halves' nearest pads on other parts lie on different
                      sides of the grid (bgalib.partner_sides), so there
                      is no side both can leave by.
  pair_side_crowded   more pairs leave by one side than it has ball rows. Each
                      pair counts on the nearest side both halves face.

All three are warnings. The first two are geometry. The third is a rule of
thumb read off two boards with 16-row grids: 18 pairs on one side left ten of
them trapped, 9 and 8 pairs on two sides routed. It says the side is full, not
which pair will fail: every trapped pair on that board had neighbouring balls
and a side in common. A grid turned by something other than 90 degrees is judged for
neighbouring balls only.

Not a CLI - library only (place_metrics runs it in the `place` gate).
"""
from __future__ import annotations

import math

import bgalib
import checklib

KINDS = ("pair_balls_apart", "pair_sides_apart", "pair_side_crowded")
SOURCE = "pair_escape"
SQUARE_TOL = 0.5     # degrees off a right angle the sides still make sense at


def _balls(bg, ref: str) -> dict[str, list]:
    out: dict[str, list] = {}
    for p in bg.pads_of(ref=ref):
        if p.net:
            out.setdefault(p.net, []).append(p)
    return out


def _closest(ps: list, ns: list):
    return min(((p, n) for p in ps for n in ns),
               key=lambda t: math.dist(t[0].center, t[1].center))


def _side_rows(bga: bgalib.Bga, side: str) -> int:
    """Ball rows that end on a side, in board axes (bbox is the balls')."""
    x0, y0, x1, y1 = bga.bbox
    span = (y1 - y0) if side in ("left", "right") else (x1 - x0)
    return round(span / bga.pitch) + 1


def judge(bg, pairs: list[dict]) -> tuple[list[dict], list[dict]]:
    """(warnings, a fact per ball grid with pairs). PAIRS: rules_gen's
    detect_diff_pairs rows, {p, n, base?}."""
    viols: list[dict] = []
    facts: list[dict] = []
    for bga in bgalib.find_bgas(bg):
        balls = _balls(bg, bga.ref)
        here = [d for d in pairs if d["p"] in balls and d["n"] in balls]
        if not here:
            continue
        angle = float(bg.footprints.get(bga.ref, {}).get("angle") or 0.0)
        square = abs((angle + 45.0) % 90.0 - 45.0) <= SQUARE_TOL
        faces = bgalib.partner_sides(
            bg, bga, {d[k] for d in here for k in ("p", "n")}) \
            if square else {}
        by_side: dict[str, list] = {}
        n_apart = n_split = 0
        for d in here:
            p, n = _closest(balls[d["p"]], balls[d["n"]])
            mid = tuple((a + b) / 2 for a, b in zip(p.center, n.center))
            name = f"{d['p']} / {d['n']}"
            where = f"{bga.ref} balls {p.number} and {n.number}"
            gap = math.dist(p.center, n.center)
            if gap > bga.pitch * math.sqrt(2) + 2 * bgalib.GRID_TOL:
                n_apart += 1
                viols.append(checklib.violation(
                    "place", "warning", mid, bga.layer, d["p"], [bga.ref],
                    f"{name}: {where} are {gap:.2f} mm apart on a "
                    f"{bga.pitch:g} mm grid, so other balls sit between the "
                    "halves and they can't leave the grid side by side. Move "
                    "the pair to two neighbouring balls before routing",
                    SOURCE, kind="pair_balls_apart", other_net=d["n"],
                    balls=[p.number, n.number], gap_mm=checklib.rnd(gap),
                    pitch_mm=checklib.rnd(bga.pitch)))
            sp, sn = faces.get(d["p"]), faces.get(d["n"])
            if not sp or not sn:
                continue        # nothing to go to off this part
            both = [s for s in sp if s in sn]
            if not both:
                n_split += 1
                viols.append(checklib.violation(
                    "place", "warning", mid, bga.layer, d["p"], [bga.ref],
                    f"{name}: {where} have no side in common to leave by: "
                    f"one half's part lies {'/'.join(sp)}, the other's "
                    f"{'/'.join(sn)}. Bring the two parts together or change "
                    "the pins before routing", SOURCE,
                    kind="pair_sides_apart", other_net=d["n"],
                    balls=[p.number, n.number], sides=[list(sp), list(sn)]))
                continue
            deep = bgalib.side_depths(bga, *mid)
            side = min(both, key=lambda s: (deep[s], s))
            by_side.setdefault(side, []).append((deep[side], name))
        sides = {}
        for side, members in sorted(by_side.items()):
            rows = _side_rows(bga, side)
            sides[side] = {"pairs": len(members), "rows": rows}
            if len(members) <= rows:
                continue
            members.sort(key=lambda t: (-t[0], t[1]))
            x0, y0, x1, y1 = bga.bbox
            at = {"left": (x0, (y0 + y1) / 2), "right": (x1, (y0 + y1) / 2),
                  "up": ((x0 + x1) / 2, y0), "down": ((x0 + x1) / 2, y1)}[side]
            viols.append(checklib.violation(
                "place", "warning", at, bga.layer, None, [bga.ref],
                f"{bga.ref}: {len(members)} differential pairs leave by its "
                f"{side} side, which has {rows} ball rows. On a board like "
                "this some found no way out at routing. Turn the part, or "
                "move the deepest pairs to pins on another side: "
                + ", ".join(n for _, n in members[:6])
                + (", ..." if len(members) > 6 else ""), SOURCE,
                kind="pair_side_crowded", side=side, pairs=len(members),
                rows=rows, deepest=[n for _, n in members[:12]]))
        facts.append({"ref": bga.ref, "pairs": len(here),
                      "balls_apart": n_apart, "sides_apart": n_split,
                      "sides": sides, "sides_judged": square})
    return viols, facts
