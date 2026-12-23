"""check_amp_input.py - an amplifier's input coupling capacitor settles
before the part's DC-detect fault trips (P8 verify suite, #1612).

The hit: a TPA3118 board with 2.2 uF input capacitors. Pull the audio plug
and one input of the pair ramps to its 3 V bias through the capacitor and
the 60 kohm input while the other already sits there. The amplifier sees
that ramp as DC. It stays over the DC-detect threshold for up to 465 ms, the
part waits 420 ms, and it shuts down with a fault. ERC, DRC and an
audio-band simulation all pass.

What it reads, from the board's own <board>.net beside the .kicad_pcb:
  - an amplifier: a part whose value or lib part matches a row of
    reference/amp_inputs.yaml (input pins, bias, impedance per gain setting,
    DC-detect window and threshold)
  - its gain: the divider on the gain pin, matched to the row's settings by
    its ratio; one that can't be read is taken at the slowest setting
  - its supply: constraints.json `voltages` and the rail's name, the lower
    of the two; one that can't be read is taken at the table's lowest
  - every fitted capacitor on an input pin, straight or through one series
    resistor or bead; parallel ones add. The tolerance comes from the
    part's parts.json row, its value text, or its dielectric class

The time over the threshold is C x Zi x ln(bias / input threshold), with the
capacitor and Zi at the top of their tolerance and the input threshold the
output offset over the gain. An input with no capacitor (DC coupled) or tied
to ground is left out.

Finding:
  dc_detect_slow_input  warning, one per amplifier: that time is over the
                        window. Gives the time, the window and the largest
                        capacitor that fits

CLI: --pcb board.kicad_pcb [--netlist board.net] [--constraints c.json]
     [--parts parts_dir] [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
from check_cap_load import Board, _prefix, _row  # noqa: E402
from check_ratings import volts_from_name  # noqa: E402
from check_straps import find_netlist  # noqa: E402
from engcalc import parse_value  # noqa: E402
from netlist_audit import _is_ground_name, parse_netlist  # noqa: E402
from tolerance import part_tolerance  # noqa: E402

SCRIPT = "check_amp_input"
SOURCE = SCRIPT
TABLE = HERE.parent / "reference" / "amp_inputs.yaml"

RATIO_TOL = 0.04     # a gain divider this close to a setting's ratio is it


def load_table(path: Path = TABLE) -> list[dict]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["amps"]
    for r in rows:
        r["_re"] = re.compile(r["match"], re.I)
    return rows


def _fn(name: str) -> str:
    """A pin's name without the _<number> KiCad adds to a repeated one."""
    return re.sub(r"_\d+$", "", name or "")


def _pin_nets(board: Board, ref: str, pattern: str) -> list[tuple[str, str]]:
    """(name, net) of the part's pins whose name matches."""
    rx = re.compile(pattern, re.I)
    return sorted({(_fn(f), net)
                   for net, f, _ in board.pins.get(ref, {}).values()
                   if rx.search(_fn(f))})


def _fitted(board: Board, ref: str) -> bool:
    return not board.comps.get(ref, {}).get("dnp")


def _two_pins(board: Board, net: str, prefixes: tuple[str, ...]):
    """(ref, far net) of the fitted 2-pin parts on a net."""
    for m in board.nets.get(net, []):
        ref = m["ref"]
        if _prefix(ref) in prefixes and _fitted(board, ref):
            far = board.two_pin(ref, m["pin"], net)
            if far is not None and far != net:
                yield ref, far


# --------------------------------------------------------------- the inputs

def parts_rows(pcb: Path, parts_dir: Path | None) -> dict[str, dict]:
    """ref -> its parts.json row: the file beside the board, else the parts
    dir's."""
    for p in (pcb.parent / "parts.json",
              *((parts_dir / "parts.json",) if parts_dir else ())):
        if not p.is_file():
            continue
        data = checklib.load_json(p, "parts.json")
        rows = data.get("parts") if isinstance(data, dict) else data
        return {str(ref): r for r in rows or [] if isinstance(r, dict)
                for ref in (r.get("refs") or r.get("refdes") or [])}
    return {}


def _attr_tol(row: dict) -> str | None:
    attrs = row.get("attributes") or {}
    if isinstance(attrs, list):
        attrs = {a.get("name"): a.get("value") for a in attrs
                 if isinstance(a, dict)}
    return next((str(v) for k, v in attrs.items()
                 if str(k).lower().startswith("tolerance") and v), None)


def cap_max(board: Board, ref: str, rows: dict) -> tuple[float, str] | None:
    """(the capacitor at the top of its tolerance, where that came from)."""
    comp, row = board.comps.get(ref, {}), rows.get(ref) or {}
    text, bom = comp.get("value") or "", str(row.get("value") or "")
    nom = parse_value(text) or parse_value(bom)
    if not nom:
        return None
    tol = row.get("tolerance") or _attr_tol(row)
    p = part_tolerance("C", f"{text} {bom}".strip(), tol, nom=nom)
    return p.hi, f"{_fmt_c(nom)} +{(p.hi / nom - 1) * 100:.0f} % ({p.source})"


def gain_state(board: Board, ref: str, row: dict) -> dict | None:
    """The gain setting the part's divider picks, or None when it can't be
    read (no divider, or a ratio the datasheet doesn't list)."""
    g = row["gain"]
    pins = _pin_nets(board, ref, f"^{re.escape(g['pin'])}$")
    if len({n for _, n in pins}) != 1:
        return None
    net = pins[0][1]
    if _is_ground_name(net):
        return None
    top_nets = {n for _, n in _pin_nets(board, ref,
                                        f"^{re.escape(g['top'])}$")}
    down, up = [], []
    for r, far in _two_pins(board, net, ("R",)):
        ohms = board.value(r)
        if not ohms:
            return None
        if _is_ground_name(far):
            down.append(ohms)
        elif far in top_nets:
            up.append(ohms)
        else:
            return None
    if not down:
        return None

    def ratio(gnd, top):
        return gnd / (gnd + top) if top else 0.0

    r_gnd = 1 / sum(1 / o for o in down)
    got = ratio(r_gnd, 1 / sum(1 / o for o in up) if up else None)
    best = min(g["states"],
               key=lambda s: abs(ratio(s["r_gnd"], s["r_top"]) - got))
    return best if abs(ratio(best["r_gnd"], best["r_top"]) - got) \
        <= RATIO_TOL else None


def supply_volts(board: Board, ref: str, row: dict,
                 constraints: dict | None) -> float | None:
    """The amplifier's supply, the lowest figure given for its rail: a
    `voltages` entry is the rail's worst case, so it can be the high end."""
    nets = {n for _, n in _pin_nets(board, ref, row["threshold"]["supply"])}
    stated = {e.get("net"): e.get("voltage")
              for e in (constraints or {}).get("voltages") or []}
    volts = [v for n in nets for v in (stated.get(n), volts_from_name(n))
             if isinstance(v, (int, float)) and v > 0]
    return float(min(volts)) if volts else None


def output_threshold(points: list, volts: float | None) -> float:
    """The output offset that trips at a supply, between the table's points;
    past either end, that end's (a lower threshold is slower to clear)."""
    pts = sorted((float(v), float(o)) for v, o in points)
    if volts is None or volts <= pts[0][0]:
        return pts[0][1]
    for (v0, o0), (v1, o1) in zip(pts, pts[1:]):
        if volts <= v1:
            return o0 + (o1 - o0) * (volts - v0) / (v1 - v0)
    return pts[-1][1]


def settle_factor(row: dict, state: dict, offset: float) -> float:
    """ln(bias / input threshold): how many time constants the ramp stays
    over the DC-detect threshold."""
    return max(0.0, math.log(
        row["bias_v"] / (offset / 10 ** (state["gain_db"] / 20))))


def input_caps(board: Board, amp: str, net: str
               ) -> tuple[list[str], list[str], float]:
    """(capacitors, series parts, series ohms) on an input pin's net: the
    ones on the pin, else the ones behind one series resistor or bead."""
    caps = sorted({r for r, _ in _two_pins(board, net, ("C",))})
    for r, far in _two_pins(board, net, ("R", "FB", "L")):
        if _is_ground_name(far) or volts_from_name(far) is not None:
            continue
        behind = sorted({c for c, _ in _two_pins(board, far, ("C",))}
                        - set(caps))
        if behind:
            ohms = board.value(r) if _prefix(r) == "R" else 0.0
            return sorted(caps + behind), [r], ohms or 0.0
    return caps, [], 0.0


# ---------------------------------------------------------------- the check

def _fmt_c(c: float) -> str:
    for unit, k in (("uF", 1e-6), ("nF", 1e-9)):
        if c >= k:
            return f"{c / k:.3g} {unit}"
    return f"{c * 1e12:.3g} pF"


def judge_amp(board: Board, ref: str, row: dict, constraints: dict | None,
              rows: dict) -> tuple[list[dict], list[dict], list[str]]:
    part = board.comps[ref].get("value") or ref
    state, volts = gain_state(board, ref, row), \
        supply_volts(board, ref, row, constraints)
    offset = output_threshold(row["threshold"]["points"], volts)
    assumed = []
    if volts is None:
        low = min(row["threshold"]["points"])[0]
        assumed.append(f"the supply's volts weren't found, so {low:g} V was "
                       "used (declare the rail in constraints `voltages`)")
    if state is None:
        state = max(row["gain"]["states"], key=lambda s: s["zi_ohm"]
                    * settle_factor(row, s, offset))
        assumed.append(f"the gain setting on {row['gain']['pin']} wasn't "
                       f"read, so the slowest, {state['gain_db']} dB, was "
                       "used")
    k = settle_factor(row, state, offset)
    window, records, not_judged, slow = row["window_s"], [], [], []
    for name, net in _pin_nets(board, ref, row["inputs"]):
        if _is_ground_name(net):
            continue                         # tied off (PBTL)
        caps, series, ohms = input_caps(board, ref, net)
        if not caps:
            continue                         # DC coupled: nothing ramps
        tops = {c: cap_max(board, c, rows) for c in caps}
        bad = [c for c, t in tops.items() if t is None]
        if bad:
            not_judged.append(f"{ref} {name}: can't read the value of "
                              f"{', '.join(bad)}")
            continue
        zi = state["zi_ohm"] * (1 + row["zi_tol"]) + ohms
        c_top = sum(t[0] for t in tops.values())
        rec = {"ref": ref, "pin": name, "net": net, "caps": caps,
               "series": series, "c_max_f": c_top, "zi_max_ohm": zi,
               "gain_db": state["gain_db"], "supply_v": volts,
               "settle_s": checklib.rnd(c_top * zi * k, 4),
               "window_s": window, "assumed": assumed}
        records.append(rec)
        if c_top * zi * k > window:
            slow.append((c_top * zi * k, zi, name, caps, tops, series, net))
    if not slow:
        return [], records, not_judged
    t, zi, name, caps, tops, series, net = max(slow, key=lambda s: s[0])
    all_caps = sorted({c for s in slow for c in s[3]})
    fits = window / (zi * k)
    msg = (f"{ref} ({part}): with the audio source unplugged or at power-up, "
           f"input {name} takes up to {t * 1e3:.0f} ms to charge "
           + " and ".join(f"{c} {tops[c][1]}" for c in caps)
           + (f" through {series[0]}" if series else "")
           + f" and clear the DC-detect threshold; the part shuts down after "
           f"{window * 1e3:.0f} ms. That is {k:.2f} time constants of the "
           f"capacitor and {zi / 1e3:.3g} kohm at {state['gain_db']} dB gain"
           + (f" and {volts:g} V" if volts is not None else "")
           + f". Use {_fmt_c(fits)} or less, tolerance included, on "
           f"{', '.join(s[2] for s in slow)} ({', '.join(all_caps)}), and "
           "hold the shutdown pin low at power-up until the inputs settle")
    if any(tops[c][0] >= state["c_rec"] for c in caps):
        msg += (f". The datasheet's own table lists {_fmt_c(state['c_rec'])} "
                "at this gain for its low-end response, and allows ten times "
                "less where -3 dB at 20 Hz will do")
    if assumed:
        msg += ". Assumed: " + "; ".join(assumed)
    return [checklib.violation(
        SCRIPT, "warning", None, None, net, [ref, *all_caps], msg, SOURCE,
        kind="dc_detect_slow_input", pin=name,
        settle_ms=checklib.rnd(t * 1e3, 0), window_ms=window * 1e3,
        c_fits_uf=checklib.rnd(fits * 1e6, 2), gain_db=state["gain_db"],
        supply_v=volts)], records, not_judged


def check(pcb: Path, netlist: Path | None = None,
          constraints: dict | None = None, parts_dir: Path | None = None,
          table: list[dict] | None = None):
    """(violations, input records, not judged, why there was nothing)."""
    table = load_table() if table is None else table
    netlist = netlist or find_netlist(pcb)
    if netlist is None:
        amps = sorted(ref for ref, fp in geom.load_board(pcb).footprints.items()
                      if any(r["_re"].search(fp.get("value") or "")
                             for r in table))
        return [], [], [], (
            f"no netlist beside the board, so {', '.join(amps)} inputs "
            "weren't read" if amps else
            "no amplifier with a reference/amp_inputs.yaml row")
    board = Board(parse_netlist(netlist))
    rows = parts_rows(pcb, parts_dir)
    viols, records, not_judged, seen = [], [], [], 0
    for ref in sorted(board.comps):
        row = _row(board.comps[ref], table)
        if row is None or not _fitted(board, ref):
            continue
        seen += 1
        if not row.get("verified"):
            not_judged.append(f"{ref}: [unverified: {row['mpn']} row in "
                              "reference/amp_inputs.yaml]")
            continue
        v, r, n = judge_amp(board, ref, row, constraints, rows)
        viols, records, not_judged = viols + v, records + r, not_judged + n
    if records:
        why = None
    elif seen:
        why = "no amplifier input with a coupling capacitor it could judge"
    else:
        why = "no amplifier with a reference/amp_inputs.yaml row"
    return viols, records, not_judged, why


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--netlist")
    ap.add_argument("--constraints")
    ap.add_argument("--parts", help="P3 parts dir, for parts.json when none "
                    "is beside the board")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    nl = Path(args.netlist) if args.netlist else None
    if nl is not None and not nl.is_file():
        raise checklib.CheckError(f"netlist not found: {nl}")
    cons = checklib.load_json(args.constraints, "constraints") \
        if args.constraints else None
    viols, records, not_judged, why = check(
        pcb, nl, cons, Path(args.parts) if args.parts else None)
    return checklib.report(SCRIPT, pcb, viols, inputs=records,
                           nothing_to_judge=why,
                           not_judged=not_judged), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
