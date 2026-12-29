"""Run a KRT script with hwde's patches (#489, #529, #552, #547, #1008).

  cd <krt plugins>
  python krt_launch.py [--layer-widths W.json] [--via-joint-ends]
                       [--hold-pairs]
                       [--hole-to-hole MM] [--npth-clearance MM]
                       [--escape-open O.json] SCRIPT ARGS...

--layer-widths (#489): KRT (KiCadRoutingTools 0.19.0) draws each layer at
  GridRouteConfig.layer_widths[layer] when that map is set, but only its own
  --impedance option fills it, from KRT's own solver. hwde wants the widths
  rules_gen wrote into the .kicad_dru (zrules.layer_geometry), so the
  router, rules_gen and DRC agree. W.json = {"F.Cu": 0.0948, "In2.Cu":
  0.0889}. A run that already sets layer_widths (KRT's --impedance) keeps
  its own. KRT 0.24 also keeps a per-net, per-layer map (net_layer_widths)
  that outranks layer_widths, filled from an explicit --track-width clamped
  into each net's rule window; on W's layers W's width is what is clamped.

--via-joint-ends (#529): KRT's connectivity.find_stub_free_ends clusters a
  stub's endpoints per (x, y, layer), so a dog-bone escape (ball -> F.Cu
  neck -> via -> In2 stub to the field edge) reports the via joint itself
  as a "free end" on F.Cu and on In2, beside the real tip. route_diff picks
  its terminals among the free ends by P-N spacing, every candidate ties at
  the ball pitch, and the first one (the via, deep in the ball field) wins:
  the pair then has no room to launch (no-escape-path). With this flag a
  free end that coincides with an endpoint of the same group on ANOTHER
  layer (a via joint) is not a free end; a group whose only ends are such
  joints keeps KRT's answer.

--hold-pairs: KRT draws a pair coupled, then routes each net again alone and
  keeps that when it scores shorter (its "#444 seam re-ask"). It refuses one
  only when P and N no longer run side by side at any distance, so from
  0.24.5 on a 100 ohm pair on In2 kept 10 of its 45 mm at the wrong gap and
  read 110 ohm. With this flag a re-ask that leaves a smaller share of the
  route within HOLD_GAP times the pair's gap is refused too. For pairs whose
  gap sets their impedance; 0.19.0 has no such step and nothing is patched.

Always on: from 0.25 KRT plans a run's nets together and ends each planned
  route with a short joint (about 0.05 mm) onto the net's own copper, at the
  full track width, without asking how near the board edge is. On oasis two
  0.5 mm joints came 0.252 mm from an edge that asks for 0.3. Such a joint
  is narrowed to fit; see edge_safe_joints.

--hole-to-hole MM (#552): KRT checks drill hole-to-hole against its own
  constant (routing_defaults.HOLE_TO_HOLE_CLEARANCE, JLC's 0.20 via-to-via
  spacing), not the --fab-overrides value. A board whose floor is wider
  (rules_gen's aiee_hole_to_hole_floor, 0.5 on JLC 6L) then gets dog-bone
  gap vias 0.566 mm from a via-in-pad at 0.8 mm pitch: hole_to_hole and
  hole_clearance errors DRC rips both nets for. The constant is raised to
  MM (never lowered) before KRT imports it. KRT 0.25's bga_fanout.py reads
  the board's own min_hole_to_hole instead, which hides a field's finer
  courtyard rule (0.2 for filled 0.25/0.15 vias on a 0.5 board: 28 of 36
  balls out, not 32), so it also gets MM as --hole-to-hole-clearance.

--npth-clearance MM: KRT 0.19.0 keeps tracks off an NPTH hole at
  max(--clearance, routing_defaults.NPTH_TO_TRACK_CLEARANCE), JLC's 0.20
  floor, and never reads the board's min_hole_clearance, which KiCad's
  hole_clearance check grades against. linux-computer declares 0.25: KRT's
  finish laid tracks 0.233 mm from its mounting holes, 23 hole_clearance
  errors, and the batch was thrown away. The constant is raised to MM
  (never lowered) before KRT imports it, so every pass that reads it (the
  NPTH track keep-out, the DRC grader, the nudge and joint passes) holds
  max(clearance, MM). KRT 0.24 reads the rule itself
  (obstacle_map.resolve_hole_clearance); the flag is harmless there.

--escape-open O.json (#547): KRT's dog-bone engine escapes every ball and
  every coupled pair toward the NEARER edge of the ball field. O.json =
  {"open": {"/DRAM_SDCLK0_P": ["left", "up"], ...}} names, per net, the
  field sides (board axes, up = -y) its escape may leave by. KRT's
  under-pad/dog-bone engine (bga_fanout/underpad.py) is re-compiled from
  its own source with four edits (escape_open_source): the A* goal is
  "outside the field on an open side" for such a net and the margin past a
  closed side is not walkable; a coupled pair (side-by-side or end-on) does
  not try a closed direction; the dog-bone gap site prefers the nearest
  OPEN side. Nets not named escape as before. Each edit
  must match the source of KRT 0.19.0 or 0.25.3 exactly once, else the launch fails (a KRT bump needs a look).

Always on, net-tie copper stays copper (#1008): KRT's writer
  (kicad_writer.move_copper_graphics_to_silkscreen) moves every copper
  graphic without a (net ...) to silkscreen, so that routed copper and pours
  can't short to a net-less copper logo. A footprint's graphics never carry
  a net in the file, so the move also took the bridge of a net-tie footprint
  (net_tie_pad_groups) off copper and left its pads open, which DRC can't
  see (KiCad's connectivity ignores footprint graphics; check_net_tie
  catches it). The mover now gets the board with every net-tie footprint
  held out, and those footprints come back byte for byte. Logos and other
  net-less copper still move, footprint logos included (a copper logo is
  often a footprint, and keeping all footprint copper would bring back the
  shorts the move is there for). KiCad itself defines a net-tie
  footprint's copper as the tie. hwde starts every KRT script through here
  (route_critical.run_krt, route_escape._run); KRT's KiCad plugin runs its
  own copy of the move (gui_utils) and is not covered. Upstream fixed the
  same bug in KRT issue #908 (closed 2026-09-11; its writer half stops
  the writer deleting a component's own copper, which covers the net-tie
  bridge), first released in KRT 0.22.1, so on the pinned 0.25.3 KRT keeps the
  bridge itself and this patch is only a backstop (#1545).
  A footprint whose copper graphic touches one of its own pads is held
  too, net tie or not: a normally closed solder jumper (KiCad's
  *_Jumper_NC, ulx3s D51/D52/RP3) draws its bridge as a net-less fp_poly
  across its two pads, and the move opened six of them on ulx3s (DRC's
  shorting_items went from the board's own 6 to 0, and the bridges left
  the fab copper). A logo touches no pad of its own, so it still moves.

Before adding a patch here, or an "offer upstream" note for one, search
KRT's issues and releases (github.com/drandyhaas/KiCadRoutingTools): the
pinned copy can be months behind a fix that is already released (#1545).

The KRT script itself runs unchanged (runpy).
"""
from __future__ import annotations

import json
import math
import os
import re
import runpy
import sys
from pathlib import Path

JOINT_TOL_MM = 0.01


def via_joint_free_ends(orig):
    """Wrap KRT's find_stub_free_ends(segments, pads, ...) so via joints
    are not reported as stub tips."""
    def find_stub_free_ends(segments, pads, *a, **kw):
        ends = orig(segments, pads, *a, **kw)

        def joint(x, y, layer):
            for s in segments:
                if s.layer == layer:
                    continue
                for sx, sy in ((s.start_x, s.start_y), (s.end_x, s.end_y)):
                    if abs(sx - x) <= JOINT_TOL_MM and abs(sy - y) <= JOINT_TOL_MM:
                        return True
            return False

        keep = [e for e in ends if not joint(e[0], e[1], e[2])]
        return keep or ends
    find_stub_free_ends.__wrapped__ = orig
    return find_stub_free_ends


def _patch_layer_widths(widths: dict) -> None:
    import routing_config

    cls = routing_config.GridRouteConfig
    orig = cls.__init__

    def init(self, *a, **kw):
        if not kw.get("layer_widths"):
            kw["layer_widths"] = dict(widths)
        orig(self, *a, **kw)

    cls.__init__ = init

    # KRT 0.24 turns an explicit --track-width into a per-net, per-layer map
    # (net_layer_widths: the flag clamped into each net's rule window on each
    # layer), which outranks layer_widths: /D0 drew its 0.1313 outer width on
    # In2 where the DRU sets 0.1194. So on W's layers the width clamped is W's,
    # not the flag: every config KRT builds (its reconcile and pair-unit laps
    # rebuild the map) gets it, and a net whose own rule sets a floor (a power
    # class's 0.3 min) or a ceiling keeps it. 0.19 has no such map.
    try:
        import design_rules
    except ImportError:
        return
    rules = getattr(design_rules, "DesignRules", None)
    clamp = getattr(rules, "clamp_track_width", None)
    if clamp is None:
        # 0.24.1 and 0.24.2 build the same per-net map with the clamp
        # written inline in route.py: nothing to hook, and the flag's width
        # would win on W's layers with no word. Stop, as a hook that
        # doesn't match does for --escape-open.
        try:
            with open(os.path.join(os.getcwd(), "route.py"),
                      encoding="utf-8") as fh:
                inline = "net_layer_widths" in fh.read()
        except OSError:
            inline = False
        if inline:
            raise SystemExit(
                "krt_launch --layer-widths: this KRT builds a per-net width "
                "map (net_layer_widths) but has no "
                "DesignRules.clamp_track_width to hook (0.24.1/0.24.2), so "
                "--track-width would beat W's widths: use KRT 0.19.0 or "
                "0.24.3 and later")
        return

    # Later KRTs pass more by keyword (diff_pair from 0.25.0): hand it on. A
    # hook that refuses it loses the whole map, with only a warning from KRT.
    def clamp_w(self, net_id, layer, width, *a, **kw):
        return clamp(self, net_id, layer, widths.get(layer, width), *a, **kw)

    rules.clamp_track_width = clamp_w


HOLD_GAP = 1.2      # --hold-pairs: at most this many pair gaps is still held


def hold_pair_gap(orig, coupling):
    """Wrap KRT's seam_splits_pair(base, cand, p, n, config), which returns
    None to accept a re-ask and (base share, candidate share) to refuse it."""
    def share(segs, p, n, gap):
        side = [[s for s in segs if s.net_id == i] for i in (p, n)]
        length = max(sum(math.hypot(s.end_x - s.start_x, s.end_y - s.start_y)
                         for s in t) for t in side)
        if length <= 0:
            return 0.0
        c = coupling(None, p, n, None, gap * HOLD_GAP, p_tracks=side[0],
                     n_tracks=side[1], obstruction=False)
        return min(1.0, c["coupled_mm"] / length)

    def seam_splits_pair(base_segs, cand_segs, p, n, config):
        split = orig(base_segs, cand_segs, p, n, config)
        if split:
            return split
        was, now = (share(s, p, n, config.diff_pair_gap)
                    for s in (base_segs, cand_segs))
        return (was, now) if now < was - 0.01 else None
    seam_splits_pair.__wrapped__ = orig
    return seam_splits_pair


def _patch_hold_pairs() -> None:
    try:
        import diff_pair_routing
        from net_queries import diff_pair_coupling
    except ImportError:
        return
    orig = getattr(diff_pair_routing, "seam_splits_pair", None)
    if orig is not None:
        diff_pair_routing.seam_splits_pair = hold_pair_gap(
            orig, diff_pair_coupling)


def edge_safe_joints(route_results, idle_joints, rings_of, edge_distance,
                     least):
    """Wrap plan_together's _idle_joints(pcb, config, small) and
    route_results(config, routes, small, joints): a planned route's joint is
    narrowed to what the board edge leaves it, down to the net's own minimum
    or the fab's `least`; with less room than that it stays as it was and DRC
    reports it. Only pieces as short as a joint are looked at: the planner
    checks its longer runs against the edge itself."""
    def _idle_joints(pcb, config, *a, **kw):
        joints = idle_joints(pcb, config, *a, **kw)

        def with_edges(nid):
            return joints(nid)
        with_edges.edge_rings = rings_of(pcb)
        with_edges.least = least(pcb)
        return with_edges

    def patched(config, routes, *a, **kw):
        out = route_results(config, routes, *a, **kw)
        joints = kw.get("joints", a[1] if len(a) > 1 else None)
        rings = getattr(joints, "edge_rings", None)
        if not rings:
            return out
        keep = config.board_edge_clearance or config.clearance
        floor_of = getattr(config, "neck_floor", None)
        for res in out.values():
            for s in res["new_segments"]:
                ends = s.start_x, s.start_y, s.end_x, s.end_y
                if math.dist(ends[:2], ends[2:]) > 2 * config.grid_step:
                    continue
                room = 2 * (edge_distance(*ends, rings) - keep - 0.001)
                if room >= s.width or room < joints.least:
                    continue
                room = (floor_of(s.net_id, s.layer, room, s) if floor_of
                        else config.rule_width_bounds(s.net_id, s.layer, room))
                if edge_distance(*ends, rings) - room / 2 >= keep \
                        and room < s.width:
                    print(f"  hwde: joint of net {s.net_id} {s.width:g} -> "
                          f"{room:.4f} mm wide, the board edge is that close")
                    s.width = room
        return out
    patched.__wrapped__ = route_results
    return patched, _idle_joints


def _patch_edge_joints() -> None:
    import importlib.util
    if importlib.util.find_spec("plan_together") is None:
        return              # before 0.25: no planner
    import plan_together as pt
    from check_drc import _segment_to_rings_distance, board_edge_geometry
    from fab_tiers import escalation_rungs

    def least(pcb):     # no rungs: the run may not narrow anything
        rungs = escalation_rungs(len(pcb.board_info.copper_layers) or 2)
        return min((r["track_width"] for r in rungs or []),
                   default=math.inf)
    pt.route_results, pt._idle_joints = edge_safe_joints(
        pt.route_results, pt._idle_joints,
        lambda pcb: board_edge_geometry(pcb.board_info, rect_ring=True)[0],
        _segment_to_rings_distance, least)


def _patch_free_ends() -> None:
    import connectivity

    orig = connectivity.find_stub_free_ends
    patched = via_joint_free_ends(orig)
    # every module already holding KRT's function (a `from connectivity
    # import find_stub_free_ends` that ran while connectivity loaded); the
    # ones the script imports later read the patched attribute
    for mod in list(sys.modules.values()):
        if getattr(mod, "find_stub_free_ends", None) is orig:
            mod.find_stub_free_ends = patched


def raise_hole_to_hole(mm: float) -> float:
    """Set KRT's hole-to-hole constant to max(KRT's, mm); returns it."""
    import routing_defaults

    v = max(float(routing_defaults.HOLE_TO_HOLE_CLEARANCE), float(mm))
    routing_defaults.HOLE_TO_HOLE_CLEARANCE = v
    return v


def fanout_hole_args(script: str, argv: list[str], mm: float) -> list[str]:
    """argv, plus --hole-to-hole-clearance MM for a bga_fanout.py that has
    the flag (KRT 0.25; its default is the board's min_hole_to_hole)."""
    flag = "--hole-to-hole-clearance"
    main_py = Path(script).with_suffix("") / "__init__.py"
    if (Path(script).name != "bga_fanout.py" or flag in argv
            or not main_py.is_file()
            or f"'{flag}'" not in main_py.read_text(encoding="utf-8")):
        return argv
    return [*argv, flag, f"{mm:g}"]


def raise_npth_clearance(mm: float) -> float:
    """Set KRT's NPTH-to-track floor to max(KRT's, mm); returns it."""
    import routing_defaults

    v = max(float(routing_defaults.NPTH_TO_TRACK_CLEARANCE), float(mm))
    routing_defaults.NPTH_TO_TRACK_CLEARANCE = v
    return v


SIDES = ("left", "right", "up", "down")

_HW_HELPERS = """
    _hw_open = {}
    for _hp in fp_pads:
        _hs = HWDE_OPEN.get(_hp.net_name)
        if _hs:
            _hw_open[_hp.net_id] = frozenset(_hs)
    _hw_far = 10 ** 9

    def _hw_inb(ix, iy, nid):
        s = _hw_open.get(nid)
        if not s:
            return in_bbox(ix, iy)
        return ((bx0 - (0 if 'left' in s else _hw_far)) <= ix
                <= (bx1 + (0 if 'right' in s else _hw_far))
                and (by0 - (0 if 'up' in s else _hw_far)) <= iy
                <= (by1 + (0 if 'down' in s else _hw_far)))

    def _hw_shut(pad, e):
        s = _hw_open.get(pad.net_id)
        if not s:
            return False
        ex, ey = e
        if abs(ex) >= abs(ey):
            side = 'right' if ex > 0 else 'left'
        else:
            side = 'down' if ey > 0 else 'up'
        return side not in s

    def _hw_dists(p, d_e, d_w, d_s, d_n):
        s = _hw_open.get(p.net_id)
        if not s:
            return d_e, d_w, d_s, d_n
        big = 1e6
        return (d_e + (0 if 'right' in s else big),
                d_w + (0 if 'left' in s else big),
                d_s + (0 if 'down' in s else big),
                d_n + (0 if 'up' in s else big))
"""

# (anchor, replacement) on KRT's bga_fanout/underpad.py; each anchor must occur
# exactly once. Where 0.19.0 and 0.25.3 word a line differently the entry is a
# list of pairs, one per version, and exactly one of them must match.
ESCAPE_OPEN_EDITS = [
    ("    def heur(ix, iy):\n"
     "        return max(0, min(ix - bx0, bx1 - ix, iy - by0, by1 - iy))\n",
     "    def heur(ix, iy):\n"
     "        return max(0, min(ix - bx0, bx1 - ix, iy - by0, by1 - iy))\n"
     + _HW_HELPERS),
    # A* goal: past an open side for a steered net
    [("            if not in_bbox(cx, cy):\n                path = [cur]\n",
      "            if not _hw_inb(cx, cy, net_id):\n                path = [cur]\n"),
     ("                _done = (not (bx0 <= cx <= bx1 and by0 <= cy <= by1)\n",
      "                _done = (not _hw_inb(cx, cy, net_id)\n")],
    # the margin past a closed side is not walkable (outside the bbox KRT
    # checks no obstacle, so a walk around the field would short things)
    [("                    if not occ.inside(nx, ny):\n"
      "                        continue\n",
      "                    if not occ.inside(nx, ny):\n"
      "                        continue\n"
      "                    if not in_bbox(nx, ny) and _hw_inb(nx, ny, net_id):\n"
      "                        continue\n"),
     ("                    inwin = bx0 <= nx <= bx1 and by0 <= ny <= by1\n",
      "                    inwin = bx0 <= nx <= bx1 and by0 <= ny <= by1\n"
      "                    if goal is None and not inwin \\\n"
      "                            and _hw_inb(nx, ny, net_id):\n"
      "                        continue\n")],
    # coupled pair, side by side
    ("          for e in cand_e:\n            ex, ey = e\n",
     "          for e in cand_e:\n            ex, ey = e\n"
     "            if _hw_shut(pp, e):\n                continue\n"),
    # coupled pair, end-on
    ("            ex, ey = sgn * ax, sgn * ay\n"
     "            De = boundary_dist(mx, my, (ex, ey))\n",
     "            ex, ey = sgn * ax, sgn * ay\n"
     "            if _hw_shut(pp, (ex, ey)):\n                continue\n"
     "            De = boundary_dist(mx, my, (ex, ey))\n"),
    # dog-bone gap site toward the nearest open side
    ("        d_s, d_n = grid.max_y - gy, gy - grid.min_y\n",
     "        d_s, d_n = grid.max_y - gy, gy - grid.min_y\n"
     "        d_e, d_w, d_s, d_n = _hw_dists(p, d_e, d_w, d_s, d_n)\n"),
]


def escape_open_source(src: str) -> str:
    """KRT's underpad.py source with the --escape-open edits applied."""
    for edit in ESCAPE_OPEN_EDITS:
        pairs = edit if isinstance(edit, list) else [edit]
        found = [(src.count(a), a, r) for a, r in pairs]
        n = sum(f[0] for f in found)
        if n != 1:
            raise SystemExit(
                f"krt_launch --escape-open: KRT underpad.py anchor found {n}x "
                f"(expected 1): {pairs[0][0].strip()[:60]!r}")
        anchor, repl = next((a, r) for c, a, r in found if c)
        src = src.replace(anchor, repl)
    return src


def _patch_escape_open(plan: dict) -> None:
    import bga_fanout.underpad as up

    opened = {str(k): [s for s in v if s in SIDES]
              for k, v in (plan.get("open") or {}).items()}
    src = escape_open_source(open(up.__file__, encoding="utf-8").read())
    up.__dict__["HWDE_OPEN"] = opened
    # re-define the module's functions from the edited source in its own
    # namespace (bga_fanout imports generate_underpad_escape at call time)
    exec(compile(src, up.__file__, "exec"), up.__dict__)


_NET_TIE = re.compile(r'\(net_tie_pad_groups\s+"[^"]')
_HELD = "[hwde-net-tie-held-{}]"


def _sexpr_end(text: str, start: int) -> int:
    """Index just past the s-expression opening at text[start] (quoted
    strings, with their escapes, are skipped)."""
    depth, i, n = 0, start, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def net_tie_footprints(content: str) -> list[tuple[int, int]]:
    """(start, end) of each footprint block that declares
    net_tie_pad_groups, in file order."""
    spans: list[tuple[int, int]] = []
    for m in _NET_TIE.finditer(content):
        if spans and m.start() < spans[-1][1]:
            continue
        start = content.rfind("(footprint ", 0, m.start())
        if start < 0:
            continue
        end = _sexpr_end(content, start)
        if m.start() < end and (not spans or start >= spans[-1][1]):
            spans.append((start, end))
    return spans


_COPPER_GFX = re.compile(r"\((fp_(?:poly|line|rect|circle|arc|curve))\b")
_PAD = re.compile(r'\(pad\s+"[^"]*"\s+\w+\s+\w+')
_AT = re.compile(r"\(at\s+(-?[\d.]+)\s+(-?[\d.]+)")
_SIZE = re.compile(r"\(size\s+(-?[\d.]+)\s+(-?[\d.]+)")
_LAYERS = re.compile(r"\(layers((?:\s+\"[^\"]*\")+)\s*\)")
_LAYER = re.compile(r'\(layer\s+"([^"]+)"')
_PTS = re.compile(r"\((?:xy|start|end|mid|center)\s+(-?[\d.]+)\s+(-?[\d.]+)")
_WIDTH = re.compile(r"\(width\s+(-?[\d.]+)")


def _children(block: str, pattern: re.Pattern):
    """The text of each depth-1 child of `block` that `pattern` matches at
    its opening paren."""
    depth, i, n = 0, 0, len(block)
    while i < n:
        ch = block[i]
        if ch == '"':
            i += 1
            while i < n and block[i] != '"':
                i += 2 if block[i] == "\\" else 1
        elif ch == "(":
            depth += 1
            if depth == 2 and pattern.match(block, i):
                end = _sexpr_end(block, i)
                yield block[i:end]
                i, depth = end, 1
                continue
        elif ch == ")":
            depth -= 1
        i += 1


def _pad_layers(pad: str) -> set[str]:
    m = _LAYERS.search(pad)
    names = set(re.findall(r'"([^"]*)"', m.group(1))) if m else set()
    if names & {"*.Cu", "F&B.Cu"}:
        names |= {"F.Cu", "B.Cu"}
    return names


def touches_own_pad(fp: str) -> bool:
    """Whether a footprint block has a copper graphic (fp_poly, fp_line,
    ...) on F.Cu or B.Cu whose box meets the box of one of its own pads on
    that layer. Both are in the footprint's frame; a pad's box is its
    circumscribed square, so a rotated pad is never missed."""
    pads = []
    for pad in _children(fp, _PAD):
        at, size = _AT.search(pad), _SIZE.search(pad)
        if not (at and size):
            continue
        x, y = float(at.group(1)), float(at.group(2))
        r = math.hypot(float(size.group(1)), float(size.group(2))) / 2.0
        pads.append((_pad_layers(pad), (x - r, y - r, x + r, y + r)))
    if not pads:
        return False
    for g in _children(fp, _COPPER_GFX):
        lay = _LAYER.search(g)
        if not lay or lay.group(1) not in ("F.Cu", "B.Cu"):
            continue
        pts = [(float(a), float(b)) for a, b in _PTS.findall(g)]
        if not pts:
            continue
        w = _WIDTH.search(g)
        grow = float(w.group(1)) / 2.0 if w else 0.0
        if g.startswith("(fp_circle") and len(pts) >= 2:
            grow += math.dist(pts[0], pts[1])
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = (min(xs) - grow, min(ys) - grow, max(xs) + grow, max(ys) + grow)
        for layers, pb in pads:
            if lay.group(1) in layers and box[0] <= pb[2] and pb[0] <= box[2] \
                    and box[1] <= pb[3] and pb[1] <= box[3]:
                return True
    return False


def held_footprints(content: str) -> list[tuple[int, int]]:
    """(start, end) of each footprint block the mover must not see: the net
    ties (net_tie_pad_groups) and every footprint whose copper graphic
    touches one of its own pads, in file order."""
    spans = set(net_tie_footprints(content))
    i = 0
    while True:
        start = content.find("(footprint ", i)
        if start < 0:
            break
        end = _sexpr_end(content, start)
        if (start, end) not in spans and touches_own_pad(content[start:end]):
            spans.add((start, end))
        i = end
    return sorted(spans)


def keep_net_tie_copper(orig):
    """Wrap KRT's move_copper_graphics_to_silkscreen(content) so that the
    footprints declaring net_tie_pad_groups, and those whose copper
    touches their own pads, keep their copper: the mover sees a placeholder
    for each and they are put back unchanged."""
    def move_copper_graphics_to_silkscreen(content, *a, **kw):
        spans = held_footprints(content)
        if not spans:
            return orig(content, *a, **kw)
        held, parts, last = [], [], 0
        for k, (s, e) in enumerate(spans):
            held.append(content[s:e])
            parts += [content[last:s], _HELD.format(k)]
            last = e
        parts.append(content[last:])
        out = orig("".join(parts), *a, **kw)
        for k, block in enumerate(held):
            mark = _HELD.format(k)
            if out.count(mark) != 1:
                raise RuntimeError(
                    f"krt_launch: net-tie footprint placeholder {mark} came "
                    f"back {out.count(mark)}x from KRT's mover (expected 1)")
            out = out.replace(mark, block, 1)
        return out
    move_copper_graphics_to_silkscreen.__wrapped__ = orig
    return move_copper_graphics_to_silkscreen


def _patch_net_tie_copper() -> None:
    try:
        import kicad_writer
    except ModuleNotFoundError as exc:
        if exc.name != "kicad_writer":
            raise
        return          # no KRT writer, so no mover to wrap (a test's stand-in)
    orig = getattr(kicad_writer, "move_copper_graphics_to_silkscreen", None)
    if orig is None:
        raise SystemExit("krt_launch: KRT's kicad_writer has no "
                         "move_copper_graphics_to_silkscreen (a KRT bump "
                         "needs a look, #1008)")
    patched = keep_net_tie_copper(orig)
    # kicad_writer's own calls read its module global; output_writer and
    # plane_io import the function by name, so any module already holding
    # it is rebound (the ones the script imports later get the patched one)
    for mod in list(sys.modules.values()):
        if getattr(mod, "__dict__", {}).get(
                "move_copper_graphics_to_silkscreen") is orig:
            mod.move_copper_graphics_to_silkscreen = patched


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    widths, joints, h2h, npth, opened = None, False, None, None, None
    hold = False
    while argv and argv[0].startswith("--"):
        flag = argv.pop(0)
        if flag == "--layer-widths":
            with open(argv.pop(0), encoding="utf-8") as fh:
                widths = {str(k): float(v) for k, v in json.load(fh).items()}
        elif flag == "--via-joint-ends":
            joints = True
        elif flag == "--hold-pairs":
            hold = True
        elif flag == "--hole-to-hole":
            h2h = float(argv.pop(0))
        elif flag == "--npth-clearance":
            npth = float(argv.pop(0))
        elif flag == "--escape-open":
            with open(argv.pop(0), encoding="utf-8") as fh:
                opened = json.load(fh)
        else:
            raise SystemExit(f"krt_launch: unknown flag {flag}")
    if not argv:
        raise SystemExit("krt_launch: no KRT script given")
    script = argv.pop(0)
    here = os.getcwd()                  # KRT runs with cwd = its plugins dir
    if here not in sys.path:
        sys.path.insert(0, here)
    if widths:
        _patch_layer_widths(widths)
    if joints:
        _patch_free_ends()
    if h2h is not None:
        argv = fanout_hole_args(script, argv, raise_hole_to_hole(h2h))
    if npth is not None:
        raise_npth_clearance(npth)
    if opened:
        _patch_escape_open(opened)
    _patch_net_tie_copper()
    # last: these import KRT's router, which reads the constants
    _patch_edge_joints()
    if hold:
        _patch_hold_pairs()
    sys.argv = [script, *argv]
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
