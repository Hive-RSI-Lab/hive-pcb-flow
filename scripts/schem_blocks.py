"""Lay out a block diagram for schem_draw's s.blocks(): boxes on a grid, and
arrows for signals and supplies that branch, join and come back. It only works
out lines and words. Nothing here touches the circuit.

Arrows run level and upright. One that can't go straight takes the gap between
two columns or two rows. An arrow with no way through is a BlockError that says so."""
from __future__ import annotations

import re
from collections import defaultdict

STEP = 2.6          # between two arrows that leave one side of a box
LANE = 2.0          # between two arrows side by side in a gap
TIP = 1.4           # an arrow's head
LINE = re.compile(r"\s*(<=>|<>|=>|>)\s*")


class BlockError(ValueError):
    pass


def parse(grid, what, links):
    """grid: rows of names, "-" for an empty place. links: "a > b > c: words"."""
    cell = {}
    for r, row in enumerate(grid):
        for c, key in enumerate(row.split() if isinstance(row, str) else row):
            if set(key) == {"-"}:
                continue
            if key in cell:
                raise BlockError(f"blocks: {key} stands in the grid twice")
            cell[key] = (r, c)
    for k in cell.keys() ^ what.keys():
        raise BlockError(f"blocks: {k} is " + ("in the grid but has no words" if k in cell else "not in the grid"))
    out = []
    for ln in links:
        path, _, words = ln.partition(":")
        bits = LINE.split(path.strip())
        if len(bits) < 3:
            raise BlockError(f"blocks: {ln!r} joins nothing: write 'a > b', 'a <> b', or 'a => b' or 'a <=> b' for a supply")
        for i in range(0, len(bits) - 2, 2):
            a, how, b = bits[i:i + 3]
            for k in (a, b):
                if k not in cell:
                    raise BlockError(f"blocks: {ln!r} names {k!r}, which is not in the grid")
            if a == b:
                raise BlockError(f"blocks: {ln!r} joins a box to itself")
            out.append(dict(a=a, b=b, how=how, words=words.strip().replace("\\n", "\n") if i == 0 else "", src=ln))
    return cell, out


def route(cell, lk):
    """Which way an arrow goes: ("level"|"upright"|"gap"|"under"|"between", which gap)."""
    full = set(cell.values())
    (ra, ca), (rb, cb) = cell[lk["a"]], cell[lk["b"]]

    def row_free(r, c0, c1):
        return not any((r, c) in full for c in range(min(c0, c1) + 1, max(c0, c1)))

    def col_free(c, r0, r1):
        return not any((r, c) in full for r in range(min(r0, r1) + 1, max(r0, r1)))
    if ra == rb and row_free(ra, ca, cb):
        return ("level",)
    if ca == cb and col_free(ca, ra, rb):
        return ("upright",)
    if ra != rb and ca != cb:
        s = 1 if cb > ca else -1
        if row_free(ra, ca, cb):                                   # along a's row, then the gap beside b
            return ("gap", cb - 1 if s > 0 else cb)
        if row_free(rb, ca, cb):                                   # the gap beside a, then along b's row
            return ("gap", ca if s > 0 else ca - 1)
    if ra == rb:
        return ("under", ra)
    if abs(ra - rb) == 1:                                          # the gap between the two rows
        return ("between", min(ra, rb))
    raise BlockError(f"blocks: {lk['src']!r} has boxes in its way: move {lk['a']} or {lk['b']}")


def layout(grid, what, links, text_w, text_h, signal, supply):
    """Returns (boxes, lines, words, width, height) in mm, y down. boxes: (key,
    x0, y0, x1, y1, title, words, whether only supplies reach it). lines: (points, colour, width). words: (x, y, text, just, colour)."""
    cell, links = parse(grid, what, links)
    rows, cols = 1 + max(r for r, _ in cell.values()), 1 + max(c for _, c in cell.values())
    for lk in links:
        lk["way"] = route(cell, lk)
        lk["col"] = supply if "=" in lk["how"] else signal

    # ---- a place on a side of a box for every end
    used = defaultdict(dict)                                       # (box, side) -> slot -> who

    def take(places, who):
        for n in range(13):
            k = (n + 1) // 2 * (1 if n % 2 else -1) if n else 0
            if all(used[p].get(k, who) == who for p in places):
                for p in places:
                    used[p][k] = who
                return k
        raise BlockError(f"blocks: too many arrows on {places[0][0]}")

    for lk in sorted(links, key=lambda k: k["way"][0] not in ("level", "upright")):      # straight ones get the middle
        (ra, ca), (rb, cb), w = cell[lk["a"]], cell[lk["b"]], lk["way"][0]
        right, down = cb > ca, rb > ra
        fan = (lk["a"], lk["how"], lk["way"]) if "<" not in lk["how"] else id(lk)  # arrows from one box share their stem
        lk["fan"] = fan
        if w == "level":
            lk["sa"] = lk["sb"] = take([(lk["a"], "right" if right else "left"), (lk["b"], "left" if right else "right")], id(lk))
        elif w == "upright":
            lk["sa"] = lk["sb"] = take([(lk["a"], "foot" if down else "top"), (lk["b"], "top" if down else "foot")], id(lk))
        elif w == "gap":
            lk["sa"] = take([(lk["a"], "right" if right else "left")], fan)
            lk["sb"] = take([(lk["b"], "left" if right else "right")], id(lk))
        elif w == "under":
            lk["sa"], lk["sb"] = take([(lk["a"], "foot")], fan), take([(lk["b"], "foot")], id(lk))
        elif w == "between":
            upper, lower = ("foot", "top") if down else ("top", "foot")     # two that face each other don't share a line
            lk["sa"] = take([(lk["a"], upper)] + [(k, lower) for k, at in cell.items() if at == (rb, ca)], fan)
            lk["sb"] = take([(lk["b"], lower)] + [(k, upper) for k, at in cell.items() if at == (ra, cb)], id(lk))

    # ---- lanes in the gaps
    lanes_c, lanes_r = defaultdict(list), defaultdict(list)
    for lk in links:
        w = lk["way"]
        if w[0] in ("gap", "under", "between"):
            on = (lanes_c if w[0] == "gap" else lanes_r)[w[1]]
            if lk["fan"] not in on:
                on.append(lk["fan"])

    # ---- sizes
    def size(key):
        head, words, page = (tuple(what[key]) + ("", ""))[:3] if not isinstance(what[key], str) else (what[key], "", "")
        words = "\n".join(s for s in (words, page) if s)
        w = max(text_w(head) * 1.08, text_w(re.sub(r"@[^@]*@", "00", words))) + 3.6
        sides = {s: [abs(k) for k in used[key, s]] for s in ("left", "right", "top", "foot")}
        tall = 2 * STEP * max(sides["left"] + sides["right"] + [0]) + 2.4
        wide = 2 * STEP * max(sides["top"] + sides["foot"] + [0]) + 2.4
        h = 1.6 + text_h(head) + (1.3 + text_h(words) if words else 0) + 1.6
        return max(w, wide), max(h, tall), head, words
    box = {k: size(k) for k in cell}
    cw = [max([box[k][0] for k, (_r, c) in cell.items() if c == i] or [0]) for i in range(cols)]
    rh = [max([box[k][1] for k, (r, _c) in cell.items() if r == i] or [0]) for i in range(rows)]
    say_c, say_r = [0.0] * max(cols, 1), [0.0] * rows
    for lk in links:
        (ra, ca), (rb, cb), w = cell[lk["a"]], cell[lk["b"]], lk["way"]
        if not lk["words"]:
            continue
        if w[0] == "level":
            g = max(ca, cb) - 1
            lk["at"] = g
            say_c[g] = max(say_c[g], text_w(lk["words"]))
        elif w[0] == "gap":
            g = w[1]
            say_c[g] = max(say_c[g], text_w(lk["words"]))
        else:
            g = min(ra, rb) if w[0] == "upright" else w[1]
            say_r[g] = max(say_r[g], text_h(lk["words"]))
    gc = [max(7.0, (LANE * len(lanes_c[i]) + 1.4 if lanes_c[i] else 0) + (say_c[i] + 3.4 if say_c[i] else 3.0)) for i in range(cols)]
    gr = [max(6.0, (STEP + say_r[i]) * len(lanes_r[i]) + 3.4, say_r[i] + 4.0) for i in range(rows)]
    X = [sum(cw[:i]) + sum(gc[:i]) for i in range(cols)]
    Y = [sum(rh[:i]) + sum(gr[:i]) for i in range(rows)]

    def side(key, s, k):
        r, c = cell[key]
        if s in ("left", "right"):
            return X[c] + (cw[c] if s == "right" else 0), Y[r] + rh[r] / 2 + k * STEP
        return X[c] + cw[c] / 2 + k * STEP * 1.6, Y[r] + (rh[r] if s == "foot" else 0)

    lines, words, foot = [], [], Y[-1] + rh[-1]
    runs = []                                                      # (link, points)
    for lk in links:
        (ra, ca), (rb, cb), w = cell[lk["a"]], cell[lk["b"]], lk["way"]
        right, down = cb > ca, rb > ra
        if w[0] == "level":
            p, q = side(lk["a"], "right" if right else "left", lk["sa"]), side(lk["b"], "left" if right else "right", lk["sb"])
            pts = [p, q]
            g = max(ca, cb) - 1
            lo = X[g] + cw[g] + (LANE * len(lanes_c[g]) + 1.4 if lanes_c[g] else 0)      # clear of the upright arrows
            tips = [TIP if how else 0 for how in ("<" in lk["how"] or not right, "<" in lk["how"] or right)]
            say = ((lo + tips[0] + X[g + 1] - tips[1]) / 2, p[1], "center")
        elif w[0] == "upright":
            p, q = side(lk["a"], "foot" if down else "top", lk["sa"]), side(lk["b"], "top" if down else "foot", lk["sb"])
            pts = [p, q]
            top = Y[min(ra, rb)] + rh[min(ra, rb)]
            say = (p[0] + 0.9, top + (gr[min(ra, rb)] - text_h(lk["words"] or " ")) / 2, "beside")
        elif w[0] == "gap":
            p, q = side(lk["a"], "right" if right else "left", lk["sa"]), side(lk["b"], "left" if right else "right", lk["sb"])
            i = lanes_c[w[1]].index(lk["fan"])
            x = X[w[1]] + cw[w[1]] + 1.4 + LANE * i + 0.6
            pts = [p, (x, p[1]), (x, q[1]), q]
            far = X[w[1] + 1]
            y = q[1] if right else p[1]
            say = (far - (TIP if right or "<" in lk["how"] else 0) - 0.5, y, "right")
        else:
            lift = w[0] == "between" and not down
            p = side(lk["a"], "top" if lift else "foot", lk["sa"])
            q = side(lk["b"], "foot" if lift or w[0] == "under" else "top", lk["sb"])
            i = lanes_r[w[1]].index(lk["fan"])
            y = Y[w[1]] + rh[w[1]] + 1.7 + (STEP + say_r[w[1]]) * (i + 1) - STEP / 2
            pts = [p, (p[0], y), (q[0], y), q]
            foot = max(foot, y + 0.6)
            say = ((p[0] + q[0]) / 2, y, "center")
        runs.append((lk, pts))
        lines.append((pts, lk["col"], 0.45 if "=" in lk["how"] else 0.25))
        for (x0, y0), (x1, y1) in [(pts[-2], pts[-1])] + ([(pts[1], pts[0])] if "<" in lk["how"] else []):
            dx, dy = (x1 > x0) - (x1 < x0), (y1 > y0) - (y1 < y0)
            lines.append(([(x1 - TIP * dx - 0.8 * dy, y1 - TIP * dy - 0.8 * dx), (x1, y1),
                           (x1 - TIP * dx + 0.8 * dy, y1 - TIP * dy + 0.8 * dx)], lk["col"], 0.25))
        if lk["words"]:
            x, y, how = say
            h = text_h(lk["words"])
            words.append((x, y if how == "beside" else y - h - 0.55, lk["words"], "left" if how == "beside" else how, lk["col"]))

    hows = {k: {"=" in lk["how"] for lk in links if k in (lk["a"], lk["b"])} for k in cell}
    boxes = [(k, X[c], Y[r], X[c] + cw[c], Y[r] + rh[r], box[k][2], box[k][3], hows[k] == {True}) for k, (r, c) in cell.items()]
    _check(runs, boxes, words, text_w, text_h)
    return boxes, lines, words, X[-1] + cw[-1], foot


def room(w, h, size, lines, boxes, words, text_w, text_h):
    """A free bottom corner, (x, y), for a label of this size, or None."""
    lw, lh = size
    taken = [(min(x for x, _ in p), min(y for _, y in p), max(x for x, _ in p), max(y for _, y in p))
             for pts, _c, _w in lines for p in zip(pts, pts[1:])] + [b[1:5] for b in boxes]
    for x, y, s, just, _c in words:
        x -= text_w(s) if just == "right" else text_w(s) / 2 if just == "center" else 0
        taken.append((x, y, x + text_w(s), y + text_h(s)))
    for x in (0, w - lw):
        if x >= 0 and not any(t[0] < x + lw + 2 and t[2] > x - 2 and t[1] < h + 1 and t[3] > h - lh - 2 for t in taken):
            return x, h - lh
    return None


def _check(runs, boxes, words, text_w, text_h):
    """No arrow through a box, on top of another box's arrow, or through words."""
    def segs(pts):
        return [(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])) for a, b in zip(pts, pts[1:])]
    for i, (lk, pts) in enumerate(runs):
        for s in segs(pts):
            for b in boxes:
                if s[0] < b[3] - 0.01 and s[2] > b[1] + 0.01 and s[1] < b[4] - 0.01 and s[3] > b[2] + 0.01:
                    raise BlockError(f"blocks: the arrow {lk['src']!r} runs through {b[0]}: move a box")
            for lo, pts2 in runs[:i]:
                if lo["fan"] == lk["fan"]:
                    continue
                for t in segs(pts2):
                    level = s[1] == s[3] and t[1] == t[3] and abs(s[1] - t[1]) < 0.3 and min(s[2], t[2]) - max(s[0], t[0]) > 0.3
                    up = s[0] == s[2] and t[0] == t[2] and abs(s[0] - t[0]) < 0.3 and min(s[3], t[3]) - max(s[1], t[1]) > 0.3
                    if level or up:
                        raise BlockError(f"blocks: {lk['src']!r} lies on {lo['src']!r}: move a box")
    seen = []
    for x, y, s, just, _c in words:
        w, h = text_w(s), text_h(s)
        x -= w if just == "right" else w / 2 if just == "center" else 0
        me = (x, y, x + w, y + h)
        hit = [f"the arrow {lk['src']!r}" for lk, pts in runs for t in segs(pts)
               if t[0] < me[2] and t[2] > me[0] and t[1] < me[3] and t[3] > me[1]]
        hit += [f"the words {o!r}" for o, t in seen if t[0] < me[2] and t[2] > me[0] and t[1] < me[3] and t[3] > me[1]]
        hit += [f"the box {b[0]}" for b in boxes if b[1] < me[2] and b[3] > me[0] and b[2] < me[3] and b[4] > me[1]]
        if hit:
            raise BlockError(f"blocks: the words {s!r} meet {hit[0]}: shorten them, leave them out or move a box")
        seen.append((s, me))
