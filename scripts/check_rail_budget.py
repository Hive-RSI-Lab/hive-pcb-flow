"""check_rail_budget.py - a load's supply pin still gets its minimum voltage
after the source's tolerance, the copper and the series parts on the way
(P8 verify suite; #1118).

The hit: a 1.8 V analog supply ball needs 1.71 V. Its LDO can sit at 1.782 V,
then 19.3 mV of copper to a ferrite bead, 32.5 mV in the bead (0.25 ohm max
DCR at 130 mA) and 22.0 mV of copper to the balls: the ball gets 1.708 V. No
single net breaks a rule, so check_irdrop (one net at a time, against a
hand-set limit) passes it; the budget only fails when it is added up.

For each load pin with a minimum supply this check adds it up:
  1. the source's low limit: a regulator in reference/rail_budget.yaml
     `sources` (its tolerance band on the rail's nominal, read from the net
     name or constraints) or constraints.json rail_budget.sources;
  2. the rail followed from the source's output through series parts: 2-pad
     ferrite beads (FB*) and inductors (L*), and any part named in
     rail_budget.series, up to 4 deep;
  3. each net's copper drop from check_irdrop's resistor-grid solver, with
     the upstream part as the source and the loads and series parts beyond
     as sinks at their currents;
  4. each series part's max DCR (rail_budget.series {"FB2":
     {"dcr_max_ohm": 0.25}}; a value string is never read as DCR) times the
     current through it;
     Where the source's feedback is taken off the rail (`sense`, the refdes
     of the feedback or sense resistor: {"U202": {"sense": "R218"}}), the
     source holds that point: the series parts and copper before it don't
     count, and a load loses only what it drops beyond the sense point;
  5. the margin at the load against its minimum: reference/rail_budget.yaml
     `loads` (supply pin regex, vmin) or rail_budget.loads {"U5": {"pins":
     "VDDA", "vmin_v": 1.71, "current_a": 0.13}}. A part on several rails
     (an FPGA) gives them by net: {"U5": {"rails": {"0V85": {"vmin_v":
     0.825, "current_a": 12}, "1V8": {...}}}}; only the nets it lists are
     judged. A load's current is its constraints current_a, else
     source_limits.yaml's i_supply.

What it leaves out makes the drop a lower bound: a load with no current, a
bead with no DCR, copper it could not solve (zones not filled), other parts
on the rail it has no current for, load regulation, the ground's own drop. So a shortfall is an
error whatever is missing, and a margin with something missing is a warning
that says what, never a pass.

Then each part's reset or undervoltage threshold against its rail (#1628). A
3.3 V supervisor whose threshold can sit at 3.15 V never releases reset on a
rail that can sit at 3.13 V, and most boards still start on the bench. The
threshold's highest value is constraints.json rail_budget.loads.<ref>.
reset_max_v, else the part's datasheet record (parts/<key>.json, or the
library's): its `uvlo` field, else an abs_max row in volts that names a BOR,
brown-out, reset or UVLO threshold in plain numbers. A gate driver's lockout
is check_ratings' (driver_uvlo_margin), not judged twice. The rail's lowest
is the lower of constraints voltages[].min and the budget's own (source low
limit less the drops it knows); with neither, the nominal.

Findings:
  reset_threshold_in_range
                       error: a part's reset or undervoltage threshold can
                       sit at or above the lowest voltage its rail can have
  rail_budget_short    error: the load pin gets less than its minimum
  rail_budget_unknown  warning: the margin is positive but rests on a
                       missing current, DCR, copper or source limit
  A positive margin on a rail whose copper isn't routed yet (no copper, or
  loads not joined to the source) is not a fault: it goes to not_judged as
  "rail_unrouted: ...", budget status not_judged, reason rail_unrouted. A
  shortfall stays an error, since the drop is still a lower bound.
  A finding that rests on a `verified: false` row of rail_budget.yaml or
  source_limits.yaml goes to not_judged instead.

CLI: --pcb board.kicad_pcb [--constraints c.json] [--table rail_budget.yaml]
     [--parts DIR (default <ws>/parts)] [--out report.json]; exit 0 pass / 1 violations / 2 error (SPEC 6).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
from check_ratings import (is_gate_driver, is_ground, key_by_mpn,  # noqa: E402
                           load_extraction, load_parts_on_board,
                           volts_from_name)

SCRIPT = "check_rail_budget"
SOURCE = SCRIPT
TABLE = HERE.parent / "reference" / "rail_budget.yaml"
MAX_DEPTH = 4
_SERIES_REF = re.compile(r"^(?:FB|L)\d", re.I)


def load_table(path: Path = TABLE) -> dict:
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise checklib.CheckError(f"rail budget table {path}: {exc}") from exc
    return {"sources": doc.get("sources") or [],
            "loads": doc.get("loads") or []}


def load_currents() -> list[dict]:
    """source_limits.yaml's loads rows (i_supply), shared with class 11."""
    from netlist_audit import load_source_limits  # noqa: PLC0415
    return load_source_limits()["loads"]


def _row(rows: list[dict], part: dict) -> dict | None:
    val = part.get("value") or ""
    return next((r for r in rows if re.search(r["match"], val, re.I)), None)


def _pins(part: dict, net: str | None, rx: str | None) -> list[str]:
    """Pad numbers of PART (on NET when given) whose pin function matches
    RX, or whose number does in full; every pad when RX is None."""
    out = []
    for num, n in sorted(part["pads"].items()):
        if net is not None and n != net:
            continue
        if rx is None:
            out.append(num)
            continue
        fn = part["fns"].get(num) or ""
        if (fn and re.search(rx, fn, re.I)) or re.fullmatch(rx, num, re.I):
            out.append(num)
    return out


def _load_terms(c_load: dict, ref: str, net: str) -> dict:
    """What constraints say of REF's supply on NET. An entry with `rails` is
    a part on several rails: only the nets it lists, each over the entry's
    own terms."""
    given = c_load.get(ref) or {}
    if "rails" not in given:
        return given
    one = (given["rails"] or {}).get(net)
    if one is None:
        return {}
    return {**{k: v for k, v in given.items() if k != "rails"}, **one}


def _num(d: dict, key: str) -> float | None:
    v = (d or {}).get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(
        v, bool) else None


def _low_limit(row: dict | None, given: dict, nominal: float | None):
    """(volts or None, why-not). Constraints first, then the row."""
    if _num(given, "vout_min_v") is not None:
        return _num(given, "vout_min_v"), None
    if not row:
        return None, "no low limit given"
    if _num(row, "vout_min_v") is not None:
        return _num(row, "vout_min_v"), None
    if nominal is None:
        return None, "its rail's nominal voltage is not in the net name"
    if _num(row, "vout_from_v") is not None and nominal < row["vout_from_v"]:
        return None, (f"{row['mpn']}'s band holds from {row['vout_from_v']:g}"
                      f" V; {nominal:g} V is below it")
    if _num(row, "vout_min_pct") is not None:
        return nominal * row["vout_min_pct"] / 100.0, None
    if _num(row, "vout_tol_pct") is not None:
        return nominal * (1.0 - row["vout_tol_pct"] / 100.0), None
    return None, f"{row['mpn']} row has no tolerance"


_THRESHOLD = re.compile(r"\b(?:BOR|brown[- ]?out|reset|UVLO|"
                        r"under[- ]?voltage[- ]lock-?out)\b", re.I)
# "V(IN), V(UVLO) input voltage" is what the pins stand, not a threshold
_THRESHOLD_WORD = re.compile(r"thresh|\bBOR\b|\blevel|\bpoint\b|"
                             r"(?:reset|brown[- ]?out|lock-?out|UVLO) "
                             r"voltage\b", re.I)
# a limit on the pin, a logic level or a time, not where the part resets
_NOT_THRESHOLD = re.compile(r"absolute|\brating|recommended|pin voltage|"
                            r"\binput (?:high|low)|\boutput|\blogic|"
                            r"\bdelay|\btime|\bpulse", re.I)
_CHOICE = re.compile(r"\blevel \d|\blevels\b|option|select|programm|"
                     r"configur|\bBOR ?\d|\bBORLEV", re.I)
_RESET_PIN = re.compile(r"^~?\{?n?(?:RE?SE?T|MR)N?\}?$", re.I)


def threshold_max(row: dict) -> float | None:
    """The highest volts an abs_max row gives for a reset, brown-out or
    undervoltage threshold; None when the row is anything else, or gives it
    as a share of another voltage ("0.75 x VDD")."""
    param = str(row.get("param") or "")
    if not (_THRESHOLD.search(param) and _THRESHOLD_WORD.search(param)) \
            or _NOT_THRESHOLD.search(param):
        return None
    if re.search(r"hysteresis", param, re.I) and "/" not in param:
        return None
    scale = {"V": 1.0, "MV": 1e-3}.get(str(row.get("unit") or "").upper())
    if scale is None:
        return None
    text = re.sub(r"(?i)\b(?:to|min|typ|max|nom)\b|\bV\b", " ",
                  str(row.get("value")))
    if not re.fullmatch(r"[\d.\s/,;()\-\u2013]+", text):
        return None
    vals = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
    return max(vals) * scale if vals else None


def _supply_pins(part: dict, ext: dict, param: str) -> list[str]:
    """The supply pads an abs_max row's threshold watches: the power pins
    its text names, else every power pin when they share one net. A row on
    a pin that is no supply (EN/UVLO behind a divider) watches none."""
    rows = [r for r in ext.get("pinout") or [] if isinstance(r, dict)]
    words = {w.upper() for w in re.findall(r"[A-Za-z][\w+.]*", param)}
    named = [r for r in rows
             if (nm := str(r.get("name") or "").upper())
             and not _RESET_PIN.match(nm)
             and (nm in words or nm in param.upper().split())]
    power = [str(r.get("pin")) for r in named if r.get("type") == "power_in"]
    if not power:
        if any(r.get("type") in ("input", "analog") for r in named):
            return []
        power = [str(r.get("pin")) for r in rows
                 if r.get("type") == "power_in"]
        if len({part["pads"].get(n) for n in power} - {None}) != 1:
            return []
    return [n for n in power if n in part["pads"]]


def thresholds(parts: list[dict], c_load: dict, parts_dir: Path):
    """([{ref, net, pins, max_v, source}], not_judged notes)."""
    pj = parts_dir / "parts.json"
    bom = checklib.load_json(pj, "parts.json").get("parts", []) \
        if pj.is_file() else []
    lines = {str(p.get("lcsc") or "").strip(): p for p in bom
             if p.get("lcsc")}
    key_by_mpn(parts, bom, parts_dir, lines)
    out, notes = [], []
    for part in parts:
        ref, given = part["ref"], c_load.get(part["ref"]) or {}
        ext = load_extraction(parts_dir, part["lcsc"]) if part["lcsc"] \
            else None
        ext = ext if isinstance(ext, dict) else {}
        found = []
        for net in given.get("rails") or {}:
            one = _load_terms(c_load, ref, net)
            if _num(one, "reset_max_v") is not None:
                found.append((_num(one, "reset_max_v"),
                              _pins(part, net, one.get("pins")),
                              f"constraints rail_budget.loads.{ref}.rails."
                              f"{net}"))
        if found:
            pass
        elif _num(given, "reset_max_v") is not None:
            pins = _pins(part, None, given["pins"]) if given.get("pins") \
                else _supply_pins(part, ext, "")
            found.append((_num(given, "reset_max_v"), pins,
                          f"constraints rail_budget.loads.{ref}"))
            if not pins:
                notes.append(f"{ref}: reset_max_v is given but not which pin "
                             "it watches (give rail_budget.loads."
                             f"{ref}.pins)")
        elif is_gate_driver(part, ext, lines.get(part["lcsc"])):
            continue
        elif ext.get("uvlo"):
            for e in ext["uvlo"]:
                names = {str(x).upper() for x in e.get("pins") or []}
                pins = [str(r.get("pin")) for r in ext.get("pinout") or []
                        if {str(r.get("pin")).upper(),
                            str(r.get("name")).upper()} & names]
                if _num(e, "rising_max_v") is not None and not e.get("ref"):
                    found.append((_num(e, "rising_max_v"),
                                  [n for n in pins if n in part["pads"]],
                                  e.get("source") or f"{part['lcsc']} record: "
                                  "uvlo"))
        else:
            for row in ext.get("abs_max") or []:
                v = threshold_max(row) if isinstance(row, dict) else None
                if v is None:
                    continue
                param = str(row["param"])
                pins = _supply_pins(part, ext, param)
                if pins and _CHOICE.search(param):
                    notes.append(f"{ref}: its {param!r} is one of several "
                                 "settings (give rail_budget.loads."
                                 f"{ref}.reset_max_v for the one in use)")
                    continue
                found.append((v, pins, f"{part['lcsc']} record: {param}"))
        for v, pins, src in found:
            for net in sorted({part["pads"][n] for n in pins}):
                if is_ground(net):
                    continue
                out.append({"ref": ref, "net": net, "max_v": v, "source": src,
                            "pins": [n for n in pins
                                     if part["pads"][n] == net]})
    return out, notes


def viols_for_resets(viols, rows, cons, rail_low) -> list[dict]:
    """One finding per part and net whose threshold reaches the rail's
    lowest voltage. RAIL_LOW: {net: (volts, how)} from the budget walk."""
    stated = {e["net"]: e for e in (cons or {}).get("voltages") or []
              if isinstance(e, dict) and e.get("net")}
    worst: dict[tuple, dict] = {}
    for r in rows:
        key = (r["ref"], r["net"])
        if key not in worst or r["max_v"] > worst[key]["max_v"]:
            worst[key] = r
    seen = []
    for (ref, net), r in sorted(worst.items()):
        lows = []
        if _num(stated.get(net), "min") is not None:
            lows.append((_num(stated[net], "min"),
                         "constraints voltages[].min"))
        if net in rail_low:
            lows.append(rail_low[net])
        basis = "low"
        if not lows:
            nom = _num(stated.get(net), "voltage")
            nom = volts_from_name(net) if nom is None else nom
            basis = "nominal"
            if nom is not None and nom > 0:
                lows.append((nom, "its nominal, no low limit is known"))
        rec = {"ref": ref, "pins": r["pins"], "net": net,
               "reset_max_v": checklib.rnd(r["max_v"], 4),
               "source": r["source"], "basis": basis}
        seen.append(rec)
        if not lows:
            rec["status"] = "unknown"
            continue
        low, how = min(lows)
        rec["rail_low_v"] = checklib.rnd(low, 4)
        rec["status"] = "in_range" if r["max_v"] >= low else "ok"
        if r["max_v"] < low:
            continue
        viols.append(checklib.violation(
            SCRIPT, "error", None, None, net, [ref],
            f"{ref}.{','.join(r['pins'])} on {net} can hold itself in reset "
            f"or shut down: its threshold can sit at {r['max_v']:.4g} V "
            f"({r['source']}) and the rail can be as low as {low:.4g} V "
            f"({how})", SOURCE, kind="reset_threshold_in_range",
            reset_max_v=rec["reset_max_v"], rail_low_v=rec["rail_low_v"],
            basis=basis))
    return seen


class Copper:
    """check_irdrop's solver over the board, loaded once."""

    def __init__(self, pcb: Path):
        self.bg, self.why = None, None
        try:
            bg = geom.load_board(Path(pcb))
            bg.assert_fresh()
            self.bg = bg
        except geom.StaleFillError as exc:
            self.why = f"zones not filled ({exc})"
        except Exception as exc:  # noqa: BLE001
            self.why = f"board geometry did not load ({exc})"

    def drops(self, net: str, source_ref: str, sinks: dict[str, float],
              probe: str | None = None):
        """({ref: volts}, None) or (None, why). PROBE: a part on NET that
        draws nothing and whose drop is wanted too (a sense point)."""
        import check_irdrop  # noqa: PLC0415
        if self.bg is None:
            return None, self.why
        live = {r: a for r, a in sinks.items() if a > 0}
        want = dict(sinks)
        if probe is not None and probe != source_ref:
            want.setdefault(probe, 0.0)
        if not live:
            return {r: 0.0 for r in want}, None
        try:
            layers = [l for l in self.bg.copper_layers
                      if self.bg.net_area(net, l) > 0]
            if not layers:
                return None, f"{net} has no copper"
            entry = {"source_ref": source_ref,
                     "sinks": [{"ref": r, "current_a": a}
                               for r, a in sorted(live.items())]}
            cell, _ = check_irdrop.pick_cell_mm(self.bg, net, layers, entry)
            res = check_irdrop.solve_grid(
                self.bg, entry, net, layers, cell,
                probe_refs=sorted(set(want) - set(sinks)))
        except checklib.CheckError as exc:
            return None, f"{net}: {exc}"
        got = {**res["probe_drops"], **res["sink_drops"]}
        missing = sorted((set(live) | (set(want) - set(sinks))) - set(got))
        if missing:
            return None, (f"{net}: {', '.join(missing)} not connected to "
                          f"{source_ref} on the solver grid")
        return {r: got.get(r, 0.0) for r in want}, None


def check(pcb: Path, cons: dict | None, table: dict | None = None,
          currents: list[dict] | None = None,
          parts_dir: Path | None = None):
    """(violations, seen facts, not_judged notes)."""
    table = table if table is not None else load_table()
    currents = currents if currents is not None else load_currents()
    rb = (cons or {}).get("rail_budget") or {}
    c_src = rb.get("sources") or {}
    c_ser = rb.get("series") or {}
    c_load = rb.get("loads") or {}
    parts = [p for p in load_parts_on_board(pcb) if p["in_bom"]]
    by_ref = {p["ref"]: p for p in parts}
    on_net: dict[str, set[str]] = {}
    for p in parts:
        for n in p["pads"].values():
            on_net.setdefault(n, set()).add(p["ref"])

    viols: list[dict] = []
    not_judged: list[str] = []
    budgets: list[dict] = []
    copper = None
    rail_low: dict[str, tuple[float, str]] = {}

    def load_spec(part: dict, net: str):
        ref = part["ref"]
        given = _load_terms(c_load, ref, net)
        row = _row(table["loads"], part)
        if not given and (not row or "rails" in (c_load.get(ref) or {})):
            return None
        rx = given.get("pins") or (row["supply"] if row else None)
        pins = _pins(part, net, rx)
        if not pins:
            return None
        vmin = _num(given, "vmin_v")
        rows = []
        if vmin is None and row:
            vmin = _num(row, "vmin")
            rows.append(row)
        amps = _num(given, "current_a")
        if amps is None:
            crow = _row(currents, part)
            if crow and _num(crow, "i_supply") is not None:
                amps = crow["i_supply"]
                rows.append(crow)
        return {"ref": ref, "pins": pins, "vmin": vmin, "amps": amps,
                "rows": rows}

    for ref, ent in sorted(c_load.items()):
        nets = set(by_ref[ref]["pads"].values()) if ref in by_ref else set()
        for net in (ent or {}).get("rails") or {}:
            if net not in nets:
                not_judged.append(f"load {ref}: rail_budget.loads.{ref}.rails "
                                  f"names {net}, which none of its pins is on")

    sources_seen = 0
    loads_seen = 0
    for src in parts:
        given = c_src.get(src["ref"]) or {}
        row = _row(table["sources"], src)
        if not given and not row:
            continue
        rx = given.get("pins") or (row or {}).get("out")
        out_nets = sorted({src["pads"][n] for n in _pins(src, None, rx)}
                          - {n for n in src["pads"].values() if is_ground(n)}) \
            if rx else []
        if not out_nets:
            why = ("its pads carry no pin names on this board"
                   if not any(src["fns"].values()) else "no output pin found")
            not_judged.append(f"source {src['ref']} ({src['value']}): {why} "
                              "(give rail_budget.sources."
                              f"{src['ref']}.pins)")
            continue
        sources_seen += 1
        for root_net in out_nets:
            nominal = _num(given, "vout_v")
            if nominal is None:
                nominal = volts_from_name(root_net)
            low, why_low = _low_limit(row, given, nominal)
            src_rows = [row] if row and _num(given, "vout_min_v") is None \
                else []
            # --- walk the rail through series parts
            nodes = []   # {net, up, via, parent, loads, children}
            seen_nets = {root_net}
            stack = [{"net": root_net, "up": src["ref"], "via": None,
                      "parent": None, "depth": 0}]
            while stack:
                node = stack.pop(0)
                nodes.append(node)
                node["children"], node["loads"] = [], []
                skip = {node["up"]}
                for ref in sorted(on_net.get(node["net"], ())):
                    if ref in skip or ref == src["ref"]:
                        continue
                    part = by_ref[ref]
                    nets = set(part["pads"].values())
                    if (len(part["nums"]) == 2 and len(nets) == 2
                            and (_SERIES_REF.match(ref) or ref in c_ser)):
                        other = next(iter(nets - {node["net"]}))
                        if (is_ground(other) or other in seen_nets
                                or other in src["pads"].values()
                                or node["depth"] >= MAX_DEPTH):
                            continue
                        seen_nets.add(other)
                        child = {"net": other, "up": ref, "via": ref,
                                 "parent": node, "depth": node["depth"] + 1}
                        node["children"].append(child)
                        stack.append(child)
                        continue
                    spec = load_spec(part, node["net"])
                    if spec:
                        node["loads"].append(spec)

            def through(node) -> tuple[float, list[str]]:
                amps, miss = 0.0, []
                for ld in node["loads"]:
                    if ld["amps"] is None:
                        miss.append(f"{ld['ref']} has no current")
                    else:
                        amps += ld["amps"]
                for ch in node["children"]:
                    a, m = through(ch)
                    amps += a
                    miss += m
                node["amps"], node["miss"] = amps, miss
                return amps, miss

            through(nodes[0])
            sense = given.get("sense")
            held = None
            if sense is not None:
                on = set((by_ref.get(sense) or {"pads": {}})["pads"].values())
                # a series part (the inductor) sits on two: its far side
                held = next((n for n in reversed(nodes) if n["net"] in on),
                            None)
                if held is None:
                    not_judged.append(
                        f"source {src['ref']}: its sense part {sense!r} is "
                        f"not on {root_net} or a net fed from it, so the "
                        "budget counts from the source's own pad")
                else:
                    held["sense"] = sense
            if low is not None and all(r.get("verified") is True
                                       for r in src_rows):
                for node in nodes:
                    drop, n = 0.0, node
                    while n["parent"] is not None and not n.get("sense"):
                        drop += (_num(c_ser.get(n["via"]) or {},
                                      "dcr_max_ohm") or 0.0) * n["amps"]
                        n = n["parent"]
                    at = (low - drop, f"{src['ref']}'s low limit" + (
                        f" less {drop * 1e3:.0f} mV of series parts"
                        if drop else ""))
                    rail_low[node["net"]] = min(
                        at, rail_low.get(node["net"], at))
            if not any(ld["vmin"] is not None for n in nodes
                       for ld in n["loads"]):
                continue
            if copper is None:
                copper = Copper(pcb)
            for node in nodes:
                sinks = {ld["ref"]: ld["amps"] or 0.0 for ld in node["loads"]}
                sinks.update({ch["via"]: ch["amps"]
                              for ch in node["children"]})
                node["drops"], node["copper_why"] = copper.drops(
                    node["net"], node["up"], sinks, node.get("sense"))
                node["unrouted"] = (node["drops"] is None
                                    and unrouted(node["copper_why"]))

            for node in nodes:
                for ld in node["loads"]:
                    if ld["vmin"] is None:
                        continue
                    loads_seen += 1
                    viols_for_load(viols, not_judged, budgets, src, root_net,
                                   low, why_low, src_rows, node, ld, c_ser)
    rows, notes = thresholds(
        parts, c_load, parts_dir or Path(pcb).resolve().parent.parent / "parts")
    not_judged += notes
    seen = {"sources": sources_seen, "loads": loads_seen,
            "budgets": budgets,
            "resets": viols_for_resets(viols, rows, cons, rail_low)}
    return viols, seen, not_judged


_UNROUTED = re.compile(r"has no copper|disconnected from the source|"
                       r"not connected to \S+ on the solver grid")


def unrouted(why: str | None) -> bool:
    """A copper miss that means the rail isn't routed yet (no copper, or the
    loads not joined to the source), not a solver failure."""
    return bool(why) and bool(_UNROUTED.search(why))


def viols_for_load(viols, not_judged, budgets, src, root_net, low, why_low,
                   src_rows, node, ld, c_ser):
    chain = []
    n = node
    while n is not None:
        chain.append(n)
        n = None if n.get("sense") else n["parent"]
    chain.reverse()
    steps, missing, rows = [], [], list(src_rows) + list(ld["rows"])
    total = 0.0
    if why_low:
        missing.append(f"source {src['ref']}: {why_low}")
    missing += chain[0]["miss"] if chain else []
    for i, n in enumerate(chain):
        sink = chain[i + 1]["via"] if i + 1 < len(chain) else ld["ref"]
        if n["drops"] is None:
            missing.append(f"copper of {n['net']}: {n['copper_why']}")
        else:
            d = n["drops"].get(sink, 0.0)
            total += d
            steps.append({"what": f"{n['net']} copper {n['up']}->{sink}",
                          "mv": checklib.rnd(d * 1e3)})
            if n.get("sense") and n["sense"] != n["up"]:
                back = n["drops"][n["sense"]]
                total -= back
                steps.append({"what": "made up by the source, which holds "
                              f"{n['net']} at {n['sense']}",
                              "mv": checklib.rnd(-back * 1e3)})
        if i + 1 < len(chain):
            ser = chain[i + 1]
            dcr = _num(c_ser.get(ser["via"]) or {}, "dcr_max_ohm")
            if dcr is None:
                missing.append(f"{ser['via']} has no dcr_max_ohm")
            else:
                d = dcr * ser["amps"]
                total += d
                steps.append({"what": f"{ser['via']} {dcr:g} ohm x "
                              f"{ser['amps'] * 1e3:.0f} mA",
                              "mv": checklib.rnd(d * 1e3)})
    held = chain[0].get("sense")
    path = [src["ref"]] + ([held] if held else []) + \
        [n["via"] for n in chain[1:]] + [ld["ref"]]
    pins = ",".join(ld["pins"])
    where = f"{ld['ref']}.{pins} on {node['net']}"
    rec = {"load": ld["ref"], "pins": ld["pins"], "net": node["net"],
           "path": path, "vmin_v": ld["vmin"], "steps": steps,
           "drop_mv": checklib.rnd(total * 1e3), "missing": missing}
    budgets.append(rec)
    unverified = [r.get("mpn") or r.get("match") for r in rows
                  if r.get("verified") is not True]
    if low is None:
        rec["status"] = "unknown"
        msg = (f"{where}: no budget, {src['ref']} ({src['value']}) on "
               f"{root_net} has no low limit: {why_low}")
        if unverified:
            not_judged.append(msg + f" [unverified: {', '.join(unverified)}]")
            return
        viols.append(checklib.violation(
            SCRIPT, "warning", None, None, node["net"], path, msg, SOURCE,
            kind="rail_budget_unknown", missing=missing))
        return
    v_at = low - total
    margin = v_at - ld["vmin"]
    rec.update(source_low_v=checklib.rnd(low, 4), v_at_v=checklib.rnd(v_at, 4),
               margin_mv=checklib.rnd(margin * 1e3))
    terms = " + ".join(f"{s['mv']:g} mV {s['what']}" for s in steps) or "0"
    body = (f"{where} gets {v_at:.3f} V against its {ld['vmin']:g} V "
            f"minimum ({margin * 1e3:+.1f} mV): {src['ref']} "
            f"({src['value']}) low limit {low:.3f} V - ({terms})")
    if margin < 0:
        rec["status"] = "short"
        if unverified:
            not_judged.append(body + f" [unverified: {', '.join(unverified)}]")
            return
        if missing:
            body += ("; it leaves out: " if held else
                     "; and the drop is a lower bound: ") + "; ".join(missing)
        viols.append(checklib.violation(
            SCRIPT, "error", None, None, node["net"], path, body, SOURCE,
            kind="rail_budget_short", load=ld["ref"],
            margin_mv=rec["margin_mv"],
            v_at_v=rec["v_at_v"], vmin_v=ld["vmin"], steps=steps,
            missing=missing))
    elif missing:
        rec["status"] = "unknown"
        msg = body + "; not judged, it leaves out: " + "; ".join(missing)
        if any(n.get("unrouted") for n in chain):
            rec["status"] = "not_judged"
            rec["reason"] = "rail_unrouted"
            not_judged.append("rail_unrouted: " + msg)
            return
        if unverified:
            not_judged.append(msg + f" [unverified: {', '.join(unverified)}]")
            return
        viols.append(checklib.violation(
            SCRIPT, "warning", None, None, node["net"], path, msg, SOURCE,
            kind="rail_budget_unknown", load=ld["ref"],
            margin_mv=rec["margin_mv"],
            missing=missing))
    else:
        rec["status"] = "ok"


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints")
    ap.add_argument("--table", default=str(TABLE),
                    help="the source/load table (reference/rail_budget.yaml)")
    ap.add_argument("--parts", help="parts dir (default <ws>/parts)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cons = None
    if args.constraints:
        cons = json.loads(Path(args.constraints).read_text(encoding="utf-8"))
    viols, seen, not_judged = check(
        pcb, cons, load_table(Path(args.table)),
        parts_dir=Path(args.parts) if args.parts else None)
    return checklib.report(
        SCRIPT, pcb, viols, checked=[seen],
        nothing_to_judge=None if seen["loads"] or seen["resets"] else
        "no load with a minimum supply on a rail from a source with a "
        "low-limit record, and no part with a reset threshold on record",
        not_judged=not_judged), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
