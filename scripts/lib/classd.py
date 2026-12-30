"""classd.py - a class-D amplifier's switching outputs beside its own analog
inputs (#1632), for check_si rule 10.

A class-D output swings its whole supply in about 10 ns, some hundreds of
thousands of times a second, up to the LC filter. The same package takes a
line-level audio signal, so a few tenths of a percent of the output's edge is
already a large share of the input's.

WHICH PARTS. A part counts when its pins say so - a power-stage supply
(PVCC, PVDD), two or more OUT pins that are bridged pairs or have bootstrap
pins, and IN pins - or when a constraints `blocks` entry of topology
class-d-amp names it. A charge-pump headphone amplifier (PVDD, OUTL, OUTR; no
pair and no bootstrap) is not one. Pin names come from the netlist beside the
board, else from the names the board file stores.

VICTIMS. Every input-pin net, and the nets one or two series parts (R, C, FB,
L) further back: the coupling capacitor and an input filter are in series with
the source, not a shield.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from shapely.geometry import LineString
from shapely.ops import nearest_points, unary_union

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOPOLOGY = "class-d-amp"
T_RISE_NS = 10.0            # output edge when nothing better is known (#1632)
LINE_LEVEL_V = 1.414        # peak of a 1 V rms line-level source
SUPPLY_RE = re.compile(r"^PV(CC|DD)(_?[A-D1-4LR]{1,2})?$")
BOOT_RE = re.compile(r"^(BST|BS|BOOT)[PNM]?_?[A-D1-4LR]?_?[PNM+-]?$")
OUT_RE = re.compile(r"^(SPK_?)?OUT[PNM]?_?[A-D1-4LR]?_?[PNM+-]?$")
OUT_PAIR_RE = re.compile(r"^(SPK_?)?OUT([PNM]_?[A-D1-4LR]?|_?[A-D1-4LR]?_?[PNM+-])$")
IN_RE = re.compile(r"^([LR]_?)?IN(PUT)?[PNM]?_?[A-D1-4LR]?_?[PNM+-]?$")
SERIES = ("R", "C", "FB", "L")
HOPS = 2


def board_of(bg, pcb):
    """check_cap_load's Board: the netlist beside the board, else the pin
    names, values and nets the board file stores."""
    from check_cap_load import Board
    from check_straps import find_netlist
    from netlist_audit import parse_netlist
    net = find_netlist(Path(pcb))
    if net is not None:
        return Board(parse_netlist(net))
    nets: dict = {}
    for p in bg.pads_of():
        if p.net:
            nets.setdefault(p.net, []).append(
                {"ref": p.ref, "pin": p.number, "pinfunction": p.pinfunction,
                 "pintype": p.pintype})
    return Board({"components": {r: {"value": f.get("value")}
                                 for r, f in bg.footprints.items()},
                  "nets": nets})


def declared(cons) -> dict:
    """ref -> its class-d-amp block."""
    out: dict = {}
    for b in (cons or {}).get("blocks") or []:
        if not isinstance(b, dict) or b.get("topology") != TOPOLOGY:
            continue
        refs = [b.get("ref")] + list(b.get("refs") or [])
        for k in ("name", "block"):
            refs += re.findall(r"\bU\d+\b", str(b.get(k) or ""))
        for r in refs:
            if r:
                out.setdefault(r, b)
    return out


def amps(board, cons) -> tuple[list, list]:
    """([{ref, value, outs, ins, supply, block}], [declared refs whose pins
    could not be read])."""
    from netlist_audit import _is_ground_name
    blocks = declared(cons)
    found, unread = [], []
    for ref in sorted(set(board.pins) | set(blocks)):
        comp = board.comps.get(ref) or {}
        if comp.get("dnp"):
            continue
        pins = [(re.sub(r"[~{}]", "", f), net)
                for net, f, _ in board.pins.get(ref, {}).values()
                if not net.startswith("unconnected-") and not _is_ground_name(net)]
        supply = {n for f, n in pins if SUPPLY_RE.match(f)}
        outs = {n: f for f, n in pins if OUT_RE.match(f) and n not in supply}
        ins = {n: f for f, n in pins if IN_RE.match(f) and n not in supply}
        bridged = any(OUT_PAIR_RE.match(f) for f in outs.values()) \
            or any(BOOT_RE.match(f) for f, _ in pins)
        if ref in blocks:
            if not outs:
                unread.append(ref)
                continue
        elif not (supply and len(outs) >= 2 and bridged and ins):
            continue
        found.append({"ref": ref, "value": comp.get("value"), "outs": outs,
                      "ins": ins, "supply": supply, "block": blocks.get(ref)})
    return found, unread


def supply_volts(amp, cons) -> float | None:
    """The output's swing: the highest figure given for the supply rail, or
    the block's vin_v."""
    from check_ratings import volts_from_name
    stated = {e.get("net"): e.get("voltage")
              for e in (cons or {}).get("voltages") or [] if isinstance(e, dict)}
    volts = [v for n in amp["supply"] for v in (stated.get(n), volts_from_name(n))]
    volts.append(((amp["block"] or {}).get("operating_point") or {}).get("vin_v"))
    volts = [float(v) for v in volts if isinstance(v, (int, float)) and v > 0]
    return max(volts) if volts else None


def input_volts(board, amp, volts, si) -> tuple[float, str]:
    """(peak input signal, where it came from): si.classd_input_v, the supply
    over the gain a known part's divider sets, else line level."""
    if si.get("classd_input_v"):
        return float(si["classd_input_v"]), "si.classd_input_v"
    from check_amp_input import gain_state, load_table
    from check_cap_load import _row
    row = _row(board.comps.get(amp["ref"]) or {}, load_table())
    state = gain_state(board, amp["ref"], row) if row else None
    if state:
        return volts / 10 ** (state["gain_db"] / 20), \
            f"{volts:g} V over its {state['gain_db']} dB gain"
    return LINE_LEVEL_V, "assumed: 1 V rms line level"


def input_nets(board, amp, stop) -> dict:
    """net -> the pin it feeds, back through HOPS series two-pin parts.
    `stop(net)` is true for a rail or a ground."""
    out = {n: f for n, f in amp["ins"].items() if not stop(n)}
    edge = dict(out)
    for _ in range(HOPS):
        nxt: dict = {}
        for net, pin in edge.items():
            for m in board.nets.get(net) or []:
                kind = re.match(r"^[A-Za-z]*", m["ref"]).group(0).upper()
                if kind not in SERIES or (board.comps.get(m["ref"]) or {}).get("dnp"):
                    continue
                far = board.two_pin(m["ref"], m["pin"], net)
                if far and far not in out and far not in amp["outs"] \
                        and not far.startswith("unconnected-") and not stop(far):
                    nxt[far] = pin
        out.update(nxt)
        edge = nxt
    return out


def copper(bg, net) -> dict:
    """layer -> the net's tracks and pours as one shape."""
    by: dict = {}
    for t in bg.tracks_of(net):
        by.setdefault(t.layer, []).append(t.shape.buffer(t.width / 2.0))
    for z in bg.zones_of(net):
        for layer, fills in z.fills.items():
            by.setdefault(layer, []).extend(fills)
    return {ly: unary_union(shapes) for ly, shapes in by.items() if shapes}


def coupling(bg, lm, aggressor: dict, victim: str, guards: dict, t_r_ps: float,
             reach_h: float, sample_mm: float, blind: dict | None = None) -> dict | None:
    """Noise on `victim` as a share of the aggressor's swing, by check_si rule
    6's formulas, walked along the victim so a poured output counts as well as
    a routed one. `aggressor` and `guards` are {layer: shape}; where a guard
    (a ground or supply pour) lies between the two, nothing couples. `blind`
    collects victim -> mm in reach with no plane to solve against; those count
    as if the stackup's neighbour were poured, which is the least it can be."""
    acc = None
    for vt in bg.tracks_of(victim):
        shape = aggressor.get(vt.layer)
        if shape is None or vt.length <= 0:
            continue
        far = max(lm.height(vt.layer, p) for p, _ in lm.over(vt.shape, vt.layer))
        if shape.distance(vt.shape) > reach_h * far + vt.width / 2.0:
            continue
        guard = guards.get(vt.layer)
        speed = lm.coupling_speed(vt)
        n = max(1, int(vt.length / sample_mm))
        dx = vt.length / n
        for i in range(n):
            pt = vt.shape.interpolate((i + 0.5) * dx)
            planes = lm.window(vt.layer, pt.x, pt.y)[:2] if lm.planar else None
            reach = reach_h * lm.height(vt.layer, planes) + vt.width / 2.0
            dist = shape.distance(pt)
            gap = dist - vt.width / 2.0
            if gap <= 0 or dist > reach:
                continue
            if guard is not None and guard.intersects(
                    LineString([pt, nearest_points(shape, pt)[0]])):
                continue
            c = lm.coupled(vt.layer, vt.width, gap, planes)
            if c is None:
                if blind is not None:
                    blind[victim] = blind.get(victim, 0.0) + dx
                # a floor: with the stackup's own plane poured, less couples
                c = lm.coupled(vt.layer, vt.width, gap) if planes and not any(planes) else None
                if c is None:
                    continue
            if acc is None:
                acc = {"kb": 0.0, "kf": 0.0, "kb_max": 0.0, "mm": 0.0,
                       "gap": gap, "layer": vt.layer, "pos": (pt.x, pt.y),
                       "v": speed}
            acc["kb"] += c["kb"] * dx
            acc["kf"] += c["kf"] * dx
            acc["mm"] += dx
            acc["kb_max"] = max(acc["kb_max"], c["kb"])
            if gap < acc["gap"]:
                acc.update(gap=gap, layer=vt.layer, pos=(pt.x, pt.y), v=speed)
    if acc is None:
        return None
    nxt = min(acc["kb_max"], acc["kb"] / (acc["v"] * t_r_ps / 2.0))
    fxt = abs(acc["kf"]) / (acc["v"] * t_r_ps)
    return {"noise": max(nxt, fxt), "coupled_mm": acc["mm"],
            "min_gap_mm": acc["gap"], "layer": acc["layer"], "pos": acc["pos"]}
