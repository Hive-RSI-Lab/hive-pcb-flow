#!/usr/bin/env python
"""assembly_drawing.py - the board's assembly drawing, one PDF for the bench.

One page per side that has parts, the bottom as it looks when the board is
turned over. Each part shows its body, its pads and its refdes. A dot sits on
pin 1, a K or a + on the polar pad of a diode, LED or polarised capacitor
("?" where the footprint doesn't say which pad that is). On a coil that works
one way round only (cpl_verify.one_way_coils) the dot sits on the pad where the
coil's own mark goes. How a part is fitted
(bom_cpl's assembly class) sets how it is drawn:

  machine-fitted (smt_placed, tht)   plain outline
  by hand (hand_install, customer_supplied, select_on_test)   shaded
  dnp                                crossed out
  board features, test points        thin grey, no name

A last page lists every part that is fitted by hand, through-hole or left
off: refdes, side, the square of the page's grid it sits in, value, and the
instruction BOM-full.csv gives it.

bom_cpl.py writes it to fab/<board>_assembly.pdf with the parts lists. The
PDF carries the board file's digest (Keywords), so status() can say that the
drawing is of an older board. The same board and classes give the same bytes.

JSON to stdout (or --out FILE): {script, status, input, path, pages, counts,
by_hand, dnp, polarity_unknown}. Exit 0 = written, 2 = error.

CLI:
  assembly_drawing.py --pcb board.kicad_pcb [--bom-full fab/BOM-full.csv]
                      [--pdf fab/board_assembly.pdf]
                      [--easyeda-cache DIR] [--out FILE]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import textwrap
import traceback
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import statelib  # noqa: E402

DIGEST_KEY = "hwde-board"
PLACED = ("smt_placed", "tht")
BY_HAND = ("hand_install", "customer_supplied", "select_on_test")
# classes worth a line in the table: somebody has to do, or not do, something
LISTED = ("tht", *BY_HAND, "dnp")
HOW = {"tht": "through-hole", "hand_install": "by hand",
       "customer_supplied": "customer's part",
       "select_on_test": "chosen on test", "dnp": "leave off"}
SIDE = {"F": "top", "B": "bottom"}

MM = 72 / 25.4
PAGE = (297.0, 210.0)           # A4 landscape, turned for a tall board
EDGE, HEAD, FOOT = 12.0, 14.0, 14.0     # mm kept free around the board
MAX_SCALE = 10.0                # a tiny board isn't blown up past this
MAX_REF, MIN_REF = 7.0, 1.2     # refdes size, points (vector, so it zooms)
READ_REF = 4.0                  # smaller than this, the name goes beside the part
REF_GAP = 0.25                  # mm between a part and a name beside it
GRID_MM = 30.0                  # about how big a grid square prints
ROWS_PER_PAGE = 34
_DIODE = re.compile(r"(D|LED|CR|ZD|TVS)\d")


def natural(ref: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]


def read_bom_full(path: Path) -> dict[str, dict]:
    """refdes -> {cls, value, lcsc, note} from BOM-full.csv."""
    out: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            for ref in re.split(r"[,\s]+", row.get("Designator") or ""):
                if ref:
                    out[ref] = {"cls": row.get("Assembly Class") or "",
                                "value": row.get("Comment") or "",
                                "lcsc": row.get("LCSC") or "",
                                "note": row.get("Instructions") or ""}
    return out


def board_digest(pcb: Path) -> str | None:
    return statelib.hash_artifact(pcb, "sexpr_no_uuid")


def pdf_digest(pdf: Path) -> str | None:
    """The board digest a drawing of ours carries; None on any other PDF."""
    m = re.search(rb"%s=([\w:]+)" % DIGEST_KEY.encode(), pdf.read_bytes())
    return m.group(1).decode() if m else None


def status(fab: Path, pcb: Path) -> dict:
    """The assembly drawing in a fab folder: {state, path}. `state` is
    "current", "stale" (ours, of another board file), "other" (someone
    else's PDF: there, and not judged) or "missing"."""
    pdfs = [p for p in sorted(Path(fab).glob("*.pdf"))
            if re.search(r"assembly|assy", p.name, re.I)]
    seen = {p: pdf_digest(p) for p in pdfs}
    now = board_digest(pcb) if any(seen.values()) else None
    for want, state in ((lambda d: d and d == now, "current"),
                        (lambda d: d is None, "other"),
                        (lambda d: True, "stale")):
        for p, d in seen.items():
            if want(d):
                return {"state": state, "path": p.name}
    return {"state": "missing", "path": None}


# ---------------------------------------------------------------- the parts

def _two_pad_mark(fp, model, first: str) -> dict[str, str]:
    """The mark of a polar two-pad part no pin role settles: the model's C of
    an A and C pair, the pad the part's own silk "+" stands nearest, nothing on
    a part LCSC names two-way (-BI), else "?" on its first pad."""
    import cpl_verify as cv
    if fp.name.upper().endswith("-BI"):
        return {}
    named = {n.upper(): num for num, n in model.pin_names.items()} \
        if model is not None and model.package in fp.name else {}
    if set(named) == {"A", "C"}:
        return {named["C"]: "K"}
    a, b = [p for p in fp.pads if p.number][:2]
    span = math.hypot(b.x - a.x, b.y - a.y) or 1.0
    at = {min((a, b), key=lambda p: math.hypot(x - p.x, y - p.y)).number
          for x, y in cv._plus_signs(fp, (b.x - a.x) / span,
                                     (b.y - a.y) / span)}
    return {at.pop(): "+"} if len(at) == 1 else {first: "?"}


def _marks(fp, body_free: bool, model=None) -> dict[str, str]:
    """pad number -> the mark it gets: "1", "K", "+" or "?", or "dot" at the
    marked end of a one-way coil. The LCSC model names the pads of a footprint
    whose own pins have no names."""
    import cpl_render
    import cpl_verify as cv
    numbers = {p.number for p in fp.pads if p.number}
    if len(numbers) < 2 or body_free:
        return {}
    if fp.mark_pad:
        return {fp.mark_pad: "dot"}
    if cv.is_polar(fp, model):
        roles = cv.board_roles(fp, model)
        num, mark = cpl_render.polar_label(roles, fp)
        if mark == "+" and len(numbers) == 2 and _DIODE.match(fp.ref):
            # a diode's own band is its cathode: K, not the other pad's +
            minus = next((n for n, r in roles.items() if r == "-"), None)
            if minus:
                return {minus: "K"}
        if mark != "?":
            return {num: mark}
        if len(numbers) == 2:
            return _two_pad_mark(fp, model, num)
    ball = cv.bga_pin1(fp)
    if ball is not None:
        return {ball.number: "1"}
    # a two-pad part with no polarity goes in either way round
    first = "1" if "1" in numbers else "A1" if "A1" in numbers else None
    return {first: "1"} if first and len(numbers) > 2 else {}


def read_parts(pcb: Path, info: dict[str, dict], cache: Path | None = None
               ) -> tuple[list[dict], object]:
    """-> (parts, board outline). A part: ref, side, cls, value, note, body,
    pads [(polygon, number)], marks. `cache` holds the LCSC models."""
    import sexpdata
    import check_testpoints
    import cpl_verify as cv
    import easyeda
    import geom
    from shapely.geometry import MultiPoint
    from shapely.ops import unary_union

    root = sexpdata.loads(Path(pcb).read_text(encoding="utf-8"))
    fps = cv.tree_footprints(root)
    parts = []
    for f in check_testpoints.read_board(root, {"mask_margin": 0.0},
                                         Path(pcb)):
        ref = f["ref"]
        if not ref or ref.startswith("#"):
            continue
        known = info.get(ref) or {}
        cls = known.get("cls") or "board_feature"
        copper = [p["copper"] for p in f["pads"]]
        body = f["body"]
        if body is None and copper:
            body = MultiPoint([c for g in copper
                               for c in unary_union(g).envelope.exterior.coords]
                              ).envelope
        if body is None or body.is_empty:
            continue
        free = f["is_tp"] or f["is_tc"] or cls == "board_feature"
        fp = fps.get(ref)
        # never fetched here: bom_cpl has just filled the cache
        model = easyeda.get(known["lcsc"], cache, fetch=False) \
            if cache and known.get("lcsc") else None
        parts.append({
            "ref": ref, "side": f["side"], "cls": cls,
            "value": known.get("value", ""), "note": known.get("note", ""),
            "body": body, "free": free,
            "pads": [(p["copper"], p["number"]) for p in f["pads"]],
            "marks": _marks(fp, free, model) if fp else {}})
    return parts, geom.load_board(pcb).outline


# --------------------------------------------------------------- the drawing

def _rings(g):
    for p in getattr(g, "geoms", [g]):
        if p.geom_type == "Polygon":
            yield p.exterior.coords
            for hole in p.interiors:
                yield hole.coords


class Page:
    """One side at a round scale on an A4 page, in page millimetres."""

    def __init__(self, outline, side: str):
        x0, y0, x1, y1 = outline.bounds
        self.page = PAGE if x1 - x0 >= y1 - y0 else PAGE[::-1]
        w, h = self.page
        room_w, room_h = w - 2 * EDGE, h - EDGE - HEAD - FOOT
        s = min(room_w / (x1 - x0), room_h / (y1 - y0), MAX_SCALE)
        self.scale = int(s * 10) / 10 if s >= 1 else s
        self.flip = side == "B"
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.w, self.h = (x1 - x0) * self.scale, (y1 - y0) * self.scale
        self.left = (w - self.w) / 2
        self.top = HEAD + EDGE / 2 + (room_h - self.h) / 2
        self.cols = max(1, min(26, round(self.w / GRID_MM)))
        self.rows = max(1, round(self.h / GRID_MM))

    def xy(self, x: float, y: float) -> tuple[float, float]:
        dx = (self.x1 - x) if self.flip else (x - self.x0)
        return (self.left + dx * self.scale,
                self.top + (y - self.y0) * self.scale)

    def square(self, x: float, y: float) -> str:
        """The grid square a point sits in: a letter across, a number down."""
        px, py = self.xy(x, y)
        c = int((px - self.left) / (self.w / self.cols))
        r = int((py - self.top) / (self.h / self.rows))
        return (f"{chr(65 + min(max(c, 0), self.cols - 1))}"
                f"{min(max(r, 0), self.rows - 1) + 1}")


def _figure(page):
    import matplotlib.pyplot as plt
    w, h = page
    fig = plt.figure(figsize=(w / 25.4, h / 25.4))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(h, 0)
    ax.axis("off")
    return fig, ax


def _shape(ax, pg: Page, g, **kw):
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    verts, codes = [], []
    for ring in _rings(g):
        pts = [pg.xy(*c[:2]) for c in ring]
        verts += pts
        codes += [MPath.MOVETO] + [MPath.LINETO] * (len(pts) - 2) \
            + [MPath.CLOSEPOLY]
    if verts:
        ax.add_patch(PathPatch(MPath(verts, codes), **kw))


def _ref_size(ref: str, w: float, h: float) -> float:
    """The points at which a refdes fits a w by h mm box."""
    return max(MIN_REF, min(MAX_REF, 0.86 * w * MM / (0.62 * len(ref)),
                            0.62 * h * MM))


def _page_box(pg: Page, g) -> tuple[float, float, float, float]:
    a, b = pg.xy(*g.bounds[:2]), pg.xy(*g.bounds[2:])
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]),
            max(a[1], b[1]))


def place_names(parts: list[dict], pg: Page) -> list[tuple]:
    """(ref, x, y, points, turn) for every part of a side. A name goes inside
    its body where it reads at READ_REF there; else beside it, where that
    covers no part, no name and no board edge, or failing that sits on the
    bare middle of one big part; else inside, small."""
    from shapely.geometry import box
    from shapely.strtree import STRtree
    boxes = [_page_box(pg, p["body"]) for p in parts]
    bodies = [box(*b) for b in boxes]
    tree = STRtree(bodies)
    pads = [box(*_page_box(pg, g)) for p in parts for g, _ in p["pads"]]
    pad_tree = STRtree(pads)

    def bare(b, i):
        """b lies on no pad, and on no body but one that holds all of it."""
        over = tree.query(b, "intersects")
        return i not in over and all(bodies[k].contains(b) for k in over) \
            and not len(pad_tree.query(b, "intersects"))
    out, taken = [], []
    board = box(pg.left, pg.top, pg.left + pg.w, pg.top + pg.h)
    order = sorted(range(len(parts)), key=lambda i: natural(parts[i]["ref"]))
    beside = []
    for i in order:
        ref, (x0, y0, x1, y1) = parts[i]["ref"], boxes[i]
        cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
        flat, up = _ref_size(ref, w, h), _ref_size(ref, h, w)
        inside = (ref, cx, cy, max(flat, up), 90 if up > flat else 0)
        if inside[3] >= READ_REF:
            out.append(inside)
            hw, hh = 0.33 * len(ref) * inside[3] / MM, 0.4 * inside[3] / MM
            taken.append(box(cx - hw, cy - hh, cx + hw, cy + hh)
                         if not inside[4] else
                         box(cx - hh, cy - hw, cx + hh, cy + hw))
        else:
            beside.append((i, inside))
    for i, inside in beside:
        ref, (x0, y0, x1, y1) = inside[0], boxes[i]
        cx, cy, w, h = inside[1], inside[2], x1 - x0, y1 - y0
        lw, lh = 0.66 * len(ref) * READ_REF / MM, 0.8 * READ_REF / MM
        spots = []
        for turn, tw, th in ((0, lw, lh), (90, lh, lw)):
            dx, dy = (w + tw) / 2 + REF_GAP, (h + th) / 2 + REF_GAP
            spots += [(turn, tw, th, cx, cy - dy), (turn, tw, th, cx, cy + dy),
                      (turn, tw, th, cx + dx, cy), (turn, tw, th, cx - dx, cy)]
        # along the part first: a name across a small part's end reads as its
        # neighbour's
        if h > w:
            spots = [spots[k] for k in (6, 7, 2, 3, 0, 1, 4, 5)]
        free = []
        for turn, tw, th, x, y in spots:
            b = box(x - tw / 2, y - th / 2, x + tw / 2, y + th / 2)
            if board.contains(b) and bare(b, i) \
                    and not any(b.intersects(t) for t in taken):
                free.append((len(tree.query(b, "intersects")), len(free), b,
                             (ref, x, y, READ_REF, turn)))
        if free:
            _, _, b, spot = min(free, key=lambda f: f[:2])
            taken.append(b)
            out.append(spot)
        else:
            out.append(inside)
    return out


def draw_side(parts: list[dict], outline, side: str, title: str):
    pg = Page(outline, side)
    fig, ax = _figure(pg.page)
    w, h = pg.page
    _shape(ax, pg, outline, fc="white", ec="black", lw=1.1, zorder=1)
    # the grid the table's squares refer to
    for i in range(pg.cols):
        cx = pg.left + (i + 0.5) * pg.w / pg.cols
        ax.text(cx, pg.top - 2.2, chr(65 + i), fontsize=6, color="0.45",
                ha="center", va="center")
        if i:
            x = pg.left + i * pg.w / pg.cols
            ax.plot([x, x], [pg.top, pg.top + pg.h], color="0.88", lw=0.4,
                    zorder=1.5)
    for i in range(pg.rows):
        cy = pg.top + (i + 0.5) * pg.h / pg.rows
        ax.text(pg.left - 2.6, cy, str(i + 1), fontsize=6, color="0.45",
                ha="center", va="center")
        if i:
            y = pg.top + i * pg.h / pg.rows
            ax.plot([pg.left, pg.left + pg.w], [y, y], color="0.88", lw=0.4,
                    zorder=1.5)
    off_refs = {p["ref"]: p["cls"] == "dnp" for p in parts}
    for p in parts:
        if p["side"] != side:
            # only its holes show from here
            continue
        hand, off = p["cls"] in BY_HAND, p["cls"] == "dnp"
        grey = p["free"]
        for g, _ in p["pads"]:
            _shape(ax, pg, g, fc="0.93" if grey else "0.82", ec="none",
                   zorder=2)
        _shape(ax, pg, p["body"], fc="#f6c56b" if hand else "none",
               ec="0.75" if grey else "#b3261e" if off else "black",
               alpha=None, lw=0.35 if grey else 0.6,
               ls=(0, (3, 2)) if off else "-", zorder=2.5 if hand else 3)
        if grey:
            continue
        bx0, by0, bx1, by1 = _page_box(pg, p["body"])
        if off:
            for ys in ((by0, by1), (by1, by0)):
                ax.plot([bx0, bx1], ys, color="#b3261e", lw=0.5, zorder=3)
        for g, number in p["pads"]:
            mark = p["marks"].get(number)
            if not mark:
                continue
            c = pg.xy(g.centroid.x, g.centroid.y)
            gx0, gy0, gx1, gy1 = g.bounds
            small = min(gx1 - gx0, gy1 - gy0) * pg.scale
            if mark in ("1", "dot"):
                ax.plot(*c, "o", color="#1558b0", mec="none", zorder=5,
                        ms=max(1.6, min(3.6, 0.7 * small * MM)))
            else:
                ax.text(*c, mark, color="#1558b0", ha="center",
                        va="center_baseline", fontweight="bold", zorder=5,
                        fontsize=max(MIN_REF, min(8, 0.9 * small * MM)))
    for ref, x, y, size, turn in place_names(
            [p for p in parts if p["side"] == side and not p["free"]], pg):
        ax.text(x, y, ref, fontsize=size, rotation=turn, ha="center",
                va="center" if turn else "center_baseline", zorder=6,
                color="#b3261e" if off_refs.get(ref) else "black",
                bbox={"fc": "white", "ec": "none", "alpha": 0.7, "pad": 0.2})
    ax.text(EDGE, HEAD - 3, title, fontsize=12, fontweight="bold")
    seen = "seen from below, the board turned over" if side == "B" \
        else "seen from above"
    ax.text(w - EDGE, HEAD - 3, f"{SIDE[side].capitalize()} side, {seen}.  "
            f"Scale {pg.scale:.3g}:1", fontsize=8, ha="right")
    _legend(ax, EDGE, h - 7)
    return fig, pg


def _legend(ax, x: float, y: float):
    from matplotlib.patches import Rectangle
    items = [("box", {"fc": "none", "ec": "black"}, "fitted by machine"),
             ("box", {"fc": "#f6c56b", "ec": "black"}, "fitted by hand"),
             ("off", {"fc": "none", "ec": "#b3261e", "ls": (0, (3, 2))},
              "leave off (DNP)"),
             ("dot", None, "pin 1, or the coil's dot"), ("K", None, "cathode"),
             ("+", None, "positive"),
             ("?", None, "polarity not in the footprint")]
    for kind, style, text in items:
        if style:
            ax.add_patch(Rectangle((x, y - 1.6), 5, 3.2, lw=0.6, **style))
            if kind == "off":
                for ys in ((y - 1.6, y + 1.6), (y + 1.6, y - 1.6)):
                    ax.plot([x, x + 5], ys, color="#b3261e", lw=0.5)
            x += 6.2
        elif kind == "dot":
            ax.plot(x + 1, y, "o", color="#1558b0", mec="none", ms=3.6)
            x += 3
        else:
            ax.text(x, y, kind, color="#1558b0", fontsize=8,
                    fontweight="bold", va="center")
            x += 3
        ax.text(x, y, text, fontsize=7, va="center")
        x += 5 + 1.25 * len(text)


COLUMNS = (("Part", 0, 14), ("Side", 28, 8), ("Square", 44, 6),
           ("How", 60, 16), ("Value", 88, 38), ("Note", 150, 86))


def table_rows(parts: list[dict], pages: dict[str, Page]) -> list[list[str]]:
    """One row per listed part, by how it is fitted and then by refdes."""
    rows = []
    for p in sorted((p for p in parts if p["cls"] in LISTED),
                    key=lambda p: (LISTED.index(p["cls"]), natural(p["ref"]))):
        c = p["body"].centroid
        rows.append([p["ref"], SIDE[p["side"]],
                     pages[p["side"]].square(c.x, c.y), HOW[p["cls"]],
                     p["value"], p["note"]])
    return rows


def draw_table(rows: list[list[str]], title: str):
    """The pages that list what isn't machine-fitted SMT."""
    lines = []          # (cells, first line of its row)
    for row in rows:
        cells = [textwrap.wrap(t, COLUMNS[i][2]) or [""]
                 for i, t in enumerate(row)]
        for k in range(max(len(c) for c in cells)):
            lines.append(([c[k] if k < len(c) else "" for c in cells],
                          k == 0))
    figs = []
    for start in range(0, len(lines), ROWS_PER_PAGE):
        fig, ax = _figure(PAGE)
        ax.text(EDGE, HEAD - 3, f"{title}: by hand, through-hole and left off",
                fontsize=12, fontweight="bold")
        y = HEAD + 6
        for name, x, _ in COLUMNS:
            ax.text(EDGE + x, y, name, fontsize=8, fontweight="bold")
        for cells, first in lines[start:start + ROWS_PER_PAGE]:
            y += 5
            if first:
                ax.plot([EDGE, PAGE[0] - EDGE], [y - 3.6] * 2, color="0.8",
                        lw=0.4)
            for (_, x, _), text in zip(COLUMNS, cells):
                ax.text(EDGE + x, y, text, fontsize=8, parse_math=False)
        figs.append(fig)
    return figs


def write(pcb: Path, info: dict[str, dict], pdf: Path,
          cache: Path | None = None) -> dict:
    """Draw the board into `pdf`. info: refdes -> {cls, value, lcsc, note}."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    parts, outline = read_parts(pcb, info, cache)
    if outline is None or outline.is_empty:
        raise ValueError(f"{Path(pcb).name} has no closed outline on "
                         f"Edge.Cuts to draw the parts in")
    named = [p for p in parts if not p["free"]]
    sides = [s for s in ("F", "B") if any(p["side"] == s for p in named)] \
        or ["F"]
    title = f"{Path(pcb).stem} assembly"
    pdf = Path(pdf)
    pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp = pdf.with_name(pdf.name + ".tmp")
    try:
        with matplotlib.rc_context({"pdf.fonttype": 42,
                                    "font.family": "DejaVu Sans"}):
            with PdfPages(tmp, metadata={
                    "Title": title, "Creator": "assembly_drawing.py",
                    "Keywords": f"{DIGEST_KEY}={board_digest(pcb)}",
                    "CreationDate": None}) as out:
                pages = {}
                for side in sides:
                    fig, pages[side] = draw_side(parts, outline, side, title)
                    out.savefig(fig)
                    plt.close(fig)
                rows = table_rows(parts, pages)
                for fig in draw_table(rows, title):
                    out.savefig(fig)
                    plt.close(fig)
                n_pages = out.get_pagecount()
        tmp.replace(pdf)
    finally:
        tmp.unlink(missing_ok=True)
    counts: dict[str, int] = {}
    for p in named:
        counts[p["cls"]] = counts.get(p["cls"], 0) + 1

    def refs(want):
        return sorted((p["ref"] for p in named if want(p)), key=natural)
    return {"path": str(pdf), "pages": n_pages, "sides": sides,
            "counts": counts,
            "by_hand": refs(lambda p: p["cls"] in BY_HAND),
            "dnp": refs(lambda p: p["cls"] == "dnp"),
            "polarity_unknown": refs(lambda p: "?" in p["marks"].values())}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="assembly_drawing.py",
        description="draw a board's assembly drawing as a PDF")
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--bom-full", help="BOM-full.csv with the assembly "
                    "classes (default: fab/BOM-full.csv of the workspace)")
    ap.add_argument("--pdf", help="the drawing (default: beside BOM-full.csv "
                    "as <board>_assembly.pdf)")
    ap.add_argument("--easyeda-cache", help="LCSC footprint models, for the "
                    "polarity of a part whose pins have no names (default: "
                    "bom_cpl.py's)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    try:
        pcb = Path(args.pcb)
        bom = Path(args.bom_full) if args.bom_full \
            else pcb.resolve().parent.parent / "fab" / "BOM-full.csv"
        if not bom.is_file():
            raise FileNotFoundError(f"{bom}: run bom_cpl.py first, or name "
                                    f"the parts list with --bom-full")
        pdf = Path(args.pdf) if args.pdf \
            else bom.parent / f"{pcb.stem}_assembly.pdf"
        import cpl_verify
        cache = Path(args.easyeda_cache) if args.easyeda_cache \
            else cpl_verify.default_cache(bom.resolve().parent.parent
                                          / "parts" / "parts.json")
        rep = {"script": "assembly_drawing", "status": "pass",
               "input": str(pcb), **write(pcb, read_bom_full(bom), pdf, cache)}
        code = 0
    except Exception as exc:  # noqa: BLE001 (SPEC: any error -> exit 2)
        rep = {"script": "assembly_drawing", "status": "error",
               "error": f"{type(exc).__name__}: {exc}",
               "trace": traceback.format_exc(limit=3)}
        code = 2
    text = json.dumps(rep, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        print(text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
