"""check_rf_match.py - a matching network's populated values match the load
it feeds across the band (P8 verify suite, hive-hwde #488).

The hit: every chip antenna and RF IC puts a pi-match footprint between the
radio pin and the antenna, and the values on the board are the ones a
reference design used for ITS antenna, ground and case. ERC and DRC see two
caps and an inductor; nothing says the network still matches this antenna,
or that a value was typed one decade off.

What is checked: each constraints `rf_match` entry names the load (an
antenna or connector ref, or its net) and its impedance - `zin` "R+jX@f"
(from the antenna's datasheet or a measurement) or `s1p` (a Touchstone
one-port, relative to the constraints file) - and the band. The check walks
the board from the load toward the source: on each net, two-pad L/C/R parts
to ground are shunt arms and a single two-pad part to another net is the
series arm, until the net reaches a part that is not a two-pad passive (the
radio). DNP parts are open; a 0-ohm link joins its nets. Then it computes
the return loss the source (z0, 50 ohm) sees across the band with the
populated values and generic 0402 parasitics (lib/rfmatch.py).

A power amplifier's load is not 50 ohm (#1598): a class-E stage wants, say,
4.13+j0 ohm at the drain and a set capacitance across the switch. Two more
declarations judge those:

  z_target  the impedance the network must present, looking in at `z_net`
            (default: where the walk ends), within z_tol_ohm. The copper of
            each node over ground counts as a shunt capacitor there while
            the node is small against the wavelength (under 1/20): a wide
            pour adds tens of pF that no part list shows. With no `model`
            the ideal and the generic-0402 answers are both computed and the
            nearer one is judged. Return loss into z0 is then judged only
            when z0 or rl_db is given.
  c_shunt   the switch node's capacitance band: the FETs' Coss + the
            populated capacitors to ground + the node's copper over ground.
            coss_pf (each FET, or {ref: pF}) states the figure the design
            uses; without it the extraction's Coss(tr) or Coss(er) is read
            (--parts). A small-signal Coss is not accepted: at one bias
            point it is well under what the full swing sees (110 against
            158 pF on an EPC2019), so a total over the band reads as in it.

Copper capacitance is parallel-plate to the nearest ground-named copper
above and below: no fringe, and nothing for copper over another net.
A site left empty at assembly must say so on the board (KiCad's DNP flag, or
a DNP value): a list kept only in the notes is not seen, and its part counts
as populated.

Findings:
  rf_match_rl             warning: RL under rl_db (10 dB) somewhere in the
                          band; the message names the worst frequency and
                          the `hwde rf_synth match` that designs a fix
  rf_match_no_network     warning: the load names no part / net on the
                          board, or no ladder of passives starts at it
  rf_match_value_unknown  warning: a populated L/C in the network has no
                          readable value, or a c_shunt FET has no effective
                          Coss stated or extracted
  rf_match_z_target       error: the populated network presents an impedance
                          further than z_tol_ohm from z_target
  rf_match_c_shunt        warning: the switch node's total capacitance is
                          outside c_shunt band_pf

constraints:
  "rf_match": [{"load": "AE1", "zin": "22-j31@2.45G" | "s1p": "ae1.s1p",
                "band_hz": [2.4e9, 2.4835e9], "net": "/ANT" (optional),
                "z0": 50, "rl_db": 10, "model": "generic0402" | "ideal"},
               {"load": "J301", "zin": "50", "z_target": "4.13+j0@20M",
                "z_tol_ohm": 0.4, "z_net": "/TANK_B" (optional)},
               {"c_shunt": {"net": "/SW", "fets": ["Q201", "Q202"],
                            "coss_pf": 158, "band_pf": [403, 449],
                            "basis": "Coss(tr) from the model sweep"}}]
  (band_hz defaults to the zin or z_target frequency alone.)

CLI: --pcb board.kicad_pcb [--constraints c.json] [--parts DIR]
     [--out report.json]   (parts default: ../parts from the board's dir)
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import sexpdata

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
import matinglib  # noqa: E402
import rfmatch  # noqa: E402
from geom import _is_node, _kid, _kids, _tok  # noqa: E402

SCRIPT = "check_rf_match"
SOURCE = SCRIPT
POINTS = 21
MAX_ARMS = 8   # a matching ladder longer than this is not one
GND = re.compile(r"^/?(?:.*/)?(?:[ADP]?GND\w*|GNDA|GNDD|VSS\w*|0V)$", re.I)
KIND_REF = re.compile(r"^(L|C|R|FB)\d", re.I)
DNP_VALUE = re.compile(r"^(DNP|DNF|NC|N/?C|NF|NP|OPEN|-)$", re.I)
UNIT = {"L": "H", "C": "F", "R": "ohm"}
KEYS = {"load", "net", "zin", "s1p", "band_hz", "z0", "rl_db", "model",
        "note", "reason", "z_target", "z_tol_ohm", "z_net", "c_shunt"}
SHUNT_KEYS = {"net", "fets", "coss_pf", "band_pf", "basis", "note", "reason"}
EPS0_PF_MM = 8.8541878e-3   # pF per mm
C_MM_S = 2.99792458e11      # speed of light
LUMPED = 1 / 20             # node size over wavelength: still one capacitor


def read_parts(root) -> list[dict]:
    """Every footprint: ref, value, position, dnp, pads {number: net}."""
    out = []
    for fp in _kids(root, "footprint"):
        props = {}
        for p in _kids(fp, "property"):
            if len(p) > 2:
                props[str(_tok(p[1]))] = str(_tok(p[2]))
        if not props and _kids(fp, "fp_text"):
            for t in _kids(fp, "fp_text"):
                kind = str(_tok(t[1]))
                if kind in ("reference", "value"):
                    props[kind.capitalize()] = str(_tok(t[2]))
        at = _kid(fp, "at")
        pos = (float(at[1]), float(at[2])) if at is not None else None
        attr = _kid(fp, "attr")
        flags = {str(_tok(a)) for a in (attr[1:] if attr is not None
                                        else []) if not _is_node(a)}
        dnp = "dnp" in flags or any(
            _is_node(n) and str(_tok(n[0])) == "dnp" and
            (len(n) < 2 or str(_tok(n[1])) != "no") for n in fp)
        pads = {}
        for pad in _kids(fp, "pad"):
            num = str(_tok(pad[1]))
            net = _kid(pad, "net")
            if net is None or not num:
                continue
            name = str(_tok(net[-1]))
            pads.setdefault(num, name)
        out.append({"ref": props.get("Reference", "?"),
                    "value": props.get("Value", ""), "pos": pos,
                    "dnp": dnp or bool(DNP_VALUE.match(
                        props.get("Value", "").strip())),
                    "pads": pads})
    return out


def passive(p: dict) -> str | None:
    """'L', 'C' or 'R' for a two-net, two-pad passive; else None."""
    m = KIND_REF.match(p["ref"])
    if not m or len(p["pads"]) != 2 or len(set(p["pads"].values())) != 2:
        return None
    k = m.group(1).upper()
    return "L" if k == "FB" else k


def parse_value(kind: str, text: str) -> float | None:
    s = text.strip().split()[0] if text.strip() else ""
    s = re.sub(r"(?i)(ohms?|Ω)$", "", s)
    if kind == "R" and re.fullmatch(r"0R?|0R0+", s, re.I):
        return 0.0
    if kind == "R":
        s = re.sub(r"(?i)^(\d+)R(\d*)$", lambda m: m.group(1) + "." +
                   (m.group(2) or "0"), s)
    try:
        v = rfmatch.parse_si(s, UNIT[kind])
    except ValueError:
        return None
    return v if v >= 0 else None


def walk(parts: list[dict], start: str, load_ref: str | None,
         end: str | None = None) -> tuple[list[dict], dict]:
    """The ladder from net `start` toward the source (or to net `end`, its
    shunt arms included) -> (elements listed from the load, facts). Elements
    carry ref, where, kind, value (None if unreadable)."""
    by_net: dict[str, list[dict]] = {}
    for p in parts:
        for n in set(p["pads"].values()):
            by_net.setdefault(n, []).append(p)
    seen = {load_ref} if load_ref else set()
    els, nets, hops, stop = [], [start], [0], "source"
    cur = {start}
    for _ in range(MAX_ARMS):
        here = [p for n in cur for p in by_net.get(n, [])
                if p["ref"] not in seen]
        series, others = [], []
        for p in here:
            seen.add(p["ref"])
            k = passive(p)
            if k is None:
                others.append(p)
                continue
            if p["dnp"]:
                continue
            other = [n for n in p["pads"].values() if n not in cur][0]
            v = parse_value(k, p["value"])
            if k == "R" and v == 0.0:     # a 0-ohm link: same node
                series.append((p, k, v, other, True))
                continue
            if GND.match(other):
                els.append({"ref": p["ref"], "where": "shunt", "kind": k,
                            "value": v, "text": p["value"]})
            else:
                series.append((p, k, v, other, False))
        if end in cur:
            stop, src = "z_net", []
            break
        links = [s for s in series if s[4]]
        if links and len(series) == len(links):
            cur |= {s[3] for s in links}
            nets += [s[3] for s in links]
            hops += [hops[-1]] * len(links)
            continue
        if others:
            stop = "source"
            src = sorted(p["ref"] for p in others)
            break
        if len(series) != 1:
            stop = "open" if not series else "branch"
            src = sorted(s[0]["ref"] for s in series)
            break
        p, k, v, other, _ = series[0]
        els.append({"ref": p["ref"], "where": "series", "kind": k,
                    "value": v, "text": p["value"]})
        cur = {other}
        nets.append(other)
        hops.append(hops[-1] + 1)
    else:
        stop, src = "long", []
    return els, {"nets": nets, "hops": hops, "stop": stop, "at": src}


def _z(entry: dict, key: str) -> tuple[complex, float | None]:
    try:
        return rfmatch.parse_z(entry[key])
    except ValueError as exc:
        raise checklib.CheckError(f"rf_match {key}: {exc}")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _cfg_load(entry: dict, base: Path | None) -> tuple[rfmatch.Load, list]:
    if entry.get("zin") is not None:
        z, f = _z(entry, "zin")
        if z.real <= 0:
            raise checklib.CheckError(f"rf_match zin {entry['zin']!r}: "
                                      "resistance must be positive")
        if f is None and not entry.get("band_hz") and entry.get("z_target"):
            f = _z(entry, "z_target")[1]
        band = entry.get("band_hz") or ([f] if f else None)
        if not band:
            raise checklib.CheckError("rf_match: a zin without @f needs "
                                      "band_hz")
        return rfmatch.Load(z0=z, f0=f or (band[0] + band[-1]) / 2,
                            source=str(entry["zin"])), band
    if entry.get("s1p"):
        p = Path(entry["s1p"])
        if not p.is_absolute() and base is not None:
            p = base / p
        try:
            load = rfmatch.read_s1p(p)
        except (OSError, ValueError) as exc:
            raise checklib.CheckError(f"rf_match s1p: {exc}")
        band = entry.get("band_hz") or [load.freqs[0], load.freqs[-1]]
        return load, band
    raise checklib.CheckError("rf_match entry needs zin or s1p")


def _entries(constraints: dict | None) -> list[dict]:
    raw = (constraints or {}).get("rf_match")
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw = [dict(v, load=k) for k, v in raw.items()
               if not str(k).startswith("_")]
    if not isinstance(raw, list) or not all(isinstance(e, dict)
                                            for e in raw):
        raise checklib.CheckError("constraints rf_match must be a list of "
                                  "objects")
    for e in raw:
        bad = checklib.data_keys(e) - KEYS
        if bad:
            raise checklib.CheckError(f"rf_match: unknown keys "
                                      f"{sorted(bad)}")
        if e.get("c_shunt") is not None:
            _shunt_cfg(e["c_shunt"])
        if not (e.get("load") or e.get("net") or e.get("c_shunt")):
            raise checklib.CheckError("rf_match entry needs load or net")
        tol = e.get("z_tol_ohm")
        if (e.get("z_target") is None) != (tol is None):
            raise checklib.CheckError("rf_match: z_target and z_tol_ohm go "
                                      "together")
        if tol is not None and not (_num(tol) and tol > 0):
            raise checklib.CheckError(f"rf_match z_tol_ohm {tol!r}: want a "
                                      "number above 0")
        if e.get("z_net") and tol is None:
            raise checklib.CheckError("rf_match: z_net needs z_target")
    return raw


def _shunt_cfg(c) -> None:
    if not isinstance(c, dict):
        raise checklib.CheckError("rf_match c_shunt must be an object")
    bad = checklib.data_keys(c) - SHUNT_KEYS
    if bad:
        raise checklib.CheckError(f"rf_match c_shunt: unknown keys "
                                  f"{sorted(bad)}")
    if not isinstance(c.get("net"), str) or not c["net"]:
        raise checklib.CheckError("rf_match c_shunt needs net, the switch "
                                  "node")
    fets, band, coss = c.get("fets"), c.get("band_pf"), c.get("coss_pf")
    if not isinstance(fets, list) or not fets or \
            not all(isinstance(f, str) for f in fets):
        raise checklib.CheckError("rf_match c_shunt needs fets, a list of "
                                  "refs")
    if not isinstance(band, list) or len(band) != 2 or \
            not all(_num(b) for b in band) or not 0 <= band[0] < band[1]:
        raise checklib.CheckError("rf_match c_shunt needs band_pf "
                                  "[min, max] in pF")
    vals = list(coss.values()) if isinstance(coss, dict) else [coss]
    if coss is not None and not all(_num(v) and v > 0 for v in vals):
        raise checklib.CheckError("rf_match c_shunt coss_pf must be pF per "
                                  "FET, or {ref: pF}")
    if isinstance(coss, dict) and set(coss) - set(fets):
        raise checklib.CheckError("rf_match c_shunt coss_pf names "
                                  f"{sorted(set(coss) - set(fets))}, not in "
                                  "fets")


def copper_c(bg, net: str) -> dict:
    """The parallel-plate capacitance of `net`'s copper to the ground-named
    copper it faces, up and down from each layer: the nearest copper stops
    the field, so a void in one plane looks through to the next. -> {pf, mm2
    over ground, size_mm (the node's diagonal), er (highest seen)}."""
    grounds = [n for n in bg.nets if GND.match(n)]
    stack = bg.stackup
    layers = stack.copper_layers
    pf = mm2 = er = 0.0
    boxes = []
    for i, layer in enumerate(layers):
        own = bg.net_copper(net, layer)
        if own.is_empty:
            continue
        boxes.append(own.bounds)
        for step in (-1, 1):
            left, j = own, i + step
            while 0 <= j < len(layers) and not left.is_empty:
                gaps = stack.dielectrics[min(i, j):max(i, j)]
                per_er = sum(d["height"] / d["epsilon_r"] for d in gaps)
                for g in grounds if per_er > 0 else []:
                    a = left.intersection(bg.net_copper(g, layers[j])).area
                    if a > 0:
                        mm2 += a
                        pf += EPS0_PF_MM * a / per_er
                        er = max(er, *(d["epsilon_r"] for d in gaps))
                left = left.difference(bg.layer_copper(layers[j]))
                j += step
    size = 0.0
    if boxes:
        x0, y0, x1, y1 = zip(*boxes)
        size = ((max(x1) - min(x0)) ** 2 + (max(y1) - min(y0)) ** 2) ** 0.5
    return {"pf": pf, "mm2": mm2, "size_mm": size, "er": er or 1.0}


def with_copper(els: list[dict], walked: dict, bg, f: float
                ) -> tuple[list[dict], list[dict]]:
    """`els` with each node's copper added as a shunt capacitor, and one fact
    per node. A node longer than LUMPED of the wavelength is a line, not a
    capacitor: listed, not added."""
    facts, at = [], {}
    for net, hop in zip(walked["nets"], walked["hops"]):
        c = copper_c(bg, net)
        lumped = c["size_mm"] <= LUMPED * C_MM_S / f / c["er"] ** 0.5
        facts.append({"net": net, "copper_pf": checklib.rnd(c["pf"]),
                      "over_ground_mm2": checklib.rnd(c["mm2"]),
                      "counted": lumped})
        if lumped and c["pf"] > 0:
            at.setdefault(hop, []).append(
                {"ref": f"copper {net}", "where": "shunt", "kind": "C",
                 "value": c["pf"] * 1e-12, "copper": True})
    out, hop = [], 0
    for x in els:
        if x["where"] == "series":
            out += at.pop(hop, [])
            hop += 1
        out.append(x)
    return out + at.pop(hop, []), facts


def coss_fact(parts_dir: Path | None, row: dict | None
              ) -> tuple[float | None, str]:
    """(pF, where it was read) from the part's extraction: Coss(tr) before
    Coss(er). (None, the small-signal figures found, or "") without one."""
    lcsc = str((row or {}).get("lcsc") or "")
    f = Path(parts_dir) / f"{lcsc}.json" if parts_dir and lcsc else None
    if f is None or not f.is_file():
        return None, ""
    doc = checklib.load_json(f, f"extraction {f.name}")
    eff, small = {}, []
    for group in doc.values() if isinstance(doc, dict) else []:
        for x in group if isinstance(group, list) else []:
            name = str(x.get("param", "")) if isinstance(x, dict) else ""
            m = re.match(r"C_?oss\W*(tr|er)?(?![a-z])", name, re.I)
            unit = str(x.get("unit", "")).lower() if m else ""
            if unit not in ("pf", "nf") or not _num(x.get("value")):
                continue
            pf = float(x["value"]) * (1000 if unit == "nf" else 1)
            if m.group(1):
                eff.setdefault(m.group(1).lower(),
                               (pf, f"{name} in {f.name}"))
            else:
                small.append(f"{name} {pf:g} pF")
    return eff.get("tr") or eff.get("er") or (None, ", ".join(small))


def check_shunt(c: dict, parts: list[dict], board, parts_dir: Path | None,
                rows: dict) -> tuple[list[dict], dict]:
    """The switch node's total capacitance against its declared band."""
    net, (lo, hi) = c["net"], c["band_pf"]
    by_ref = {p["ref"]: p for p in parts}
    vios, coss, notes = [], {}, []
    fact = {"net": net, "band_pf": c["band_pf"], "fets": c["fets"]}

    def warn(kind, msg, pos=None, refs=()):
        vios.append(checklib.violation(SCRIPT, "warning", pos, None, net,
                                       list(refs), msg, SOURCE, kind=kind))

    for ref in c["fets"]:
        p = by_ref.get(ref)
        if p is None or net not in p["pads"].values():
            warn("rf_match_no_network", f"rf_match c_shunt {net}: "
                 + (f"no part {ref} on the board" if p is None else
                    f"{ref} has no pad on {net}"),
                 p and p["pos"], [ref] if p else [])
            continue
        if p["dnp"]:
            continue
        stated = c.get("coss_pf")
        stated = stated.get(ref) if isinstance(stated, dict) else stated
        got = (float(stated), "stated") if stated is not None else \
            coss_fact(parts_dir, rows.get(ref))
        if got[0] is None:
            warn("rf_match_value_unknown", f"{ref} on {net} has no effective "
                 "Coss" + (f" (only the small-signal {got[1]})" if got[1]
                           else "") +
                 ": state c_shunt coss_pf, the charge-equivalent Coss(tr) "
                 "over the switch's voltage swing; the switch node's "
                 "capacitance can't be judged", p["pos"], [ref])
            continue
        coss[ref] = got[0]
        if got[1] != "stated" and got[1] not in notes:
            notes.append(got[1])
    caps = {}
    for p in parts:
        nets = set(p["pads"].values())
        if p["dnp"] or passive(p) != "C" or net not in nets or \
                not GND.match((nets - {net}).pop()):
            continue
        v = parse_value("C", p["value"])
        if v is None:
            warn("rf_match_value_unknown", f"{p['ref']} on {net} has no "
                 f"readable value ({p['value']!r}); the switch node's "
                 "capacitance can't be judged", p["pos"], [p["ref"]])
        else:
            caps[p["ref"]] = v * 1e12
    if vios:
        return vios, fact
    cu = copper_c(board(), net)
    total = sum(coss.values()) + sum(caps.values()) + cu["pf"]
    fact.update(coss_pf=coss, caps_pf=caps, copper_pf=checklib.rnd(cu["pf"]),
                over_ground_mm2=checklib.rnd(cu["mm2"]),
                total_pf=checklib.rnd(total),
                coss_from=notes or [c.get("basis") or "stated"])
    if lo <= total <= hi:
        return vios, fact
    over = total > hi
    off, edge = (total - hi, hi) if over else (lo - total, lo)
    pct = f" ({100 * off / edge:.1f} %)" if edge else ""
    first = by_ref[c["fets"][0]]
    vios.append(checklib.violation(
        SCRIPT, "warning", first["pos"], None, net,
        list(coss) + sorted(caps),
        f"rf_match c_shunt {net}: {_pf(total)} across the switch, "
        f"{_pf(off)}{pct} {'above' if over else 'below'} the "
        f"{lo:g}-{hi:g} pF band: {_pf(sum(coss.values()))} Coss "
        f"({', '.join(coss) or 'no FET populated'}"
        + (f"; {', '.join(notes)}" if notes else "") +
        f") + {_pf(sum(caps.values()))} in capacitors "
        f"({', '.join(sorted(caps)) or 'none'}) + {_pf(cu['pf'])} from "
        f"{cu['mm2']:.0f} mm2 of its copper over ground; "
        f"{'take' if over else 'add'} at least {_pf(off)} "
        f"{'off' if over else 'to'} the capacitors", SOURCE,
        kind="rf_match_c_shunt", total_pf=checklib.rnd(total)))
    return vios, fact


def judge_z(e: dict, els: list[dict], walked: dict, load, band, bg
            ) -> tuple[dict, str | None]:
    """The impedance the populated network presents against z_target ->
    (facts, message or None)."""
    want, f = _z(e, "z_target")
    f = f or (band[0] + band[-1]) / 2
    tol = float(e["z_tol_ohm"])
    full, nodes = with_copper(els, walked, bg, f)
    kinds = [e["model"]] if e.get("model") else ["ideal", "generic0402"]
    got = {k: rfmatch.zin(full, load.z(f), f, rfmatch.PartModel(kind=k))
           for k in kinds}
    kind = min(got, key=lambda k: abs(got[k] - want))
    z = got[kind]
    off = abs(z - want)
    fact = {"z_target": _fmt(want), "z_tol_ohm": tol, "z": _fmt(z),
            "z_off_ohm": checklib.rnd(off), "z_hz": round(f),
            "z_model": kind, "z_net": walked["nets"][-1], "nodes": nodes}
    if off <= tol:
        return fact, None
    vals = ", ".join(f"{x['ref']} {x['text']} ({x['where']})" for x in els)
    cu = [f"{n['copper_pf']:.3g} pF at {n['net']}" for n in nodes
          if n["counted"] and n["copper_pf"] > 0]
    return fact, (
        f"the populated network ({vals}"
        + (f"; copper to ground {', '.join(cu)}" if cu else "") +
        f") presents {_fmt(z)} ohm at {walked['nets'][-1]} at "
        f"{f / 1e6:.6g} MHz, {off:.2g} ohm from the {_fmt(want)} asked "
        f"(tolerance {tol:g} ohm, {kind} parts)")


def _pf(v: float) -> str:
    return f"{v:.1f} pF" if v < 100 else f"{v:.0f} pF"


def _fmt(z: complex) -> str:
    return f"{z.real:.3g}{'-' if z.imag < 0 else '+'}j{abs(z.imag):.3g}"


def check(pcb: Path, constraints: dict | None = None,
          base: Path | None = None, parts_dir: Path | None = None
          ) -> tuple[list[dict], dict]:
    entries = _entries(constraints)
    if not entries:
        return [], {"networks": [], "note": "no rf_match in constraints"}
    root = sexpdata.loads(pcb.read_text(encoding="utf-8"))
    parts = read_parts(root)
    by_ref = {p["ref"]: p for p in parts}
    vios, facts, seen = [], [], {}

    def board():
        if not seen:
            seen["bg"], seen["fill"] = geom.fresh_board(pcb)
        return seen["bg"]

    rows = matinglib.load_parts(parts_dir) if any(
        e.get("c_shunt") for e in entries) else {}
    for e in entries:
        if e.get("c_shunt"):
            found, fact = check_shunt(e["c_shunt"], parts, board, parts_dir,
                                      rows)
            vios += found
            facts.append({"c_shunt": fact})
            if not (e.get("load") or e.get("net")):
                continue
        load, band = _cfg_load(e, base)
        z0 = float(e.get("z0", rfmatch.Z0_DEFAULT))
        target = float(e.get("rl_db", 10.0))
        model = rfmatch.PartModel(kind=e.get("model", "generic0402"))
        ref = e.get("load")
        lp = by_ref.get(ref) if ref else None
        start = e.get("net")
        if start is None and lp is not None:
            sig = sorted({n for n in lp["pads"].values()
                          if not GND.match(n)
                          and not n.startswith("unconnected-")})
            start = sig[0] if len(sig) == 1 else None
        pos = lp["pos"] if lp else None
        label = ref or start
        if start is None:
            why = (f"no part {ref} on the board" if ref and lp is None else
                   f"{ref} has {len(lp['pads'])} pads on several signal "
                   "nets; name the feed with rf_match net")
            vios.append(checklib.violation(
                SCRIPT, "warning", pos, None, None, [ref] if lp else [],
                f"rf_match {label}: {why}", SOURCE,
                kind="rf_match_no_network"))
            continue
        els, walked = walk(parts, start, ref if lp else None,
                           e.get("z_net"))
        hops = walked.pop("hops")
        refs = [x["ref"] for x in els]
        fact = {"load": label, "net": start, "zin": load.source,
                "band_hz": band, "z0": z0, "rl_db": target, **walked,
                "elements": [{k: x[k] for k in ("ref", "where", "kind",
                                                "text")} for x in els]}
        facts.append(fact)
        if not els:
            vios.append(checklib.violation(
                SCRIPT, "warning", pos, None, start, [ref] if lp else [],
                f"rf_match {label}: no matching network of two-pad "
                f"passives starts at {start} (stopped: {walked['stop']} "
                f"{', '.join(walked['at'])})", SOURCE,
                kind="rf_match_no_network"))
            continue
        unknown = [x for x in els if x["value"] is None]
        if unknown:
            for x in unknown:
                p = by_ref[x["ref"]]
                vios.append(checklib.violation(
                    SCRIPT, "warning", p["pos"], None, start, [x["ref"]],
                    f"{x['ref']} in the {label} matching network has no "
                    f"readable value ({x['text']!r}); the match can't be "
                    "judged", SOURCE, kind="rf_match_value_unknown"))
            continue
        if e.get("z_target") is not None:
            if e.get("z_net") and walked["stop"] != "z_net":
                vios.append(checklib.violation(
                    SCRIPT, "warning", pos, None, start, refs,
                    f"rf_match {label}: the network from {start} never "
                    f"reaches z_net {e['z_net']} (stopped at "
                    f"{walked['nets'][-1]}: {walked['stop']} "
                    f"{', '.join(walked['at'])})", SOURCE,
                    kind="rf_match_no_network"))
                continue
            got, miss = judge_z(e, els, dict(walked, hops=hops), load, band,
                                board())
            fact.update(got)
            if miss:
                vios.append(checklib.violation(
                    SCRIPT, "error", pos, None, start,
                    refs + ([ref] if lp else []),
                    f"rf_match {label}: {miss}", SOURCE,
                    kind="rf_match_z_target", z=got["z"],
                    z_off_ohm=got["z_off_ohm"]))
            if e.get("rl_db") is None and e.get("z0") is None:
                continue
        freqs = rfmatch.band(band[0] if len(band) == 1 else
                             (band[0] + band[-1]) / 2,
                             0.0 if len(band) == 1 else band[-1] - band[0],
                             POINTS)
        r = rfmatch.rl_band(els, load, freqs, z0, model)
        fact.update(rl_min_db=r["min_db"], worst_hz=round(r["worst_hz"]),
                    rl_mean_db=r["mean_db"], model=model.kind)
        if r["min_db"] >= target:
            continue
        vals = ", ".join(f"{x['ref']} {x['text']} ({x['where']})"
                         for x in els)
        f0 = (band[0] + band[-1]) / 2
        bw = band[-1] - band[0]
        zf = load.z(f0)
        hint = (f"hwde rf_synth match --z {zf.real:.4g}"
                f"{'+' if zf.imag >= 0 else '-'}j{abs(zf.imag):.4g} "
                f"--f0 {f0 / 1e6:.6g}M" +
                (f" --bw {bw / 1e6:.6g}M" if bw else "") +
                f" --z0 {z0:g}")
        vios.append(checklib.violation(
            SCRIPT, "warning", pos, None, start,
            refs + ([ref] if lp else []),
            f"rf_match {label}: the populated network ({vals}) gives "
            f"{r['min_db']:.1f} dB return loss at "
            f"{r['worst_hz'] / 1e6:.6g} MHz into {load.source}, under "
            f"the {target:g} dB asked across "
            f"{band[0] / 1e6:.6g}-{band[-1] / 1e6:.6g} MHz; redesign with "
            f"`{hint}`", SOURCE, kind="rf_match_rl",
            rl_min_db=r["min_db"], worst_hz=round(r["worst_hz"])))
    out = {"networks": facts}
    if seen.get("fill"):
        out["zone_fill"] = seen["fill"]
    return vios, out


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints")
    ap.add_argument("--parts", help="parts dir with parts.json and "
                    "extractions, for a c_shunt FET's Coss (default: "
                    "../parts from the board's dir)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cons, base = None, None
    if args.constraints and Path(args.constraints).is_file():
        cons = checklib.load_json(args.constraints, "constraints")
        base = Path(args.constraints).resolve().parent
    pdir = Path(args.parts) if args.parts else \
        pcb.resolve().parent.parent / "parts"
    vios, seen = check(pcb, cons, base, pdir if pdir.is_dir() else None)
    return checklib.report(SCRIPT, pcb, vios, checked=[seen],
                           nothing_to_judge=None if seen.get("networks") else
                           "no rf_match in constraints"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
