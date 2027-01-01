"""print_shift.py - is the whole silkscreen of a side off its parts?

A print that went out of place as a whole (a library converted with the wrong
origin, a layer moved by hand) gives check_silk and dfm_check dozens of
findings about single letters and lines, and none says what happened. Here
each part's own silk drawing is measured against the part: the centre of its
silk graphics less the centre of its Fab drawing (else its courtyard, else
its pads), in board coordinates. One part's drawing may sit off centre on
purpose (a diode's band); a whole side never does by the same vector.

`find(root)` calls a side shifted when the median offset is OFF_MM or more
and AGREE of its parts, and AGREE of its different footprints, lie within
NEAR_MM of it, with at least MIN_PARTS parts of MIN_FOOTPRINTS footprints.
Of 842 boards measured on 2027-01-01 none comes near all of that: the closest
have 52 % of their parts agreeing, or one footprint only.

`moved_back(root, shifts)` is the board with that print put back, so a check
can be run again on it: a finding that is then gone was the shift, not a fault
of its own (`split`).
"""
from __future__ import annotations

import math
import statistics

import checklib
from geom import _is_node, _kid, _kids, _nums, _rot, _strs, _tok

OFF_MM = 0.3         # JLC prints within 0.15 mm; less than this reads right
NEAR_MM = 0.25       # a part agrees when its own offset is this near the median
AGREE = 0.6
MIN_PARTS = 4
MIN_FOOTPRINTS = 3
KIND = "silk_layer_shifted"
_DRAWN = ("fp_line", "fp_rect", "fp_circle", "fp_poly", "fp_arc")
_PLACED = ("start", "end", "mid", "center", "xy", "at")


def _layer(node) -> str:
    n = _kid(node, "layer")
    s = _strs(n) if n is not None else []
    return s[0] if s else ""


def _points(node) -> list[tuple]:
    if str(_tok(node[0])) == "fp_circle":
        c, e = _kid(node, "center"), _kid(node, "end")
        if c is None or e is None:
            return []
        (x, y), r = _nums(c)[:2], math.dist(_nums(c)[:2], _nums(e)[:2])
        return [(x - r, y - r), (x + r, y + r)]
    pts = _kid(node, "pts")
    at = [_kid(node, n) for n in ("start", "mid", "end")]
    return [tuple(_nums(n)[:2]) for n in
            [a for a in at if a is not None]
            + (_kids(pts, "xy") if pts is not None else [])]


def _centre(pts: list[tuple]) -> tuple[float, float]:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def offsets(root, side: str) -> list[dict]:
    """[{footprint, at: (dx, dy)}] for each part with its own silk drawing on
    this side and something to hold it against."""
    out = []
    for fp in _kids(root, "footprint"):
        by: dict[str, list] = {}
        for name in _DRAWN:
            for node in _kids(fp, name):
                by.setdefault(_layer(node), []).extend(_points(node))
        silk = by.get(f"{side}.SilkS")
        ref = by.get(f"{side}.Fab") or by.get(f"{side}.CrtYd") or [
            tuple(_nums(_kid(p, "at"))[:2]) for p in _kids(fp, "pad")
            if _kid(p, "at") is not None]
        if not silk or not ref:
            continue
        at = _kid(fp, "at")
        rot = (_nums(at) + [0, 0, 0])[2] if at is not None else 0.0
        (sx, sy), (rx, ry) = _centre(silk), _centre(ref)
        out.append({"footprint": (_strs(fp) or ["?"])[0],
                    "at": _rot(sx - rx, sy - ry, -rot)})
    return out


def find(root) -> dict[str, dict]:
    """{side: {dx, dy, parts, agree}} for each side whose print is off."""
    out = {}
    for side in "FB":
        offs = offsets(root, side)
        if len(offs) < MIN_PARTS:
            continue
        m = (statistics.median(o["at"][0] for o in offs),
             statistics.median(o["at"][1] for o in offs))
        if math.hypot(*m) < OFF_MM:
            continue
        near = [o for o in offs if math.dist(o["at"], m) <= NEAR_MM]
        kinds = {o["footprint"] for o in offs}
        agree = {o["footprint"] for o in near}
        if len(near) < AGREE * len(offs) or len(agree) < AGREE * len(kinds) \
                or len(near) < MIN_PARTS or len(agree) < MIN_FOOTPRINTS:
            continue
        out[side] = {"dx": m[0], "dy": m[1], "parts": len(offs),
                     "agree": len(near)}
    return out


def _moved(node, dx: float, dy: float):
    if not _is_node(node):
        return node
    if str(_tok(node[0])) in _PLACED and len(node) > 2:
        return [node[0], node[1] + dx, node[2] + dy, *node[3:]]
    return [node[0], *(_moved(c, dx, dy) for c in node[1:])]


def moved_back(root, shifts: dict[str, dict]):
    """The parsed board with each shifted side's print put back. The board
    passed in is left as it was."""
    def back(node, rot=0.0):
        s = shifts.get(_layer(node)[:1]) if _layer(node).endswith(".SilkS") \
            else None
        # board = origin + R(-rot).local, so a move in the part's own frame
        # is the board's turned by +rot
        return node if s is None else _moved(
            node, *_rot(-s["dx"], -s["dy"], rot))

    out = []
    for c in root:
        if _is_node(c) and str(_tok(c[0])) == "footprint":
            at = _kid(c, "at")
            rot = (_nums(at) + [0, 0, 0])[2] if at is not None else 0.0
            c = [back(k, rot) if _is_node(k) and str(_tok(k[0])) in
                 (*_DRAWN, "fp_text", "property") else k for k in c]
        elif _is_node(c) and str(_tok(c[0])).startswith("gr_"):
            c = back(c)
        out.append(c)
    return out


def _key(v: dict) -> tuple:
    return (v.get("kind"), tuple(v.get("refs") or []), v.get("layer"),
            v.get("pad"), v.get("silk_text"))


def split(found: list[dict], back: list[dict]) -> tuple[list, list]:
    """(the findings that are still there with the print moved back, the ones
    that are the shift's own)."""
    still = {_key(v) for v in back}
    return ([v for v in found if _key(v) in still],
            [v for v in found if _key(v) not in still])


def _way(dx: float, dy: float, words: tuple) -> str:
    """A move in words, KiCad's y down: words for right, left, down, up."""
    right, left, down, up = words
    return " and ".join(f"{abs(d):.2f} mm {a if d > 0 else b}" for d, a, b in
                        ((dx, right, left), (dy, down, up)) if abs(d) >= 0.005)


def finding(check: str, source: str, side: str, s: dict, gone: int) -> dict:
    """The one finding for a side's whole print."""
    name = "top" if side == "F" else "bottom"
    off = _way(s["dx"], s["dy"], ("too far right", "too far left", "too low",
                                  "too high"))
    move = _way(-s["dx"], -s["dy"], ("right", "left", "down", "up"))
    msg = (f"the whole {name} silkscreen ({side}.SilkS) is off its parts: on "
           f"{s['agree']} of {s['parts']} parts the drawing sits "
           f"{off} (as KiCad shows the board). "
           f"Move everything on {side}.SilkS {move}")
    if gone:
        msg += (f". {gone} finding{'s' * (gone != 1)} about single pieces of "
                f"print {'go' if gone != 1 else 'goes'} away with that move "
                f"and {'are' if gone != 1 else 'is'} left out; run the check "
                "again after it")
    return checklib.violation(
        check, "error", None, f"{side}.SilkS", None, [], msg, source,
        kind=KIND, scope="board", offset_mm=[checklib.rnd(s["dx"]),
                                             checklib.rnd(s["dy"])],
        parts=s["parts"], parts_agree=s["agree"], left_out=gone)
