"""picture_stop.py - pictures the person can mark, for the two points where a board waits for them.

One concern: checkpoint 3 (placement, before routing) and checkpoint 4
(routing, before an order) wait for the person (lib/stoplib.py), and a person
answers about a picture, not about a gate report. This draws the board as it is
now, front and back, plainly enough to point at:

  * a grid named in the margin (A, B, C... across, 1, 2, 3... down) with the
    same names on both sides, so "C4 looks weird" is a complete answer;
  * the back drawn as you would see it with the board turned over;
  * a few numbered things worth a look, described in the message in plain
    words. At placement: the parts wired together that sit furthest apart. At
    routing: the traces that wander most against the shortest way they could
    have gone (route_quality.py's cost), and the ones cut into the most short
    pieces.

What it numbers is where to start looking, not a verdict; it has no pass or
fail. The answer is recorded with `state.py human --checkpoint 3|4`.

Writes, under <workspace>/log/stops/<checkpoint>/: front.png, back.png,
3d-*.png when kicad-cli is there to render them, message.md (what to send with
the pictures) and packet.json (the board they show, which the answer is bound
to). Making a new packet does not touch a recorded answer.

With --pcb and --out instead of --workspace it draws any board into any folder
and writes no packet: for a look outside a run.

CLI: --workspace WS --checkpoint 3|4 [--no-3d]
     --pcb board.kicad_pcb --out DIR --checkpoint 3|4 [--no-3d]
     exit 0 made / 2 error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
import route_quality as rq  # noqa: E402
import stoplib  # noqa: E402

SCRIPT = "picture_stop"
LONG_PX = 2000          # the board's longer side
MARGIN_PX = 70
CELLS = 8               # grid cells along the longer side
SHOW_N = 6              # numbered items per picture set
HOP_MM = 15.0           # a connection shorter than this is not worth a number
HOP_SHARE = 0.3         # nor one under this share of the board's diagonal
WANDER = 0.8            # route quality under this is worth a number
WASTE_MM = 5.0          # when it also wastes at least this much
SHORT_MM = 0.5          # a track piece shorter than this is a "short piece"
SHORT_N = 12            # this many on one net is worth a number

BG = (255, 255, 255)
BOARD = (238, 241, 236)
EDGE = (60, 60, 60)
GRID = (205, 210, 205)
POUR = (222, 230, 220)
COPPER = (176, 128, 74)
INNER = (188, 196, 210)
PAD = (150, 150, 150)
PART = (92, 104, 122)
INK = (30, 34, 42)
MARKS = [(208, 32, 48), (20, 98, 200), (0, 130, 84), (150, 50, 170),
         (200, 96, 0), (0, 124, 140)]


def _font(size: int):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:          # Pillow < 10.1 has one fixed size
        return ImageFont.load_default()


def _polys(shape) -> list:
    if shape is None or shape.is_empty:
        return []
    if shape.geom_type == "Polygon":
        return [shape]
    return [g for g in getattr(shape, "geoms", []) if g.geom_type == "Polygon"]


class Sheet:
    """One side of the board: millimetres in, pixels out."""

    def __init__(self, bg, side: str):
        from PIL import Image, ImageDraw
        self.side = side
        self.x0, self.y0, self.x1, self.y1 = bg.outline.bounds
        w, h = self.x1 - self.x0, self.y1 - self.y0
        self.s = LONG_PX / max(w, h)
        self.size = (int(w * self.s) + 2 * MARGIN_PX,
                     int(h * self.s) + 2 * MARGIN_PX)
        self.im = Image.new("RGB", self.size, BG)
        self.d = ImageDraw.Draw(self.im)
        self.taken: list[tuple] = []
        for p in _polys(bg.outline):
            self.poly(p, BOARD, EDGE, hole=BG)

    def px(self, x: float, y: float) -> tuple[float, float]:
        u = (self.x1 - x) if self.side == "back" else (x - self.x0)
        return MARGIN_PX + u * self.s, MARGIN_PX + (y - self.y0) * self.s

    def poly(self, p, fill, outline=None, hole=None):
        self.d.polygon([self.px(*c[:2]) for c in p.exterior.coords],
                       fill=fill, outline=outline)
        for ring in p.interiors:
            self.d.polygon([self.px(*c[:2]) for c in ring.coords],
                           fill=hole or BOARD, outline=outline)

    def line(self, pts, color, width):
        w = max(1, round(width))
        q = [self.px(*p[:2]) for p in pts]
        self.d.line(q, fill=color, width=w, joint="curve")
        r = w / 2
        if w > 2:
            for x, y in (q[0], q[-1]):
                self.d.ellipse((x - r, y - r, x + r, y + r), fill=color)

    def dot(self, at, r, color):
        x, y = self.px(*at)
        self.d.ellipse((x - r, y - r, x + r, y + r), fill=color)

    def grid(self, cells):
        f = _font(30)
        cols, rows, step = cells
        for i in range(cols + 1):
            x = min(self.x0 + i * step, self.x1)
            self.d.line([self.px(x, self.y0), self.px(x, self.y1)], fill=GRID)
        for j in range(rows + 1):
            y = min(self.y0 + j * step, self.y1)
            self.d.line([self.px(self.x0, y), self.px(self.x1, y)], fill=GRID)
        for i in range(cols):
            x = (self.x0 + i * step + min(self.x0 + (i + 1) * step, self.x1)) / 2
            u = self.px(x, self.y0)[0]
            for v in (MARGIN_PX / 2, self.size[1] - MARGIN_PX / 2):
                self.d.text((u, v), col_name(i), fill=INK, font=f, anchor="mm")
        for j in range(rows):
            y = (self.y0 + j * step + min(self.y0 + (j + 1) * step, self.y1)) / 2
            v = self.px(self.x0, y)[1]
            for u in (MARGIN_PX / 2, self.size[0] - MARGIN_PX / 2):
                self.d.text((u, v), str(j + 1), fill=INK, font=f, anchor="mm")

    def tag(self, n: int, at, color):
        """A numbered disc beside `at`, off any other disc."""
        x, y = self.px(*at)
        r = 22
        for k in range(24):
            a, far = k * math.pi / 4, 34 + 22 * (k // 8)
            u, v = x + far * math.cos(a), y - far * math.sin(a)
            if all(math.dist((u, v), t) > 2 * r for t in self.taken) and (
                    r < u < self.size[0] - r and r < v < self.size[1] - r):
                break
        self.taken.append((u, v))
        self.d.line([(x, y), (u, v)], fill=color, width=3)
        self.d.ellipse((u - r, v - r, u + r, v + r), fill=color, outline=BG,
                       width=2)
        self.d.text((u, v), str(n), fill=BG, font=_font(28), anchor="mm")


def col_name(i: int) -> str:
    out = ""
    i += 1
    while i:
        i, k = divmod(i - 1, 26)
        out = chr(65 + k) + out
    return out


def grid_of(bg) -> tuple[int, int, float]:
    x0, y0, x1, y1 = bg.outline.bounds
    step = max(5.0, math.ceil(max(x1 - x0, y1 - y0) / CELLS / 5) * 5.0)
    return (math.ceil((x1 - x0) / step - 1e-6),
            math.ceil((y1 - y0) / step - 1e-6), step)


def cell(bg, cells, at) -> str:
    cols, rows, step = cells
    x0, y0, _x1, _y1 = bg.outline.bounds
    i = min(cols - 1, max(0, int((at[0] - x0) // step)))
    j = min(rows - 1, max(0, int((at[1] - y0) // step)))
    return f"{col_name(i)}{j + 1}"


# ------------------------------------------------------------ what to number
def long_hops(bg, cls: dict) -> list[dict]:
    """Placement: pairs of parts whose connection is long, longest first. A
    net's hops are the edges of the shortest tree over its pads; hops between
    the same two parts count as one row."""
    x0, y0, x1, y1 = bg.outline.bounds
    floor = max(HOP_MM, HOP_SHARE * math.hypot(x1 - x0, y1 - y0))
    rows: dict[tuple, dict] = {}
    for net in sorted(n for n in bg.nets if n and cls.get(n) != "plane"):
        pads = [p for p in bg.pads_of(net=net) if p.ref]
        for a, b in _tree(pads):
            mm = rq.octi(a.copper_center, b.copper_center)
            if mm < floor or a.ref == b.ref:
                continue
            key = tuple(sorted((a.ref, b.ref)))
            row = rows.setdefault(key, {"parts": key, "nets": [], "mm": 0.0})
            row["nets"].append(net)
            if mm > row["mm"]:
                row.update(mm=mm, parts=(a.ref, b.ref), a=a.copper_center,
                           b=b.copper_center)
    return sorted(rows.values(), key=lambda r: (-r["mm"], r["parts"]))[:SHOW_N]


def _tree(pads: list) -> list[tuple]:
    if len(pads) < 2:
        return []
    best = {i: (math.inf, 0) for i in range(1, len(pads))}
    at, out = 0, []
    while best:
        for i, (d, _j) in best.items():
            e = rq.octi(pads[at].copper_center, pads[i].copper_center)
            if e < d:
                best[i] = (e, at)
        i = min(best, key=lambda k: (best[k][0], k))
        out.append((pads[best.pop(i)[1]], pads[i]))
        at = i
    return out


def pieces(bg, net: str) -> int:
    """Track pieces of `net` shorter than SHORT_MM."""
    return sum(1 for t in bg.tracks_of(net=net) if t.length < SHORT_MM)


def odd_nets(bg, quality: dict) -> list[dict]:
    """Routing: nets that wander, worst first, then nets in many short pieces
    that are not already on the list. A quarter of the places at least are
    kept for the second kind, when there are any."""
    nets = quality["nets"]
    wander = [n for n in rq.worst_nets(quality, below=WANDER)
              if nets[n]["cost_mm"] - nets[n]["ideal_mm"] >= WASTE_MM]
    short = {n: pieces(bg, n) for n in nets if nets[n]["class"] != "plane"}
    jagged = sorted((n for n, k in short.items() if k >= SHORT_N),
                    key=lambda n: (-short[n], n))
    keep = min(max(1, SHOW_N // 4),
               len([n for n in jagged if n not in wander]))
    pick = wander[:SHOW_N - keep]
    pick += [n for n in jagged if n not in pick][:SHOW_N - len(pick)]
    return [{"net": n, "length_mm": nets[n]["length_mm"],
             "ideal_mm": nets[n]["ideal_mm"], "vias": nets[n]["vias"],
             "wanders": n in wander, "short": short.get(n, 0)} for n in pick]


# ---------------------------------------------------------------- drawing
def _part_boxes(bg, side: str) -> list[tuple]:
    """(ref, x0, y0, x1, y1) of each part's pads on `side`. Refs shared by
    several footprints are drawn as pads only."""
    where = {p["ref"]: p["side"] for p in bg.placements}
    boxes: dict[str, list] = {}
    for p in bg.pads_of():
        if p.ref and p.ref not in bg.dup_refs and where.get(p.ref) == side:
            b = p.poly.bounds
            o = boxes.setdefault(p.ref, list(b))
            o[:] = [min(o[0], b[0]), min(o[1], b[1]),
                    max(o[2], b[2]), max(o[3], b[3])]
    return [(r, *b) for r, b in sorted(boxes.items())]


def draw(bg, side: str, cells, cp: str, marks: list[dict]):
    sh = Sheet(bg, side)
    layer = "F.Cu" if side == "front" else "B.Cu"
    if cp == "4":
        for z in bg.zones_of():
            if layer in z.layers:
                for p in _polys(z.fill_on(layer)):
                    sh.poly(p, POUR)
    sh.grid(cells)
    odd = {m["net"]: i for i, m in enumerate(marks)} if cp == "4" else {}
    if cp == "4":
        for t in bg.tracks_of():
            if t.layer not in ("F.Cu", "B.Cu"):
                sh.line(t.shape.coords, INNER, max(1, t.width * sh.s * 0.5))
        for t in bg.tracks_of():
            if t.layer == layer and t.net not in odd:
                sh.line(t.shape.coords, COPPER, t.width * sh.s)
        for v in bg.vias_of():
            sh.dot(v.at, max(2, v.diameter * sh.s / 2), PAD)
    for p in bg.pads_of():
        if p.on(layer):
            for q in _polys(p.poly):
                sh.poly(q, PAD)
    boxes = _part_boxes(bg, side)
    for _r, x0, y0, x1, y1 in boxes:
        a, b = sh.px(x0, y0), sh.px(x1, y1)
        sh.d.rectangle((min(a[0], b[0]) - 3, a[1] - 3,
                        max(a[0], b[0]) + 3, b[1] + 3), outline=PART, width=2)
    if cp == "4":
        for t in bg.tracks_of():
            i = odd.get(t.net)
            if i is None:
                continue
            here = t.layer == layer
            sh.line(t.shape.coords, MARKS[i % len(MARKS)],
                    max(4, t.width * sh.s) if here else 2)
        for v in bg.vias_of():
            if v.net in odd:
                sh.dot(v.at, max(4, v.diameter * sh.s / 2),
                       MARKS[odd[v.net] % len(MARKS)])
    # part names last, biggest part first, so a small one never hides a big one
    put: list[tuple] = []
    for ref, x0, y0, x1, y1 in sorted(
            boxes, key=lambda b: -(b[3] - b[1]) * (b[4] - b[2])):
        a, b = sh.px(x0, y0), sh.px(x1, y1)
        cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        w, h = abs(a[0] - b[0]), abs(a[1] - b[1])
        f = _font(int(min(34, max(13, min(h * 0.6, w / len(ref) * 1.5)))))
        t = sh.d.textbbox((cx, cy), ref, font=f, anchor="mm")
        if any(t[0] < q[2] and q[0] < t[2] and t[1] < q[3] and q[1] < t[3]
               for q in put):
            continue
        put.append(t)
        sh.d.text((cx, cy), ref, fill=INK, font=f, anchor="mm",
                  stroke_width=2, stroke_fill=BG)
    for i, m in enumerate(marks):
        color = MARKS[i % len(MARKS)]
        if cp == "3":
            sh.line([m["a"], m["b"]], color, 5)
            sh.tag(i + 1, ((m["a"][0] + m["b"][0]) / 2,
                           (m["a"][1] + m["b"][1]) / 2), color)
            continue
        mine = [t for t in bg.tracks_of(net=m["net"]) if t.layer == layer]
        if mine:
            t = max(mine, key=lambda t: t.length)
            at = t.shape.interpolate(0.5, normalized=True)
            sh.tag(i + 1, (at.x, at.y), color)
    return sh.im


# ---------------------------------------------------------------- words
def _hop_line(i: int, m: dict, bg, cells) -> str:
    a, b = m["parts"]
    n = len(m["nets"])
    what = f"{n} connections" if n > 1 else f"one connection ({m['nets'][0]})"
    return (f"{i}. {a} and {b} sit {m['mm']:.0f} mm apart and share {what}: "
            f"{cell(bg, cells, m['a'])} to {cell(bg, cells, m['b'])}.")


def _net_line(i: int, m: dict) -> str:
    bits = []
    if m["wanders"]:
        bits.append(f"{m['length_mm']:.0f} mm of track where about "
                    f"{m['ideal_mm']:.0f} would do")
    if m["vias"] > 2:
        bits.append(f"changes layer {m['vias']} times")
    if m["short"] >= SHORT_N:
        bits.append(f"{m['short']} pieces shorter than {SHORT_MM:g} mm")
    return f"{i}. {m['net']}: {', '.join(bits)}."


def message(cp: str, bg, cells, marks, changed, earlier) -> str:
    out = []
    if cp == "3":
        out += ["The parts are placed. " + (
                    "This board already has wiring, not drawn here; moving "
                    "parts means redoing the wiring around them."
                    if bg.tracks_of() else
                    "Nothing is wired yet, so moving things is still cheap."),
                "",
                "**Does anything look out of place?** Circle it, or name the "
                "square (like \"C4 is cramped\"). If it looks right, say so "
                "and routing starts."]
    else:
        out += ["The board is wired. Nothing has been ordered.", "",
                "**Does any of the wiring look wrong to you?** Circle it, or "
                "name the square (like \"C4 is a mess\"). If it looks right, "
                "say so and this layout can go on to an order."]
    out += ["", "The squares have the same names on both pictures. The back is "
            "drawn as you'd see it with the board turned over."]
    if marks:
        out += ["", "The coloured numbers are where I'd look first: "
                + ("parts wired together that sit far apart."
                   if cp == "3" else "traces that wander or are chopped up."
                   ), ""]
        out += [_hop_line(i, m, bg, cells) if cp == "3" else _net_line(i, m)
                for i, m in enumerate(marks, 1)]
    if changed:
        out += ["", "Changed since you last answered: "
                + stoplib._few(changed, 8) + "."]
    if earlier:
        out += ["", "What you marked before:", ""]
        for r in earlier:
            did = {"fixed": "fixed", "waived": "left as it is"}.get(
                r.get("status"), "still open")
            became = f" ({r['became']})" if r.get("became") else ""
            out.append(f"- \"{r.get('text')}\": {did}{became}")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------- run
def make(pcb: Path, cp: str, out: Path, *, render: bool = True,
         changed=(), earlier=()) -> dict:
    """Draw `pcb` into `out`; returns {"snapshot", "pictures", "message",
    "marks", "warnings"}."""
    if cp not in stoplib.STOPS:
        raise checklib.CheckError(
            f"checkpoint must be one of {', '.join(stoplib.STOPS)}")
    bg = geom.BoardGeom.from_file(pcb)
    if bg.outline is None or bg.outline.is_empty:
        raise checklib.CheckError(f"{pcb} has no board outline to draw")
    cons, pro = rq.load_context(pcb)
    if cp == "3":
        marks = long_hops(bg, rq.classify(bg, cons, pro)[0])
    else:
        if not bg.tracks_of():
            raise checklib.CheckError(f"{pcb} has no tracks: checkpoint 4 is "
                                      "for a routed board")
        marks = odd_nets(bg, rq.score_board(bg, cons, pro))
    cells = grid_of(bg)
    out.mkdir(parents=True, exist_ok=True)
    pics, warnings = [], []
    for side in ("front", "back"):
        p = out / f"{side}.png"
        draw(bg, side, cells, cp, marks).save(p)
        pics.append(p)
    for old in out.glob("3d-*.png"):
        old.unlink()
    if render:
        import render as rn
        tmp = out / "render"
        try:
            for r in rn.render_views(pcb, ["top", "bottom"], tmp, width=1600,
                                     height=1200,
                                     quality="basic")["outputs"]:
                src = Path(r.get("path") or "")
                if src.is_file():
                    dst = out / f"3d-{r['view']}.png"
                    shutil.move(str(src), dst)
                    pics.append(dst)
                else:
                    warnings.append(f"no 3D {r.get('view')} picture")
        except Exception as exc:  # noqa: BLE001 - the drawings stand alone
            warnings.append(f"no 3D pictures ({type(exc).__name__}: {exc})")
        shutil.rmtree(tmp, ignore_errors=True)
    text = message(cp, bg, cells, marks, list(changed), list(earlier))
    (out / "message.md").write_text(text, encoding="utf-8")
    return {"snapshot": stoplib.snapshot(bg, cp), "pictures": pics,
            "message": text, "marks": marks, "warnings": warnings}


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workspace", help="a board workspace (state.json)")
    ap.add_argument("--checkpoint", required=True, choices=sorted(stoplib.STOPS),
                    help="3 placement, before routing; 4 routing, before an order")
    ap.add_argument("--pcb", help="draw this board instead, with --out")
    ap.add_argument("--out", help="folder for --pcb's pictures")
    ap.add_argument("--no-3d", action="store_true",
                    help="skip kicad-cli's 3D pictures")
    a = ap.parse_args(argv)
    cp = a.checkpoint
    if bool(a.workspace) == bool(a.pcb) or bool(a.pcb) != bool(a.out):
        raise checklib.CheckError("give --workspace, or --pcb with --out")
    if a.pcb:
        pcb, out = Path(a.pcb), Path(a.out)
        if not pcb.is_file():
            raise checklib.CheckError(f"board not found: {pcb}")
        got = make(pcb, cp, out, render=not a.no_3d)
        rel = [str(p) for p in got["pictures"]]
    else:
        ws = Path(a.workspace)
        data = checklib.load_json(ws / "state.json", "state.json")
        pcb = stoplib.board_path(ws, data)
        if not pcb.is_file():
            raise checklib.CheckError(f"board not found: {pcb}")
        out = stoplib.stop_dir(ws, cp)
        old = stoplib.last_answer(ws, data, cp)
        changed = (stoplib.changes(old, stoplib.snapshot(
            geom.load_board(pcb), cp), cp) if old else [])
        earlier = [i for i in data.get("open_issues") or []
                   if stoplib.MARK_KIND in (i.get("kinds") or [])
                   and i.get("checkpoint") == cp]
        # the old packet goes first: a run that stops half way must not leave
        # its new pictures beside the old board's record
        (out / "packet.json").unlink(missing_ok=True)
        got = make(pcb, cp, out, render=not a.no_3d, changed=changed,
                   earlier=earlier)
        rel = [p.relative_to(ws).as_posix() for p in got["pictures"]]
        packet = {"checkpoint": cp,
                  "made": datetime.now(timezone.utc).isoformat(
                      timespec="seconds"),
                  "snapshot": got["snapshot"],
                  "pictures": [
                      {"path": r, "sha256": hashlib.sha256(
                          (ws / r).read_bytes()).hexdigest()} for r in rel]}
        (out / "packet.json").write_text(
            json.dumps(packet, separators=(",", ":")) + "\n", encoding="utf-8")
    return checklib.report(SCRIPT, pcb, [], checkpoint=cp, pictures=rel,
                           message=str(out / "message.md"),
                           numbered=len(got["marks"]),
                           warnings=got["warnings"]), None


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
