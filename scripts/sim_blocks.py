#!/usr/bin/env python3
"""sim_blocks: the schematic's functional blocks as simulation testbenches.

Parent: circuit simulation of a schematic's functional blocks

In full: transient / AC / noise testbenches, worst case and Monte Carlo over
tolerance and temperature, each block reduced to the model that answers its
question.

The netlist's regulators, op-amp stages, clamps and power sequencing become
eng.sim.blocks benches (the physics and bounds live there; this file only
reads the board), run side by side through eng.sim.bench, and land in
<ws>/reports/sim_blocks.json:

    {"schema": "pcb-flow/sim-blocks/1", "status": "pass" | "finding",
     (a check that could not be judged, a varied point that did not run,
     is a finding with "unjudged": true; so is a board with blocks and none
     of them judged, say as nobody declared their input rail)
     "coverage": {"blocks", "simulated", "judged", "skipped", "ratio"},
     (a block that ran with nothing to judge, or with a bound that
     straddled its range and no finding, is "reported"; it counts as
     judged when its other bounds passed; ratio is simulated / blocks)
     "findings": [failed checks, with the block and its margin; "ends"
     when judged at both ends of a range, eng.sim.bench],
     "reported"?: [checks judged at both ends of a range the board leaves
     open (a pin's ESD r_on) that pass at one end and fail at the other:
     not findings; the note names the end that failed. Also a boost's
     phase margin over its floor: the model's boost loop missed its
     measurement, so it is never a pass; an LDO's load step under its
     limit the same, and a switcher's on a loop the bench designed, a
     boost's input current at start and an ESD strike's first peak (the
     kinds with rely: false in eng/sim/margins.yaml). And any
     switcher's phase margin,
     over or under: the netlist does not say which parts are the loop's
     network or the amp's gm, so the bench designed its own or took the one
     the chip's datasheet draws],
     "thin"?: [checks that pass, but by less than the model's own error on
     measured boards (eng/sim/MEASURED.md): not findings; "want" is the
     value that covers it. Judged this way: a switcher's load step and
     phase margin, its ripple (where constraints power ripple_pct gives the
     rail a limit), a surge clamp and an input's inrush; the room each needs
     is in eng/sim/margins.yaml],
     "esd_upstream"?: [{"block", "at" (the connector), "volts": {part: the
     peak across it}}: series parts between a connector and its clamp, and
     what an ESD strike puts across each while it holds. A small chip
     resistor may arc over at less, so a pin check passes only if it also
     passes with them arced over],
     "esd_ports"?: [{"block", "line", "at" (the connectors its ESD strike
     comes in at, [] when none was found), "net" (the one they are on),
     "through" (parts between them and the clamp), "as_wire"? (those of
     them with no model here: a fuse, a diode or a FET, whose own drop is
     not counted), "why"? (what was passed, or why there is none)}],
     "surge_ports"?: [{"block", "line", "ports": [{"ref", "net", "through"
     (parts between it and the clamp), "output" (it feeds a cable from a
     supply made on this board)}], "surge": "judged" | "not needed" |
     "not stated", "why"}: each clamped supply line, the connectors its
     surge comes in at, and whether constraints surge.ports (check_surge's)
     asks for one. "not stated": the surge is run, but a failed bound is in
     "reported" and "why" names the missing fact],
     "undecided"?: [checks whose verdict turns on an input the board does
     not state (a load's edge, an LDO's loop bandwidth, a switcher's
     compensation or its amp's gm, a converter's enable delay): "input", the default "taken", "ok" with it and its
     "margin"; pin the input, then rerun],
     "not_checked"?: [{"block", "kind", "what", "why"}: what a block's model
     cannot say at all, such as the load step and loop of a buck that is not
     peak current mode, or the ripple, inductor peak and full load of a chip
     without a clock (PFM): no number is given, so read the datasheet's plot
     or measure it],
     "blocks": [eng.sim.bench results, without decks],
     "skipped": [{"kind", "ref", "why", "finding"?}] (finding: true, e.g. a
     reversed TVS, is also in findings), "models": [vendor model lookups],
     "elapsed_s", "workers"}

A failed check is a finding for the design agent to weigh, never a veto:
the exit code is 0 unless the tool itself failed (2). Every value the board
does not say is filled with a stated default and listed in the block's
"assumed". Decks go to <ws>/reports/sim_blocks/<id>.cir for review.

What it finds:
    regulator  a U with an LX/SW pin and an inductor on it (buck, or boost
               when the inductor's far end is the input; a boost with no OUT
               pin feeds its output through a diode of its own, and the FB
               divider picks between several), or IN and OUT pins (LDO); vout
               from the FB divider and regulator_vref.yaml, else
               the rail; fsw from converter_fsw.yaml; a switcher's soft
               start, control mode and, where its datasheet draws one, control
               loop from converter_control.yaml
    stage      each op-amp unit (+IN/-IN/OUT pins, a part in
               opamp_drive.yaml or a vendor model in spice_models.yaml):
               its R/C/L network out to the ICs or connectors that drive it
    protect    a TVS or zener to ground, and each I/O line of an ESD array,
               with the series parts up to the IC pin it guards, struck at
               its connector: behind the series R or L before the clamp
               when that is where the connector is
    sequence   two or more regulators from one input, their enables read
               from the netlist (own input, divider, RC, power good)
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import time
from collections import deque
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
for _p in (str(ROOT), str(SCRIPTS), str(SCRIPTS / "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import yaml  # noqa: E402

import check_current  # noqa: E402
import check_esd  # noqa: E402
import check_ldo_esr as ldo_esr  # noqa: E402
import check_surge  # noqa: E402
import checklib  # noqa: E402
import engcalc  # noqa: E402
import signal_limits  # noqa: E402
import sim_board as sb  # noqa: E402
import surgelib  # noqa: E402
from lib import env, mlcc, pdnlib  # noqa: E402

from eng.sim import bench as eng_bench  # noqa: E402
from eng.sim import blocks as eng_blocks  # noqa: E402
from eng.sim import esd_loop  # noqa: E402
from eng.sim.blocks.regulator import PFM, q_of_ramp  # noqa: E402
from eng.sim.models import ModelStore  # noqa: E402
from eng.sim.ngspice import NgSpice  # noqa: E402

SCRIPT = "sim_blocks"
RAIL_SLACK = 0.01   # a divider's vout may sit this far past its tolerances
                    # from the rail's declared voltage (E-series rounding)
SCHEMA = "pcb-flow/sim-blocks/1"
REF = ROOT / "reference"

LX_FN = re.compile(r"^(LX|SW)\d?$")
IN_FN = re.compile(r"^(V?IN\d?|PVIN\d?)$")
OUT_FN = re.compile(r"^(V?OUT\d?|VO)$")
PG_FN = re.compile(r"^N?(PG|PGOOD|POK|PWRGD)$")
EN_FN = re.compile(r"^N?(EN\d?|ENABLE|SHDN|ON)$")
VCC_FN = re.compile(r"^(V\+|VCC|VDD|VS\+|V_?POS|\+VS|VS)$")
VEE_FN = re.compile(r"^(V-|VEE|VSS|VS-|V_?NEG|-VS|GND)$")
OPAMP_IN = [re.compile(r"^([+-])IN([A-D])?$"),
            re.compile(r"^IN([A-D])([+-])$"),
            re.compile(r"^IN([+-])([A-D])?$"),
            re.compile(r"^([-+])$")]
OPAMP_OUT = re.compile(r"^V?OUT([A-D])?$")
OPAMP_FAMILY = re.compile(
    r"^(OPA\d|OPA2|TL0[78]|LM358|LM324|LM2904|LMV\d|TLV\d|TLC2|NE553|"
    r"MCP6\d|AD8[0-6]\d|ADA4|LT1\d|LTC6|OP\d|TSV\d|NCS\d|SGM8)", re.I)
OPAMP_LIB = "Amplifier_Operational:"  # KiCad's own op-amp library
# voltage references have VIN/VOUT pins but no load-step or loop to check
VREF_FAMILY = re.compile(r"^(?:LT1460|LT1236|LT1019|LT1021|LT1027|LT665\d|"
                         r"LTC665\d|REF\d|ADR\d|MAX60\d\d|MCP15\d\d|"
                         r"ISL21\d\d|LM4040|LM4041|LM4050|LM4120|LM4132|"
                         r"TL431|REF3\d)", re.I)
ESD_ARRAY = re.compile(r"USBLC6|PESD\d|TPD\d|SRV05|RCLAMP|ESDA|IP4220|"
                       r"SP05|ESD5|ESD7|ESD9", re.I)
EN_PIN_TH = 1.2       # an EN pin's rising threshold when nothing says
STAGE_MAX_PARTS = 60  # a stage bigger than this is not one block
PROTECT_HOPS = 3
PORT_HOPS = 5         # parts between a supply's clamp and its connector
PORT_OHM = 10.0       # a surge still gets through a series resistor up to this
WIRE_OHM = 0.01       # a series resistor up to this is a jumper: wire
DEFAULT_FSW = 500e3
DEFAULT_TSS = 1e-3    # the regulator bench's own, for a switcher


def _rows(name: str, key: str) -> list[dict]:
    p = REF / name
    if not p.is_file():
        return []
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get(key) or []


def _row(rows: list[dict], *texts) -> dict | None:
    for r in rows:
        if any(t and re.search(r["match"], t, re.I) for t in texts):
            return r
    return None


class Board:
    """The netlist, parts and rails, with the lookups the finders share."""

    def __init__(self, board, parts, cons, rails):
        self.b, self.parts, self.cons, self.rails = board, parts, cons, rails
        self.comps = board["comps"]
        self.model = sb.build_model(board, parts, rails)
        self.gnd = self.model["grounds"]
        self.group = sb._groups_by_zero_ohm(self.model)
        self.on: dict[str, list[dict]] = {}
        for e in self.model["elems"]:
            for n in e["nets"]:
                self.on.setdefault(n, []).append(e)
        self.pins_on: dict[str, list[tuple[str, str]]] = {}
        for c in self.comps.values():
            for pin, p in c["pins"].items():
                self.pins_on.setdefault(p["net"], []).append((c["ref"], pin))
        self.npins = {n: len(v) for n, v in self.pins_on.items()}
        self.power = {e.get("net"): e for e in (cons or {}).get("power") or []
                      if isinstance(e, dict)}

    def mpn(self, ref: str) -> str:
        c = self.comps[ref]
        return (self.parts.get(ref) or {}).get("mpn") or c.get("mpn") or \
            c["value"]

    def texts(self, ref: str) -> list[str]:
        c = self.comps[ref]
        return [c["value"], c.get("mpn", ""),
                (self.parts.get(ref) or {}).get("mpn", "")]

    def lcsc(self, ref: str) -> str:
        """The part's LCSC code, from the netlist or parts.json."""
        return self.comps[ref].get("lcsc") or \
            (self.parts.get(ref) or {}).get("lcsc") or ""

    def pin_net(self, c: dict, rx) -> str | None:
        for p in c["pins"].values():
            if any(rx.match(f) for f in p["fn"]):
                return p["net"]
        return None

    def volts(self, net: str | None) -> float | None:
        if net in self.gnd:
            return 0.0
        r = self.rails.get(net)
        if r:
            return r[0]
        g = self.group.get(net)
        for n, (v, _s) in self.rails.items():
            if self.group.get(n) == g:
                return v
        return None

    def same(self, a, b) -> bool:
        return a is not None and b is not None and \
            self.group.get(a, a) == self.group.get(b, b)

    def caps_to_ground(self, net: str) -> list[dict]:
        g = self.group.get(net, net)
        return [e for e in self.model["elems"] if e["kind"] == "C" and
                any(n in self.gnd for n in e["nets"]) and
                any(self.group.get(n, n) == g for n in e["nets"])]

    def c_small(self, e: dict, vdc: float) -> dict:
        """A capacitor's typical value with vdc across it (lib/mlcc): `dc`
        for a swing of volts, `ac` for the millivolts of a loop or ripple,
        and where the step between them came from (mlcc.ac_fraction)."""
        c, part = self.comps[e["ref"]], self.parts.get(e["ref"])
        text = " ".join([(part or {}).get("description") or ""] + [
            str(v) for v in ((part or {}).get("attrs") or {}).values()])
        mpn = (part or {}).get("mpn", "")
        got = mlcc.c_eff(e["value"], vdc, footprint=c.get("footprint", ""),
                         value=c["value"], text=text, mpn=mpn,
                         rated_v=sb.cap_rating(c, part)[0])
        frac, src = mlcc.ac_fraction(got["kind"], mpn)
        return {"dc": got["c_eff"], "ac": got["c_eff"] * frac, "src": src}

    def active_pins(self, net: str, skip: set = frozenset()) -> list[str]:
        """Refs of non-passive comps with a pin on net."""
        return [r for r, _p in self.pins_on.get(net, [])
                if self.comps[r]["kind"] not in sb.PASSIVE_KINDS
                and r not in skip]

    def current(self, net: str) -> float | None:
        e = self.power.get(net)
        if e and isinstance(e.get("current_a"), (int, float)):
            return float(e["current_a"])
        for n, e in self.power.items():
            if self.same(n, net) and isinstance(e.get("current_a"),
                                                (int, float)):
                return float(e["current_a"])
        return None

    def ripple_pct(self, net: str) -> float | None:
        """The rail's ripple_pct, when its constraints state one."""
        return next((float(e["ripple_pct"]) for n, e in self.power.items()
                     if (n == net or self.same(n, net)) and isinstance(
                         e.get("ripple_pct"), (int, float))), None)

    def r_tol(self, ref: str) -> float:
        return sb.r_tolerance(self.b, self.parts, ref)


def _dielectric(bd: Board, ref: str) -> str | None:
    txt = " ".join([bd.comps.get(ref, {}).get("value", ""),
                    sb.attr(bd.parts.get(ref), r"Dielectric|Temperature "
                            r"Coeff|^TC") or ""]).upper()
    for d in ("C0G", "NP0", "X7R", "X5R", "X7S", "X6S", "Y5V"):
        if d in txt:
            return "C0G" if d == "NP0" else d
    return None


def _part(bd: Board, e: dict, node) -> dict:
    out = {"ref": e["ref"], "kind": e["kind"],
           "nodes": [node(n) for n in e["nets"]], "value": e["value"]}
    if e["kind"] == "R":
        out["tol"] = bd.r_tol(e["ref"])
    elif e["kind"] == "C":
        d = _dielectric(bd, e["ref"])
        if d:
            out["dielectric"] = d
    return out


# ---------------------------------------------------------------- regulators

def _fb_divider(bd: Board, c: dict, fb: str, out: str) -> dict:
    """{rtop, rbot, refs} of the FB divider, or {} (FB tied to out, or no
    divider found)."""
    tops, bots = [], []
    for e in bd.on.get(fb, []):
        if e["kind"] != "R" or e["value"] <= 1.0:
            continue
        ch = sb._r_chain(e, fb, bd.model, bd.npins, bd.rails)
        if ch["end"] in bd.gnd:
            bots.append(ch)
        elif bd.same(ch["end"], out):
            tops.append(ch)
    if len(tops) == 1 and len(bots) == 1:
        return {"rtop": tops[0]["value"], "rbot": bots[0]["value"],
                "refs": tops[0]["refs"] + bots[0]["refs"]}
    return {}


def _row_fsw(bd: Board, c: dict, row: dict, vout: float):
    """(fsw, source) a converter_fsw.yaml row gives IC `c` at `vout` volts
    out, or a string saying why it can't: check_current.row_fsw read off the
    schematic. A fixed row gives fsw_hz; an `rt` row's frequency is the
    datasheet's equation (check_current.rt_fsw) for the one resistor from the
    IC's rt.pin to ground, or to its rt.to pin's net, inside range_hz."""
    rt = row.get("rt")
    if not rt:
        return float(row["fsw_hz"]), f"converter_fsw.yaml {row['match']}"
    pin = str(rt["pin"]).upper()
    ref = c["ref"]
    nets = {p["net"] for p in c["pins"].values() if pin in p["fn"]}
    if len(nets) != 1:
        return (f"{ref}'s switching frequency is set by the resistor on its "
                f"{pin} pin, and {len(nets)} nets carry that pin")
    net, = nets
    end = str(rt.get("to") or "").upper()
    ends = {p["net"] for p in c["pins"].values() if end in p["fn"]} \
        if end else bd.gnd
    others = sorted({r for r, _p in bd.pins_on.get(net, []) if r != ref})
    fitted = [e for e in bd.on.get(net, []) if e["kind"] == "R"
              and e["ref"] in others and any(n in ends for n in e["nets"])]
    if len(fitted) != 1 or len(others) != 1 or not fitted[0]["value"]:
        return (f"{ref}'s switching frequency is set by the resistor on its "
                f"{pin} pin ({net}), and it isn't one resistor to "
                f"{end or 'ground'} (parts on it: "
                f"{', '.join(others) or 'none'})")
    e, = fitted
    fsw, eqn = check_current.rt_fsw(rt, e["value"], vout)
    lo, hi = rt["range_hz"]
    slack = check_current.RT_SLACK
    if not lo * (1 - slack) <= fsw <= hi * (1 + slack):
        return (f"{ref}'s {pin} resistor {e['ref']} {e['value']:g} ohm gives "
                f"{fsw / 1e3:.4g} kHz, outside the datasheet's "
                f"{lo / 1e3:g}-{hi / 1e3:g} kHz")
    return fsw, (f"{e['ref']} {e['value']:g} ohm on its {pin} pin, fsw = "
                 f"{eqn} = {fsw / 1e3:.4g} kHz "
                 f"(converter_fsw.yaml {row['match']})")


def _ff_cap(bd: Board, fb: str, out: str) -> dict | None:
    """The feed-forward capacitor(s) from the output straight to the FB pin,
    {value, refs}, or None."""
    caps = [e for e in bd.on.get(fb, []) if e["kind"] == "C" and e["value"]
            and bd.same(sb._other(e, fb), out)]
    return {"value": sum(e["value"] for e in caps),
            "refs": [e["ref"] for e in caps]} if caps else None


def _row_loop(bd: Board, c: dict, row: dict, p: dict):
    """(block keys, source) for the control loop a converter_control.yaml row
    has from the chip's datasheet, or a string saying why this board can't use
    it: the network inside the chip is only in use with gnd_pin at ground, and
    the block has no answer for a slope ramp too small for the inductor."""
    loop, ref = row["loop"], c["ref"]
    pin = loop.get("gnd_pin")
    if pin:
        nets = {q["net"] for q in c["pins"].values()
                if str(pin).upper() in q["fn"]}
        if not nets or not nets <= bd.gnd:
            return (f"{ref}'s own loop is in use only with its {pin} pin at "
                    f"ground, and here it is on {', '.join(sorted(nets)) or 'no net'}"
                    ": the loop is not read off the board")
    amps = float(loop["slope_v"]) / float(loop["ri"])
    try:
        q = q_of_ramp(p, amps)
    except ValueError as e:
        return f"{ref}'s own loop from its datasheet can't be used: {e}"
    keys = {k: float(loop[k]) for k in ("rc", "cc", "gm", "ri") if k in loop}
    said = [f"rc {keys['rc'] / 1e3:g} kohm", f"cc {keys['cc'] * 1e9:g} nF",
            f"{keys['ri']:g} V/A", f"slope ramp {amps:.3g} A per cycle"]
    said.append(f"gm {keys['gm'] * 1e6:g} uA/V" if "gm" in keys else
                "the datasheet prints no gm")
    return {**keys, "q_sample": q}, (
        f"the datasheet's block diagram (converter_control.yaml "
        f"{row['match']}): " + ", ".join(said))


def _row_tss(row: dict, fsw: float) -> float:
    """The whole soft start of a converter_control.yaml row, s: the sheet's
    time, or its count of switching cycles, over the share of the output's
    rise that the sheet says it covers."""
    tss = float(row["tss_s"]) if "tss_s" in row else row["tss_cycles"] / fsw
    return tss / float(row.get("tss_share", 1))


# an ohm figure anywhere in a text: "ESR 0.8ohm", "800m\u03a9@100kHz", "15 mOhm".
# A bare R is left out: "X7R" holds "7R".
_OHM_TEXT = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*([um\u00b5\u03bck]?)"
                       r"(?:\u03a9|\u2126|ohms?\b)", re.I)
_CAP_WORDS = [
    ("polymer", re.compile(r"polymer|POSCAP|OS-?CON|\bSP-?CAP", re.I)),
    *ldo_esr.DIELECTRIC_WORDS,
    ("tantalum", re.compile(r"\bCA45|\b[25]9[1-5]D\d", re.I)),
    ("electrolytic", re.compile(r"alumini?um", re.I)),
]
_CAP_FPS = [*ldo_esr.DIELECTRIC_LIBS,
            ("tantalum", re.compile(r"CASE-[A-EVXY]_\d{4}", re.I)),
            ("electrolytic", re.compile(r"CAP-(?:SMD|TH)_BD", re.I)),
            # a plain chip outline: C0402, C_0805, lib:C_1210_3225Metric
            ("ceramic", re.compile(r"(?:^|:)C_?\d{4}(?:_|$)", re.I))]


def ohms_in(text) -> float | None:
    """The first resistance a text gives, or None. engcalc.parse_value reads
    the first word only: "15 m\u03a9" is 15 to it, "800m\u03a9@100kHz" nothing."""
    m = _OHM_TEXT.search(str(text or ""))
    if not m:
        return None
    mult = {"": 1.0, "k": 1e3, "K": 1e3, "m": 1e-3, "M": 1e6}
    return float(m.group(1)) * mult.get(m.group(2), 1e-6)


def _cap_kind(bd: Board, ref: str) -> tuple[str | None, str]:
    """(kind, what says so) of a capacitor: constraints ldo_caps, then the
    words in its value, part number and parts data, then its footprint. The
    kind is None when nothing says."""
    cons = bd.cons or {}
    declared = cons.get("ldo_caps") or {}
    d = declared.get(ref)
    said = d if isinstance(d, str) else (d or {}).get("dielectric") \
        if isinstance(d, dict) else None
    if said:
        return str(said).lower(), "constraints ldo_caps"
    part = bd.parts.get(ref) or {}
    texts = [*bd.texts(ref), part.get("description") or "",
             sb.attr(part, r"Dielectric|Temperature Coeff|^TC") or ""]
    for t in texts:
        for kind, rx in _CAP_WORDS:
            if t and rx.search(t):
                return kind, f"{t!r}"
    fp = bd.comps[ref].get("footprint", "")
    for kind, rx in _CAP_FPS:
        if rx.search(fp):
            return kind, f"footprint {fp}"
    if "polarized" in (sb.attr(part, r"^Polarity") or "").lower():
        return "electrolytic", "its parts data says polarized"
    return None, ""


def _cap_esr(bd: Board, ref: str) -> tuple[float | None, str]:
    """(ohms, source) of a capacitor's stated ESR: constraints ldo_caps
    esr_ohm, the parts data's ESR attribute, a resistance in its value."""
    cons = bd.cons or {}
    declared = cons.get("ldo_caps") or {}
    d = declared.get(ref)
    e = d.get("esr_ohm") if isinstance(d, dict) else None
    if isinstance(e, (int, float)) and not isinstance(e, bool) and e > 0:
        return float(e), "constraints ldo_caps"
    for text, src in (
            (sb.attr(bd.parts.get(ref), r"Equivalent Series Res|^ESR"),
             "its parts data"), (bd.comps[ref]["value"], "its value text")):
        e = ohms_in(text)
        if e:
            return e, src
    return None, ""


# stand-ins while nothing states a bulk capacitor's ESR: the middle of a wide
# class (as pdnlib.ESR_BULK_OHM), never a value to judge a load step by
ESR_STAND_IN = {"electrolytic": 0.10, "tantalum": 0.10, "polymer": 0.02}


def _output_bank(bd: Board, caps: list[dict], vout: float) -> dict:
    """What the regulator block needs of the output capacitors: the bulk
    (tantalum, electrolytic, polymer, or any the constraints give an ESR) as
    cout with its own esr, the ceramics as cfast beside it, or ceramics alone
    as cout. A ceramic counts what DC bias leaves of it, and what a small AC
    swing leaves of that where the maker's figure is known. Its ESR is the
    stated one, else the usual one for its size, as check_converter takes it.
    {p: block keys, src: what the ESR rests on, unread: refs, dc: the sum
    after DC bias alone, ac_table / ac_unknown: refs by where the AC loss
    came from}."""
    bulk, cer, unread = [], [], []
    for e in caps:
        kind, _why = _cap_kind(bd, e["ref"])
        esr, src = _cap_esr(bd, e["ref"])
        if kind in ESR_STAND_IN or src == "constraints ldo_caps":
            bulk.append((e, kind or "capacitor", esr, src))
        else:
            cer.append((e, esr))
            if kind is None:
                unread.append(e["ref"])
    plate = [e for e, k, _r, _s in bulk if k in ESR_STAND_IN]
    small = {e["ref"]: bd.c_small(e, vout) for e in caps if e not in plate}
    out = {"unread": unread,
           "dc": sum(e["value"] for e in plate)
           + sum(s["dc"] for s in small.values()),
           "ac_table": [r for r, s in small.items() if s["src"] == "table"],
           "ac_unknown": [r for r, s in small.items()
                          if s["src"] == "unknown"]}
    fast = sum(small[e["ref"]]["ac"] for e, _r in cer)
    r_cer = 1 / sum(1 / (r or pdnlib.esr_default(e["value"]))
                    for e, r in cer) if cer else None
    said = []
    if cer:
        given = [e["ref"] for e, r in cer if r]
        usual = [e["ref"] for e, r in cer if not r]
        said.append(f"ceramics {r_cer * 1e3:.2g} mohm together: " + ", ".join(
            [*(f"{ref} as stated" for ref in given),
             *([f"{' '.join(usual)} by size (lib/pdnlib)"] if usual else [])]))
    if not bulk:
        return {"p": {"cout": fast, "esr": r_cer}, "src": said[0], **out}
    p = {"cout": sum(small[e["ref"]]["ac"] if e["ref"] in small
                     else e["value"] for e, _k, _r, _s in bulk)}
    p["esr"] = 1 / sum(1 / (r or ESR_STAND_IN.get(k, 0.1))
                       for _e, k, r, _s in bulk)
    if fast:
        p["cfast"], p["esr_fast"] = fast, r_cer
    lost = [f"{e['ref']} ({bd.comps[e['ref']]['value']}, {k})"
            for e, k, r, _s in bulk if not r]
    if lost:
        p["esr_unknown"] = ", ".join(lost)
    said = [f"{e['ref']} {r:.3g} ohm ({s})" if r else
            f"{e['ref']} not stated, {ESR_STAND_IN[k]:g} ohm stands in "
            f"({k})" for e, k, r, s in bulk] + said
    return {"p": p, "src": "; ".join(said), **out}


def _ac_words(bank: dict) -> str:
    """How the small-AC loss of an output bank was come by, for the report."""
    said = []
    if bank["ac_table"]:
        said.append("by the maker's curve for "
                    + ", ".join(bank["ac_table"]))
    if bank["ac_unknown"]:
        said.append("not counted for " + ", ".join(bank["ac_unknown"])
                    + " (no maker's curve in mlcc_dcbias.yaml)")
    return "; ".join(said)


# a capacitor this large straight to ground is a supply's; a switch node
# carries a snubber of a few nF at most
SW_NODE_C_MAX = 47e-9


def _sheet_step(row: dict, key: str) -> str | None:
    """The worst `key` (dip_v, ovs_v) among a load-step row's plots, in words
    with its own conditions: a sheet's mildest plot can be a quarter of it."""
    got = [x for x in row["plots"] if x.get(key) is not None]
    if not got:
        return None
    w = max(got, key=lambda x: x[key])
    lo, hi = min(x[key] for x in got) * 1e3, w[key] * 1e3
    at = f" ({w[key] / w['vout']:.2g} of {w['vout']:g} V)" if w["vout"] else ""
    start = ("a light load" if w["from_a"] is None else
             f"{w['from_a'] * 1e3:g}")
    edge = (f"in {w['edge_us']:g} us" if w.get("edge_us") else
            f"at {w['slew_a_us']:g} A/us" if w.get("slew_a_us") else
            "(edge not stated)")
    more = (f", the worst of {len(got)}: {lo:.3g} to {hi:.3g} mV"
            if len(got) > 1 else "")
    return (f"its data sheet measured {hi:.3g} mV{at} for {start} to "
            f"{w['to_a'] * 1e3:g} mA {edge} with {w['cout_uf']:g} uF "
            + (f"and {w['l_uh']:g} uH " if w.get("l_uh") else "")
            + f"({row['doc']} {w['where']}{more})"
            + (f"; {row['note']}" if row.get("note") else ""))


def _behind_diode(bd: Board, c: dict, lx: str, n_in: str | None):
    """The output of a boost whose rectifier is a diode of its own, so the
    chip has no OUT pin (TPS55340, TPS61040): (net, None), or (None, why).

    The diode's anode is on the switch pin and its cathode on the output. With
    several (a clamp into a capacitor beside the rectifier) the output is the
    one the FB divider reads. A zener or a TVS there protects the switch and
    feeds nothing."""
    nets: list[str] = []
    for e in bd.on.get(lx, []):
        if e["kind"] != "D" or e["type"] not in ("schottky", "diode") \
                or not bd.same(e["a"], lx):
            continue
        k = e["k"]
        if k and k not in bd.gnd and not bd.same(k, lx) \
                and not bd.same(k, n_in) \
                and not any(bd.same(k, n) for n in nets):
            nets.append(k)
    if len(nets) > 1:
        fb = bd.pin_net(c, sb.FB_FN)
        read = [n for n in nets if fb and _fb_divider(bd, c, fb, n)]
        if len(read) != 1:
            return None, (f"{len(nets)} nets behind its diodes "
                          f"({', '.join(sorted(nets))}), and the FB divider "
                          "does not say which is the output")
        nets = read
    if not nets:
        return None, (f"no OUT pin, and no diode leads from its switch pin "
                      f"{lx} to an output")
    return nets[0], None


def find_regulators(bd: Board, skipped: list) -> list[dict]:
    regs = []
    vrefs = sb.load_vrefs()
    fsw_rows = _rows("converter_fsw.yaml", "regulators")
    ctl_rows = _rows("converter_control.yaml", "regulators")
    lim_rows = _rows("converter_limits.yaml", "regulators")
    ind_rows = _rows("inductor_ratings.yaml", "inductors")
    step_rows = {t: _rows(f"{t}_load_step.yaml", "regulators")
                 for t in ("ldo", "buck", "boost")}
    for ref in sorted(bd.comps, key=sb._natural):
        c = bd.comps[ref]
        if c["kind"] not in ("U", "IC"):
            continue
        lx = bd.pin_net(c, LX_FN)
        n_in = bd.pin_net(c, IN_FN)
        n_out = bd.pin_net(c, OUT_FN)
        # an op-amp is told by its pins, not its part number: TLV755 and
        # LT1117 share prefixes with op-amp families
        if _opamp_units(c):
            continue
        texts = bd.texts(ref)
        if any(VREF_FAMILY.match(t or "") for t in texts):
            continue  # a reference, not a block: not counted either way
        r = {"ref": ref, "mpn": bd.mpn(ref), "in": n_in}
        no_out = None

        def coils(net):
            return [e for e in bd.on.get(net, []) if e["kind"] == "L" and
                    not e["ref"].upper().startswith("FB")
                    and e["value"] >= 1e-7]
        if not lx and n_out and coils(n_out) and not any(
                e["value"] >= SW_NODE_C_MAX and n_out in e["nets"]
                for e in bd.caps_to_ground(n_out)):
            # an OUT pin into an inductor is a switch node (LM2596 names
            # its switch pin OUTPUT): a buck, not an LDO. A rail with its
            # own output capacitor is no switch node: that inductor is a
            # filter to another supply pin (an AP2112K's 3.3 V to an AVDD)
            lx, n_out = n_out, None
        if lx:
            ls = coils(lx)
            if not ls:
                skipped.append({"kind": "regulator", "ref": ref,
                                "why": f"switch pin {lx} has no inductor"})
                continue
            ind = ls[0]
            far = sb._other(ind, lx)
            if bd.same(far, n_in):
                fed, no_out = _behind_diode(bd, c, lx, n_in)
                n_out = n_out or fed
                r.update(topology="boost", out=n_out,
                         boost="diode" if bd.same(fed, n_out) else "sync")
            else:
                r.update(topology="buck", out=far)
            r["ind"] = ind
        elif n_in and n_out and n_in != n_out:
            r.update(topology="ldo", out=n_out)
        else:
            continue
        name = f"{r['topology']} {ref}"
        if not r.get("out"):
            skipped.append({"kind": "regulator", "ref": ref,
                            "why": f"{name}: output net not found"
                                   + (f" ({no_out})" if no_out else "")})
            continue
        vin = bd.volts(n_in)
        if vin is None:
            skipped.append({"kind": "regulator", "ref": ref,
                            "why": f"{name}: input {n_in} has no known "
                                   "voltage (constraints voltages)"})
            continue
        fb = bd.pin_net(c, sb.FB_FN)
        p = {"topology": r["topology"], "vin": vin}
        vr = sb.find_vref(c, bd.parts.get(ref), {}, vrefs)
        div = _fb_divider(bd, c, fb, r["out"]) if fb else {}
        vout = None
        if vr and div:
            p.update(vref=vr[0], vref_tol=vr[1], rtop=div["rtop"],
                     rbot=div["rbot"],
                     r_tol=max(bd.r_tol(x) for x in div["refs"]))
            vout = vr[0] * (1 + div["rtop"] / div["rbot"])
            r["vout_src"] = f"FB divider, vref {vr[0]:g} ({vr[2]})"
        rail_v = bd.volts(r["out"])
        if vout and rail_v and rail_v > 0:
            # the bench bounds vout around the divider's own vout, so a
            # divider set for the wrong rail would pass there: read it here
            off = vout / rail_v - 1
            room = vr[1] + 2 * p["r_tol"] + RAIL_SLACK
            if abs(off) > room:
                skipped.append({
                    "kind": "regulator", "ref": ref, "finding": True,
                    "simulated": True,
                    "why": f"{name}: the FB divider sets {vout:.4g} V but "
                           f"{r['out']} is declared {rail_v:g} V ({off:+.1%}"
                           f", past the {room:.1%} the vref and resistor "
                           "tolerances explain); simulated at the "
                           "divider's value"})
        if vout is None and rail_v:
            vout = rail_v
            r["vout_src"] = "rail voltage"
            if vr:
                p.update(vref=vr[0], vref_tol=vr[1])
        if not vout or vout <= 0:
            skipped.append({"kind": "regulator", "ref": ref,
                            "why": f"{name}: output voltage unknown (no FB "
                                   "divider with a known vref, no rail)"})
            continue
        if r["topology"] == "ldo" and vout >= vin:
            skipped.append({"kind": "regulator", "ref": ref,
                            "why": f"{name}: vout {vout:g} >= vin {vin:g} "
                                   "(not a regulator, or the rails are off)"})
            continue
        p["vout"] = vout
        iout = bd.current(r["out"])
        lim = _row(lim_rows, *texts)
        if iout is None and lim and lim.get("iout_rated_a"):
            iout = float(lim["iout_rated_a"])
            r["iout_src"] = "converter_limits iout_rated_a"
        elif iout is not None:
            r["iout_src"] = "constraints power current_a"
        if iout is None:
            iout = 0.1 if r["topology"] == "ldo" else 0.5
            r["iout_src"] = "assumed"
        p["iout"] = iout
        if (pct := bd.ripple_pct(r["out"])) and r["topology"] != "ldo":
            p["ripple_max"] = vout * pct / 100
        caps = bd.caps_to_ground(r["out"])
        if not caps:
            skipped.append({"kind": "regulator", "ref": ref,
                            "why": f"{name}: no output capacitor on "
                                   f"{r['out']}"})
            continue
        # the block's cout is what DC bias and a small AC swing leave, not
        # the nameplate; a power-up swings by volts and keeps the DC sum
        nom = sum(e["value"] for e in caps)
        bank = _output_bank(bd, caps, vout)
        p.update(bank["p"])
        left = p["cout"] + p.get("cfast", 0)
        r["cout_dc"] = bank["dc"]
        r["cout_refs"] = [e["ref"] for e in caps]
        if left < nom * (1 - 1e-9):
            r["cout_src"] = (f"{nom * 1e6:.4g} uF nameplate derated to "
                             f"{left * 1e6:.4g} uF at {vout:.4g} V "
                             "(lib/mlcc)")
            if words := _ac_words(bank):
                r["cout_src"] += (f": DC bias leaves {bank['dc'] * 1e6:.4g} "
                                  "uF; loss at 10 mV AC " + words)
        if bank.get("src"):
            r["esr_src"] = bank["src"]
        if bank["unread"]:
            r["cap_kind_gap"] = (
                f"{ref} output capacitors {', '.join(bank['unread'])} taken "
                "as ceramic: nothing says their kind (constraints ldo_caps)")
        srow = _row(step_rows.get(r["topology"], []), *texts)
        said = {m: w for m, k in (("step_dip", "dip_v"),
                                  ("step_ovs", "ovs_v"))
                if srow and (w := _sheet_step(srow, k))}
        if said:
            p["step_sheet"] = said
        if r["topology"] == "ldo":
            r["step_gap"] = f"{ref} load step: 300 kHz assumed for the loop; " + (
                "; ".join(f"{m[5:]}: {w}" for m, w in said.items()) if said
                else f"no ldo_load_step.yaml row for {r['mpn']}, so look up "
                     "the load-step plot in its data sheet")
        else:
            ind = r["ind"]
            p["l"] = ind["value"]
            irow = _row(ind_rows, *bd.texts(ind["ref"]))
            if irow and irow.get("isat_a"):
                p["isat"] = float(irow["isat_a"])
            txt = sb.attr(bd.parts.get(ind["ref"]), r"DC Resistance|^DCR")
            dcr = ohms_in(txt) or engcalc.parse_value(txt or "")
            if dcr:
                p["dcr"] = dcr
            crow = _row(ctl_rows, *texts)
            frow = _row(fsw_rows, *texts)
            got = _row_fsw(bd, c, frow, vout) if frow else (
                f"no converter_fsw.yaml row for {r['mpn']}")
            if crow and crow.get("control") == PFM:
                p["fsw"] = DEFAULT_FSW
                r["gap"] = (f"{ref} has no fixed switching frequency ({PFM}): "
                            f"the stand-in runs at {DEFAULT_FSW / 1e3:g} kHz")
            elif isinstance(got, tuple):
                p["fsw"], r["fsw_src"] = got
            else:
                p["fsw"] = DEFAULT_FSW
                r["gap"] = f"{got}: fsw {DEFAULT_FSW / 1e3:g} kHz assumed"
            if crow is None:
                r["control_gap"] = (
                    f"no converter_control.yaml row for {r['mpn']}: a "
                    f"{DEFAULT_TSS * 1e3:g} ms soft start and peak current "
                    "mode assumed")
            else:
                if "tss_s" in crow or "tss_cycles" in crow:
                    p["tss"] = _row_tss(crow, p["fsw"])
                    r["tss_src"] = (
                        f"converter_control.yaml {crow['match']}: "
                        f"{p['tss'] * 1e3:.3g} ms" + (
                            f", {crow['tss_cycles']} cycles of the assumed fsw"
                            if "tss_cycles" in crow and r.get("gap") else ""))
                else:
                    r["tss_gap"] = ("its datasheet gives no soft-start time: "
                                    f"{DEFAULT_TSS * 1e3:g} ms assumed")
                if crow.get("control"):
                    p["control"] = crow["control"]
                    r["control_src"] = (f"converter_control.yaml "
                                        f"{crow['match']}: {crow['control']}")
                else:
                    r["control_gap"] = (
                        f"{ref}'s datasheet does not state its control mode: "
                        "peak current mode assumed")
                if crow.get("loop") and r["topology"] == "buck":
                    got = _row_loop(bd, c, crow, p)
                    if isinstance(got, str):
                        r["loop_gap"] = got
                    else:
                        p.update(got[0], loop_src=got[1])
                        r["loop_src"] = got[1]
                        ff = _ff_cap(bd, fb, r["out"]) if "rtop" in p else None
                        if ff:
                            p["cff"] = ff["value"]
                            r["cff_src"] = (f"{'+'.join(ff['refs'])}, "
                                            f"{ff['value'] * 1e12:.4g} pF from "
                                            f"{r['out']} to {fb}")
            if lim and lim.get("peak_limit_a"):
                pk = lim["peak_limit_a"]
                p["ilim"] = float(pk.get("typ") or pk.get("min"))
        r["p"] = p
        r["id"] = f"reg:{ref}:{r['out']}"
        regs.append(r)
    return regs


def regulator_spec(r: dict) -> dict:
    p = dict(r["p"], id=r["id"], mpn=r["mpn"])
    spec = eng_blocks.bench("regulator", p)
    spec.setdefault("assumed", [])
    for k in ("vout_src", "iout_src", "fsw_src", "tss_src", "control_src",
              "loop_src", "cff_src", "cout_src", "esr_src"):
        if r.get(k):
            spec["assumed"].append(f"{r['ref']} {k[:-4]} from {r[k]}")
    for k in ("gap", "tss_gap", "control_gap", "loop_gap", "cap_kind_gap",
              "step_gap"):
        if r.get(k):
            spec["assumed"].append(r[k])
    return spec


# -------------------------------------------------------------------- stages

def _opamp_units(c: dict) -> dict[str, dict]:
    """{unit letter: {inp, inn, out}} (nets). KiCad's own op-amp symbols
    leave the output pin's name empty, so signal_limits reads the pins by
    type, unit and number; the names below cover what it doesn't."""
    units: dict[str, dict] = {
        u.pop("unit"): u for u in signal_limits.amp_units(c)}
    if units:
        return units
    for p in c["pins"].values():
        for f in p["fn"]:
            m = OPAMP_OUT.match(f)
            if m:
                units.setdefault(m.group(1) or "", {})["out"] = p["net"]
                continue
            for rx in OPAMP_IN:
                m = rx.match(f)
                if not m:
                    continue
                g = m.groups()
                sign = next(x for x in g if x in ("+", "-"))
                unit = next((x for x in g if x and x not in "+-"), "")
                units.setdefault(unit, {})["inp" if sign == "+" else "inn"] \
                    = p["net"]
                break
    return {u: v for u, v in units.items() if {"inp", "inn", "out"} <= set(v)}


def _walk(bd: Board, starts: list[str], stops: set, own: set):
    """BFS over R/C/L from starts. -> (elems, boundary nets reached, rail
    nets touched). Stops at grounds, rails and `stops`; a net with an IC
    or connector pin (other than the op-amp's own) is a boundary."""
    seen, parts, bnd, rails = set(starts), {}, [], set()
    q = deque(starts)
    while q:
        n = q.popleft()
        if n not in starts:
            if n in bd.gnd:
                continue
            if bd.volts(n) is not None:
                rails.add(n)
                continue
            if n in stops:
                continue
            if bd.active_pins(n) and n not in own:
                bnd.append(n)
                continue
        for e in bd.on.get(n, []):
            if e["kind"] not in ("R", "C", "L") or \
                    e["ref"].upper().startswith("FB") or e["ref"] in parts:
                continue
            parts[e["ref"]] = e
            o = sb._other(e, n)
            if o not in seen:
                seen.add(o)
                q.append(o)
    return parts, bnd, rails


def _prune(parts: dict, cut: set, keep: set, gnd: set) -> dict:
    """Drop parts that reach a boundary net other than the stage's sources
    (another unit's pin, a second driver), then parts left hanging by one
    end: neither changes the stage's response, and each would cost the
    worst case two more runs."""
    parts = {r: e for r, e in parts.items() if not set(e["nets"]) & cut}
    while True:
        deg: dict[str, int] = {}
        for e in parts.values():
            for n in set(e["nets"]):
                deg[n] = deg.get(n, 0) + 1
        dead = [r for r, e in parts.items() if any(
            deg[n] == 1 and n not in keep and n not in gnd
            for n in e["nets"])]
        if not dead:
            return parts
        for r in dead:
            del parts[r]


def find_stages(bd: Board, skipped: list, store: ModelStore,
                models: list) -> list[dict]:
    drive = _rows("opamp_drive.yaml", "parts")
    out = []
    for ref in sorted(bd.comps, key=sb._natural):
        c = bd.comps[ref]
        if c["kind"] not in ("U", "IC"):
            continue
        units = _opamp_units(c)
        if not units and not signal_limits.has_amp_inputs(c):
            continue
        texts = bd.texts(ref)
        row = _row(drive, *texts)
        if not row and not c["lib_id"].startswith(OPAMP_LIB) and \
                not any(OPAMP_FAMILY.match(t or "") for t in texts):
            continue
        mpn = bd.mpn(ref)
        if not units:
            skipped.append({"kind": "stage", "ref": ref,
                            "why": f"{mpn}: no output pin found that goes "
                                   "with its + and - inputs, so none of its "
                                   "stages was judged"})
            continue
        mr = store.resolve(mpn)
        models.append({"ref": ref, "mpn": mpn, "status": mr["status"],
                       "reason": mr.get("reason") or mr.get("note", ""),
                       "sha256": mr.get("sha256"),
                       "pinned": mr.get("pinned", False)})
        vendor = mr["status"] != "missing" and mr.get("roles")
        if not row and not vendor:
            skipped.append({"kind": "stage", "ref": ref,
                            "why": f"{mpn}: no GBW in opamp_drive.yaml and "
                                   f"no vendor model ({mr['reason']})"})
            continue
        vcc = bd.pin_net(c, VCC_FN)
        vee = bd.pin_net(c, VEE_FN)
        for u, pins in sorted(units.items()):
            name = f"{ref}{u}"
            own = {pins["inp"], pins["inn"], pins["out"]}
            stop = {pins["out"]} | {n for n in (vcc, vee) if n}
            ip, bi, ri = _walk(bd, [pins["inp"]], stop, own)
            nn, bn, rn = _walk(bd, [pins["inn"]], stop, own)
            op, _bo, ro = _walk(bd, [pins["out"]],
                                {pins["inp"], pins["inn"]} | stop, own)
            if bd.active_pins(pins["inp"], {ref}):
                bi = [pins["inp"]] + bi
            if bd.active_pins(pins["inn"], {ref}):
                bn = [pins["inn"]] + bn
            parts = {**ip, **nn, **op}
            if not bi and not bn:
                skipped.append({"kind": "stage", "ref": name,
                                "why": "no driving IC or connector found "
                                       "on either input"})
                continue
            if len(parts) > STAGE_MAX_PARTS:
                skipped.append({"kind": "stage", "ref": name,
                                "why": f"{len(parts)} parts: more than "
                                       f"{STAGE_MAX_PARTS}, not one block"})
                continue
            src_in = bi[0] if bi else bn[0]
            src_n = None
            if bi and bn:
                a = set(bd.active_pins(bi[0])) & set(bd.active_pins(bn[0]))
                if a and bi[0] != bn[0]:
                    src_n = bn[0]
            keep = {src_in, src_n, pins["inp"], pins["inn"], pins["out"]}
            parts = _prune(parts, set(bi + bn) - keep, keep | ri | rn | ro,
                           bd.gnd)
            gnd_names = bd.gnd

            def node(n, _g=gnd_names):
                return "0" if n in _g else n
            rails = {}
            for n in (ri | rn | ro | {vcc, vee}) - {None}:
                v = bd.volts(n)
                if v is not None and n not in gnd_names:
                    rails[n] = v
            o = {"ref": name, "inp": node(pins["inp"]),
                 "inn": node(pins["inn"]), "out": node(pins["out"]),
                 "mpn": mpn, "vcc": node(vcc) if vcc else "0",
                 "vee": node(vee) if vee else "0"}
            if row:
                o["gbw_hz"] = float(row["gbw_hz"])
                if row.get("ro_ohm"):
                    o["ro_ohm"] = float(row["ro_ohm"])
            if vendor:
                o["model"] = {"lib": mr["lib"], "subckt": mr["subckt"],
                              "pins": mr["roles"], "dialect": mr["dialect"],
                              "sha256": mr.get("sha256")}
            p = {"id": f"stage:{name}:{pins['out']}",
                 "parts": [_part(bd, e, node) for e in parts.values()],
                 "opamps": [o], "in": node(src_in), "out": node(pins["out"]),
                 "rails": rails,
                 "tolerance": {"analysis": "wca", "mc": 100}}
            if src_n:
                p["in_n"] = node(src_n)
            out.append({"ref": name, "p": p, "id": p["id"]})
    return out


# ------------------------------------------------------------------ protect

def _protected(bd: Board, line: str, clamp_ref: str):
    """Walk series R/L from the line up to PROTECT_HOPS to an IC pin. ->
    (node, ic ref or None, pin is a supply, series elems)."""
    seen, q = {line}, deque([(line, 0, [])])
    while q:
        n, hops, path = q.popleft()
        ics = [r for r in bd.active_pins(n, {clamp_ref})
               if bd.comps[r]["kind"] in ("U", "IC")]
        if ics:
            r = ics[0]
            fns = [f for pin in bd.comps[r]["pins"].values()
                   if pin["net"] == n for f in pin["fn"]]
            supply = any(sb.POWER_FN.match(f) or IN_FN.match(f)
                         for f in fns)
            return n, r, supply, path
        if hops >= PROTECT_HOPS:
            continue
        for e in bd.on.get(n, []):
            if e["kind"] not in ("R", "L") or e in path:
                continue
            o = sb._other(e, n)
            if o in seen or o in bd.gnd:
                continue
            seen.add(o)
            q.append((o, hops + 1, path + [e]))
    return line, None, False, []


def _connectors(bd: Board, net: str) -> list[str]:
    """The connectors with a pin on net, a crystal named X left out."""
    return sorted({r for r, _pin in bd.pins_on.get(net, [])
                   if check_esd.CONNECTOR_RE.match(r)
                   and not any(check_esd.CRYSTAL_RE.search(t or "") for t in (
                       bd.comps[r]["value"], bd.comps[r].get("footprint")))},
                  key=sb._natural)


def _inside(bd: Board) -> set:
    """The connectors that stay inside the case (constraints esd.internal)."""
    return set(((bd.cons or {}).get("esd") or {}).get("internal") or [])


def _upstream(bd: Board, line: str, clamp_ref: str,
              path: list) -> tuple[dict | None, list[str]]:
    """Where a strike enters a line with no connector on it: the connector
    behind the series R/L before the clamp, up to PROTECT_HOPS of them ->
    ({"node", "refs" (the connectors), "parts" (renumbered so a jumper is
    wire), "ohm", "net", "nets" (crossed on the way), "passed"}, the nets
    reached). The path of least resistance when there are several (the most
    current), one from a connector outside the case first. A fuse, a diode
    towards the line and a FET are crossed as wire and named in "passed":
    their own drop is not counted, which is the most the clamp could see.
    Never through a supply (a pull-up is no way in), except along a supply
    line itself, where only a jumper, an inductor, a ferrite or one of those
    three is; never down the path to the IC."""
    power = line in bd.rails
    ahead = {id(e) for e in path}
    seen, hits, inside = {line}, [], _inside(bd)
    q = deque([(line, line, 0, 0.0, [], [], [])])
    while q:
        n, at, hops, ohm, parts, passed, nets = q.popleft()
        refs = _connectors(bd, n)
        if refs:
            hits.append({"node": at, "refs": refs, "parts": parts,
                         "ohm": ohm, "net": n, "nets": nets,
                         "passed": passed})
            continue
        nets = nets + [n]
        for e in bd.on.get(n, []):
            if e["kind"] not in ("R", "L") or id(e) in ahead:
                continue
            o = sb._other(e, n)
            if o in seen or o in bd.gnd or (
                    e["kind"] == "R" and e["value"] > 1.0 if power
                    else bd.volts(o) is not None):
                continue
            wire = e["kind"] == "R" and e["value"] <= WIRE_OHM
            if hops >= PROTECT_HOPS and not wire:
                continue
            seen.add(o)
            q.append((o, at if wire else o, hops + (not wire), ohm + (
                e["value"] if e["kind"] == "R" else 0.0),
                parts if wire else parts + [
                    {"ref": e["ref"], "kind": e["kind"], "nodes": [o, at],
                     "value": e["value"]}], passed, nets))
        if len(parts) + len(passed) >= PORT_HOPS:
            continue
        for r in sorted({r for r, _p in bd.pins_on.get(n, [])},
                        key=sb._natural):
            if r == clamp_ref or bd.comps[r]["kind"] not in ("F", "D", "Q"):
                continue
            for o in _two_ended(bd, bd.comps[r], n):
                if o in seen or o in bd.gnd or _switched_low(bd, o, r) or (
                        not power and bd.volts(o) is not None):
                    continue
                seen.add(o)
                q.append((o, at, hops, ohm, parts, passed + [r], nets))
    if not hits:
        return None, sorted(seen - {line}, key=sb._natural)
    return min(hits, key=lambda h: (set(h["refs"]) <= inside, h["ohm"])), []


def _barrier(bd: Board, net: str, refs: list[str]) -> str | None:
    """The jack whose own isolation transformer is between the cable and
    this net (check_esd's rule: a declared pair, or TXP / TXN by name; its
    LED leads and supply taps are not). None when another connector is on
    the net too: that one is struck directly."""
    named = set(((bd.cons or {}).get("esd") or {}).get("barriers") or [])
    if net in bd.rails or not refs or not all(
            r in named or any(check_esd.BARRIER_RE.search(t or "") for t in (
                *bd.texts(r), bd.comps[r].get("footprint"))) for r in refs):
        return None
    pairs = check_esd.declared_nets(bd.cons)[0]
    on = {p["net"] for r in refs for p in bd.comps[r]["pins"].values()
          if p["net"]}
    return refs[0] if net in pairs | check_esd.named_pairs(on) else None


def _no_port(bd: Board, line: str, reached: list[str]) -> str:
    """Why no connector was found on line: what the walk from it ended on."""
    pads = [(n, sorted({r for r, _p in bd.pins_on.get(n, [])
                        if re.match(r"^(TP|PAD)\d", r)}, key=sb._natural))
            for n in [line, *reached]]
    pads = [f"{', '.join(r)} on {n}" for n, r in pads if r]
    if pads:
        return (f"no connector found for {line}: the board has only the pads "
                f"{' and '.join(pads)} there")
    return (f"no connector found on {line}, nor behind a series R or L, a "
            f"fuse, a diode or a transistor on it" + (
                f" (looked as far as {', '.join(reached[:4])})"
                if reached else ""))


def _strike(bd: Board, line: str, ref: str, series: list,
            clamped: dict) -> tuple[dict, list[str], dict]:
    """Where the ESD strike enters this clamp's line -> (keys for the
    block's p, notes, the report's esd_ports row)."""
    up, note = None, []
    refs = _connectors(bd, line)
    if not refs:
        up, reached = _upstream(bd, line, ref, series)
        if up is None:
            why = (_no_port(bd, line, reached) + ": struck at the clamp "
                   "itself, which may be more than it ever sees")
            return {}, [why], {"line": line, "at": [], "why": why}
        refs = up["refs"]
    net, keys = (up["net"] if up else line), {}
    at, passed = "/".join(refs), up["passed"] if up else []
    row = {"line": line, "at": refs, "net": net, "through": [
        *(x["ref"] for x in up["parts"]), *passed] if up else []}
    jack = _barrier(bd, net, refs)
    if jack:
        keys["esd_report"] = (
            f"{jack}'s own transformer is between the cable and {net}, and "
            "what of a strike crosses it is not published: this is the whole "
            "strike on the board side of it, the most it could be")
    if up and up["parts"]:
        names = ", ".join(x["ref"] for x in up["parts"])
        # with a part passed as wire, only the caps on the strike's own node
        caps = [{"ref": c["ref"], "kind": "C", "nodes": [
            "0" if n in bd.gnd else up["node"] for n in c["nets"]],
            "value": c["value"]} for c in bd.caps_to_ground(
                up["node"] if passed else net)
            if not bd.same(up["node"] if passed else net, line)][:4]
        keys["strike"] = {"node": up["node"], "at": at,
                          "parts": up["parts"] + caps}
        note.append(f"{line}: {names} between {at} and {ref}, so "
                    f"the ESD strike is run at {at} with "
                    f"{names} holding, and on {ref} with {names} arced over")
    if passed:
        row["as_wire"] = passed
        note.append(f"{line}: a strike at {at} also passes "
                    f"{', '.join(passed)} on its way to {ref}; "
                    f"{'that is' if len(passed) == 1 else 'those are'} taken "
                    "as wire, the most the clamp could see")
    if up and (up["parts"] or passed):
        on = [n for n in (*up["nets"][1:], net)
              if set(clamped.get(n, ())) - {ref}]
        other = sorted({c for n in on for c in clamped[n]} - {ref},
                       key=sb._natural)
        if other and "esd_report" not in keys:
            keys["esd_report"] = (f"{', '.join(other)} on {', '.join(on)}, "
                                  "on the connector's side, would take most "
                                  "of the strike and is not in this block")
    if set(refs) <= _inside(bd):
        note.append(f"{line}: {at} stays inside the case (constraints "
                    "esd.internal) and no other connector was found")
    if note:
        row["why"] = "; ".join(note)
    return keys, note, row


def _two_ended(bd: Board, c: dict, net: str) -> list[str]:
    """The nets a surge on them reaches `net` from through this part: a small
    R, an L or ferrite, a fuse, a diode towards net, a FET's channel or body
    diode."""
    nets = {p["net"] for p in c["pins"].values()}
    kind = c["kind"]
    if kind in ("R", "L", "FB", "F"):
        if len(nets) != 2:
            return []
        if kind == "R" and not any(
                e["ref"] == c["ref"] and e["value"] <= PORT_OHM
                for e in bd.on.get(net, [])):
            return []
        return sorted(nets - {net})
    if kind == "D":
        if any(check_esd.CLAMP_RE.search(t or "")
               for t in bd.texts(c["ref"])):
            return []
        fns = {f for p in c["pins"].values() if p["net"] == net
               for f in p["fn"]}
        # named and only an anode here: it blocks what comes from the far end
        return [] if fns and fns <= {"A", "A1", "A2"} else sorted(nets - {net})
    if kind == "Q":
        ds = {p["net"] for p in c["pins"].values()
              if any(re.match(r"^[DS]\d*$", f) for f in p["fn"])}
        return sorted(ds - {net}) if net in ds else []
    return []


def _switched_low(bd: Board, net: str, but: str) -> bool:
    """Another FET takes net to ground, itself or through a shunt: a bridge's
    or a low-side switch's output, a load's wire and not a supply's."""
    for r, _pin in bd.pins_on.get(net, []):
        if r == but or bd.comps[r]["kind"] != "Q":
            continue
        for o in _two_ended(bd, bd.comps[r], net):
            if o in bd.gnd or any(
                    e["kind"] == "R" and e["value"] <= 1.0
                    and sb._other(e, o) in bd.gnd for e in bd.on.get(o, [])):
                return True
    return False


def _cable_ports(bd: Board, line: str, clamp_ref: str,
                 clamped: dict) -> list[dict]:
    """The connectors a surge reaches this clamp from -> [{"ref", "net",
    "through"}], nearest first. One behind another clamp's line counts only
    when there is no other: that clamp takes its surge first. Connectors
    that stay inside the case (constraints esd.internal) are left out."""
    inside = _inside(bd)
    seen, q, hits = {line}, deque([(line, [], False)]), []
    while q:
        net, path, behind = q.popleft()
        behind = behind or (bool(path) and bool(
            set(clamped.get(net, ())) - {clamp_ref}))
        hits += [{"ref": r, "net": net, "through": path, "_b": behind}
                 for r in _connectors(bd, net) if r not in inside
                 and r not in [h["ref"] for h in hits]]
        if len(path) >= PORT_HOPS:
            continue
        for r in sorted({r for r, _p in bd.pins_on.get(net, [])},
                        key=sb._natural):
            if r == clamp_ref or r in path:
                continue
            for o in _two_ended(bd, bd.comps[r], net):
                if o in seen or o in bd.gnd or _switched_low(bd, o, r):
                    continue
                seen.add(o)
                q.append((o, path + [r], behind))
    near = [h for h in hits if not h["_b"]] or hits
    return [{k: v for k, v in h.items() if k != "_b"} for h in near]


def _surge(bd: Board, line: str, ref: str, clamped: dict,
           made: set) -> tuple[dict, dict, str]:
    """Whether this supply clamp's port gets a surge test, from constraints
    surge.ports (check_surge reads the same) -> (keys for the block's p, the
    report's surge_ports row, a note). `made`: supplies regulated here."""
    cfg = (bd.cons or {}).get("surge") or {}
    declared = cfg.get("ports") or {}
    envs = surgelib.load_levels()["environments"]
    env_name = cfg.get("environment", "residential")
    if env_name not in envs:
        raise checklib.CheckError(f"surge.environment {env_name!r}: want one "
                                  f"of {sorted(envs)}")
    ports = _cable_ports(bd, line, ref, clamped)
    if not ports:  # behind a part the walk does not cross
        ports = [{"ref": r, "net": line, "through": []}
                 for r, d in sorted(declared.items()) if any(
                     fnmatch.fnmatch(line, g) for g in d.get("nets") or [])]
    worst, unstated = None, []
    calm: dict[str, list[str]] = {}  # why -> the connectors it is said of
    for port in ports:
        # a supply made here on the line, or between it and the clamp's
        port["output"] = any(
            bd.same(n, m) for m in made for n in (
                line, port["net"], *(p["net"] for r in port["through"]
                                     for p in bd.comps[r]["pins"].values())))
        # an output's clamp sits past the part that feeds it
        port["output"] = port["output"] or any(
            bd.same(o, m) for m in made
            for r, _p in bd.pins_on.get(line, []) if r != ref
            and bd.comps[r]["kind"] in ("R", "L", "FB", "F")
            for o in _two_ended(bd, bd.comps[r], line))
        name = port["ref"] + (" (it feeds a supply made here out to a cable)"
                              if port["output"] else "")
        d = declared.get(port["ref"]) or {}
        if d and d.get("kind") not in check_surge.KINDS:
            raise checklib.CheckError(
                f"surge.ports.{port['ref']}.kind {d.get('kind')!r}: want one "
                f"of {check_surge.KINDS}")
        if d.get("nets") and not any(fnmatch.fnmatch(n, g) for g in d["nets"]
                                     for n in (port["net"], line)):
            d = {}  # declared for its other lines
        modes = check_surge.port_levels(d, envs[env_name])[0] if d else []
        for m in modes:
            hit = {"kv": m["kv"], "z": 2 + m["z_ohm"], "name": name}
            if worst is None or hit["kv"] / hit["z"] > \
                    worst["kv"] / worst["z"]:
                worst = hit
        if modes:
            continue
        if d.get("no_surge"):
            calm.setdefault(d["no_surge"].strip().rstrip("."), []).append(name)
        elif "cable_m" in d:
            row = envs[env_name][d["kind"]]["surge"]
            calm.setdefault(f"a cable of {d['cable_m']:g} m, and the test "
                            f"starts above {row['min_cable_m']:g} m",
                            []).append(name)
        else:
            unstated.append(name)
    row = {"line": line, "ports": ports}
    if worst:
        why = (f"surge {worst['kv']:g} kV into {worst['z']:g} ohm at "
               f"{worst['name']} (constraints surge.ports)")
        return ({"surge": {"kv": worst["kv"], "z": worst["z"]}},
                {**row, "surge": "judged", "why": why}, why)
    if ports and not unstated:
        why = f"no surge on {line}: " + "; ".join(
            f"{', '.join(who)}: {w}" for w, who in calm.items())
        return ({"surge": None}, {**row, "surge": "not needed", "why": why},
                why)
    if unstated:
        what = (f"nothing says what cable is on {' or '.join(unstated)}: "
                "give the longest in constraints surge.ports (cable_m), or "
                "no_surge with why")
    else:
        what = (f"no connector found for {line}: name it in constraints "
                "surge.ports with nets and its longest cable (cable_m), or "
                "no_surge with why")
    return ({"surge": {"kv": 0.5, "z": 2}, "surge_report": what},
            {**row, "surge": "not stated", "why": what},
            f"surge 0.5 kV into 2 ohm line to line, the least a DC supply "
            f"port is tested at, and not judged: {what}")


# part-number families; an optional SZ (onsemi automotive) prefix
_P = r"^(?:SZ)?"
BIDIR = [re.compile(r"^[A-Z0-9.]*\d(?:\.\d+)?CA", re.I),  # SMAJ12CA, SMBJ5.0CAHE3
         re.compile(_P + r"(?:P4KE|P6KE|1\.5KE|1\.5SMC|P6SMB|P4SMA)[\d.]+C"
                    r"(?:\b|[A-Z]{0,3}\d*\b)", re.I),  # P6KE6.8C
         re.compile(r"^PESD\d+V\d*[A-Z]{1,2}\d+B", re.I),  # PESD5V0S1BA (U: uni)
         re.compile(_P + r"ESD\d+B", re.I),             # ESD9B5.0ST5G
         re.compile(r"^ESD\d+-B\d", re.I),               # ESD101-B1-02ELS
         re.compile(r"^ESD\d+V\d+[A-Z]\d*B", re.I),      # ESD5V3L1B-02LRH
         re.compile(r"^TPD\dE\d+B", re.I),              # TPD1E10B
         re.compile(_P + r"(?:SD|CDSOD323-T)\d+S?C(?:\b|T\d)", re.I)]  # SD05C
BIDIR_WORDS = re.compile(r"\bbi-?dir", re.I)      # "bidirectional", "Bi-Dir"
BIDIR_ATTR = re.compile(r"^bi(?:-?dir|\b)", re.I)   # "Bi", not "Bipolar"


def _clamp_row(rows: list[dict], texts, lcsc: str = "") -> dict | None:
    """esd_clamps.yaml's row for a part, as check_esd takes it: a row for its
    own LCSC code first, else a maker row; never another code's row."""
    hit = [r for r in rows
           if any(t and re.search(r["match"], t, re.I) for t in texts)]
    return next((r for r in hit if lcsc and r.get("lcsc") == lcsc),
                next((r for r in hit if not r.get("lcsc")), None))


def _bidir(texts, bom: dict | None = None, erow: dict | None = None) -> bool:
    """Bidirectional from the part number, the ESD table's polarity, or the
    parts row's own Polarity / Type / Direction or description. Part-number
    patterns run on part numbers only, never on a description."""
    if erow and str(erow.get("polarity", "")).lower().startswith("bi"):
        return True
    attrs = [str(x.get("value") or "")
             for x in (bom or {}).get("attributes") or []
             if str(x.get("name") or "").lower() in ("polarity", "type",
                                                     "direction")]
    if any(BIDIR_ATTR.match(w.strip()) for w in attrs):
        return True
    desc = str((bom or {}).get("description") or "")
    texts = [str(t or "").strip() for t in texts]
    return bool(BIDIR_WORDS.search(desc)
                or any(BIDIR_WORDS.search(t) for t in texts)
                or any(rx.search(t) for rx in BIDIR for t in texts))


def _supply_net(bd: Board, c: dict) -> str | None:
    """The net of an IC's supply, as sim_board picks it (VBUS and sense
    pins left out while a logic supply pin is on a powered rail)."""
    return sb.supply_net(c, bd.rails)


def _caps_direct(bd: Board, net: str) -> tuple[list[dict], float]:
    """The caps to ground on net and on nets joined to it by a resistor of
    1 ohm or less (not through an inductor or ferrite, which is open to
    an ESD edge) -> (those caps, the uF behind an inductor left out)."""
    seen, todo = {net}, [net]
    while todo:
        n = todo.pop()
        for e in bd.on.get(n, []):
            if e["kind"] == "R" and e["value"] <= 1.0:
                for m in e["nets"]:
                    if m not in seen:
                        seen.add(m)
                        todo.append(m)
    caps = [e for e in bd.caps_to_ground(net)
            if any(n in seen for n in e["nets"])]
    behind = sum(float(e["value"]) for e in bd.caps_to_ground(net)
                 if e not in caps)
    return caps, behind * 1e6


def _array_rail(bd: Board, comp: dict) -> tuple[dict | None, str]:
    """An ESD array's rail pin (VBUS / VCC, or any pin on a rail) -> (a
    protect rails entry or None for an open pin, a note on how it was
    read). The rail's capacitors are lumped at the pin: the charge a
    strike leaves there spreads over all of them in microseconds."""
    pins = [p for p in comp["pins"].values() if p["net"] not in bd.gnd
            and (any(sb.POWER_FN.match(f) for f in p["fn"])
                 or (p["net"] and bd.volts(p["net"])))]
    if not pins:
        return None, ("it has no connected rail pin: the clamp alone takes "
                      "the strike")
    nets = sorted({p["net"] for p in pins
                   if p["net"] and not p["net"].startswith("unconnected")
                   and len(bd.pins_on.get(p["net"], [])) > 1})
    if not nets:
        return None, ("its rail pin is open: the clamp alone takes the "
                      "strike")
    known = sorted((bd.volts(n), n) for n in nets
                   if bd.volts(n) and bd.volts(n) > 0)
    if not known:
        return None, (f"its rail pin's net {nets[0]} has no known voltage: "
                      "modelled as open (the clamp alone takes the strike, "
                      "the worse case for the line)")
    v, n = known[-1]
    more = (f" (of {', '.join(nets)}, the highest)" if len(nets) > 1
            else "")
    caps, behind = _caps_direct(bd, n)
    c = sum(float(x["value"]) for x in caps)
    far = (f"; {behind:.3g} uF behind an inductor or ferrite not counted"
           if behind else "")
    if not c:
        return None, (f"its rail pin on {n}{more} has no capacitor before "
                      f"an inductor or ferrite{far}: modelled as open (the "
                      "clamp alone takes the strike, the worse case for the "
                      "line; the rail's rise is not judged)")
    return ({"node": n, "v": v, "c": c},
            f"its rail pin on {n}{more} ({v:g} V) with {len(caps)} "
            f"capacitor(s), {c * 1e6:.3g} uF, lumped at the pin{far}")


def _package(bd: Board, ref: str) -> dict:
    """The clamp's outline by its footprint, when eng.sim.esd_loop has a lead
    inductance for it."""
    pkg = esd_loop.package_of(bd.comps[ref].get("footprint", ""))
    return {"package": pkg} if pkg else {}


def find_protect(bd: Board, skipped: list) -> list[dict]:
    table = surgelib.load_clamp_table()
    esd_rows = _rows("esd_clamps.yaml", "parts")
    found = []
    single: set = set()  # two-pin clamps: judged here, never as an array
    for e in bd.model["elems"]:
        if e["kind"] != "D" or e.get("type") not in ("tvs", "zener"):
            continue
        single.add(e["ref"])
        if e["a"] in bd.gnd:
            line = e["k"]
        elif e["k"] in bd.gnd:
            line = e["a"]
        else:
            continue
        texts = bd.texts(e["ref"])
        bidir = _bidir(texts, bd.parts.get(e["ref"]),
                       _clamp_row(esd_rows, texts, bd.lcsc(e["ref"])))
        if not bidir and line == e["a"]:
            v = bd.volts(line)
            # both pins named: with one name the other is guessed by KiCad's
            # pin-1-is-K convention and the orientation may be read reversed
            named = {"A", "K"} <= {f for pn in
                                   bd.comps[e["ref"]]["pins"].values()
                                   for f in pn["fn"]}
            why = f"{bd.mpn(e['ref'])}: anode on {line}"
            if v is not None and v <= 0:
                skipped.append({"kind": "protect", "ref": e["ref"],
                                "why": why + ", a negative or 0 V line: the "
                                       "bench drives positive pulses only"})
            elif v is None or not named:
                skipped.append({"kind": "protect", "ref": e["ref"],
                                "why": why + "; orientation not judged ("
                                + ("the line's voltage is unknown"
                                   if v is None else "its pins are not "
                                   "named A/K") + "); not simulated as a "
                                "clamp"})
            else:
                # a unidirectional clamp with its anode on a positive line:
                # forward-biased, a short not a clamp
                skipped.append({"kind": "protect", "ref": e["ref"],
                                "finding": True,
                                "why": why + f" ({v:g} V) and its cathode "
                                       "at ground: unidirectional, so the "
                                       "line forward-biases it; check its "
                                       "orientation (or that it is "
                                       "bidirectional)"})
            continue
        cl = surgelib.find_clamp(texts, table, None, bd.lcsc(e["ref"]))
        if cl is None:
            skipped.append({"kind": "protect", "ref": e["ref"],
                            "why": f"{bd.mpn(e['ref'])}: no clamp ratings "
                                   "(surge_clamps.yaml or the family rule)"})
            continue
        c = {"ref": e["ref"], "nodes": [line, "0"], "vbr": cl["vbr"],
             "vc": cl["vc"], "bidir": bidir, **_package(bd, e["ref"]),
             **cl.get("curve", {})}
        # the family rule's vc belongs to its 10/1000 us current; paired with
        # the scaled 8/20 one it halves the dynamic resistance
        c.update({"ipp": cl["ipp_1000_a"], "ipp_wave": "10/1000"}
                 if cl.get("ipp_1000_a") else
                 {"ipp": cl["ipp_a"], "ipp_wave": "8/20"})
        if cl.get("vrwm"):
            c["vrwm"] = float(cl["vrwm"])
        found.append((e["ref"], line, [c], [f"{e['ref']} ratings from "
                                            f"{cl['source']}"], None))
    for ref in sorted(bd.comps, key=sb._natural):
        comp = bd.comps[ref]
        texts = bd.texts(ref)
        if ref in single or comp["kind"] not in ("U", "IC", "D") or \
                not any(ESD_ARRAY.search(t or "") for t in texts):
            continue
        cl = surgelib.find_clamp(texts, table, None, bd.lcsc(ref))
        erow = _clamp_row(esd_rows, texts, bd.lcsc(ref))
        if cl is None:
            skipped.append({"kind": "protect", "ref": ref,
                            "why": f"{bd.mpn(ref)}: ESD array with no "
                                   "clamp ratings in surge_clamps.yaml"})
            continue
        rail, rnote = _array_rail(bd, comp)
        for pin in sorted(comp["pins"].values(), key=lambda x: x["net"]):
            n = pin["net"]
            if n in bd.gnd or n in bd.rails or \
                    any(sb.POWER_FN.match(f) for f in pin["fn"]):
                continue
            c = {"ref": f"{ref}_{re.sub(r'[^A-Za-z0-9]', '', n)[-8:]}",
                 "nodes": [n, "0"], "vbr": cl["vbr"], "vc": cl["vc"],
                 "ipp": cl["ipp_a"], "ipp_wave": "8/20", "bidir": False,
                 "kind": "array",
                 "rail": rail["node"] if rail else None,
                 **_package(bd, ref), **cl.get("curve", {})}
            if rail:
                c["v_work"] = rail["v"]
            if cl.get("vrwm"):
                c["vrwm"] = float(cl["vrwm"])
            if erow and erow.get("cap_pf_typ"):
                c["cj"] = float(erow["cap_pf_typ"]) * 1e-12
            found.append((ref, n, [c], [
                f"{ref} I/O line {n} modelled as the array's steering "
                f"diodes and its central clamp (breakdown {cl['vbr']:g} V, "
                f"{cl['vc']:g} V line to ground at {cl['ipp_a']:g} A, from "
                f"{cl['source']}); " + rnote], rail))
    out = []
    seen_ids = set()
    clamped: dict = {}
    for ref, line, *_ in found:
        clamped.setdefault(line, []).append(ref)
    made = {r["out"] for r in find_regulators(bd, [])}
    for ref, line, clamps, notes, arail in found:
        node, ic, supply, series = _protected(bd, line, ref)
        v_line = bd.volts(line)
        power = supply or (line in bd.rails)
        prot = {"node": node, "ref": ic,
                "rail": None if (power or ic is None)
                else sb.ic_supply(bd.comps[ic], bd.rails)}
        if arail and prot["rail"] is not None and \
                bd.same(_supply_net(bd, bd.comps[ic]), arail["node"]) and \
                abs(prot["rail"] - arail["v"]) < 1e-6:
            # the IC's own diodes go to the rail the strike pumps
            prot["rail_node"] = arail["node"]
        if prot["rail"] is None and not power and ic:
            notes.append(f"{ic}: its supply rail is unknown, so the pin's "
                         "absolute maximum is not bounded")
        parts = []
        for e in series:
            parts.append({"ref": e["ref"], "kind": e["kind"],
                          "nodes": list(e["nets"]), "value": e["value"]})
        for c in bd.caps_to_ground(line)[:4]:
            parts.append({"ref": c["ref"], "kind": "C",
                          "nodes": ["0" if n in bd.gnd else n
                                    for n in c["nets"]], "value": c["value"]})
        bid = f"prot:{ref}:{line}"
        if bid in seen_ids:
            continue
        seen_ids.add(bid)
        p = {"id": bid, "line": line, "protected": prot, "clamps": clamps,
             "parts": parts, "esd": {"kv": 8}, "surge": None}
        if arail:
            p["rails"] = [arail]
        ports = None
        if power:
            keys, ports, said = _surge(bd, line, ref, clamped, made)
            p.update(keys)
            notes.append(said)
        if v_line:
            p["v_work"] = v_line
        keys, more, struck = _strike(bd, line, ref, series, clamped)
        p.update(keys)
        notes += more
        if p["surge"] and "strike" in p:
            notes.append(f"the surge is run at {ref} itself: the parts "
                         "before it are not counted")
        out.append({"ref": ref, "id": bid, "p": p, "notes": notes,
                    "esd_ports": {"block": bid, **struck},
                    **({"surge_ports": {"block": bid, **ports}}
                       if ports else {})})
    return out


# ----------------------------------------------------------------- sequence

def _enable(bd: Board, reg: dict, by_out: dict) -> tuple[dict, str]:
    """The en dict for eng.sim.blocks.sequence and a note on how it was
    read."""
    c = bd.comps[reg["ref"]]
    en = bd.pin_net(c, EN_FN)
    if en is None or bd.same(en, reg["in"]):
        return {}, f"{reg['ref']} EN on its input: starts at its UVLO"
    for r, pin in bd.pins_on.get(en, []):
        if r == reg["ref"]:
            continue
        fns = bd.comps[r]["pins"][pin]["fn"]
        if any(PG_FN.match(f) for f in fns):
            src = next((g for g in by_out.values() if g["ref"] == r), None)
            if src:
                return ({"node": f"PG:{src['out']}"},
                        f"{reg['ref']} EN from {r}'s power good")
    rs = [e for e in bd.on.get(en, []) if e["kind"] == "R"]
    up = [e for e in rs if bd.volts(sb._other(e, en)) not in (None, 0.0)]
    dn = [e for e in rs if sb._other(e, en) in bd.gnd]
    if up and dn:
        rt, rb = up[0]["value"], dn[0]["value"]
        top = sb._other(up[0], en)
        return ({"node": top, "th": EN_PIN_TH * (rt + rb) / rb},
                f"{reg['ref']} EN on a divider from {top} "
                f"({up[0]['ref']}/{dn[0]['ref']}), pin threshold "
                f"{EN_PIN_TH} V assumed")
    if up:
        top = sb._other(up[0], en)
        caps = bd.caps_to_ground(en)
        d = {"node": top, "th": EN_PIN_TH}
        if caps:
            d["rc"] = up[0]["value"] * sum(x["value"] for x in caps)
        return d, (f"{reg['ref']} EN pulled up to {top}"
                   + (" with an RC delay" if caps else "")
                   + f", pin threshold {EN_PIN_TH} V assumed")
    drv = [r for r in bd.active_pins(en, {reg['ref']})]
    if drv:
        return {}, (f"{reg['ref']} EN driven by {drv[0]}: assumed high from "
                    "the start (the firmware's timing is not simulated)")
    return {}, f"{reg['ref']} EN not read: treated as tied to its input"


def sequence_spec(bd: Board, regs: list[dict], skipped: list):
    if len(regs) < 2:
        return None
    by_out = {bd.group.get(r["out"], r["out"]): r for r in regs}
    roots: dict[str, list] = {}
    for r in regs:
        g = bd.group.get(r["in"], r["in"])
        if g not in by_out:
            roots.setdefault(r["in"], []).append(r)

    def below(net):
        n, todo = 0, [net]
        while todo:
            x = todo.pop()
            for r in regs:
                if bd.same(r["in"], x):
                    n += 1
                    todo.append(r["out"])
        return n
    if not roots:
        skipped.append({"kind": "sequence", "ref": "",
                        "why": "no input that no regulator drives"})
        return None
    root = max(roots, key=below)
    chain, todo = [], [root]
    while todo:
        x = todo.pop(0)
        for r in regs:
            if bd.same(r["in"], x) and r not in chain:
                chain.append(r)
                todo.append(r["out"])
    if len(chain) < 2:
        return None
    notes = []
    rails = []
    for r in chain:
        src = by_out.get(bd.group.get(r["in"], r["in"]))
        en, note = _enable(bd, r, by_out)
        notes.append(note)
        if en.get("node") and not str(en["node"]).startswith("PG:"):
            n = en["node"]
            if bd.same(n, root):
                en["node"] = root
            else:
                prod = by_out.get(bd.group.get(n, n))
                if prod:
                    en["node"] = prod["out"]
                else:
                    notes.append(f"{r['ref']} EN source {n} is not a rail "
                                 "here: assumed high")
                    en = {}
        rails.append({"name": r["out"], "ref": r["ref"], "vout":
                      r["p"]["vout"], "input": src["out"] if src else root,
                      "en": en,
                      "cout": r["cout_dc"],
                      "iout": r["p"]["iout"],
                      **({"tss": r["p"]["tss"]} if r["p"].get("tss") else {}),
                      **({"boost": r["boost"]} if r.get("boost") else {}),
                      "linear": r["p"].get("topology") == "ldo"})
    for r in regs:
        if r not in chain:
            skipped.append({"kind": "sequence", "ref": r["ref"],
                            "why": f"fed from another input ({r['in']}) "
                                   f"than the sequenced root {root}"})
    p = {"id": f"seq:{root}", "vin": bd.volts(root), "input": root,
         "rails": rails}
    seqc = (bd.cons or {}).get("sequencing")
    if isinstance(seqc, dict):
        seqc = seqc.get("order")
    if isinstance(seqc, list) and seqc:
        if all(isinstance(x, str) for x in seqc):
            seqc = [[a, b] for a, b in zip(seqc, seqc[1:])]
        names = {x["name"] for x in rails}
        p["order"] = [x for x in seqc if isinstance(x, list) and
                      x[0] in names and x[1] in names]
    return {"id": p["id"], "p": p, "notes": notes}


# ---------------------------------------------------------------------- run

def _safe(bid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.+-]", "_", bid).strip("_")[:120]


def collect(bd: Board, store: ModelStore) -> tuple[list, list, list]:
    """-> (specs, skipped, models). A builder that refuses its p is a
    skipped block with the builder's reason."""
    skipped: list = []
    models: list = []
    specs: list = []
    regs = find_regulators(bd, skipped)
    for r in regs:
        try:
            specs.append(regulator_spec(r))
        except (ValueError, KeyError) as exc:
            skipped.append({"kind": "regulator", "ref": r["ref"],
                            "why": f"bench refused: {exc}"})
    for kind, items in (("stage", find_stages(bd, skipped, store, models)),
                        ("protect", find_protect(bd, skipped))):
        for it in items:
            try:
                s = eng_blocks.bench(kind, it["p"])
            except (ValueError, KeyError) as exc:
                skipped.append({"kind": kind, "ref": it["ref"],
                                "why": f"bench refused: {exc}"})
                continue
            s.setdefault("assumed", []).extend(it.get("notes", []))
            if it.get("surge_ports"):
                s["surge_ports"] = it["surge_ports"]
            if it.get("esd_ports"):
                s["esd_ports"] = it["esd_ports"]
            specs.append(s)
    seq = sequence_spec(bd, regs, skipped)
    if seq:
        try:
            s = eng_blocks.bench("sequence", seq["p"])
            s.setdefault("assumed", []).extend(seq["notes"])
            specs.append(s)
        except (ValueError, KeyError) as exc:
            skipped.append({"kind": "sequence", "ref": seq["id"],
                            "why": f"bench refused: {exc}"})
    return specs, skipped, models


def _upstream_volts(res: dict, up: dict | None) -> dict | None:
    """The peak voltage an ESD strike puts across each series part before a
    clamp, for the report; said in the notes of the block's ESD checks too,
    since their verdict leans on it."""
    if not up:
        return None
    v = {r: ((res.get("spread") or {}).get(m) or {}).get("max")
         for r, m in up["measures"].items()}
    v = {r: round(x) for r, x in v.items() if x is not None}
    if v:
        said = " and ".join(f"{x / 1000:.2g} kV across {r}"
                            for r, x in v.items())
        said = (f"the strike puts {said} while it holds; a small chip "
                "resistor can arc over at less")
        res.setdefault("assumed", []).append(said)
        for ch in (res.get("reported_checks") or []) + (
                res.get("checks") or []):
            if "arced over" in str((ch.get("ends") or {}).get("what")) and \
                    ch.get("note"):
                ch["note"] += "; " + said
    return {"block": res["id"], "at": up["at"], "volts": v}


def _judged(res: dict) -> bool:
    """Whether a block's bench judged a bound. "reported" covers two cases:
    every bound was reported (nothing judged), or some were and the rest
    passed, as a buck's voltage and dip do beside a loop margin that is
    only reported."""
    return res.get("status") in ("pass", "finding") or (
        res.get("status") == "reported" and bool(res.get("checks")))


def run(a) -> tuple[dict, str | None]:
    t0 = time.time()
    inp = sb.resolve_inputs(a)
    dll = Path(a.dll) if a.dll else env.find_ngspice_dll()
    if dll is None:
        raise checklib.CheckError(
            "no ngspice shared library found - install KiCad 10 with its "
            "simulator or set HWDE_NGSPICE_DLL")
    board = sb.load_board(inp["net"])
    parts = sb.load_parts(inp["parts"], board, [])
    cons = checklib.load_json(inp["constraints"], "constraints") \
        if inp["constraints"] else None
    rails = sb.resolve_rails(board, parts, cons, inp["power_tree"], {})
    bd = Board(board, parts, cons, rails)
    index = (yaml.safe_load((REF / "spice_models.yaml").read_text(
        encoding="utf-8")) or {}).get("models") or {} \
        if (REF / "spice_models.yaml").is_file() else {}
    store = ModelStore(index, cache=a.model_cache, fetch=not a.no_fetch)
    specs, skipped, models = collect(bd, store)
    results = eng_bench.run_benches(specs, solver=NgSpice(dll),
                                    workers=a.workers, timeout=a.timeout)
    ws = Path(a.workspace) if a.workspace else inp["net"].parent.parent
    deck_dir = ws / "reports" / "sim_blocks"
    blocks, findings, reported, thin = [], [], [], []
    undecided, not_checked, upstream = [], [], []
    before = {s["id"]: s.get("upstream") for s in specs}
    surge_ports = [s["surge_ports"] for s in specs if s.get("surge_ports")]
    esd_ports = [s["esd_ports"] for s in specs if s.get("esd_ports")]
    for res in results:
        up = _upstream_volts(res, before.get(res["id"]))
        if up:
            upstream.append(up)
        decks = res.pop("decks", None) or {}
        res.pop("runs", None)
        if decks:
            deck_dir.mkdir(parents=True, exist_ok=True)
            for an, text in decks.items():
                (deck_dir / f"{_safe(res['id'])}.{an}.cir").write_text(
                    text, encoding="utf-8")
        blocks.append(res)
        for ch in res.get("checks") or []:
            if not ch.get("ok"):
                findings.append({"block": res["id"], "kind": res["kind"],
                                 **({"unjudged": True, "note": ch.get("note")}
                                    if ch.get("ok") is None else
                                    {"note": ch["note"]} if ch.get("note")
                                    else {}),
                                 **{k: ch.get(k) for k in
                                    ("measure", "nom", "min", "max",
                                     "lo_bound", "hi_bound", "margin",
                                     "margin_rel", "why", "worst_at")},
                                 # judged at both ends of a range: which
                                 **({"ends": ch["ends"]} if ch.get("ends")
                                    else {})})
            elif ch.get("thin") is not None:
                thin.append({"block": res["id"], "kind": res["kind"],
                             **{k: ch.get(k) for k in
                                ("measure", "nom", "min", "max", "lo_bound",
                                 "hi_bound", "why")}, "want": ch["thin"]})
        for gap in res.get("missing_inputs") or []:
            undecided += [{"block": res["id"], "kind": res["kind"],
                           "input": gap["input"], "taken": gap["taken"], **f}
                          for f in gap["flips"]]
        not_checked += [{"block": res["id"], "kind": res["kind"], **n}
                        for n in res.get("not_checked") or []]
        for ch in res.get("reported_checks") or []:
            # the bound falls inside the range of what the design leaves
            # open (eng.sim.bench "ends"): neither a pass nor a finding
            reported.append({"block": res["id"], "kind": res["kind"],
                             **{k: ch.get(k) for k in
                                ("measure", "nom", "lo_bound", "hi_bound",
                                 "why", "note", "ends")}})
        if res.get("status") == "error":
            findings.append({"block": res["id"], "kind": res.get("kind"),
                             "measure": None, "why": "bench did not run: "
                             + str(res.get("error"))})
    for s_ in skipped:
        if s_.get("finding"):  # read off the netlist, no run needed
            findings.append({"block": s_["ref"], "kind": s_["kind"],
                             "measure": None, "why": s_["why"]})
    done = sum(1 for r in blocks if r.get("status") in
               ("pass", "finding", "unjudged", "reported"))
    judged = sum(1 for r in blocks if _judged(r))
    total = len(blocks) + sum(1 for s_ in skipped
                              if not s_.get("simulated"))
    if total and not judged and not findings:
        # none judged a bound, or none could run at all (an input rail
        # nobody declared): nothing passed either
        findings.append({"block": None, "kind": None, "measure": None,
                         "unjudged": True,
                         "why": f"{total} block(s) found, {len(blocks)} "
                                "simulated and none judged: read reported "
                                "and skipped before calling it a pass"})
    rep = {"script": SCRIPT, "schema": SCHEMA,
           "status": "finding" if findings else "pass",
           "input": {k: str(v) if v else None for k, v in inp.items()},
           "coverage": {"blocks": total, "simulated": done,
                        "judged": judged, "skipped": sum(1 for s_ in skipped
                                       if not s_.get("simulated")),
                        "ratio": round(done / total, 3) if total else None},
           "elapsed_s": round(time.time() - t0, 2),
           "workers": a.workers, "findings": findings,
           **({"not_fitted": board["not_fitted"]}
              if board["not_fitted"] else {}),
           **({"reported": reported} if reported else {}),
           **({"thin": thin} if thin else {}),
           **({"esd_upstream": upstream} if upstream else {}),
           **({"esd_ports": esd_ports} if esd_ports else {}),
           **({"surge_ports": surge_ports} if surge_ports else {}),
           **({"undecided": undecided} if undecided else {}),
           **({"not_checked": not_checked} if not_checked else {}),
           "blocks": blocks,
           "skipped": skipped, "models": models,
           "note": "a finding is a margin for the design agent to weigh, "
                   "not a veto"}
    out = a.out or str(ws / "reports" / "sim_blocks.json")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    return rep, out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workspace")
    ap.add_argument("--net")
    ap.add_argument("--constraints")
    ap.add_argument("--parts", help="parts dir holding parts.json")
    ap.add_argument("--power-tree")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--timeout", type=float, default=60.0,
                    help="per solver run, s")
    ap.add_argument("--no-fetch", action="store_true",
                    help="use only cached vendor models")
    ap.add_argument("--model-cache", default=None)
    ap.add_argument("--dll", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--out", help="report path (default "
                                  "<ws>/reports/sim_blocks.json)")
    a = ap.parse_args(argv)
    box: dict = {}

    def go():
        box["rep"], out = run(a)
        return box["rep"], out
    rc = checklib.cli_wrap(SCRIPT, go)
    # a finding is a margin for the design agent, not a failed gate: exit 0
    # (emit's SPEC map knows only pass/violations and would say 2)
    if box.get("rep", {}).get("status") == "finding":
        return 0
    return rc


if __name__ == "__main__":
    sys.exit(main())
