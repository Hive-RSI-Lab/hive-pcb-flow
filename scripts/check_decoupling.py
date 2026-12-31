"""check_decoupling.py - decoupling proximity + loop inductance (SPEC 6.3).

Input is the schematic-generation metadata (cap<->pin association; S7 emits it,
tests/golden/<board>/decoupling.json hand-writes it for the corpus):

    {"associations": [
        {"cap": "C1",            # decoupler refdes
         "ic": "U1", "pin": "48",# served IC pin (pad number, string)
         "rail": "+3V3",         # power net (exact board name)
         "gnd": "GND",           # return net (default GND)
         "value": "100nF",       # cap value -> threshold class
         "role": "reg_input",    # optional: switching-regulator input cap
         "max_dist_mm": 10.0,    # optional DECLARED limits: exceeding one is
         "max_loop_nh": 10.0}]}  # an ERROR (class defaults only as fallback)

Per association:
 - Manhattan distance cap rail-pad -> IC pin pad (spec metric; Euclidean also
   reported). Duplicate pin numbers (tabs) resolve to the nearest pad.
 - Vias in the loop: 0 rail vias when cap pad and pin pad sit on connected
   same-layer rail copper, else 2 (down/up through the plane); the ground leg
   is the distance to the nearest ground via (through pour or trace) and
   counts 1 via.
 - Loop inductance estimate: 0.7 nH/mm trace (kicad-happy DC-003 heuristic)
   x (rail Manhattan + ground leg) + 1 nH per via (spec heuristic).
 - Thresholds per cap value class (defaults below, per-association override):
       class      value          dist warn/error   loop warn/error
       bulk       >= 1 uF          20 / 30 mm        30 / 60 nH
       mid        10 nF..1 uF      10 / 15 mm        10 / 20 nH
       hf         < 10 nF           5 / 7.5 mm        6 / 12 nH
 - A stale association (missing ref/pin, net mismatch) is itself an error
   violation (kind=metadata_mismatch): the metadata no longer matches the
   board, which the fix loop must reconcile.
 - role "reg_input" marks a SWITCHING-REGULATOR input cap (buck/boost VIN).
   Grouped per (ic, pin, rail): at least one reg_input association must be
   an HF-capable ceramic (<= 1 uF, or explicit class "hf") whose rail pad
   sits within the hf-class error distance (7.5 mm) of the pin, along rail
   copper once it is routed, else ONE
   error (kind=reg_input_no_hf) anchored at the pin. The input loop carries
   the full trapezoidal switch current, so a lone bulk cap is not enough -
   the exact blind spot that let lumina-carrier ship U21 (TPS563201) with
   only a 22 uF at 9.89 mm (retrospective R1, rework on assembled boards).
   A group that passes is also judged on its hot loop (#1581 item 3): VIN pad -
   cap - the regulator's own GND pad at 0.7 nH/mm + 1 nH per via, the best of
   its near HF caps; over 3 nH is a warning (kind=reg_input_hot_loop).
   Individual associations keep their value-class distance/loop checks:
   declaring the bulk cap reg_input does NOT tighten its own limits.
 - Rail copper (kind=decoupler_copper): the walk along tracks, vias and pours
   from the cap's rail pad to the pin (lib/copperpath.py), judged against the
   class's distance limits or a declared "max_copper_mm". A cap 2 mm away in
   plan can feed its pin through 22 mm of copper (fmcw B1, netsw R1, twin W1).
   max_dist_mm does not apply: it is a plan limit, and copper is always longer.
   A bulk cap that takes a detour (DETOUR_RATIO) fails at its warning limit:
   20 mm is fine for a reservoir out on the rail, not for one beside the pin
   and wired the long way round (fmcw B1, 10 uF). A walk that's only long
   because a straight line across a pour hit a slot can't be proven long, so it
   warns at most (copperpath's floor, slots=False).
   An association with no rail copper yet (place gate, unrouted) is skipped and
   listed in the report as copper_mm null. When the cap's pad and the pin do
   share same-layer copper but the walk can't join them (it joins a track only
   at its ends, so a T-junction with no vertex at the tee breaks it), the
   copper is not judged and the association's entry in the report carries
   copper_unwalked saying so: split the track at the tee to have it judged.
 - Ground copper (kind=decoupler_ground_copper): the same walk from the cap's
   ground pad to the IC's nearest ground pad, judged only when it is a detour,
   longer than the class's error limit and DETOUR_RATIO times the plan distance between
   those pads (iso-io R2 S2: 80 mm of copper, 3 mm in plan, a plane cut under
   the part). A long walk with no detour is just an IC whose ground pin is far
   from this rail pin, across a whole plane, and isn't flagged. The floor must
   pass too, and "max_copper_mm" also overrides this limit. It warns and doesn't
   fail: most of such a walk is pour and plane, far less inductive per mm than
   the track the class limits were set for.
 - Filter capacitor past its pin (kind=filter_cap_past_pin, a warning): one
   inductor or ferrite feeds the rail, the rest of it is this IC, capacitors,
   resistors and test points, and the copper from the inductor reaches the pin
   first. The capacitor then hangs on a stub behind the pin, and the ripple
   meets the pin before it meets the capacitor. With the shortest lines over
   one layer's copper (copperpath.geodesic_mm), inductor to pin P, inductor to
   cap C and pin to cap S, the cap's own branch leaves (P + S - C) / 2 before
   the pin. It is past the pin when that is under PAST_SHARE of S and the rest
   of S is over PAST_MIN_MM; a cap square to the side of the pin gets about
   half of S. Quiet when any other capacitor on the rail isn't past the pin,
   when the inductor's far side is a switch node or ground (a converter's own
   inductor), and when the three pads share no one piece of copper on a layer.

 - Ground stub (kind=gnd_stub_long, a warning): the cap's ground pad is over
   GND_STUB_WARN_MM from any ground via, or a via is near but the copper to it
   goes a long way round (a 0.2 mm track 14 mm long, its via 4 mm off in plan;
   #layout-test cap_loop). The second is the shortest line over the pad's own
   layer (copperpath.nearest_mm) to a ground via, a plated ground pin or the
   IC's own ground pad, looked for up to GND_LEG_REACH_MM. It stays out of the
   loop estimate: most of such a line is pour on most boards, far less
   inductive per mm than NH_PER_MM.

CLI: --pcb board.kicad_pcb --metadata decoupling.json [--out report.json]
     exit 0/1/2 per SPEC section 6.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

from shapely.geometry import Point

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import checklib  # noqa: E402
import copperpath  # noqa: E402
import geom  # noqa: E402
from check_current import _is_ic, _switchers_on  # noqa: E402
from check_ratings import is_ground  # noqa: E402
from checklib import CheckError, manhattan, violation  # noqa: E402

SCRIPT = "check_decoupling"
NH_PER_MM = 0.7        # trace inductance heuristic (kicad-happy DC-003)
NH_PER_VIA = 1.0       # spec: via ~1 nH
GND_STUB_WARN_MM = 5.0 # cap ground pad this far from any ground via -> warning
GND_LEG_REACH_MM = 25.0  # past this the copper to a via is just "over 25 mm"
DETOUR_RATIO = 2.0     # ground copper / plan distance that counts as a detour
PAST_SHARE = 1 / 3     # filter cap: less of its branch than this before the pin
PAST_MIN_MM = 2.0      # and more than this past it (~1.4 nH, a ceramic's own ESL)

CLASSES = {  # value_min_f, dist warn/error mm, loop warn/error nH
    "bulk": {"min_f": 1e-6, "dist": (20.0, 30.0), "loop": (30.0, 60.0)},
    "mid":  {"min_f": 1e-8, "dist": (10.0, 15.0), "loop": (10.0, 20.0)},
    "hf":   {"min_f": 0.0,  "dist": (5.0, 7.5),   "loop": (6.0, 12.0)},
}

# The input hot loop of a switching regulator (#1581 item 3): VIN pad - cap -
# the regulator's own GND pad, over the reg_input group's best HF ceramic.
HOT_LOOP_WARN_NH = 3.0

# role=reg_input: a cap this size or smaller still works as the HF input
# ceramic (the retro rework spec is "100 nF, a 1 uF alongside is better");
# anything bigger is a reservoir, not the switch-current loop.
REG_INPUT_HF_MAX_F = 1e-6

# accept the micro sign and Greek mu (datasheets use both) alongside ASCII 'u'.
_VAL_RE = re.compile(r"^\s*([0-9.]+)\s*([pnumµμ]?)F?\s*$", re.IGNORECASE)
# real-world value strings carry suffixes ("10uF 25V X5R", "22uF 16V tantalum");
# fall back to the first <number><prefix>F token. Unit letter + F required so
# "25V"/"X7R" can never match (S14 finding: pdn_no_bulk false-positived on
# every multi-token bulk cap value).
_TOKEN_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*([pnumµμ])F(?![a-z0-9])",
                       re.IGNORECASE)
_SCALE = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6,
          "m": 1e-3, "": 1.0}


def parse_farads(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value or "")
    m = _VAL_RE.match(s)
    if not m:
        m = _TOKEN_RE.search(s)
    if not m:
        return None
    return float(m.group(1)) * _SCALE[m.group(2).lower()]


def association_value(bg: geom.BoardGeom, a: dict):
    """A cap's value: the association's, else its footprint's on the board
    (decoupling.json need not carry one, and an unread value would judge a
    10 uF cap against the mid class's limits)."""
    if a.get("value") not in (None, ""):
        return a["value"]
    fp = (getattr(bg, "footprints", None) or {}).get(a.get("cap")) or {}
    return fp.get("value")


def value_class(farads: float | None) -> str:
    if farads is None:
        return "mid"  # unknown value: middle class, documented default
    for name in ("bulk", "mid", "hf"):
        if farads >= CLASSES[name]["min_f"]:
            return name
    return "hf"


def same_layer_connected(bg: geom.BoardGeom, net: str, a, b) -> bool:
    """True if pads at centers a/b share connected same-layer copper of net."""
    common = set(a.layers) & set(b.layers) & set(bg.copper_layers)
    for layer in common:
        copper = bg.net_copper(net, layer)
        for part in getattr(copper, "geoms", [copper]):
            if part.intersects(Point(a.center)) and part.intersects(Point(b.center)):
                return True
    return False


def nearest_via_mm(bg: geom.BoardGeom, net: str, center) -> float | None:
    ds = [math.hypot(v.at[0] - center[0], v.at[1] - center[1])
          for v in bg.vias_of(net)]
    return min(ds) if ds else None


def ground_leg(bg: geom.BoardGeom, gnd: str, pads, ic: str) -> float | None:
    """mm of copper from the cap's ground pad to where the return can leave its
    layer or reach the IC: a ground via, a plated ground pin or the IC's own
    ground pad. The best of the cap's ground pads. All of it is on the pad's
    own layer, since a change of layer takes a via. None when nothing on that
    layer is joined to the pad."""
    legs = []
    for pad in pads:
        if len(pad.layers) > 1:
            return 0.0
        for layer in pad.layers:
            ends = [v.at for v in bg.vias_of(gnd) if v.spans(layer)]
            ends += [p.copper_center for p in bg.pads_of(net=gnd)
                     if p.ref != pad.ref and layer in p.layers
                     and (p.ref == ic or len(p.layers) > 1)]
            legs.append(copperpath.nearest_mm(bg.net_copper(gnd, layer),
                                              pad.copper_center, ends,
                                              GND_LEG_REACH_MM))
    return min((x for x in legs if x is not None), default=None)


def sev_for(value: float, warn: float, error: float) -> str | None:
    if value > error:
        return "error"
    if value > warn:
        return "warning"
    return None


def rail_copper(bg: geom.BoardGeom, rail: str, cap_pad, pin_pad,
                paths: dict | None) -> dict | None:
    """{"mm", "vias"} along the rail from the cap's pad to the pin's, or None
    when the two aren't joined yet. `paths` keeps one walker per net."""
    if paths is None:
        return None
    if rail not in paths:
        paths[rail] = copperpath.CopperPaths(bg, rail)
    return paths[rail].between(("pad", cap_pad.ref, cap_pad.number),
                               ("pad", pin_pad.ref, pin_pad.number))


def ground_copper(bg: geom.BoardGeom, gnd: str, gnd_pads, ic: str,
                  paths: dict | None, limit: float) -> tuple[float, float, float] | None:
    """(copper mm, floor mm, plan mm) from the cap's ground pad to the IC's
    nearest ground pad along copper, or None when they aren't joined yet."""
    ic_pads = bg.pads_of(net=gnd, ref=ic)
    if paths is None or not gnd_pads or not ic_pads:
        return None
    if gnd not in paths:
        paths[gnd] = copperpath.CopperPaths(bg, gnd)
    start = gnd_pads[0]
    a = ("pad", start.ref, start.number)
    b = {("pad", p.ref, p.number) for p in ic_pads}
    floor = paths[gnd].between(a, b, slots=False)
    if floor is None:
        return None
    floor = floor["mm"]
    # the slot-aware walk is slow on a ground net: only a long floor needs it
    copper = floor if floor <= limit else paths[gnd].between(a, b)["mm"]
    plan = min(math.hypot(p.center[0] - start.center[0],
                          p.center[1] - start.center[1]) for p in ic_pads)
    return copper, floor, plan


def hot_loop(bg: geom.BoardGeom, ic: str, rail: str, gnd: str, cap: str,
             cap_pad, pin_pad, copper_mm: float | None,
             joined: bool) -> dict | None:
    """{"nh", "rail_mm", "gnd_mm", "vias"} of the loop VIN pad - cap - the
    regulator's GND pad, or None when either part has no GND pad to close it.
    A leg joined on one layer has no via; a leg that changes layer, or is
    joined only through other layers, has two. Unrouted, pads sharing a
    layer count none, so the number is a floor at placement."""
    ic_gnd = bg.pads_of(net=gnd, ref=ic)
    cap_gnd = bg.pads_of(net=gnd, ref=cap)
    if not (ic_gnd and cap_gnd):
        return None
    a, b = min(((c, p) for c in cap_gnd for p in ic_gnd),
               key=lambda cp: manhattan(cp[0].center, cp[1].center))
    rail_mm = (copper_mm if copper_mm is not None
               else manhattan(cap_pad.center, pin_pad.center))
    gnd_mm = manhattan(a.center, b.center)

    def leg_vias(net, x, y, joined_here):
        if joined_here:
            return 0
        shared = set(x.layers) & set(y.layers) & set(bg.copper_layers)
        routed = bg.tracks_of(net) or bg.vias_of(net)
        return 2 if routed or not shared else 0

    vias = (leg_vias(rail, cap_pad, pin_pad, joined)
            + leg_vias(gnd, a, b, same_layer_connected(bg, gnd, a, b)))
    return {"nh": NH_PER_MM * (rail_mm + gnd_mm) + NH_PER_VIA * vias,
            "rail_mm": rail_mm, "gnd_mm": gnd_mm, "vias": vias}


def filter_feed(bg: geom.BoardGeom, rail: str, ic: str):
    """(the pad of the one inductor or ferrite that feeds `rail`, its
    capacitors' pads there), or None when anything else could feed the rail."""
    feeds, caps = [], []
    for p in bg.pads_of(net=rail):
        if p.ref == ic:
            if p.pintype not in ("", "power_in", "input", "passive"):
                return None
        elif re.match(r"(L|FB)\d", p.ref):
            feeds.append(p)
        elif re.match(r"C\d", p.ref):
            caps.append(p)
        elif not re.match(r"(R|TP)\d", p.ref):
            return None
    if len(feeds) != 1 or not _is_ic(ic):
        return None
    far = {p.net for p in bg.pads_of(ref=feeds[0].ref)} - {rail}
    if len(far) != 1:
        return None
    far = far.pop()
    if not far or is_ground(far) or _switchers_on(bg, far):
        return None
    return feeds[0], caps


def past_pin(copper, feed, pin_pad, cap_pad):
    """How `cap_pad` sits behind the pin, seen from `feed`: a dict of lengths
    in mm with "past" True or False, or None when this copper doesn't join
    the three."""
    at = [p.copper_center for p in (feed, pin_pad, cap_pad)]
    legs = [copperpath.geodesic_mm(copper, a, b) for a, b in
            ((at[0], at[1]), (at[0], at[2]), (at[1], at[2]))]
    if None in legs:
        return None
    to_pin, to_cap, stub = legs
    before = max(0.0, (to_pin + stub - to_cap) / 2)
    return {"to_pin": to_pin, "to_cap": to_cap, "stub": stub,
            "past": before < PAST_SHARE * stub and stub - before > PAST_MIN_MM}


def filter_cap_past(bg: geom.BoardGeom, rail: str, ic: str, pin_pad, cap_pad):
    """(inductor refdes, past_pin's lengths) when every capacitor on a filtered
    rail sits behind the pin and `cap_pad` is the nearest of them, else None."""
    found = filter_feed(bg, rail, ic)
    if not found:
        return None
    feed, caps = found
    worst = None
    for layer in set(feed.layers) & set(pin_pad.layers) & set(cap_pad.layers):
        copper = bg.net_copper(rail, layer)
        mine = past_pin(copper, feed, pin_pad, cap_pad)
        if mine is None:
            continue
        rest = [past_pin(copper, feed, pin_pad, c) for c in caps
                if c.ref != cap_pad.ref]
        if not mine["past"] or any(
                r is None or not r["past"] or r["stub"] < mine["stub"]
                for r in rest):
            return None
        worst = mine
    return worst and (feed.ref, worst)


def check_association(bg: geom.BoardGeom, a: dict, reg_groups: dict | None = None,
                      paths: dict | None = None):
    cap, ic = a.get("cap"), a.get("ic")
    pin = str(a.get("pin", ""))
    rail, gnd = a.get("rail"), a.get("gnd", "GND")
    if not (cap and ic and pin and rail):
        raise CheckError(f"association needs cap/ic/pin/rail: {a}")

    def mismatch(msg):
        return [violation(SCRIPT, "error", None, None, rail, [cap, ic],
                          msg, SCRIPT, kind="metadata_mismatch")], None

    rail_pads = bg.pads_of(net=rail, ref=cap)
    if not rail_pads:
        other = rail[1:] if rail.startswith("/") else f"/{rail}"
        if bg.pads_of(net=other, ref=cap):  # a sheet-local label (#2000)
            return mismatch(f"{cap} has no pad on rail {rail}: the board "
                            f"calls that net {other}, so write it that way "
                            "in the decoupling metadata")
        return mismatch(f"{cap} has no pad on rail {rail} (moved/rewired? "
                        f"decoupling metadata is stale)")
    pin_pads = [p for p in bg.pads_of(ref=ic) if p.number == pin]
    if not pin_pads:
        return mismatch(f"{ic} has no pad number {pin}")
    if all(p.net != rail for p in pin_pads):
        return mismatch(f"{ic} pin {pin} is not on rail {rail} "
                        f"(board says {sorted({p.net for p in pin_pads})})")
    pin_pads = [p for p in pin_pads if p.net == rail]

    cap_pad, pin_pad = min(
        ((c, p) for c in rail_pads for p in pin_pads),
        key=lambda cp: manhattan(cp[0].center, cp[1].center))
    dist = manhattan(cap_pad.center, pin_pad.center)
    euclid = math.hypot(cap_pad.center[0] - pin_pad.center[0],
                        cap_pad.center[1] - pin_pad.center[1])

    copper = rail_copper(bg, rail, cap_pad, pin_pad, paths)
    copper_mm = copper["mm"] if copper else None

    joined = same_layer_connected(bg, rail, cap_pad, pin_pad)
    rail_vias = 0 if joined else 2
    gnd_pads = bg.pads_of(net=gnd, ref=cap)
    gnd_leg = None
    if gnd_pads:
        gnd_leg = nearest_via_mm(bg, gnd, gnd_pads[0].center)
    gnd_leg = 0.0 if gnd_leg is None else gnd_leg
    loop_nh = NH_PER_MM * (dist + gnd_leg) + NH_PER_VIA * (rail_vias + 1)

    value = association_value(bg, a)
    farads = parse_farads(value)
    cls = a.get("class") or value_class(farads)
    if reg_groups is not None and a.get("role") == "reg_input":
        reg_groups.setdefault((ic, pin, rail), []).append({
            "cap": cap, "value": value or "?",
            "dist": dist if copper_mm is None else copper_mm,
            "hf_capable": (a.get("class") == "hf"
                           or (farads is not None
                               and farads <= REG_INPUT_HF_MAX_F)),
            "pin_pad": pin_pad,
            "hot": hot_loop(bg, ic, rail, gnd, cap, cap_pad, pin_pad,
                            copper_mm, joined)})
    # U20: a DECLARED per-association limit is the board's own engineering
    # contract - exceeding it is an ERROR outright. The warn/error band only
    # applies to the class-default heuristics (bb-adc escape: a declared
    # 2.5 mm limit exceeded at 3.97 mm read as a warning because the error
    # threshold stayed at the class default, so `gate --gate place` passed).
    dist_warn, dist_err = CLASSES[cls]["dist"]
    if a.get("max_dist_mm") is not None:
        dist_warn = dist_err = float(a["max_dist_mm"])
    loop_warn, loop_err = CLASSES[cls]["loop"]
    if a.get("max_loop_nh") is not None:
        loop_warn = loop_err = float(a["max_loop_nh"])

    violations = []
    common = {"kind": None, "cap_class": cls,
              "manhattan_mm": checklib.rnd(dist),
              "euclid_mm": checklib.rnd(euclid),
              "loop_nh": checklib.rnd(loop_nh),
              "vias_in_loop": rail_vias + 1, "pin": f"{ic}.{pin}"}
    sev = sev_for(dist, dist_warn, dist_err)
    if sev:
        violations.append(violation(
            SCRIPT, sev, cap_pad.center, cap_pad.layers[0], rail, [cap, ic],
            f"{cap} ({a.get('value', '?')}) rail pad is {dist:.1f} mm "
            f"Manhattan ({euclid:.1f} mm direct) from {ic} pin {pin} "
            f"({cls} class limit {dist_warn:.1f} mm)", SCRIPT,
            **{**common, "kind": "decoupler_distance",
               "limit_mm": dist_warn}))
    sev = sev_for(loop_nh, loop_warn, loop_err)
    if sev:
        violations.append(violation(
            SCRIPT, sev, cap_pad.center, cap_pad.layers[0], rail, [cap, ic],
            f"{cap} decoupling loop ~{loop_nh:.1f} nH for {ic} pin {pin} "
            f"({cls} class limit {loop_warn:.1f} nH: {dist:.1f} mm rail + "
            f"{gnd_leg:.1f} mm gnd + {rail_vias + 1} via)", SCRIPT,
            **{**common, "kind": "decoupler_loop", "limit_nh": loop_warn}))
    copper_warn, copper_err = CLASSES[cls]["dist"]
    if a.get("max_copper_mm") is not None:
        copper_warn = copper_err = float(a["max_copper_mm"])
    sev = None if copper_mm is None else sev_for(copper_mm, copper_warn, copper_err)
    if sev and a.get("max_copper_mm") is None and cls == "bulk" \
            and copper_mm > DETOUR_RATIO * dist:
        copper_err = copper_warn
        sev = "error"
    if sev == "error":
        floor = paths[rail].between(("pad", cap_pad.ref, cap_pad.number),
                                    ("pad", pin_pad.ref, pin_pad.number),
                                    slots=False)["mm"]
        if floor <= copper_err:
            sev = "warning"
    if sev:
        violations.append(violation(
            SCRIPT, sev, cap_pad.center, cap_pad.layers[0], rail, [cap, ic],
            f"{cap} ({a.get('value', '?')}) reaches {ic} pin {pin} through "
            f"{copper_mm:.1f} mm of {rail} copper and {copper['vias']} via(s), "
            f"{dist:.1f} mm in plan ({cls} class limit {copper_warn:.1f} mm "
            f"warn, {copper_err:.1f} mm error). Fix: route the cap's pad to the "
            f"pin first, or move the cap to where the rail reaches the pin",
            SCRIPT, **{**common, "kind": "decoupler_copper",
                       "copper_mm": checklib.rnd(copper_mm),
                       "limit_mm": copper_err}))
    behind = filter_cap_past(bg, rail, ic, pin_pad, cap_pad)
    if behind:
        ind, way = behind
        violations.append(violation(
            SCRIPT, "warning", cap_pad.center, cap_pad.layers[0], rail,
            [cap, ind, ic],
            f"{cap} filters {rail} with {ind}, but the copper from {ind} "
            f"reaches {ic} pin {pin} first: {way['to_pin']:.1f} mm to the pin, "
            f"{way['to_cap']:.1f} mm to {cap}, {way['stub']:.1f} mm between "
            f"them. Fix: move {cap} between {ind} and the pin, or beside the "
            f"pin", SCRIPT,
            **{**common, "kind": "filter_cap_past_pin", "inductor": ind,
               "to_pin_mm": checklib.rnd(way["to_pin"]),
               "to_cap_mm": checklib.rnd(way["to_cap"]),
               "pin_to_cap_mm": checklib.rnd(way["stub"])}))
    gnd_limit = (CLASSES[cls]["dist"][1] if a.get("max_copper_mm") is None
                 else float(a["max_copper_mm"]))
    # metadata often leaves gnd at its default on a board with split grounds
    return_pads = gnd_pads
    return_net = gnd
    if not return_pads and "gnd" not in a:
        others = [p for p in bg.pads_of(ref=cap) if p.net and p.net != rail]
        if others:
            return_net = others[0].net
            return_pads = others[:1]
    ground = ground_copper(bg, return_net, return_pads, ic, paths, gnd_limit)
    if (ground and ground[1] > gnd_limit
            and ground[0] > DETOUR_RATIO * ground[2]):
        violations.append(violation(
            SCRIPT, "warning", return_pads[0].center, return_pads[0].layers[0],
            return_net, [cap, ic],
            f"{cap}'s ground pad reaches {ic} through {ground[0]:.1f} "
            f"mm of {return_net} copper, {ground[2]:.1f} mm in plan (limit {gnd_limit:.1f} "
            f"mm). Fix: join them on the "
            f"cap's layer, or add ground vias at both", SCRIPT,
            **{**common, "kind": "decoupler_ground_copper",
               "copper_mm": checklib.rnd(ground[0]),
               "plan_mm": checklib.rnd(ground[2]), "limit_mm": gnd_limit}))
    # a net without a single via has its return on this layer by design
    leg_copper = (ground_leg(bg, gnd, gnd_pads, ic)
                  if nearest_via_mm(bg, gnd, (0, 0)) is not None else None)
    stub = None
    if gnd_pads and gnd_leg > GND_STUB_WARN_MM:
        stub = (f"{cap} ground pad is {gnd_leg:.1f} mm from the "
                f"nearest {gnd} via (> {GND_STUB_WARN_MM} mm return stub)")
    elif leg_copper is not None and leg_copper > GND_STUB_WARN_MM:
        far = (f"over {GND_LEG_REACH_MM:g}" if leg_copper == math.inf
               else f"{leg_copper:.1f}")
        stub = (f"{cap}'s ground pad runs through {far} mm of {gnd} copper "
                f"before it meets a via, a plated pin or {ic}'s ground pad "
                f"(limit {GND_STUB_WARN_MM} mm), though a {gnd} via is "
                f"{gnd_leg:.1f} mm away in a straight line. Fix: a {gnd} via "
                f"beside the pad")
    if stub:
        violations.append(violation(
            SCRIPT, "warning", gnd_pads[0].center, gnd_pads[0].layers[0],
            gnd, [cap], stub,
            SCRIPT, **{**common, "kind": "gnd_stub_long"}))

    facts = {"cap": cap, "pin": f"{ic}.{pin}", "rail": rail, "class": cls,
             "manhattan_mm": checklib.rnd(dist),
             "euclid_mm": checklib.rnd(euclid),
             "copper_mm": None if copper_mm is None else checklib.rnd(copper_mm),
             "gnd_copper_mm": checklib.rnd(ground[0]) if ground else None,
             "gnd_leg_mm": checklib.rnd(gnd_leg),
             "gnd_leg_copper_mm": (None if leg_copper in (None, math.inf)
                                   else checklib.rnd(leg_copper)),
             "vias_in_loop": rail_vias + 1,
             "loop_nh": checklib.rnd(loop_nh)}
    if copper is None and paths is not None and joined:
        # the pads share copper, but the walk joins a track only at its ends
        # (lib/netconn.py): a T-junction with no vertex at the tee reads as
        # unrouted. KiCad's DRC can pass a tee, so it is named here, not flagged
        facts["copper_unwalked"] = (
            "the pads share copper but the copper walk can't join them (a "
            "track probably ends on another track's body: a T-junction with "
            "no vertex at the tee), so the rail copper is not judged; split "
            "the track at the tee to have it judged")
    if a.get("role"):
        facts["role"] = a["role"]
    return violations, facts


def check_reg_inputs(reg_groups: dict) -> list[dict]:
    """Per regulator input pin (associations marked role=reg_input): error
    unless one member is an HF-capable ceramic within the hf error distance.
    Metadata-mismatched associations never reach the group (their own error
    already fired), so an all-stale group is silently absent by design."""
    limit = CLASSES["hf"]["dist"][1]
    out = []
    for (ic, pin, rail), members in sorted(reg_groups.items()):
        near_hf = [m for m in members
                   if m["hf_capable"] and m["dist"] <= limit]
        if near_hf:
            loops = [(m["hot"], m["cap"]) for m in near_hf if m.get("hot")]
            if not loops:
                continue
            hot, cap = min(loops, key=lambda x: x[0]["nh"])
            if hot["nh"] <= HOT_LOOP_WARN_NH:
                continue
            pin_pad = members[0]["pin_pad"]
            out.append(violation(
                SCRIPT, "warning", pin_pad.center, pin_pad.layers[0], rail,
                [ic, cap],
                f"{ic} pin {pin} ({rail}) input hot loop ~{hot['nh']:.1f} nH "
                f"(limit {HOT_LOOP_WARN_NH:g} nH): {hot['rail_mm']:.1f} mm "
                f"from {cap} to the pin + {hot['gnd_mm']:.1f} mm from {cap} "
                f"back to {ic}'s GND pad + {hot['vias']} via", SCRIPT,
                kind="reg_input_hot_loop", pin=f"{ic}.{pin}",
                loop_nh=checklib.rnd(hot["nh"]), limit_nh=HOT_LOOP_WARN_NH))
            continue
        near = min(members, key=lambda m: m["dist"])
        pin_pad = near["pin_pad"]
        out.append(violation(
            SCRIPT, "error", pin_pad.center, pin_pad.layers[0], rail,
            [ic] + sorted(m["cap"] for m in members),
            f"{ic} pin {pin} ({rail}) is a switching-regulator input with "
            f"no HF ceramic (<= {REG_INPUT_HF_MAX_F * 1e6:g} uF) within "
            f"{limit:g} mm (along copper once routed): nearest input cap {near['cap']} "
            f"({near['value']}) is {near['dist']:.2f} mm away", SCRIPT,
            kind="reg_input_no_hf", pin=f"{ic}.{pin}",
            nearest_mm=checklib.rnd(near["dist"]), limit_mm=limit))
    return out


def run(argv=None):
    ap = argparse.ArgumentParser(
        description="Decoupling proximity / loop inductance check.")
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--metadata", required=True,
                    help="decoupling.json (cap<->pin associations)")
    ap.add_argument("--out", help="write JSON report here instead of stdout")
    args = ap.parse_args(argv)

    meta = checklib.load_json(args.metadata, "decoupling metadata")
    assocs = meta.get("associations", [])
    bg = geom.load_board(Path(args.pcb))
    bg.assert_fresh()

    violations: list[dict] = []
    checked: list[dict] = []
    reg_groups: dict = {}
    paths: dict = {}
    for a in assocs:
        vs, facts = check_association(bg, a, reg_groups, paths)
        violations.extend(vs)
        if facts:
            checked.append(facts)
    violations.extend(check_reg_inputs(reg_groups))

    payload = checklib.report(SCRIPT, args.pcb, violations, checked=checked)
    return payload, args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
