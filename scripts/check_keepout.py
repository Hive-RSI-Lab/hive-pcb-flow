"""check_keepout - a declared copper keep-out is drawn on the board and holds
no copper.

constraints["placement"]["keepouts"] only steers placement. keepout_gen draws
the entries that say "copper": true as KiCad rule areas; an entry that says
"antenna" or "no copper" in words and leaves the flag out is never drawn, no
router or DRC knows of it, and the pour goes straight over it. check_antenna
judges the antenna area from the module's datasheet, not the area the board
declared.

An entry is a copper keep-out when its "copper" is true (or a dict naming
what is kept out), or when it has no "copper" key and its reason or name says
antenna or no copper. "copper": false says the area is about parts only.
"any layer" in the words means every copper layer; otherwise "side" and
"layers" say which, as keepout_gen reads them. The area is cut to the board:
a keep-out over a notch or past the edge has nothing to hold.

Per kept-out kind (tracks, vias, pours) and layer:
  keepout_uncovered (warning)  the rule areas that forbid the kind, a
      footprint's own included, leave more than 0.01 mm2 of the area open,
      or a track, via or zone fill lies in more than 0.01 mm2 of it. Pads
      are not counted: the module's own may sit at the edge.
One finding per entry, with uncovered_mm2 and copper_inside per layer.

A pluggable connector (SFP, QSFP-DD, OSFP) is judged unasked, against the areas
its standard keeps copper out of (lib/connkeep.py, trace_keepouts in
reference/connector_mating.yaml), unless placement.connector_keepouts is false:
  keepout_uncovered (warning)  one per connector: an area isn't drawn, copper
      lies in it (ground may, where the standard lets it), or the board's
      .kicad_dru lacks the aiee_connector_keepout rule that holds other nets
      out of the areas ground may enter.
  keepout_unread (warning)  a cage or pluggable connector whose standard has
      no row, or whose pegs and pad 1 don't fit its row: nobody has checked
      what may run under it.

Contract (SPEC section 6):
  check_keepout.py --pcb B.kicad_pcb [--constraints c.json] [--out r.json]
  exit 0 = pass, 1 = findings, 2 = error. nothing_to_judge when no entry is a
  copper keep-out and no connector is a pluggable. Reads the board and its
  .kicad_dru only (unfilled zones: a scratch refill).

Parent: keep-out geometry rule on copper layers
Domains: layout, rf
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

from shapely.geometry import Polygon, box  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

import checklib  # noqa: E402
import connkeep  # noqa: E402
import geom  # noqa: E402
import keepout_gen  # noqa: E402

SCRIPT = "check_keepout"
AREA_TOL = 0.01          # mm2 left open, or of copper inside, that counts
FLAG = {"tracks": "tracks", "vias": "vias", "pours": "copperpour"}
# "bare copper island" and "10 mm from copper" are not a ban on copper, and "no
# copper cutout prevents it" (a heatsink land that is copper) is not one either
WORDS = re.compile(r"\bantennas?\b|\bno (?:\w+ (?:or|and) )?copper\b"
                   r"(?!\s+(?:cut-?\s?outs?|voids?|reliefs?|slots?)\b)", re.I)
EVERY_LAYER = re.compile(r"\b(?:any|all|every|both|either) (?:copper )?"
                         r"layers?\b", re.I)


def words_of(entry: dict) -> str:
    text = f"{entry.get('name') or ''} {entry.get('reason') or ''}"
    return " ".join(text.replace("_", " ").split())


def copper_entries(constraints: dict, copper_layers: list[str]) -> list[dict]:
    """The placement keepouts that keep copper out, as keepout_gen areas plus
    index and declared (False: only the words say so) (pure)."""
    keeps = ((constraints.get("placement") or {}).get("keepouts") or [])
    out = []
    for i, k in enumerate(keeps):
        if not isinstance(k, dict):
            continue
        declared = bool(k.get("copper"))
        if not declared:
            text = words_of(k)
            if k.get("copper") is not None or not WORDS.search(text):
                continue
            k = dict(k, copper=True)
            if EVERY_LAYER.search(text) and not k.get("layers"):
                k["side"] = "both"
        (area,) = keepout_gen.plan_areas(
            {"placement": {"keepouts": [k]}}, copper_layers)
        out.append(dict(area, index=i, declared=declared))
    return out


def board_region(faces: list):
    """The largest Edge.Cuts face less the windows in it; None without one."""
    if not faces or faces[0].is_empty:
        return None
    return faces[0].difference(
        unary_union([f for f in faces[1:] if f.within(faces[0])]))


def _over(shapes, region) -> int:
    return sum(1 for s in shapes if s.intersection(region).area > AREA_TOL)


def judge(bg, area: dict, region) -> tuple[dict, dict]:
    """({layer: mm2 no rule area covers}, {layer: {kind: copper inside}}),
    both only where something is wrong. Tracks and vias are counted, a pour
    is its mm2."""
    rule_areas = list(bg.rule_areas) + list(bg.footprint_rule_areas)
    uncovered, inside = {}, {}
    for layer in area["layers"]:
        open_mm2, found = 0.0, {}
        for kind in keepout_gen.KEPT:
            if not area[kind]:
                continue
            cover = unary_union([
                ra["outline"].buffer(0) for ra in rule_areas
                if layer in ra["layers"] and (ra.get("flags") or {}).get(
                    FLAG[kind]) == "not_allowed"])
            open_mm2 = max(open_mm2, region.difference(cover).area)
            if kind == "tracks":
                n = _over((t.poly for t in bg.tracks_of(layer=layer)), region)
            elif kind == "vias":
                n = _over((v.poly for v in bg.vias_of(layer=layer)), region)
            else:
                n = round(unary_union([
                    z.fill_on(layer).intersection(region)
                    for z in bg.zones_of(layer=layer)]).area, 3)
                n = n if n > AREA_TOL else 0
            if n:
                found[kind] = n
        if open_mm2 > AREA_TOL:
            uncovered[layer] = round(open_mm2, 3)
        if found:
            inside[layer] = found
    return uncovered, inside


def _message(area: dict, uncovered: dict, inside: dict, mm2: float) -> str:
    why = " ".join(str(area["reason"] or area["name"]).split())
    why = why if len(why) <= 80 else why[:77].rstrip() + "..."
    says = [f"copper keep-out placement.keepouts[{area['index']}] "
            f"({why}), {mm2:.1f} mm2 on the board:"]
    if uncovered:
        kept = [k for k in keepout_gen.KEPT if area[k]]
        what = ("copper" if len(kept) == len(keepout_gen.KEPT)
                else " and ".join(kept))
        says.append(f"no rule area forbids {what} on " + ", ".join(
            f"{la} ({a:.2f} mm2 open)" for la, a in uncovered.items()) + ".")
    if inside:
        def one(kind, n):
            return f"{n:.2f} mm2 of pour" if kind == "pours" else \
                f"{n} {kind if n > 1 else kind[:-1]}"
        says.append("It holds " + "; ".join(
            f"{la}: " + ", ".join(one(k, n) for k, n in f.items())
            for la, f in inside.items()) + ".")
    if not area["declared"]:
        says.append('Add "copper": true to the entry (or "copper": false if '
                    "it is about parts only)" +
                    (", run keepout_gen and refill." if uncovered else "."))
    elif uncovered:
        says.append("Run keepout_gen, then refill the zones.")
    if not uncovered or any(set(f) - {"pours"} for f in inside.values()):
        says.append("Move the copper out, or correct the declared area.")
    return " ".join(says)


def check(bg, constraints: dict) -> tuple[list[dict], list[dict]]:
    """(violations, one row per copper keep-out judged)."""
    viols, rows = [], []
    board = board_region(bg.outline_faces)
    for area in copper_entries(constraints, bg.copper_layers):
        shape = (box(*area["rect"]) if "rect" in area
                 else Polygon(area["poly"]).buffer(0))
        region = shape if board is None else shape.intersection(board)
        row = {"index": area["index"], "reason": area["reason"],
               "declared": area["declared"], "layers": area["layers"],
               "on_board_mm2": round(region.area, 3)}
        rows.append(row)
        if region.area <= AREA_TOL:
            continue
        uncovered, inside = judge(bg, area, region)
        row.update(uncovered_mm2=uncovered, copper_inside=inside)
        if uncovered or inside:
            at = region.representative_point()
            viols.append(checklib.violation(
                "keepout_uncovered", "warning", (at.x, at.y),
                next(la for la in area["layers"]
                     if la in uncovered or la in inside), None, [],
                _message(area, uncovered, inside, region.area), SCRIPT,
                kind="keepout_uncovered", keepout=area["index"],
                declared=area["declared"],
                uncovered_mm2=uncovered, copper_inside=inside))
    return viols, rows


def _ground_area(bg, area: dict, region, allowed: set) -> tuple[dict, dict]:
    """judge() for an area ground may enter: drawn is a rule area of
    keepout_gen's or one that bars tracks, inside is copper of other nets."""
    layer = area["layers"][0]
    cover = unary_union([
        ra["outline"].buffer(0)
        for ra in list(bg.rule_areas) + list(bg.footprint_rule_areas)
        if layer in ra["layers"] and (
            str(ra.get("name") or "").startswith(connkeep.GROUND)
            or (ra.get("flags") or {}).get("tracks") == "not_allowed")])
    gap = region.difference(cover).area
    other = {
        "tracks": _over((t.poly for t in bg.tracks_of(layer=layer)
                         if t.net not in allowed), region),
        "vias": _over((v.poly for v in bg.vias_of(layer=layer)
                       if v.net not in allowed), region),
        "pours": round(unary_union([
            z.fill_on(layer).intersection(region)
            for z in bg.zones_of(layer=layer) if z.net not in allowed]).area, 3)}
    found = {k: n for k, n in other.items()
             if n > (AREA_TOL if k == "pours" else 0)}
    return ({layer: round(gap, 3)} if gap > AREA_TOL else {},
            {layer: found} if found else {})


def check_connectors(bg, constraints: dict,
                     dru_text: str) -> tuple[list[dict], list[dict]]:
    """(violations, one row per pluggable connector judged)."""
    if not (constraints.get("placement") or {}).get("connector_keepouts", True):
        return [], []
    planned = connkeep.plan(bg)
    allowed = connkeep.let_in(bg, planned)
    board = board_region(bg.outline_faces)
    has_rule = f'(rule "{connkeep.RULE}"' in dru_text \
        or f"(rule {connkeep.RULE}" in dru_text
    viols, rows = [], []
    for c in planned["connectors"]:
        row = dict(c)
        rows.append(row)
        if "covered_by" in c:
            continue
        areas = [a for a in connkeep.rule_areas(planned)
                 if a["ref"] == c["ref"]]
        open_, inside, at, ground = [], {}, None, False
        for a in areas:
            shape = Polygon(a["poly"]).buffer(0)
            region = shape if board is None else shape.intersection(board)
            if region.area <= AREA_TOL:
                continue
            soft = a["name"].startswith(connkeep.GROUND)
            ground |= soft
            bare, found = (_ground_area(bg, a, region, allowed) if soft
                           else judge(bg, a, region))
            label = a["area"]
            if bare:
                open_.append(label)
            if found:
                inside[label] = next(iter(found.values()))
            if (bare or found) and at is None:
                at = region.representative_point()
        no_rule = ground and not has_rule
        row.update(areas=len(areas), not_drawn=open_, copper_inside=inside,
                   rule_missing=no_rule)
        if not (open_ or inside or no_rule):
            continue
        says = [f"{c['ref']} ({c['family']}): its standard keeps copper out of "
                f"{len(areas)} areas on {c['side']} ({c['source']})."]
        if open_:
            says.append(f"Not drawn on the board: {', '.join(open_)}.")
        if inside:
            says.append("Copper lies in " + "; ".join(
                f"{k}: " + ", ".join(
                    f"{n:.2f} mm2 of pour" if kind == "pours" else
                    f"{n} {kind if n > 1 else kind[:-1]}"
                    for kind, n in f.items())
                for k, f in inside.items()) + ".")
        if no_rule:
            says.append(f"The .kicad_dru has no {connkeep.RULE} rule, so DRC "
                        "won't see other nets there.")
        if open_ or no_rule:
            says.append("Run " + " and ".join(
                (["keepout_gen"] if open_ else [])
                + (["rules_gen"] if no_rule else []))
                + ", then refill the zones.")
        if inside:
            says.append("Move that copper out.")
        if at is None:
            at = Polygon(next(a["poly"] for a in areas)).representative_point()
        viols.append(checklib.violation(
            "keepout_uncovered", "warning", (at.x, at.y), c["side"], None,
            [c["ref"]], " ".join(says), SCRIPT, kind="keepout_uncovered",
            connector=c["ref"], not_drawn=open_, copper_inside=inside,
            rule_missing=no_rule))
    for u in planned["unread"]:
        rows.append({"ref": u["ref"], "unread": u["why"]})
        viols.append(checklib.violation(
            "keepout_unread", "warning", u["at"], u["side"], None, [u["ref"]],
            f"{u['ref']} ({u['footprint']}) is a pluggable connector or its "
            f"cage, and {u['why']}, so nothing has checked which traces may "
            "run under it. Read the host-board drawing in its standard: add a "
            "trace_keepouts row to reference/connector_mating.yaml, or draw "
            "the areas in placement.keepouts and set "
            "placement.connector_keepouts to false.", SCRIPT,
            kind="keepout_unread", connector=u["ref"]))
    return viols, rows


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints",
                    help="constraints.json (default: the board's own)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    path = args.constraints or checklib.find_constraints(pcb)
    cons = checklib.load_json(path, "constraints") if path else {}
    bg, fill = geom.fresh_board(pcb)
    viols, rows = check(bg, cons)
    dru = pcb.with_suffix(".kicad_dru")
    more, connectors = check_connectors(
        bg, cons, dru.read_text(encoding="utf-8") if dru.is_file() else "")
    viols += more
    on = [r for r in rows if r["on_board_mm2"] > AREA_TOL] or connectors
    facts = checklib.zone_fill_facts(viols, fill) if on else {}
    if connectors:
        facts["connectors"] = connectors
    why = None if on else (
        "every copper keep-out in placement.keepouts lies off the board"
        if rows else "no placement.keepouts entry keeps copper out and no "
        "connector is a pluggable module's")
    return checklib.report(SCRIPT, pcb, viols, checked=rows,
                           nothing_to_judge=why, **facts), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
