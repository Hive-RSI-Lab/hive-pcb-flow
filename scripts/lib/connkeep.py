"""connkeep - the copper keep-outs a pluggable connector's standard draws on
the host board (#2154).

An SFP, QSFP-DD or OSFP cage lies on the board, and its standard hatches the
areas under it where no trace may go: the cage's metal floor and its spring
legs rest there, and a trace under them shorts to chassis once the solder mask
wears through. The areas are in the standard's drawing, not in the footprint.

reference/connector_mating.yaml `trace_keepouts` holds them, a row per family:

  family      the row's name
  match       footprint-name regex (after "lib:", case-insensitive)
  pegs_mm     centre distance of the connector's two alignment pegs (its
              unplated holes)
  pad1        where pad 1 (or A1) is, in the frame below
  source      the standard, revision, figure and page
  areas       [{name, rect: [x0, y0, x1, y1], ground: true|false}]; empty when
              the drawing was read and bars nothing beyond the pads

Frame: mm, KiCad's y down. The origin is midway between the two pegs, x runs
along them, +y towards the module's mouth, seen from the side the connector is
on. A footprint can be drawn at any origin and turned any way, so the frame is
found from the pegs and pad 1, never from the footprint's own origin.

`ground: true` lets ground copper in, and the net of the connector's own legs
there; false bars all copper. Pads are never counted. An area is on the outer
copper layer the connector sits on.

A connector is unread, which check_keepout reports, when no row knows it
(`trace_keepouts_unread` names pluggable families with no row) or when its
pegs and pad 1 fit no row it matches. A cage soldered over a connector that is
a footprint of its own has no pegs: that connector's row covers it.
"""
from __future__ import annotations

import math
import re
import sys
from functools import lru_cache
from pathlib import Path

import yaml
from shapely.geometry import MultiPoint, Point, Polygon

import checklib

TABLE = Path(__file__).resolve().parents[2] / "reference" / "connector_mating.yaml"
CONNECTOR_REF = re.compile(r"^(J|P|CN|CON)\d+$")
PREFIX = "aiee_keepout__conn"
STRICT = f"{PREFIX}_"            # no track, via or pour
GROUND = f"{PREFIX}gnd_"         # ground may go in: only the DRU rule bars
RULE = "aiee_connector_keepout"  # rules_gen's rule for the GROUND areas
PEG_TOL = 0.15
PAD1_TOL = 0.6
MIN_PADS = 4                     # fewer is a logo or a label, not a connector


@lru_cache(maxsize=1)
def load_table(path: str = str(TABLE)) -> dict:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    rows = []
    for r in doc.get("trace_keepouts") or []:
        for a in r["areas"]:
            x0, y0, x1, y1 = a["rect"]
            if not (x0 < x1 and y0 < y1) or not isinstance(a["ground"], bool):
                raise checklib.CheckError(
                    f"{path}: trace_keepouts {r['family']} area {a['name']}: "
                    "rect is [x0, y0, x1, y1] and ground true or false")
        rows.append(dict(r, re=re.compile(r["match"], re.I)))
    unread = doc.get("trace_keepouts_unread")
    return {"rows": rows, "unread": re.compile(unread, re.I) if unread
            else None}


def _frames(pegs: list, dist: float, back: bool):
    """Both ways round of every peg pair `dist` apart: (origin, x unit,
    y unit)."""
    for i, a in enumerate(pegs):
        for b in pegs[i + 1:]:
            dx, dy = b[0] - a[0], b[1] - a[1]
            d = math.hypot(dx, dy)
            if abs(d - dist) > PEG_TOL:
                continue
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            for s in (1, -1):
                u = (s * dx / d, s * dy / d)
                # seen from the back the board is mirrored
                v = (u[1], -u[0]) if back else (-u[1], u[0])
                yield mid, u, v


def _place(rect, frame) -> list[list[float]]:
    (ox, oy), u, v = frame
    x0, y0, x1, y1 = rect
    return [[round(ox + x * u[0] + y * v[0], 4),
             round(oy + x * u[1] + y * v[1], 4)]
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


def _named(ref: str, fp: dict, table: dict) -> tuple[list, bool]:
    """(rows the part's names fit, whether it is a pluggable at all)."""
    texts = [str(fp.get("lib") or "").split(":", 1)[-1]]
    if CONNECTOR_REF.match(ref):
        texts.append(str(fp.get("value") or ""))
    if table["unread"] and any(table["unread"].search(t) for t in texts):
        return [], True
    rows = [r for r in table["rows"] if any(r["re"].search(t) for t in texts)]
    # a shield can (its ref is no connector's) is a cage too, but no pluggable
    return rows, bool(rows) or (bool(CONNECTOR_REF.match(ref)) and any(
        "cage" in t.lower() for t in texts))


def plan(bg, table: dict | None = None) -> dict:
    """{"areas": [{name, area, ref, family, layers, ground, poly, source}],
    "connectors": [{ref, family, side, source} or {ref, covered_by}],
    "unread": [{ref, footprint, why, at, side}],
    "own_nets": nets of pluggable parts' pads inside a ground area}."""
    table = table or load_table()
    pads: dict[str, list] = {}
    for p in bg.pads_of():
        pads.setdefault(p.ref, []).append(p)
    pegs: dict[str, list] = {}
    for p in bg.npth:
        pegs.setdefault(p.ref, []).append(p.center)
    front, back = bg.copper_layers[0], bg.copper_layers[-1]
    out = {"areas": [], "connectors": [], "unread": [], "own_nets": set()}
    placed, waiting, pluggable = [], [], []
    for ref, fp in sorted(bg.footprints.items()):
        rows, known = _named(ref, fp, table)
        mine = pads.get(ref, [])
        if not known or len(mine) < MIN_PADS:
            continue
        pluggable.append(ref)
        # an SMD connector's pads say its side; a press-fit cage's don't
        smd = [p for p in mine if not p.drill]
        sides = {back} if smd and all(p.layers == (back,) for p in smd) else \
            {front} if smd else {front, back}
        layer = back if sides == {back} else front
        ones = [p.center for p in mine if p.number in ("1", "A1")]
        hit = None
        for row in rows:
            for fr in _frames(pegs.get(ref, []), row["pegs_mm"],
                              layer == back):
                x, y = _place([*row["pad1"], *row["pad1"]], fr)[0]
                off = min((math.dist((x, y), c) for c in ones),
                          default=math.inf)
                if off <= PAD1_TOL and (hit is None or off < hit[0]):
                    hit = (off, row, fr)
        if hit is None:
            waiting.append((ref, fp, rows, sides, mine))
            continue
        _, row, fr = hit
        placed.append((ref, row["family"], layer, fr[0]))
        tag = re.sub(r"[^A-Za-z0-9]+", "_", ref)
        out["connectors"].append({"ref": ref, "family": row["family"],
                                  "side": layer, "source": row["source"]})
        for a in row["areas"]:
            out["areas"].append({
                "name": f"{GROUND if a['ground'] else STRICT}{tag}_{a['name']}",
                "area": a["name"], "ref": ref, "family": row["family"],
                "layers": [layer],
                "ground": a["ground"], "source": row["source"],
                "poly": _place(a["rect"], fr)})
    for ref, fp, rows, sides, mine in waiting:
        hull = MultiPoint([p.center for p in mine]).minimum_rotated_rectangle
        names = {r["family"] for r in rows}
        over = [c for c, fam, layer, mid in placed if fam in names
                and layer in sides and hull.covers(Point(mid))]
        if over and not pegs.get(ref):
            out["connectors"].append({"ref": ref, "covered_by": over})
            continue
        out["unread"].append({
            "ref": ref, "footprint": fp.get("lib"), "at": hull.centroid.coords[0],
            "side": sorted(sides)[-1],
            "why": ("its pegs and pad 1 are not where the "
                    f"{'/'.join(sorted(names))} drawing has them" if names
                    else "no trace_keepouts row for this connector")})
    for a in out["areas"]:
        if a["ground"]:
            shape = Polygon(a["poly"])
            out["own_nets"] |= {
                p.net for r in pluggable for p in pads[r]
                if p.net and p.on(a["layers"][0]) and p.poly.intersects(shape)}
    return out


def rule_areas(planned: dict) -> list[dict]:
    """The planned areas as set_rule_areas entries."""
    return [{"name": a["name"], "layers": a["layers"], "poly": a["poly"],
             "ref": a["ref"], "area": a["area"], "reason": f"{a['ref']}: {a['source']}",
             **{k: not a["ground"] for k in ("tracks", "vias", "pours")}}
            for a in planned["areas"]]


def let_in(bg, planned: dict | None = None) -> set[str]:
    """The nets that may run through a ground area: the board's grounds and
    the cage legs' own net."""
    scripts = str(Path(__file__).resolve().parents[1])
    if scripts not in sys.path:
        sys.path.append(scripts)
    from check_ratings import is_ground
    planned = planned or plan(bg)
    return {n for n in bg.nets if is_ground(n)} | planned["own_nets"]


def drawn(bg) -> list[dict]:
    """The ground areas drawn on the board, as its rule areas."""
    return [ra for ra in bg.rule_areas
            if str(ra.get("name") or "").startswith(GROUND)
            and not ra["outline"].is_empty]


def barred(bg, net: str | None) -> list[dict]:
    """The drawn ground areas `net` may not enter: a router holds its tracks
    and vias out of them, as the board file's flags alone don't say so."""
    areas = drawn(bg)
    if not areas:
        return []
    if "_connkeep_let_in" not in bg.__dict__:
        bg.__dict__["_connkeep_let_in"] = let_in(bg)
    return [] if net in bg.__dict__["_connkeep_let_in"] else areas
