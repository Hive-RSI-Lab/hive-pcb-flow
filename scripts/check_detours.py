"""Traces that take the long way round: each net's track against its shortest route.

DRC, check_route_style and the gates pass a net that runs across the board and
back to join two pads 20 mm apart. route_quality scores it, but a score nobody
reads stops nothing: a network switch passed every gate with 79 mm of track on
a net that needed 22 mm. This check fails it.

A net is judged when its tracks carry it (at least two pads, tracks over half
the shortest route). Its track length is held to the shortest 45-degree tree
over its pads; a member of a matched set (a pair, a length_match or
length_groups group) is held to the set's longest member, so tuning to length
is not a detour. On a net with zones the tree runs over the pads and the zone
pieces, and neither track inside its own zone nor a run under WARN_MM outside
it (a pad's tie to its plane) counts: a zone on one pad changes little, and
only zones that reach every pad take the net out. A pad is joined to a zone on
its own layer, or through a via or a tie to one: a surface pad over a plane on
another layer isn't, and its way to the plane ends at the plane's nearest via
or pad. Each net of two pads or more that is not judged is listed
in `unjudged` with the reason.

  - error    over FAIL_RATIO times the shortest route AND FAIL_MM or more
             longer than it
  - warning  over FAIL_RATIO and WARN_MM or more, or over WARN_RATIO and
             FAIL_MM or more
  - a power net past the error limits is a warning, and every long one is
    listed in the report's `rails_long`: a rail's second path in parallel adds
    length on purpose. One with half its pads joined to one plane is only
    listed: its tracks run beside a plane that already carries it. A small
    pour on each pad is no plane. A net is power when
    constraints or its `Pwr_` netclass say so, when its whole name is a rail's
    (`+3V3`, `VDD_IO`, not `SDIO_3V3_D0` or `VBUS_DET`), or when it feeds two
    chip supply pins (`VDD`, `VCCIO`, `GND`; a regulator's `VOUT` or an
    amplifier's `VIN` doesn't count)

A net that is long on purpose (a printed heater, a test coupon, a tamper loop,
a line that must go round a shield) is declared in constraints.json, with why:

  "detours_ok": [{"net": "/monitor/LOOP*", "max_mm": 320,
                  "reason": "open-circuit loop round the flex"}]

`net` is a net name or a glob with at least two letters or digits of its own;
`max_mm` is the longest track the entry allows, and past it the net is an
error. Where entries overlap the lowest `max_mm` holds. A declared net is
listed in the report's `declared`; an entry that matches no net on the board,
or no net that is long, is a warning (stale). route_improve leaves declared
nets as routed.

Output: SPEC section 6. kind: trace_detour (net, `length_mm`, `ideal_mm`,
`ratio`), pos: the piece of track farthest from the net's own pads;
detour_entry_stale. Remediation: reference/remediations/trace_detour.md.
Exit: 0 pass, 1 violations, 2 cannot judge (a missing board, a KiCad 5
file, a bad entry).

CLI: --pcb board.kicad_pcb [--constraints c.json] [--out F]
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

from shapely.geometry import MultiPoint, Point, Polygon
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
import route_quality as rq  # noqa: E402
from check_length_groups import match_nets  # noqa: E402
from checklib import CheckError, violation  # noqa: E402

SCRIPT = "check_detours"
KIND = "trace_detour"
STALE = "detour_entry_stale"
FAIL_RATIO = 2.0
FAIL_MM = 20.0
WARN_RATIO = 1.5
WARN_MM = 10.0
ENTRY_KEYS = {"net", "reason", "max_mm", "note", "notes"}
# One word of a rail's name: a voltage (3V3, 12V, 1V8A), a supply (VDD, VBUS,
# AVCC, VDDIO), a ground. Every word of the name has to be one of these or a
# word that only says which rail it is.
RAIL_WORD = re.compile(
    r"[+-]?P?\d+V\d*[A-Z]?|[+-]\d+(\.\d+)?V?|\d+\.\d+V|"
    r"[+-]?[ADP]?V(CC|DD|DC|SS|EE|PP|BUS|BAT|SYS|IN|OUT|MOT|PWR|STOR|AA)"
    r"(IO|A|D|L|H|Q|PLL|REG|CORE)?\d*|"
    r"[ACDPS]?V?GND[A-Z]?\d*|VBATT|PWR|BATT?|EARTH|CHASSIS")
WHICH_WORD = re.compile(
    r"\d*|[A-F]|IO|IN|OUT|SW|RAW|FILT|FUSED?|MAIN|SYS|EXT|INT|USB|MCU|FPGA|RF|"
    r"ANA|DIG|PLL|CORE|AUX|BUCK|BOOST|LDO|STBY|ISO|PRI|SEC|HV|LV|ETH|PHY|DDR")
POWER_PIN = {"power_in", "power_out"}
# A pin a chip is fed or grounded by, whatever type its symbol gives it. Not
# VIN and VOUT: a DAC's VOUT to an amplifier's VIN is a signal.
FEED_PIN = re.compile(r"[ADP]?V(CC|DD|SS|BUS)[A-Z]*\d*|[ADP]?GND[A-Z]?\d*")


def grade(length: float, ideal: float) -> str | None:
    """error, warning or None for a track of this length."""
    waste, ratio = length - ideal, length / ideal
    if ratio > FAIL_RATIO and waste >= FAIL_MM:
        return "error"
    if (ratio > FAIL_RATIO and waste >= WARN_MM) or \
            (ratio > WARN_RATIO and waste >= FAIL_MM):
        return "warning"
    return None


def _rail_name(name: str) -> bool:
    words = [w for w in re.split(r"[_.\s]+", name.rsplit("/", 1)[-1].upper())
             if w]
    return any(RAIL_WORD.fullmatch(w) for w in words) and all(
        RAIL_WORD.fullmatch(w) or WHICH_WORD.fullmatch(w) for w in words)


def is_rail(bg, net: str, net_class: str) -> bool:
    """A power net: declared, named as a rail and nothing else, an unnamed net
    (KiCad's `Net-(U1-VDDA)`) on a supply pin with a rail's name, or a net of
    any name that feeds two chip pins or more (`P_1V2_FPGA`)."""
    if net_class == "power" or _rail_name(net):
        return True
    pins = [(p.pintype, re.sub(r"\[\d+\]", "", p.pinfunction or "").upper())
            for p in bg.pads_of(net=net)]
    if net.rsplit("/", 1)[-1].startswith("Net-(") and any(
            kind in POWER_PIN and _rail_name(pin) for kind, pin in pins):
        return True
    return sum(kind in POWER_PIN and _rail_name(pin)
               or bool(FEED_PIN.fullmatch(pin.split("_")[0]))
               for kind, pin in pins) >= 2


def _too_wide(pattern: str) -> bool:
    """A glob with under two letters or digits of its own takes in nets
    nobody looked at (`*`, `[!~]*`, `*[A-Z]*`)."""
    if not re.search(r"[*?\[]", pattern):
        return False
    own = re.sub(r"\[!?\]?[^\]]*\]", "", pattern)
    return sum(ch.isalnum() for ch in own) < 2


def _named(pattern: str, nets) -> list[str]:
    """The nets a `net` covers: the net of that very name (`D[0]`), or the
    glob's matches."""
    exact = [n for n in nets if n and n in (pattern, "/" + pattern)]
    return exact or match_nets(pattern, nets)[0]


def entries(constraints: dict | None, nets=()) -> list[dict]:
    """constraints detours_ok, each entry validated: an entry that gives no
    reason or no limit, or that carries a key this check does not read,
    excuses nothing."""
    rows = (constraints or {}).get("detours_ok")
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise CheckError("constraints detours_ok is not a list")
    for i, e in enumerate(rows):
        where = f"constraints detours_ok[{i}]"
        if not isinstance(e, dict):
            raise CheckError(f"{where} is not an object")
        for key in ("net", "reason"):
            if not isinstance(e.get(key), str) or not e[key].strip():
                raise CheckError(f"{where} needs a {key}")
        if e["net"] not in nets and _too_wide(e["net"]):
            raise CheckError(f"{where}: net {e['net']!r} names too many nets: "
                             f"give at least two letters or digits of the name")
        cap = e.get("max_mm")
        if isinstance(cap, bool) or not isinstance(cap, (int, float)) or \
                not 0 < cap < math.inf:
            raise CheckError(f"{where} needs a max_mm: the longest track, in "
                             f"mm, that the reason explains")
        extra = {k for k in e if not k.startswith("_")} - ENTRY_KEYS
        if extra:
            raise CheckError(f"{where}: unknown keys {sorted(extra)}")
    return rows


def covering(constraints: dict | None, nets) -> dict[str, list[dict]]:
    """net -> every detours_ok entry that covers it, the lowest max_mm first."""
    out: dict[str, list[dict]] = {}
    for e in entries(constraints, nets):
        for n in _named(e["net"], nets):
            out.setdefault(n, []).append(e)
    for rows in out.values():
        rows.sort(key=lambda e: e["max_mm"])
    return out


def declared_nets(constraints: dict | None, nets) -> dict[str, dict]:
    """net -> the detours_ok entry that holds it (the lowest max_mm)."""
    return {n: rows[0] for n, rows in covering(constraints, nets).items()}


def _zone_pieces(bg, net: str) -> list[tuple[str, Polygon]]:
    """(layer, polygon) for each piece of the net's own zones: the fill, or
    the outline of a zone that was never filled. Teardrops are not zones."""
    out = []
    for z in bg.zones_of(net=net):
        if z.teardrop:
            continue
        for layer in z.layers:
            if z.filled:
                g = z.fill_on(layer)
            elif len(z.outline) >= 3:
                g = Polygon(z.outline).buffer(0)
            else:
                continue
            out += [(layer, p) for p in getattr(g, "geoms", [g])
                    if not p.is_empty]
    return out


def _plane_fed(bg, net: str) -> bool:
    """At least half the net's pads (two or more) are joined to one plane:
    one zone piece, or pieces the net's own copper joins."""
    pads = {(p.ref, p.number, p.copper_center) for p in bg.pads_of(net=net)}
    most = max((len(g["pads"]) for g in _groups(bg, net)[1] if g["pieces"]),
               default=0)
    return most >= 2 and 2 * most >= len(pads)


def _apart(a: dict, b: dict) -> float:
    """45-degree distance between two groups' copper on the layers both have.
    With none in common the one lies over or beside the other, a via away."""
    shared = [(a[ly], b[ly]) for ly in a.keys() & b.keys()] or [
        (unary_union(list(a.values())), unary_union(list(b.values())))]
    return min(rq.octi(*(p.coords[0] for p in nearest_points(*two)))
               for two in shared)


def _tree(groups: list[dict]) -> float:
    """Shortest 45-degree tree that joins these groups' copper."""
    if len(groups) < 2:
        return 0.0
    left = dict.fromkeys(range(1, len(groups)), math.inf)
    at, total = 0, 0.0
    while left:
        for j in left:
            if left[j] > 0:
                left[j] = min(left[j], _apart(groups[at], groups[j]))
        at = min(left, key=lambda j: left[j])
        total += left.pop(at)
    return total


def _joined(n: int, pairs) -> list[int]:
    """The group number of each of n items, given the pairs that touch."""
    root = list(range(n))

    def find(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i
    for i, j in pairs:
        root[find(i)] = find(j)
    return [find(i) for i in range(n)]


def _groups(bg, net: str) -> tuple[float, list[dict]]:
    """(track outside the net's zones, what the rest of the net's copper joins).

    A run of track under WARN_MM is left out of the length: it ties a pad to
    its plane and can't be a detour, and a plane has hundreds of them. Such a
    run joins what it touches, as a via or a through pad does. Copper on two
    layers that only overlaps is not joined. Each group has its pads, its zone
    pieces and its copper on each layer."""
    pieces = _zone_pieces(bg, net)
    copper = {layer: unary_union([g for ly, g in pieces if ly == layer])
              for layer in {ly for ly, _g in pieces}}
    # (kind, layers, shape, track length or pad key)
    items = [("zone", {ly}, g, None) for ly, g in pieces]
    items += [("pad", set(p.layers), p.poly, p) for p in
              {(p.ref, p.number, p.copper_center): p
               for p in bg.pads_of(net=net)}.values()]
    items += [("via", set(v.layers), v.poly, None) for v in bg.vias_of(net=net)]
    for t in bg.tracks_of(net=net):
        g = t.shape.difference(copper[t.layer]) if t.layer in copper \
            else t.shape
        items += [("run", {t.layer}, p.buffer(t.width / 2), p.length)
                  for p in getattr(g, "geoms", [g]) if p.length > 1e-6]
    if not items:
        return 0.0, []
    shapes = [it[2] for it in items]
    pairs = [(i, j) for i, j in STRtree(shapes).query(
        shapes, predicate="intersects").T.tolist()
        if i < j and items[i][1] & items[j][1]]
    run = _joined(len(items), [(i, j) for i, j in pairs
                               if "zone" not in (items[i][0], items[j][0])])
    length: dict[int, float] = {}
    for k, it in zip(run, items):
        if it[0] == "run":
            length[k] = length.get(k, 0.0) + it[3]
    long = [it[0] == "run" and length[k] >= WARN_MM
            for k, it in zip(run, items)]
    groups: dict[int, dict] = {}
    for i, k in enumerate(_joined(len(items), [
            (i, j) for i, j in pairs if not (long[i] or long[j])])):
        kind, layers, shape, pad = items[i]
        if long[i]:
            continue
        g = groups.setdefault(k, {"pads": [], "pieces": 0, "copper": {}})
        if kind == "pad":
            g["pads"].append(pad)
            shape = Point(pad.copper_center)
        g["pieces"] += kind == "zone"
        for ly in layers:
            g["copper"].setdefault(ly, []).append(shape)
    for g in groups.values():
        g["copper"] = {ly: unary_union(s) for ly, s in g["copper"].items()}
    return sum(n for n in length.values() if n >= WARN_MM), \
        list(groups.values())


def _with_zones(bg, net: str) -> tuple[float, float]:
    """(track outside the net's own zones, shortest route) for a net with
    zones. The route joins the groups that hold a pad. A zone no pad is joined
    to is a way across, used when it makes the route shorter. The
    distance to a group is measured on a layer both have copper on: a plane
    under a pad joins it only where a via or pad of the plane's group comes up,
    while a pour on the pad's own layer is reached at its edge."""
    outside, groups = _groups(bg, net)
    must = [g for g in groups if g["pads"]]
    if len(must) < 2:
        return outside, 0.0

    def tree(gs):
        return _tree([g["copper"] for g in gs])
    ideal = tree(must)
    spare = [g for g in groups if g["pieces"] and not g["pads"]]
    across = tree(must + spare) if spare else 0.0
    if across > 1e-6:       # nothing: it lies under them all, joined to none
        ideal = min(ideal, across)
    return outside, ideal


def _lengths(bg, net: str, f: dict) -> tuple[float, float, str | None]:
    """(length, shortest route, why the net can't be judged or None)."""
    length, ideal = f["length_mm"], f["ideal_mm"]
    if f["quality"] is not None:
        return length, ideal, None
    if f["class"] != "plane" or f["pads"] < 2 or length <= 0:
        why = f["reason"]
        if f["class"] == "plane":
            why = "fewer than two pads" if f["pads"] < 2 else "no tracks"
        return length, ideal, why
    outside, own = _with_zones(bg, net)
    if own <= 1e-6:
        return length, 0.0, "its zones reach or lie under every pad"
    if outside < rq.PARTIAL * own:
        return length, own, "tracks cover under half the shortest route"
    if f.get("group"):
        own = max(own, ideal)
    return checklib.rnd(outside, 4), checklib.rnd(own, 4), None


def _far_piece(bg, net: str):
    """The piece of the net's track farthest from its own pads."""
    pads = MultiPoint([p.copper_center for p in bg.pads_of(net=net)])
    hull = pads.convex_hull

    def key(t):
        mid = t.shape.interpolate(0.5, normalized=True)
        return (round(mid.distance(hull), 3), round(mid.distance(pads), 3),
                round(t.length, 3), t.layer, mid.x, mid.y)
    t = max(bg.tracks_of(net=net), key=key)
    mid = t.shape.interpolate(0.5, normalized=True)
    return (mid.x, mid.y), t.layer


def check_board(bg, constraints: dict | None = None,
                pro: dict | None = None) -> tuple[list[dict], dict]:
    nets = rq.score_board(bg, constraints, pro)["nets"]
    ok = covering(constraints, bg.nets)
    # a net with a zone is class `plane`, whatever else it is declared
    power = {p.get("net") for p in (constraints or {}).get("power") or []}
    violations, declared, rails, used = [], [], [], set()
    judged, unjudged = 0, []
    for n, f in nets.items():
        length, ideal, why = _lengths(bg, n, f)
        if why is None:
            judged += 1
        elif f["pads"] >= 2:
            unjudged.append({"net": n, "reason": why,
                             "length_mm": f["length_mm"]})
        sev = None if why else grade(length, ideal)
        held_to = ok.get(n, [])
        cap = held_to[0]["max_mm"] if held_to else None
        over_cap = cap is not None and length > cap
        if held_to:
            if sev or over_cap:
                used |= {id(e) for e in held_to}
                declared.append({"net": n, "length_mm": length,
                                 "ideal_mm": ideal, "max_mm": cap,
                                 "reason": held_to[0]["reason"]})
            sev = "error" if over_cap else None
        if sev is None:
            continue
        if not over_cap and (n in power or is_rail(bg, n, f["class"])):
            rails.append({"net": n, "length_mm": length, "ideal_mm": ideal})
            if sev != "error" or _plane_fed(bg, n):
                continue
            sev = "warning"
        pos, layer = _far_piece(bg, n)
        times = checklib.rnd(length / ideal, 2) if ideal > 0 else None
        held = (f"over the {cap:g} mm its detours_ok entry allows"
                if over_cap else
                f"{length / ideal:.1f} times the {ideal:.1f} mm its "
                f"{'matched set needs' if f.get('group') else 'pads need'}")
        violations.append(violation(
            SCRIPT, sev, pos, layer, n,
            {p.ref for p in bg.pads_of(net=n)},
            f"{n}: {length:.1f} mm of track, {held}", SCRIPT, kind=KIND,
            length_mm=length, ideal_mm=ideal, ratio=times,
            net_class=f["class"]))
    for e in entries(constraints, bg.nets):
        if id(e) not in used:
            violations.append(violation(
                SCRIPT, "warning", None, None, e["net"], [],
                f"detours_ok {e['net']}: no net it names is long, "
                f"so the entry excuses nothing", SCRIPT, kind=STALE))
    violations.sort(key=lambda v: (v["severity"] != "error", v["kind"],
                                   -(v.get("length_mm") or 0), v["net"]))
    return violations, {"judged": judged, "unjudged": unjudged,
                        "declared": declared,
                        "rails_long": rails,
                        "limits": {"fail_ratio": FAIL_RATIO, "fail_mm": FAIL_MM,
                                   "warn_ratio": WARN_RATIO,
                                   "warn_mm": WARN_MM}}


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--constraints", default=None,
                    help="constraints.json (default: beside the board)")
    ap.add_argument("--out", help="write the report JSON here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.exists():
        raise CheckError(f"board not found: {pcb}")
    cons, pro = rq.load_context(pcb, args.constraints)
    bg = geom.load_board(pcb)
    if not bg.pads_of() and re.search(
            r"^\s*\(module\s", pcb.read_text(encoding="utf-8"), re.M):
        raise CheckError(f"{pcb}: a KiCad 5 board, whose pads can't be read "
                         f"here. Save it in the new format first: "
                         f"kicad-cli pcb upgrade {pcb.name}")
    violations, facts = check_board(bg, cons, pro)
    return checklib.report(
        SCRIPT, pcb, violations, **facts,
        nothing_to_judge=None if facts["judged"] else
        "no net is carried by tracks"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
