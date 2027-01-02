#!/usr/bin/env python
"""sim_inrush.py - a board's load switches against a USB PD source.

sim_board holds every rail at its voltage; a load switch's inrush, its
turn-on SOA and what a charger sees are exactly what that hides. This
builds the board's own passive and discrete network the way sim_board does
(its netlist reading and models), but with the power entry driven by a PD
source through a cable (lib/pdsource.py) and each load switch's output left
free, then runs the scenarios a sink meets: attach, the 5 V -> contract
step at 0.5/3/30 V/ms with firmware off, firmware turning the switch on,
and a hard reset with firmware still on.

Load switches: a P-MOSFET whose source is on a rail and whose drain net is
a rail or carries >= 10 uF to ground (a high-side N-MOSFET the same way
round). The entry: the net on a connector's VBUS pin, else the net of the
first constraints hotplug.supplies row, else the first switch's input; the
nets it reaches through resistors of 100 ohm or less, inductors and fuses
are the source side and are not held by ideal sources. Only a USB VBUS has
a contract to default to (3 A) and cSnkBulkPd to keep; any other supply is
its stated source_v, and its current is judged when pd_source states
contract_a. Every other rail is an ideal source from t = 0 (the board's logic rails up
before anything else - the worst case for a switch's gate), except a rail
only the entry can feed, which rises and falls with it, and except in the
plug-in run: nothing powers the board before the plug does, so no rail is
held there, and a FET only a chip drives is held off (hotplug.gates_off).
A gate a chip drives is not held by an ideal source either, whatever its
constraints voltages[] row says: that row is the most the net reaches. It
sits at its FET's source with firmware off and at that voltage with it on;
the high side of a half bridge stays off. A reverse-polarity FET or ideal
diode at the entry is no load switch.
IC I/O nets are driven through 25 ohm low with firmware off and to their IC's supply
with it on; open-drain status nets (PG, FAULT...) are pulled low through
25 ohm while the contract is good. A FET found in reference/fet_power.yaml
uses its fitted model and thermal data; its Vth corners (min/max) are run
on the 30 V/ms step. Ceramic capacitors are taken at their DC-bias value
(lib/mlcc.py) where their DC is known; in the hot-plug run they follow
their DC-bias curve as the net rings, since a ceramic that shrinks on the
way up can pass twice the supply.

Findings (kind; severity):
  pd_overcurrent     the source delivers more than the contract current
                     for over 1 ms, or over twice it at any instant
                     (error: a source's OCP trips and hard-resets); above
                     the contract briefly (warning)
  switch_on_fw_off   a switch output rises with firmware off: over half
                     the contract voltage (error), over 1 V (warning)
  fet_soa            the switch's peak junction temperature over its
                     maximum (error), within 25 C of it (warning) - from
                     the simulated p(t) and the part's Zth (lib/soa.py);
                     generic package data only warns
  fet_vgs_transient  |Vgs| over the part's rating at any instant (error)
  sink_bulk_over_pd  more than 100 uF effective on the source side
                     (cSnkBulkPd; error); over 10 uF is a fact (cSnkBulk)

  hotplug_overvoltage  a source already at the entry's voltage (a USB-C
                     socket's: 5 V, below) closed onto the entry through 0.08 ohm and 0.5/1/2 uH of cable
                     (no switch in the way: the entry's own ceramics, RC
                     dampers and TVS take the edge) rings a net on the
                     source side over an IC pin's abs max (error). Abs max
                     from the part's extraction (<parts>/<LCSC or MPN>.json),
                     else its reference/pin_ratings.yaml abs_max_v; a
                     pin with neither is a known unknown. Runs with or
                     without a load switch; --no-hotplug skips it. A TVS
                     is given the series resistance its family's clamping
                     voltage implies. Against sixteen published scope
                     plots this ring read from 24 % low to 76 % high
                     (eng/sim/MEASURED.md): near a limit, measure it.
                     When a pin or capacitor goes over, each part of
                     reference/dampers.yaml is put across the entry in turn
                     (hotplug.dampers) and the finding names the smallest
                     that keeps every limit 35 % over the peak, or says
                     that none does.
                     A run lasts 100 us, then 4 times longer, up to 25.6 ms,
                     until no net on the path is still climbing and the
                     entry has passed the source or settled under it.
  hotplug_over_allowed  the same ring over the top of an IC pin's allowed
                     (recommended) range, where its extraction gives that
                     and no abs max (warning: what the part stands is not
                     known)
  hotplug_cap_overvoltage  the same plug-in puts a capacitor on the entry
                     path over its voltage rating (error); rating from
                     parts.json, else the value field
  hotplug_fet_idm    a FET in the entry path (a reverse-polarity FET, a
                     load switch already on) carries a plug-in peak drain
                     current over its IDM (error)
  hotplug_reverse_overvoltage  a 2-net power input (a jack, header or
                     battery) plugged in the wrong way round, board
                     unpowered: |Vds| of a FET in the entry path over its
                     BVdss - an error, a warning when its repetitive
                     avalanche energy (EAR) exceeds the ring's - or an IC
                     pin over its abs max that the right way round is not

Hot-plug entries: the entry above, and every connector whose pads sit on
one ground and one positive rail (check_ratings.input_connectors), at the
rail's constraints voltages[].max (else its voltage). So is a connector that
brings one rail beside signals (V+, data, ground), plugged in the right way
round alone; one that carries several supplies is in `inputs_skipped`. A rail
one of the board's own regulators makes is an output, not an entry, and so is
a connector on the net a USB socket feeds or, beside a signal, on one another
input feeds, unless it is a jack or battery or constraints hotplug.inputs
names it (lib/usb_entry.py). A net only USB-C
sockets feed is plugged in at 5 V, also with --contract-v: a charger raises
VBUS to the contract after the plug-in, on a ramp the scenarios above run.
The entry path is
every net a plug-in charges - through L, a fuse, R <= 100 ohm, a hand
switch or jumper, a series diode or a FET (only its body diode when an IC drives the gate) - and
starts at 0 V, not at its rail. A hand switch is taken as on: plugged in
with it on or switched on with the supply live, the edge is the same. Not
followed: a push button, a solder jumper drawn open, a contact with three
nets or between two rails of different volts (`known_unknowns`). A
connector that feeds a rail or an IC's supply from a net with no known
voltage is not plugged in: it is in `inputs_skipped` and `not_judged`, or,
with nothing else to run, `nothing_to_judge`. FET ratings: the part's extraction, else hwde's own; BVdss else
fet_power.yaml's vds_max. A reverse-protection N-FET in the ground lead is
followed where the input itself turns it on: the source's minus then goes to
the connector's own return net. A return that a chip or a button switches is
an output's, and that connector is not plugged in.

Facts: per scenario the peak source current, time above contract, and per
switch peak power, energy, Tj peak, output peak/final, Vgs peak, the
10-90 % rise time with firmware on; `hotplug`: per cable L the peak on
each source-side net and the source current, how long it ran (`run_us`),
the nets a run ended too soon for (`still_climbing`), when the simulator
gave the run up early (`quit_at_us`) and, on an entry that
stayed under its source, the clamp, FET or load that holds it there and its
current (`held_under_source`); the pins judged; its
`inputs` the connectors plugged (and those skipped, with why), `reversed`
the reversed runs, `fets` each entry-path FET's peak drain current.
`known_unknowns` names the FETs on
generic models or data, assumed dielectrics, the open IC loads, a clamp
that conducts for as long as the source stays connected, a plug-in run the
simulator gave up on, and a plug-in peak the longest run did not reach.

`thin`: the limits that hold, but by less than this simulation's own error
on measured boards: each pin, capacitor and reversed FET whose limit is less
than 35 % over its plug-in peak, each FET whose IDM is less than 5 % over its
plug-in current, and the contract when it is less than 40 %
over the source's largest peak current ({kind, refs, net, scenario, value,
limit, want, msg}; "want" is the most the value may be). Not findings. The
room comes from eng/sim/margins.yaml.

CLI:
  sim_inrush.py --workspace boards/<b> [--contract-v 28] [--contract-a 5]
                [--entry VBUS_IN] [--load NET=ohms] [--ta 25]
                [--slews 0.5,3,30] [--window-ms 400] [--out ...]
constraints.json may carry {"pd_source": {"contract_v": 28,
"contract_a": 5}}; a USB VBUS defaults to its rail's voltage at 3 A.
{"hotplug": {"cable_r_ohm": [0.03, 0.1], "cable_l_uh": [0.5, 1]}} replaces
the plug-in's cable; the lowest resistance is the one simulated.
{"hotplug": {"inputs": ["J2"]}} names a 2-pin connector on a USB socket's
net that a supply is plugged into.
{"hotplug": {"supplies": [{"net": "+VIN", "source_v": 18, "why": "..."}]}}
says what is really plugged into one input: its voltage, where the net's
"voltages" row is the peak it rings or clamps to, and its own cable_r_ohm
and cable_l_uh. Name the net the supply's lead lands on (a solder pad will
do), not the rail behind a reverse-polarity FET. `hotplug.supplies` repeats it beside the voltage it replaced.
{"hotplug": {"not_live": [{"net": "+3V3", "why": "...", "signed_by":
"..."}]}} says an input is never plugged into a live supply. It is still
simulated; its findings go to `hotplug.accepted` with the reason and the name.
Exit 0 pass / 1 violations / 2 error.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
if str(SCRIPTS.parent) not in sys.path:
    sys.path.append(str(SCRIPTS.parent))    # eng

import checklib  # noqa: E402
import dampers  # noqa: E402
import mlcc  # noqa: E402
import pdsource  # noqa: E402
import sim_board  # noqa: E402
import soa  # noqa: E402
import switch_pads  # noqa: E402
import usb_entry  # noqa: E402
from eng.sim import margins  # noqa: E402
from lib import env  # noqa: E402

SCRIPT = "sim_inrush"
BULK_F = 10e-6
SOURCE_SIDE_OHMS = 100.0
DOWNSTREAM_OHMS = 1.0
ESR_FROM_F = 10e-6
ESR_OHMS = 0.02
CSNKBULK_F = 10e-6
CSNKBULKPD_F = 100e-6
FW_OFF_WARN_V = 1.0
DEFAULT_CONTRACT_A = 3.0
GATE_OHMS = 100.0     # a series gate resistor: the net behind it is the gate
GATE_CAP_F = 10e-9    # to ground: a net with more is a supply, not a gate
VTO_RE = re.compile(r"Vto=\s*-?[\d.eE+-]+", re.I)
# hot-plug: a source already at its voltage switched onto the entry net
# through a cable (contact closure), no load switch in the way
HOTPLUG_L = (0.5e-6, 1e-6, 2e-6)
# How far the plug-in ring has read off published scope plots
# (eng/sim/MEASURED.md, "the capacitor shrinks as it rings").
RING_TRUST = ("; against sixteen published plots this ring read from 24 % "
              "low to 76 % high, so near the limit measure the real plug-in")
HOTPLUG_R = 0.08
GATE_OFF_OHMS = 10.0  # gate to source, a FET only an unpowered chip drives: our guess of its
#                     output stage and gate resistor; it must only hold the FET off
FUSE_OHMS = 0.02      # a cold fuse or a closed contact in the plug-in's path
SAME_RAIL = 1.25      # a contact joins two rails only this close in volts
CHIP_PIN_RE = re.compile(
    r"^(V(IN|OUT|CC|DD|BAT|BIAS)|IN|OUT|EN|ON|CT|GND)\d*$")
HOTPLUG_T0 = 1e-6
HOTPLUG_RISE = 10e-9
# A run's length: long enough for a small entry's ring. A big capacitor or a
# clamp is still moving then, so an entry that has not peaked is run again
# HOTPLUG_GROW times longer, to HOTPLUG_TMAX at most.
HOTPLUG_TSTOP = 100e-6
HOTPLUG_GROW = 4
HOTPLUG_TMAX = 25.6e-3
# The last steps before the engine gives a run up are where it diverged, not
# the board: PCB-0021-A's 4.2 V input sat still for 70 us, then read 6.6 V.
QUIT_TAIL = 20e-9
STILL = 0.002       # of the source: a net that moves less has settled
REACHED = 0.999     # of the source: an entry that got here was not held under
HOLD_SHARE = 0.2    # of the source's current: a part that holds the entry down
CLAMP_IDLE_W = 0.1  # a clamp at rest under this only leaks
HELD_BY = 0.9       # of the source's current that such parts must account for
# A rectifier's junction capacitance. With none, a net fed only through one
# has nothing to give the engine a finite step where it turns off: its runs
# quit early (PCB-0022-A's +5V). 20 pF to 1 nF gives the same peaks to 0.02 V.
# (.options cshunt, the usual cure, rang these decks up to megavolts.)
# A FET on the generic model gets it too, drain to bulk, unless its current is
# judged (PCB-0018-A's bridge: its runs quit at 4 us).
DIODE_CJO = 100e-12
# a FET extraction's abs-max rows
IDM_RE = re.compile(r"\bI_?DM\b|\bpulsed? drain|drain current.*puls", re.I)
BVDSS_RE = re.compile(r"\b(?:BV_?|V_?\(BR\)_?|V_?)DSS?\b|drain.source "
                      r"(?:breakdown )?voltage", re.I)
# a gate threshold's row is measured at "VDS = VGS": it names VDS, and its few
# volts are no drain-source rating (PCB-0008-B's Q1 read as a 3 V FET)
VGS_TH_RE = re.compile(r"threshold|\bV_?GS_?\(?_?TH\b|\bV_?TH\b", re.I)
EAR_RE = re.compile(r"\bE_?AR\b|repetitive avalanche energy", re.I)
ENERGY_UNIT = {"J": 1.0, "MJ": 1e-3, "UJ": 1e-6}
# TVS families: peak pulse power (10/1000 us) and Vc / Vrwm at Ipp
TVS_FAMILY = (("SMAJ", 400.0), ("P4SMA", 400.0), ("SMBJ", 600.0),
              ("P6KE", 600.0), ("SMCJ", 1500.0), ("SMF", 200.0))
TVS_VC_X = 1.62
TVS_RE = re.compile(r"(SMAJ|P4SMA|SMBJ|P6KE|SMCJ|SMF)(\d+(?:\.\d+)?)", re.I)


def _vio(kind, sev, refs, net, msg, **extra):
    return checklib.violation(SCRIPT, sev, None, None, net, refs, msg,
                              SCRIPT, kind=kind, **extra)


# ------------------------------------------------------------- the board

def _clusters(model: dict, ohms: float) -> dict[str, str]:
    """net -> representative, joined through R <= ohms and inductors."""
    parent = {n: n for n in model["node"]}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in model["elems"]:
        if e["kind"] == "L" or (e["kind"] == "R" and e["value"] <= ohms):
            a, b = e["nets"]
            if a in model["grounds"] or b in model["grounds"]:
                continue
            parent[find(a)] = find(b)
    return {n: find(n) for n in parent}


def idle_gates(model: dict, live: set[str]) -> list[str]:
    """FETs whose gate only a chip can move: through resistors it reaches no
    ground, no net in `live` and no other FET's drain or source. On a dead
    board that chip's output stage holds them off; left open, a fast edge at
    the drain turns them on through their own capacitance."""
    near = {n: {n} for n in model["node"]}
    for e in model["elems"]:
        if e["kind"] in ("R", "L"):
            a, b = (near[n] for n in e["nets"])
            if a is not b:
                a |= b
                near.update({n: a for n in b})
    qs = [e for e in model["elems"] if e["kind"] == "Q"]
    fixed = set(model["grounds"]) | live | {
        n for e in qs for k, n in e["roles"].items() if k != "G"}
    return [e["ref"] for e in qs if e["type"] in ("nmos", "pmos")
            and not near[e["roles"]["G"]] & fixed]


def driven_gates(board: dict, model: dict, rails: dict, switches: list[dict]
                 ) -> dict[str, dict]:
    """{switch ref: {"nets", "on_v"}} for the switches whose gate a chip
    drives on a net the constraints list as a voltage (a high side's gate at
    57 V, which spacing and ratings need) and for the high side of a half
    bridge. Such a row is the most the net reaches, not a supply: held there,
    the gate turned PCB-0018-A's motor FETs on with the firmware off. on_v is
    the gate drive with the firmware on, None for a half bridge: the chip
    switches it against its low side, which no scenario here runs."""
    group = _clusters(model, GATE_OHMS)
    chips = {group[p["net"]] for c in board["comps"].values()
             if c["kind"] in ("U", "IC") for p in c["pins"].values()
             if p["net"] in group and p["net"] not in model["grounds"]}
    caps = ground_caps(model)
    lows = {e["roles"]["D"] for e in model["elems"]
            if e["kind"] == "Q" and e["type"] == "nmos"}
    out = {}
    for s in switches:
        nets = {n for n in group if group[n] == group[s["gate"]]}
        if group[s["gate"]] not in chips or nets & (
                model["grounds"] | {s["in"], s["out"]}) or \
                sum(caps.get(n, 0.0) for n in nets) >= GATE_CAP_F:
            continue
        bridge = s["type"] == "nmos" and s["out"] in lows
        listed = [rails[n][0] for n in nets if n in rails]
        if not bridge and not listed:
            continue
        src = s["in"] if s["type"] == "pmos" else s["out"]
        out[s["ref"]] = {"nets": nets, "on_v": None if bridge else
                         max(listed) - rails.get(src, (0.0,))[0]}
    return out


def ground_caps(model: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for e in model["elems"]:
        if e["kind"] != "C":
            continue
        a, b = e["nets"]
        for x, y in ((a, b), (b, a)):
            if y in model["grounds"] and x not in model["grounds"]:
                out[x] = out.get(x, 0.0) + e["value"]
    return out


def fet_row(board: dict, parts: dict, ref: str, table: dict) -> dict | None:
    c = board["comps"][ref]
    mpn = (parts.get(ref) or {}).get("mpn") or ""
    return soa.find(mpn, c["value"], c["footprint"], table)


def reverse_fets(model: dict, entry: str) -> list[dict]:
    """The FETs whose body diode carries the current in at `entry`: a
    reverse-polarity FET or an ideal diode. {ref, type, in, out, gate}, the
    way a switch is given (in: the net behind it)."""
    group = _clusters(model, SOURCE_SIDE_OHMS)
    out = []
    for e in model["elems"]:
        if e["kind"] != "Q" or e["type"] not in ("pmos", "nmos"):
            continue
        r = e["roles"]
        behind, at = (r["S"], r["D"]) if e["type"] == "pmos" else \
            (r["D"], r["S"])
        if group[at] == group[entry] != group[behind] and \
                behind not in model["grounds"]:
            out.append({"ref": e["ref"], "type": e["type"], "in": behind,
                        "out": at, "gate": r["G"]})
    return out


def find_switches(board, parts, rails, model, table,
                  entry: str | None = None) -> list[dict]:
    """`entry`: the net the supply feeds. Its reverse-polarity FETs
    (reverse_fets) are no load switches."""
    caps = ground_caps(model)
    back = {s["ref"] for s in reverse_fets(model, entry)} if entry else ()
    down = _clusters(model, DOWNSTREAM_OHMS)
    out = []
    for e in model["elems"]:
        if e["kind"] != "Q" or e["type"] not in ("pmos", "nmos"):
            continue
        r = e["roles"]
        if e["type"] == "pmos":
            vin, vout = r["S"], r["D"]
        else:
            vin, vout = r["D"], r["S"]
        if vin not in rails or rails[vin][0] <= 0 or vout in model["grounds"]:
            continue
        if e["ref"] in back:
            continue
        bulk = sum(v for n, v in caps.items() if down.get(n) == down[vout])
        if vout not in rails and bulk < BULK_F:
            continue
        out.append({"ref": e["ref"], "type": e["type"], "in": vin,
                    "out": vout, "gate": r["G"], "bulk_f": bulk,
                    "row": fet_row(board, parts, e.get("comp", e["ref"]),
                                   table)})
    return out


def usb_fed(board: dict, model: dict, entry: str | None) -> bool:
    """`entry` is a USB VBUS: it is named so, or a connector's VBUS pin is on
    it. Only there does a source with a PD contract plug in."""
    if entry is None or "VBUS" in entry.upper():
        return entry is not None
    group = _clusters(model, SOURCE_SIDE_OHMS)
    return any(group.get(p["net"]) == group[entry]
               for c in board["comps"].values()
               if c["kind"] in ("J", "USB", "CN", "P")
               for p in c["pins"].values()
               if any(f.startswith("VBUS") for f in p["fn"]))


def supply_rows(cons: dict | None) -> list[dict]:
    return ((cons or {}).get("hotplug") or {}).get("supplies") or []


def entry_net(board: dict, model: dict, switches: list[dict],
              forced: str | None, cons: dict | None = None) -> str | None:
    if forced:
        if forced not in model["node"]:
            raise checklib.CheckError(f"--entry {forced}: no such net")
        return forced
    for ref in sorted(board["comps"], key=sim_board._natural):
        c = board["comps"][ref]
        if c["kind"] not in ("J", "USB", "CN", "P"):
            continue
        for p in c["pins"].values():
            if any(f.startswith("VBUS") for f in p["fn"]):
                return p["net"]
    # the net the constraints say a supply goes to (a solder pad is no J)
    for s in supply_rows(cons):
        if s.get("net") in model["node"]:
            return s["net"]
    return switches[0]["in"] if switches else None


# ------------------------------------------------------------- the deck

def _cap_facts(e: dict, board: dict, parts: dict) -> dict:
    """What lib/mlcc.py reads a capacitor's DC-bias curve from."""
    c = board["comps"][e["ref"]]
    part = parts.get(e["ref"]) or {}
    text = " ".join([part.get("description") or ""] +
                    list((part.get("attrs") or {}).values()))
    rated, _ = sim_board.cap_rating(c, parts.get(e["ref"]))
    return {"footprint": c["footprint"], "value": c["value"], "text": text,
            "mpn": part.get("mpn", ""), "rated_v": rated}


def derated(e: dict, board: dict, parts: dict, volts: dict) -> float:
    a, b = e["nets"]
    if a not in volts or b not in volts:
        return e["value"]
    return mlcc.c_eff(e["value"], abs(volts[a] - volts[b]),
                      **_cap_facts(e, board, parts))["c_eff"]


def tvs_card(e: dict, board: dict, parts: dict) -> str | None:
    """A TVS card with the series resistance its clamping voltage implies:
    sim_board's card clamps hard at BV, which hides a hot-plug's overshoot.
    RS = (Vc - Vbr) / Ipp, Vc = 1.62 x Vrwm and Ipp = Ppk / Vc for the
    SMAJ/SMBJ/SMCJ-style families (SMAJ24A: Vbr 26.7, 38.9 V at 10.3 A)."""
    text = " ".join([board["comps"][e["ref"]]["value"],
                     (parts.get(e["ref"]) or {}).get("mpn") or ""])
    m = TVS_RE.search(text)
    if not m or not e.get("bv"):
        return None
    ppk = dict(TVS_FAMILY)[m.group(1).upper()]
    vc = TVS_VC_X * float(m.group(2))
    rs = max(vc - e["bv"], 0.0) / (ppk / vc)
    return f"D(IS=1e-12 N=1 BV={e['bv']:g} IBV=1m RS={rs:.3g})"


def build(board, parts, rails, model, switches, entry, vc, table, loads,
          free: set[str] = frozenset(), meter: set[str] = frozenset(),
          swing: bool = False, dead: bool = False, va: float | None = None,
          gates: dict[str, dict] | None = None):
    """Everything but the scenario: element lines, models, which rails get
    ideal sources, the io/open-drain nets, and the per-net DC the caps are
    derated at. `free` nets get no ideal source either; `meter` names FETs
    to give a drain ammeter besides the switches. `swing`: a ceramic on a net
    no ideal source holds follows its DC-bias curve as the net moves, not
    its value at the net's DC. `dead`: nothing powers the board yet, so a
    FET whose gate only a chip drives is off (idle_gates). `va`: the entry's
    own voltage, where the switches hang on another input's `vc`. `gates`
    (driven_gates): the chip drives these gates against their FET's source,
    so no ideal source holds them."""
    node = model["node"]
    src_side = _clusters(model, SOURCE_SIDE_OHMS)
    down = _clusters(model, DOWNSTREAM_OHMS)
    side = {n for n in node if src_side[n] == src_side[entry]}
    outs = {n for n in node for s in switches if down[n] == down[s["out"]]}
    gates = gates or {}
    driven = {n for g in gates.values() for n in g["nets"]}
    held = {n: v for n, (v, _s) in rails.items()
            if n not in side and n not in outs and n not in free
            and n not in driven and node.get(n) != "0"}
    # a regulator's switch node listed for its peak is no supply either: two
    # sources across its choke are a short the simulator can't solve
    to_gnd = ground_caps(model)
    for e in model["elems"]:
        if e["kind"] == "L" and set(e["nets"]) <= set(held):
            held.pop(min(e["nets"], key=lambda n: (to_gnd.get(n, 0.0), n)))
    volts = {n: 0.0 for n in model["grounds"]}
    volts.update({n: v for n, v in held.items()})
    volts.update({n: vc for n in outs})
    volts.update({n: vc if va is None else va for n in side | free})
    sw = {s["ref"] for s in switches} | set(meter)
    lines, models, unknowns, cards = [], [], [], {}
    for e in model["elems"]:
        if e["kind"] == "C":
            a, b = (node[n] for n in e["nets"])
            c = derated(e, board, parts, volts)
            esr = c >= ESR_FROM_F
            bot = f"esr_{e['ref']}" if esr else b
            q = mlcc.charge_expr(e["value"], a, bot,
                                 **_cap_facts(e, board, parts)) \
                if swing and set(e["nets"]) & (side | outs | free) else None
            lines.append(f"C{e['ref']} {a} {bot} " +
                         (f"Q='{q}'" if q else f"{c:.6g}"))
            if esr:
                lines.append(f"RESR{e['ref']} {bot} {b} {ESR_OHMS:g}")
            continue
        if e["kind"] == "Q" and e["type"] in ("pmos", "nmos"):
            row = fet_row(board, parts, e.get("comp", e["ref"]), table)
            r = e["roles"]
            d, g, s = node[r["D"]], node[r["G"]], node[r["S"]]
            if e["ref"] in sw:
                lines.append(f"VSW_{e['ref']} {d} swd_{e['ref']} 0")
                d = f"swd_{e['ref']}"
            name = f"Q_{e['ref']}".upper()
            if row and row.get("spice") and not row.get("generic"):
                cards[e["ref"]] = row["spice"]
                lines.append(f"M{e['ref']} {d} {g} {s} {name}")
                models.append(f".model {name} {row['spice']}")
            else:
                lines.append(f"M{e['ref']} {d} {g} {s} {s} {name}")
                m = e["model"]
                # not on a judged FET: its ring would be this guess's
                if swing and e["ref"] not in meter and "CBD" not in m:
                    m = f"{m.rstrip()[:-1]} CBD={DIODE_CJO:g})"
                models.append(m)
                if e["ref"] in sw:
                    unknowns.append({"ref": e["ref"], "what": "FET model",
                                     "why": "not in reference/fet_power.yaml:"
                                            " a generic LEVEL 1 model with "
                                            "no capacitances"})
            continue
        if e.get("tran"):
            lines.append(e["tran"])
        if e["kind"] == "D" and e.get("type") == "tvs":
            card = tvs_card(e, board, parts)
            if card:
                models.append(f".model D_{e['ref']}".upper() + f" {card}")
                continue
            unknowns.append({"ref": e["ref"], "what": "TVS clamp",
                             "why": "family not read: clamps hard at BV "
                                    "(no series resistance)"})
        if e.get("model"):
            m = e["model"]
            if swing and e["kind"] == "D" and e.get("type") in (
                    "schottky", "diode") and "CJO" not in m:
                m = f"{m.rstrip()[:-1]} CJO={DIODE_CJO:g})"
            models.append(m)
    off = idle_gates(model, side | outs | free) if dead else []
    for e in model["elems"]:
        if e["ref"] in off:
            g, s = (node[e["roles"][k]] for k in "GS")
            lines.append(f"ROFF_{e['ref']} {g} {s} {GATE_OFF_OHMS:g}")
    for net, ohms in loads.items():
        lines.append(f"RLOAD_{node[net]} {node[net]} 0 {ohms:g}")
    io, od = sim_board.io_nets(board, rails, model)
    # an open-drain status pin is pulled low whatever its IC's supply (a PD
    # controller's PG, its IC fed from a net no rail names)
    for c in board["comps"].values():
        if c["kind"] not in ("U", "IC"):
            continue
        for pin in c["pins"].values():
            n = pin["net"]
            if n in rails or n in model["grounds"] or n in io:
                continue
            if any(sim_board.OPEN_DRAIN_FN.match(f) for f in pin["fn"]):
                io[n] = 0.0
                od.add(n)
    io = {n: v for n, v in io.items()
          if n not in side and n not in outs and n not in free
          and n not in driven}
    drives = [(e["ref"], node[e["roles"]["G"]], node[e["roles"]["S"]],
               gates[e["ref"]]["on_v"]) for e in model["elems"]
              if e["ref"] in gates]
    return {"drives": drives, "lines": lines, "models": models,
            "held": held, "side": side, "outs": outs, "io": io, "od": od, "unknowns": unknowns,
            "cards": cards, "volts": volts, "gates_off": off}


def deck(model, b, entry, sc, corner: tuple[str, float] | None = None,
         src: list[str] | None = None, tran: str | None = None) -> str:
    node = model["node"]
    out = [f"* sim_inrush {sc['name']}", ".options rshunt=1e9"]
    out += src if src is not None else \
        pdsource.source_lines(node[entry], sc)
    used = {t for ln in b["lines"] for t in ln.split()[1:]}
    for net, v in sorted(b["held"].items()):
        nd = node[net]
        if nd in used and v:
            out.append(f"VR_{nd} {nd} 0 DC {v:.6g}")
    for net, v in sorted(b["io"].items()):
        nd = node[net]
        if nd not in used:
            continue
        if net in b["od"]:
            out.append(f"VPGC_{nd} pgc_{nd} 0 "
                       f"{pdsource.drive_pwl(sc['pg'], 1.0)}")
            out.append(f"SPG_{nd} {nd} 0 pgc_{nd} 0 SW_OD")
        else:
            out.append(f"VIO_{nd} io_{nd} 0 {pdsource.drive_pwl(sc['fw'], v)}")
            out.append(f"RIO_{nd} io_{nd} {nd} 25")
    for ref, g, s, on_v in b["drives"]:
        if on_v is None:
            out.append(f"RGD_{ref} {g} {s} {GATE_OFF_OHMS:g}")
        else:
            out.append(f"VGD_{ref} gd_{ref} {s} "
                       f"{pdsource.drive_pwl(sc['fw'], on_v)}")
            out.append(f"RGD_{ref} gd_{ref} {g} {GATE_OFF_OHMS:g}")
    out += b["lines"]
    models = list(b["models"])
    if corner:
        ref, vth = corner
        name = f"Q_{ref}".upper()
        card = b["cards"][ref]
        sign = "-" if "pchan" in card.lower() else ""
        models = [m for m in models if not m.startswith(f".model {name} ")]
        models.append(f".model {name} " + VTO_RE.sub(f"Vto={sign}{vth:g}",
                                                    card))
    out += models
    out.append(".model SW_OD SW(Ron=25 Roff=1e9 Vt=0.5 Vh=0.1)")
    out.append(tran or f".tran 50u {sc['tstop']:.6g} 0 50u")
    out.append(".end")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------- hot-plug

def _lcsc(board: dict, parts: dict, ref: str) -> str:
    """The LCSC number `ref`'s extraction is filed under: its parts.json row
    (sim_board.load_parts, which also matches a row that names no refdes, as
    the part-sourcer writes them), else the part's own LCSC field."""
    return str((parts.get(ref) or {}).get("lcsc")
               or board["comps"][ref].get("lcsc") or "").strip()


def record_key(board: dict, parts: dict, ref: str,
               dirs: list[Path]) -> str:
    """The name of `ref`'s extraction in `dirs`: its LCSC number, else its
    MPN (the parts.json row's, the part's own field, or a value that reads
    as one). The LCSC number, or '', when none of them has a file."""
    import check_ratings
    lcsc, c = _lcsc(board, parts, ref), board["comps"][ref]
    mpns = ((parts.get(ref) or {}).get("mpn"), c.get("mpn"),
            check_ratings.value_mpn(c))
    names = [lcsc] + [x for m in mpns if m
                      for x in check_ratings.record_stems(str(m).strip())]
    return next((n for n in names if n and any(
        (d / f"{n}.json").is_file() for d in dirs)), lcsc)


def _to_ground(ref, ext: dict, pins: dict) -> bool:
    """A rating's reference is the board's ground: none is named, or the pin
    it names is on a ground net (its type decides where `pins` lacks it)."""
    import check_ratings
    if ref is None:
        return True
    pinout = ext.get("pinout") or []
    hits = check_ratings.ref_hits(ref, check_ratings.pin_index(pinout), pinout)
    return bool(hits) and all(
        check_ratings.is_ground(pins[h["pin"]]["net"]) if h["pin"] in pins
        else h.get("type") == "ground" for h in hits)


def _floating(rows: list[dict], ext: dict) -> str:
    """Why rows with no number to ground judge nothing: "its limit is VDD +
    0.3 V", "its limit is 7 V to SW"."""
    import check_ratings
    pinout = ext.get("pinout") or []
    for r in rows:
        hi = r["hi"]
        if isinstance(hi, tuple) and hi[0]:
            return f"its limit is {hi[0]} + {hi[1]:g} V"
        if r["ref"] is not None and hi is not None:
            hits = check_ratings.ref_hits(
                r["ref"], check_ratings.pin_index(pinout), pinout)
            name = hits[0]["name"] if hits else r["ref"]
            return f"its limit is {hi:g} V to {name}"
    return ""


# where a clamp idles and where it starts to conduct: no limit of a pin
STANDOFF_RE = re.compile(r"stand-?\s?off|\bV_?RWM\b|breakdown|\bV_?BR\b|"
                         r"(?:reverse )?working (?:peak )?(?:reverse )?"
                         r"voltage", re.I)


def pin_abs_max(board: dict, parts: dict, parts_dir: Path | None,
                nets: set[str], library: bool = False
                ) -> tuple[list[dict], list[dict]]:
    """IC pins on `nets` with their abs max to ground: the part's datasheet
    extraction (<parts>/<LCSC or MPN>.json; with library=True, else hwde's
    own in reference/extractions, record_key) first, then the abs_max_v of
    its reference/pin_ratings.yaml row. Only a row to ground counts
    (_to_ground). -> (rated [{ref, pin, fn, net, max_v, source}], unrated
    [{ref, pin, fn, net}], with `why` where the extraction rates the pin
    against another). An unrated pin whose extraction gives the top of
    its allowed range and no abs max also has {rec_max_v, source}; a
    suppressor's stand-off or breakdown voltage is such a range, wherever
    it is filed."""
    import check_ratings
    table = [r for r in sim_board.load_pin_ratings() if r.get("abs_max_v")]
    rated, unrated = [], []
    for ref in sorted(board["comps"], key=sim_board._natural):
        c = board["comps"][ref]
        if c["kind"] not in ("U", "IC"):
            continue
        pins = {k: p for k, p in c["pins"].items() if p["net"] in nets}
        if not pins:
            continue
        dirs = ([parts_dir] if parts_dir else []) + (
            [check_ratings.LIBRARY_DIR] if library else [])
        key = record_key(board, parts, ref, dirs)
        ext = next((f for d in dirs if key
                    and (f := d / f"{key}.json").is_file()), None)
        rec = checklib.load_json(ext, "extraction") if ext else {}
        ext_r = check_ratings.part_ratings(rec) if ext else {}
        names = [x for x in ((parts.get(ref) or {}).get("mpn"), c["value"])
                 if x]
        for pin, p in sorted(pins.items()):
            hit, low = None, {}
            for level in ("abs", "rec"):
                rows = [r for r in (ext_r.get(pin) or {}).get(
                    ("voltage", level)) or []
                    if isinstance(r["hi"], (int, float))
                    and _to_ground(r["ref"], rec, c["pins"])]
                hard = [r for r in rows if level == "abs"
                        and not STANDOFF_RE.search(r["src"])]
                for lv, rs in (("abs", hard), ("rec", [
                        r for r in rows if r not in hard])):
                    if rs:
                        r = min(rs, key=lambda r: r["hi"])
                        low[lv] = min(low.get(lv, (1e9, "")), (
                            float(r["hi"]), f"{key}.json {r['src']}"))
            if "abs" in low:
                hit = low["abs"]
            else:
                fns = sim_board._pin_fns(p)
                r = next((r for r in table
                          if any(r["_m"].search(x) for x in names)
                          and any(r["_p"].match(f) for f in fns)), None)
                if r:
                    hit = (float(r["abs_max_v"]), "reference/pin_ratings."
                           f"yaml: {str(r.get('source', '')).strip()}")
            item = {"ref": ref, "pin": pin, "fn": "/".join(p["fn"]),
                    "net": p["net"]}
            if hit:
                rated.append(item | {"max_v": hit[0], "source": hit[1]})
            elif "rec" in low:
                unrated.append(item | {"rec_max_v": low["rec"][0],
                                       "source": low["rec"][1]})
            else:
                why = _floating((ext_r.get(pin) or {}).get(
                    ("voltage", "abs")) or [], rec)
                unrated.append(item | ({"why": why} if why else {}))
    return rated, unrated


def _peak_abs(v) -> float | None:
    """The largest magnitude in an abs-max value: -30, "-20~20", "+/-20"."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return abs(float(v))
    nums = re.findall(r"\d+(?:\.\d+)?", str(v or ""))
    return max(map(float, nums)) if nums else None


def fet_ratings(ref: str, lcsc: str | None, parts_dir: Path | None,
                row: dict | None) -> dict:
    """{idm, bvdss, ear_j, source} of a FET, each the lowest its extraction
    gives (the board's own, else hwde's) or None; BVdss falls back to the
    fet_power.yaml row's vds_max."""
    import check_ratings
    ext = check_ratings.load_extraction(parts_dir or Path("."), lcsc) \
        if lcsc else None
    out: dict = {"idm": None, "bvdss": None, "ear_j": None,
                 "source": f"{lcsc}.json abs_max" if ext else None}
    for r in (ext or {}).get("abs_max") or []:
        name, unit = str(r.get("param") or ""), str(r.get("unit") or "")
        v = _peak_abs(r.get("value"))
        if not v or VGS_TH_RE.search(name):
            continue
        for key, rx, scale in (
                ("idm", IDM_RE, {"A": 1.0, "MA": 1e-3}),
                ("bvdss", BVDSS_RE, {"V": 1.0}),
                ("ear_j", EAR_RE, ENERGY_UNIT)):
            k = scale.get(unit.strip().upper())
            if k and rx.search(name):
                out[key] = min(v * k, out[key] or v * k)
    if out["bvdss"] is None and row and not row.get("generic") \
            and row.get("vds_max"):
        out["bvdss"] = abs(float(row["vds_max"]))
        out["source"] = "reference/fet_power.yaml vds_max"
    return out


def contact_nets(board: dict, model: dict, rails: dict, ref: str
                 ) -> tuple[list[str], str]:
    """(the two nets a hand switch or jumper joins when it is on, ""), or
    ([], why it is not followed); ([], "") for any other part. A contact to
    ground, a push button, a solder jumper drawn open and one between two
    rails of different volts (a selector) do not feed a board."""
    c = board["comps"][ref]
    names = (c.get("lib_id"), c["footprint"], c["value"])
    if c["kind"] in ("SW", "S"):
        # a load switch given such a ref is still a chip
        if any(CHIP_PIN_RE.match(f) for p in c["pins"].values()
               for f in p["fn"]):
            return [], ""
        what = "switch"
        if not switch_pads.stays_closed(ref, *names):
            return [], ""
    elif c["kind"] in ("JP", "SB", "NT"):
        what = "jumper"
        if re.search(r"SolderJumper[-_]\d[^ ]*Open", " ".join(
                str(n or "") for n in names), re.I):
            return [], "a solder jumper drawn open"
    else:
        return [], ""
    nets = sorted({p["net"] for p in c["pins"].values()} - model["grounds"])
    if len(nets) != 2:
        return [], f"a {what} between {len(nets)} nets" \
            if len(nets) > 2 else ""
    v = [abs(rails[n][0]) for n in nets if n in rails and rails[n][0]]
    if len(v) == 2 and max(v) > SAME_RAIL * min(v):
        return [], f"a {what} between a {v[0]:g} V and a {v[1]:g} V rail"
    return nets, ""


def with_fuses(board: dict, model: dict, rails: dict | None = None) -> dict:
    """The model with each fuse (a holder may have several pins a side), hand
    switch and jumper closed
    (sim_board leaves them open): a plug-in's surge is over long before a
    fuse or PTC opens, and a supply can be plugged in with the switch on -
    or be live when the switch goes on, the same edge. `contacts` lists the
    switches and jumpers closed, `open_contacts` those left open, and why."""
    fuses, contacts, left = [], {}, {}
    for ref, c in board["comps"].items():
        nets = sorted({p["net"] for p in c["pins"].values()})
        fuse = c["kind"] == "F" and len(nets) == 2
        if not fuse:
            on = {p["net"] for p in c["pins"].values()}
            nets, why = contact_nets(board, model, rails or {}, ref)
            if nets:
                contacts[ref] = nets
            elif why:
                left[ref] = {"nets": on - model["grounds"], "why": why}
        if nets:
            a, b = (model["node"][n] for n in nets)
            line = f"R{ref} {a} {b} {FUSE_OHMS:g}"
            fuses.append({"ref": ref, "kind": "R", "nets": nets,
                          "value": FUSE_OHMS, "footprint": c["footprint"],
                          "dc": line, "tran": line})
    return dict(model, elems=model["elems"] + fuses, contacts=contacts,
                open_contacts=left)


def plug_path(board: dict, model: dict, entry: str
              ) -> tuple[set[str], list[dict], list[dict]]:
    """(nets, fets, undriven): the nets a plug-in at `entry` charges -
    through L, R <= SOURCE_SIDE_OHMS, a series diode (anode to cathode) and
    a FET's channel or body diode - and the FETs it crosses. A FET whose
    gate an IC drives is crossed only through its body diode (the driver is
    not modelled, and has no supply yet): undriven lists the others touching
    the path."""
    group = _clusters(model, SOURCE_SIDE_OHMS)
    members: dict[str, set[str]] = {}
    for n, g in group.items():
        members.setdefault(g, set()).add(n)
    ic = {group[p["net"]] for c in board["comps"].values()
          if c["kind"] in ("U", "IC") for p in c["pins"].values()
          if p["net"] in group and p["net"] not in model["grounds"]}
    fets = [e for e in model["elems"]
            if e["kind"] == "Q" and e["type"] in ("pmos", "nmos")
            and not {e["roles"]["D"], e["roles"]["S"]} & model["grounds"]]
    nets = set(members[group[entry]])
    grew, through = True, set()
    while grew:
        grew = False
        for e in model["elems"]:
            if e["kind"] == "D" and e.get("type") != "tvs":
                hop = [(e["a"], e["k"])]
            elif e in fets:
                d, q = e["roles"]["D"], e["roles"]["S"]
                # the body diode conducts whatever drives the gate
                hop = [(d, q), (q, d)] if group[e["roles"]["G"]] not in ic \
                    else [(d, q) if e["type"] == "pmos" else (q, d)]
            else:
                continue
            for x, y in hop:
                if x in nets and y not in nets and \
                        y not in model["grounds"]:
                    nets |= members[group[y]]
                    grew = True
                    through.add(e["ref"])
    touch = [e for e in fets if {e["roles"]["D"], e["roles"]["S"]} & nets]
    crossed = [e for e in touch if group[e["roles"]["G"]] not in ic
               or e["ref"] in through]
    return nets, crossed, [e for e in touch if e not in crossed]


def made_here(board: dict, model: dict, rails: dict, net: str) -> str | None:
    """Why `net` is a rail this board makes (a connector on it is an
    output), else None: a regulator's output pin on it, or an inductor from
    a converter's switch pin."""
    src = str(rails.get(net, (None, ""))[1])
    if src.startswith("regulator "):
        return src
    pins: dict[str, list] = {}
    for c in board["comps"].values():
        if c["kind"] in ("U", "IC"):
            for p in c["pins"].values():
                pins.setdefault(p["net"], []).extend(
                    (c["ref"], f) for f in p["fn"])
    for ref, f in pins.get(net) or []:
        if re.fullmatch(r"V?OUT\d*|VO\d*", f):
            return f"{ref} {f} drives it"
    for e in model["elems"]:
        if e["kind"] == "L" and net in e["nets"]:
            other = next((n for n in e["nets"] if n != net), net)
            for ref, f in pins.get(other) or []:
                if re.fullmatch(r"(?:SW|LX|PH|PHASE)\d*", f):
                    return f"{ref} {f} drives it through {e['ref']}"
    return None


def board_items(board: dict) -> list[dict]:
    """The netlist's parts as check_ratings' board items."""
    return [{"ref": ref, "value": c["value"], "footprint": c["footprint"],
             "pads": {k: p["net"] for k, p in c["pins"].items()},
             "fns": {k: p["fn"] for k, p in c["pins"].items()}}
            for ref, c in sorted(board["comps"].items(),
                                 key=lambda kv: sim_board._natural(kv[0]))]


def _fed_from(model: dict, net: str) -> set[str]:
    """Every net a supply on `net` can reach, a FET an IC drives included: a
    connector behind a load switch is an output."""
    group = _clusters(model, SOURCE_SIDE_OHMS)
    seen, grew = {n for n in group if group[n] == group[net]}, True
    while grew:
        grew = False
        for e in model["elems"]:
            if e["kind"] == "D" and e.get("type") != "tvs":
                hop = [(e["a"], e["k"])]
            elif e["kind"] == "Q" and e["type"] in ("pmos", "nmos"):
                hop = [(e["roles"]["D"], e["roles"]["S"]),
                       (e["roles"]["S"], e["roles"]["D"])]
            else:
                continue
            for x, y in hop:
                if x in seen and y not in seen and \
                        y not in model["grounds"]:
                    seen |= {n for n in group if group[n] == group[y]}
                    grew = True
    return seen


def mixed_inputs(board: dict, model: dict, rails: dict,
                 found: dict[str, list[str]], usb: dict[str, list[dict]],
                 declared: set[str]) -> tuple[list[tuple], list[dict]]:
    """(inputs [(connector, rail)], skipped) of the connectors that bring
    power beside a signal (V+, data, ground). found: {net: connectors} of the
    2-net inputs, usb: the nets USB sockets feed. One that carries several
    rails is only listed: which is the supply is not in the netlist."""
    import check_ratings
    feeds = set(found) | set(usb)
    group = _clusters(model, SOURCE_SIDE_OHMS)
    out, skipped = [], []
    for conn in board_items(board):
        ref, nets = conn["ref"], set(conn["pads"].values())
        if not check_ratings.INPUT_CONN_RE.match(ref) or len(nets) < 3 \
                or not nets & model["grounds"] \
                or any(f.startswith("VBUS") for p in conn["fns"].values()
                       for f in p):
            continue
        # a rail this board makes, or another input feeds, goes out here
        live: dict[str, str | None] = {}
        for n in sorted(nets - model["grounds"]):
            if (rails.get(n) or (0,))[0] <= 0:
                continue
            whys = [made_here(board, model, rails, m)
                    for m in sorted(group) if group[m] == group[n]]
            if not usb_entry.is_supply(conn, declared):
                whys.append(usb_entry.output_of(conn, n, usb, declared))
                if n in found:
                    whys.append(f"{', '.join(found[n])} feeds it")
                whys += [f"{f} feeds it" for f in sorted(feeds - {n})
                         if f in group and n in _fed_from(model, f)]
            live[n] = next(filter(None, whys), None)
        ins = sorted(n for n, why in live.items() if why is None)
        if len(ins) == 1:
            out.append((conn, ins[0]))
        elif ins:
            skipped.append({"connector": ref, "rail": ", ".join(ins), "why":
                            f"it carries {len(ins)} supplies and the netlist "
                            "does not say which is plugged in first"})
        skipped += [{"connector": ref, "rail": n, "why": f"an output: {w}"}
                    for n, w in sorted(live.items()) if w]
    return out, skipped


def plug_inputs(board: dict, model: dict, rails: dict, cons: dict | None
                ) -> tuple[list[dict], list[dict]]:
    """The power inputs: (plugs [{entry, connectors, v, reversible}],
    skipped [{connector, rail, why}]). A connector with a VBUS pin is keyed
    and never reversed, nor is one that carries a signal too (mixed_inputs);
    a net only a USB-C socket feeds is plugged at 5 V."""
    import check_ratings
    vmax = {e.get("net"): e.get("max") for e in
            (cons or {}).get("voltages") or [] if e.get("max") is not None}
    items = board_items(board)
    declared = usb_entry.declared_inputs(cons, board["comps"])
    volts = {n: v for n, (v, _s) in rails.items()}
    plugs: dict[str, dict] = {}
    skipped: list[dict] = []
    outputs: list[dict] = []
    found = check_ratings.input_connectors(items, volts, cons, outputs)
    feeds: dict[str, list[str]] = {}
    for c, n in found:
        if not made_here(board, model, rails, n):
            feeds.setdefault(n, []).append(c["ref"])
    mixed, out_there = mixed_inputs(
        board, model, rails, feeds,
        usb_entry.past_fuses(usb_entry.sockets(
            items, volts, check_ratings.is_ground), items), declared)
    keyed = {c["ref"] for c, _n in mixed}
    for conn, net in found + mixed:
        ref = conn["ref"]
        why = made_here(board, model, rails, net)
        if why:
            skipped.append({"connector": ref, "rail": net,
                            "why": f"an output: {why}"})
            continue
        p = plugs.setdefault(net, {
            "entry": net, "connectors": [], "reversible": False,
            "v": max(rails[net][0], float(vmax.get(net) or 0.0))})
        p["connectors"].append(ref)
        p["reversible"] |= ref not in keyed and not any(
            f.startswith("VBUS") for q in board["comps"][ref]["pins"].values()
            for f in q["fn"])
    for ref, net, ret, fets in switched_returns(board, model, rails):
        if net not in plugs:
            plugs[net] = {"entry": net, "connectors": [ref],
                          "reversible": True, "return": ret, "guards": fets,
                          "v": max(rails[net][0], float(vmax.get(net) or 0.0))}
    for p in plugs.values():
        p["v"] = at_attach(board, rails, p["entry"], p["v"], p["connectors"])
    skipped += [dict(o, why=f"an output: {o['why']}") for o in outputs]
    skipped += out_there
    return list(plugs.values()), skipped


def switched_returns(board: dict, model: dict, rails: dict
                     ) -> list[tuple[str, str, str, list[dict]]]:
    """(connector, rail, return net, FETs) of each 2-net power input whose
    return reaches ground only through FETs the input itself turns on: a
    battery behind a guard against a reversed one. A FET an IC or a button
    drives switches a load, and its connector is an output."""
    import check_ratings
    group = _clusters(model, SOURCE_SIDE_OHMS)
    ics = {group[p["net"]] for c in board["comps"].values()
           if c["kind"] in ("U", "IC") for p in c["pins"].values()
           if p["net"] in group}
    out = []
    for conn in board_items(board):
        nets = set(conn["pads"].values())
        if not check_ratings.INPUT_CONN_RE.match(conn["ref"]) \
                or len(nets) != 2 or not nets <= set(group) \
                or nets & model["grounds"]:
            continue
        # either net may have a row in "voltages": the return's is what it
        # stands off with the battery in backwards
        for ret in sorted(nets):
            net = next(iter(nets - {ret}))
            fets = [e for e in model["elems"]
                    if e["kind"] == "Q" and e["type"] == "nmos"
                    and any(e["roles"][x] in model["grounds"]
                            and group[e["roles"][y]] == group[ret]
                            for x, y in ("DS", "SD"))
                    and group[e["roles"]["G"]] == group[net]]
            if fets and group[ret] not in ics and \
                    (rails.get(net) or (0,))[0] > 0 and \
                    not made_here(board, model, rails, net):
                out.append((conn["ref"], net, ret, fets))
    return out


def fed_by_entry(board: dict, model: dict, rails: dict, entry: str,
                 switches: list[dict], others: set[str]) -> set[str]:
    """The rails that are up only while the entry is: a series diode from it
    feeds them, no part of the board makes them and no other input (`others`)
    reaches them but through a judged switch. Held at their voltage with the
    entry at 0 V they would feed the switch from nowhere."""
    judged = {s["ref"] for s in switches}
    past = dict(model, elems=[e for e in model["elems"]
                              if e["ref"] not in judged])
    mine, theirs = _fed_from(past, entry), set()
    for net in others - {entry}:
        theirs |= _fed_from(past, net)
    return {n for n in rails if n in mine - theirs - {entry}
            and not made_here(board, model, rails, n)}


def unknown_inputs(board: dict, model: dict, rails: dict
                   ) -> list[dict]:
    """[{connector, rail, why}] for the 2-net connectors that look like a
    power input and sit on a net with no known voltage, so no supply is
    plugged into them: their net leads to a rail or to an IC's supply pin,
    and no other IC pin is on it (a signal's header is no input)."""
    import check_ratings
    group = _clusters(model, SOURCE_SIDE_OHMS)
    out = []
    for conn in board_items(board):
        ref, nets = conn["ref"], set(conn["pads"].values())
        net = next(iter(nets - model["grounds"]), None)
        if not check_ratings.INPUT_CONN_RE.match(ref) or len(nets) != 2 \
                or not nets & model["grounds"] or net is None \
                or (rails.get(net) or (0,))[0] \
                or made_here(board, model, rails, net):
            continue
        reach = plug_path(board, model, net)[0]
        near = {n for n in reach if group[n] == group[net]}
        fed, signal = {n for n in reach if (rails.get(n) or (0,))[0] > 0}, 0
        for c in board["comps"].values():
            if c["kind"] not in ("U", "IC"):
                continue
            for p in c["pins"].values():
                if p["net"] not in reach:
                    continue
                if p["type"] == "power_in" or any(
                        sim_board.POWER_FN.match(f)
                        and not sim_board.SENSE_FN.match(f)
                        for f in p["fn"]):
                    fed.add(p["net"])
                elif p["net"] in near:
                    signal += 1
        if fed and not signal:
            out.append({"connector": ref, "rail": net, "why":
                        f"no voltage is known for {net}, which feeds "
                        f"{', '.join(sorted(fed - {net})) or 'an IC'}: give "
                        "it in constraints "
                        "voltages[] (or --rail)"})
    return out


def at_attach(board: dict, rails: dict, net: str, v: float | None,
              connectors=()) -> float | None:
    """`v`, or the 5 V a USB-C charger gives before any contract when that
    is less and only USB-C sockets feed `net`."""
    import check_ratings
    items = board_items(board)
    usb = usb_entry.attach_v(net, items, usb_entry.sockets(
        items, {n: x for n, (x, _s) in rails.items()},
        check_ratings.is_ground), connectors)
    return v if v is None or usb is None else min(v, usb)


def cable(cons: dict | None) -> tuple[float, tuple[float, ...]]:
    """(ohms, henries): constraints "hotplug", else the defaults. Several
    resistances declared: the lowest, which rings and surges the most."""
    c = (cons or {}).get("hotplug") or {}
    return _lead(c.get("cable_r_ohm"), c.get("cable_l_uh"),
                 (HOTPLUG_R, HOTPLUG_L))


def _lead(r_ohm, l_uh, base) -> tuple[float, tuple[float, ...]]:
    """One declared lead as (ohms, henries); `base` fills what it leaves out."""
    out = []
    for key, v, default in (("cable_r_ohm", r_ohm, [base[0]]),
                            ("cable_l_uh", l_uh, [x * 1e6 for x in base[1]])):
        v = default if v is None else v if isinstance(v, list) else [v]
        if not v or not all(isinstance(x, (int, float)) and x > 0
                            for x in v):
            raise checklib.CheckError(
                f"constraints hotplug.{key}: positive numbers wanted")
        out.append(v)
    return min(out[0]), tuple(x * 1e-6 for x in sorted(out[1]))


def accept_plugs(plugs: list[dict], cons: dict | None) -> list[dict]:
    """constraints hotplug.not_live[]: an input nobody plugs into a live
    supply, with the reason and who agreed. It is still simulated; what it
    finds goes to `accepted`, not to the violations. -> the rows."""
    out = []
    at = sorted({p["entry"] for p in plugs})
    for s in ((cons or {}).get("hotplug") or {}).get("not_live") or []:
        net = s.get("net")
        where = f"constraints hotplug.not_live {net}"
        if net in {r["net"] for r in out} or net not in at:
            raise checklib.CheckError(
                f"{where}: " + ("nothing is plugged in there; the inputs are "
                                f"{', '.join(at) or 'none'}"
                                if net not in at else "given twice"))
        for key, want in (("why", "what keeps the supply off, and where that "
                           "is written"),
                          ("signed_by", "who agreed, and not the author")):
            if not str(s.get(key) or "").strip():
                raise checklib.CheckError(f"{where}: {key} is missing "
                                          f"({want})")
        out.append({k: s[k] for k in ("net", "why", "signed_by")})
    return out


def state_supplies(plugs: list[dict], cons: dict | None) -> list[dict]:
    """Give each plug its lead, and the voltage constraints
    hotplug.supplies[] says is really plugged in. -> what was stated, for the
    report. A net's "voltages" row may be the peak it rings or clamps to,
    which insulation and capacitors are held to; no supply gives that."""
    base = cable(cons)
    for p in plugs:
        p["cable"] = base
    at = {p["entry"]: p for p in plugs}
    out, seen = [], set()
    for s in supply_rows(cons):
        net, v, why = s.get("net"), s.get("source_v"), s.get("why")
        where = f"constraints hotplug.supplies {net}"
        if net in seen or net not in at:
            raise checklib.CheckError(
                f"{where}: " + ("given twice" if net in seen else
                                "nothing is plugged in there; the inputs are "
                                f"{', '.join(sorted(at)) or 'none'}"))
        seen.add(net)
        if not str(why or "").strip():
            raise checklib.CheckError(f"{where}: why is missing (where the "
                                      "supply's voltage or lead comes from)")
        if v is not None and not (isinstance(v, (int, float))
                                  and not isinstance(v, bool) and v > 0):
            raise checklib.CheckError(
                f"{where}: source_v must be above 0 V")
        p = at[net]
        p["cable"] = _lead(s.get("cable_r_ohm"), s.get("cable_l_uh"), base)
        out.append({"net": net, "source_v": p["v"] if v is None else v,
                    "instead_of_v": p["v"], "cable_r_ohm": p["cable"][0],
                    "cable_l_uh": [x * 1e6 for x in p["cable"][1]],
                    "why": why})
        p["v"] = out[-1]["source_v"]
    return out


def hotplug_src(node: str, vc: float, ind: float,
                ohms: float = HOTPLUG_R, back: str = "0") -> list[str]:
    """`back`: the node the source's return is plugged into."""
    t1 = HOTPLUG_T0 + HOTPLUG_RISE
    return [f"VHP hp_src {back} PWL(0 0 {HOTPLUG_T0:g} 0 {t1:g} {vc:.6g})",
            f"RHP hp_src hp_r {ohms:g}",
            f"LHP hp_r {node} {ind:g}"]


def climbing(t: list[float], v: list[float], vc: float
             ) -> tuple[bool, bool]:
    """(settled, still climbing) of one net's |v| over the last half of its
    run: settled moves under STILL of the source, still climbing has its
    largest value in the last 5 % of the run."""
    half = [(x, abs(y)) for x, y in zip(t, v) if x >= t[-1] / 2]
    top = max(half, key=lambda p: p[1])
    settled = top[1] - min(y for _x, y in half) <= STILL * abs(vc)
    return settled, not settled and top[0] > 0.95 * t[-1]


def off_path(b: dict, node: dict, nets: set[str]) -> dict[str, str]:
    """{current vector: element} of each resistor, diode and transistor from
    a net the plug-in charges to one it does not: what can hold it down."""
    on = {node[n] for n in nets}
    on |= {ln.split()[2] for ln in b["lines"]
           if ln.startswith("VSW_") and ln.split()[1] in on}
    out = {}
    for ln in b["lines"]:
        name, *t = ln.split()
        ends = {"R": t[:2], "D": t[:2], "M": t[:3:2], "Q": t[:3:2]}.get(
            name[0])
        if ends and len({x in on for x in ends}) == 2:
            i = {"R": "i", "D": "id", "M": "id", "Q": "ic"}[name[0]]
            out[f"@{name.lower()}[{i}]"] = name
    return out


def holders(plot: dict, vecs: dict[str, str], model: dict) -> list[dict]:
    """The parts that carry the source's current once the entry settled; none
    when they do not account for it (a big capacitor is still charging)."""
    isrc = abs((plot.get("vhp#branch") or [0.0])[-1])
    kinds = {e["ref"]: e.get("type") for e in model["elems"]}
    amps = {name: abs((plot.get(vec) or [0.0])[-1])
            for vec, name in vecs.items()}
    if not isrc or sum(amps.values()) < HELD_BY * isrc:
        return []
    out = []
    for name, i in amps.items():
        if i >= HOLD_SHARE * isrc:
            ref = name[1:]
            kind = {"R": "resistor", "M": "FET", "Q": "transistor"}.get(
                name[0]) or ("TVS" if kinds.get(ref) == "tvs" else "diode")
            out.append({"ref": ref, "kind": kind, "a": i})
    return sorted(out, key=lambda h: -h["a"])


def hotplug(model, b, entry, vc, dll, timeout, ohms=HOTPLUG_R,
            inds=HOTPLUG_L, nets=(), fets=(), prefix="hotplug") -> list[dict]:
    """The source at vc (negative: plugged in reversed) closed onto the
    entry through each cable L: per run the peak and the peak magnitude on
    every source-side net, the peak source current, each capacitor's peak
    |V| on `nets` and each of `fets`' peak drain current and |Vds|.

    Each cable runs until no net is still climbing and the entry has either
    passed the source or settled under it; then `held` says at what voltage
    and by which parts. `climbing` lists the nets a run ended too soon for,
    `quit_s` is when the engine gave a run up before its end."""
    out = {ind: None for ind in inds}
    tstop, since, todo = HOTPLUG_TSTOP, 0.0, list(inds)
    while todo:
        for ind, run in zip(todo, _plug_runs(
                model, b, entry, vc, dll, timeout, ohms, todo, nets, fets,
                prefix, tstop, since)):
            out[ind] = _longer(out[ind], run)
        todo = [ind for ind in todo if _again(out[ind])]
        if tstop * HOTPLUG_GROW > HOTPLUG_TMAX * 1.001:
            break
        since, tstop = tstop, tstop * HOTPLUG_GROW
    return list(out.values())


def _under(run: dict) -> bool:
    """The entry never reached the source."""
    vc = abs(run["source_v"])
    return run["peak_abs_v"].get(run["entry"], vc) < REACHED * vc


def _cut_short(run: dict) -> bool:
    """The engine gave up before the peak was surely past: a run whose nets
    were at rest by then, the entry at its source, has shown it."""
    return run["quit_s"] is not None and (
        not run["at_rest"] or _under(run))


def _again(run: dict) -> bool:
    return run["quit_s"] is None and (
        bool(run["climbing"]) or (_under(run) and run["held"] is None))


def _longer(old: dict | None, new: dict) -> dict:
    """The longer run's facts with the larger of each peak. One that quit
    adds only that it did."""
    def top(a, b):
        if isinstance(a, dict):
            return {k: top(a.get(k), b.get(k)) for k in {**a, **b}}
        return max((x for x in (a, b) if x is not None), default=None)

    if old is None:
        return new
    if new["quit_s"] is not None:
        return old | {k: new[k] for k in ("quit_s", "asked_s")}
    return new | {k: top(old[k], new[k]) for k in (
        "peak_v", "peak_abs_v", "src_peak_a", "caps", "fets")}


def _plug_runs(model, b, entry, vc, dll, timeout, ohms, inds, nets, fets,
               prefix, tstop, since) -> list[dict]:
    """hotplug's runs at one length. A first run the engine gave up on is
    done once more with Gear; it stands when that one reaches its end."""
    def go(inds, gear):
        return _run_jobs([
            _plug_job(model, b, entry, vc, ohms, ind, nets, fets,
                      f"{prefix}_{ind * 1e6:g}uH", tstop, since, gear)
            for ind in inds], dll, timeout)

    runs = go(inds, bool(since))
    quit_ = [] if since else [
        k for k, r in enumerate(runs) if r["quit_s"] is not None]
    if quit_:
        for k, r in zip(quit_, go([inds[k] for k in quit_], True)):
            if r["quit_s"] is None:
                runs[k] = r
    return runs


def _run_jobs(jobs: list[tuple], dll, timeout) -> list[dict]:
    """Every (deck, reader) of `jobs` in one engine worker."""
    plots, _v = sim_board.run_engine([d for d, _r in jobs], dll, timeout)
    return [read(plot) for (_d, read), plot in zip(jobs, plots)]


def _plug_job(model, b, entry, vc, ohms, ind, nets, fets, name, tstop,
              since, gear=False) -> tuple:
    """(deck, what reads its plot into a run's facts) of one plug-in. Peaks
    count from `since` on: a longer run takes longer steps, so what came
    before is the shorter run's to say."""
    node = model["node"]
    sc = {"fw": [(0.0, 0)], "pg": [(0.0, 0)]}
    x = tstop / HOTPLUG_TSTOP
    tran = f".tran {5e-9 * x:g} {tstop:g} 0 {10e-9 * x:g}"
    path = b["side"] | set(nets)
    vecs = off_path(b, node, path) if since else {}
    if gear:
        # Gear: on trapezoidal steps the engine can give up at a diode's
        # turn-off (PCB-0018-A, PCB-0021-A). It damps a ring of a few steps a
        # period, so it is for the longer runs, whose ring the first one has
        # measured, and for a first run that gave up.
        tran = f".options method=gear\n{tran}"
    seen = set(path) | {n for e in fets for n in e["roles"].values()}
    seen |= {n for e in model["elems"] if e["kind"] == "C"
             and set(e["nets"]) & set(nets) for n in e["nets"]}
    want = sorted({f"v({node[n]})" for n in seen
                   if n in node and node[n] != "0"})
    want += ["vhp#branch", *vecs] + [f"vsw_{e['ref']}#branch" for e in fets]
    tran = f".save {' '.join(want)}\n{tran}"
    text = deck(model, b, entry, dict(sc, name=name),
                src=hotplug_src(node[entry], vc, ind, ohms, b.get("back", "0")),
                tran=tran)

    def read(plot: dict) -> dict:
        end = plot["time"][-1]
        ended = end >= 0.99 * tstop
        if not ended:
            n = sum(x < end - QUIT_TAIL for x in plot["time"]) or 1
            plot = {k: x[:n] for k, x in plot.items()}
        t = plot["time"]
        first = next((i for i, y in enumerate(t) if y >= since), 0) \
            if ended else 0

        def late(net):
            v = _series(plot, node[net])
            return v[first:] if v else v

        def across(x, y):
            """Peak |V(x) - V(y)|; a ground is 0 V, a missing net None."""
            vs = [None if n in model["grounds"] else late(n) for n in (x, y)]
            if any(v is None and n not in model["grounds"]
                   for v, n in zip(vs, (x, y))) or vs == [None, None]:
                return None
            if None in vs:
                return max(abs(p) for v in vs if v for p in v)
            return max(abs(p - q) for p, q in zip(*vs))

        peaks, mags, rising, settled, rest = {}, {}, [], False, True
        for net in sorted(path):
            v = late(net)
            if v:
                peaks[net] = max(v)
                mags[net] = max(abs(x) for x in v)
                still, up = climbing(t, _series(plot, node[net]), vc)
                rising += [net] if up and ended else []
                rest = rest and still
                if net == entry:
                    settled = still and ended
        isrc = (plot.get("vhp#branch") or [0.0])[first:]
        by = holders(plot, vecs, model) if settled else []
        return {
            "scenario": name, "cable_l_h": ind, "entry": entry,
            "source_v": vc, "peak_v": peaks, "peak_abs_v": mags,
            "run_s": min(end, tstop), "climbing": rising, "at_rest": rest,
            "held": {"v": abs(_series(plot, node[entry])[-1]), "by": by}
            if by else None,
            "quit_s": None if ended else end, "asked_s": tstop,
            "src_peak_a": max(abs(x) for x in isrc),
            "caps": {e["ref"]: v for e in model["elems"]
                     if e["kind"] == "C" and set(e["nets"]) & set(nets)
                     and (v := across(*e["nets"])) is not None},
            "fets": {e["ref"]: {
                "id_peak_a": max((abs(x) for x in (plot.get(
                    f"vsw_{e['ref']}#branch".lower()) or [])[first:]),
                    default=None),
                "vds_peak_v": across(e["roles"]["D"], e["roles"]["S"])}
                for e in fets}}

    return text, read


def _worst(runs: list[dict], get) -> tuple[dict, float] | None:
    """(run, value) of the largest get(run), skipping None."""
    vals = [(r, v) for r in runs if (v := get(r)) is not None]
    return max(vals, key=lambda x: x[1]) if vals else None


def past_rating(run: dict, board: dict, parts: dict) -> dict[str, float]:
    """ref -> rating of each class-II ceramic this run lifts over its own
    rating. Makers' DC-bias curves stop at the rating, so from there on the
    deck runs on a curve nobody has measured: that the rating is passed
    holds, how far it is passed does not (eng/sim/MEASURED.md)."""
    out = {}
    for ref, v in run["caps"].items():
        facts = _cap_facts({"ref": ref}, board, parts)
        kind = mlcc.classify(facts["value"], facts["footprint"],
                             " ".join([facts["text"], facts["mpn"]]))["kind"]
        if kind == "class2" and facts["rated_v"] and v > facts["rated_v"]:
            out[ref] = facts["rated_v"]
    return out


def _past(run: dict, v: float, limit: float) -> tuple[list[str], str]:
    """(refs, words) for a peak of `v` that rests on a ceramic past its
    rating; ([], "") when it does not."""
    past = {r: x for r, x in run.get("past_rating", {}).items() if v > x}
    if not past:
        return [], ""
    refs, low = sorted(past, key=sim_board._natural), min(past.values())
    return refs, (
        "; past the rating, size unknown: no maker's curve for "
        f"{', '.join(refs)} goes past the rated "
        f"{' or '.join(f'{x:g}' for x in sorted(set(past.values())))} V, so "
        f"{v:.3g} V is a guess" + (
            "" if limit <= low else
            f" and whether {limit:g} V is reached is not known"))


def _how(run: dict) -> str:
    v = run["source_v"]
    return (f"{run['scenario']}: a {abs(v):g} V source plugged in"
            f"{' reversed' if v < 0 else ''} through "
            f"{run['cable_l_h'] * 1e6:g} uH of cable at {run['entry']}"
            f"{_with(run)}")


def _with(run: dict) -> str:
    """The hand switches and jumpers the plug-in went through, and a run
    that never reached its end."""
    on = run.get("contacts")
    return (f" with {', '.join(on)} closed" if on else "") + (
        "" if not _cut_short(run) else
        " (the simulator gave up part-way, so this peak is a guess)")


def judge_caps(runs, board, parts, vios, unknowns, cure):
    """Each entry-path capacitor's peak |V|, either way round, against its
    rating."""
    for ref in sorted({r for run in runs for r in run["caps"]},
                      key=sim_board._natural):
        run, v = _worst(runs, lambda r: r["caps"].get(ref))
        rated, src = sim_board.cap_rating(board["comps"][ref],
                                          parts.get(ref))
        if rated is None:
            unknowns.append({"ref": ref, "what": "capacitor rating", "why":
                             "no voltage rating in parts.json or the value: "
                             f"its {v:.3g} V hot-plug peak is not judged"})
        elif v > rated:
            net = next((p["net"] for p in board["comps"][ref]["pins"]
                        .values() if p["net"] in run["peak_v"]), run["entry"])
            past, words = _past(run, v, rated)
            vios.append(_vio(
                "hotplug_cap_overvoltage", "error", [ref], net,
                f"{_how(run)} puts {v:.3g} V across {ref}, over its "
                f"{rated:g} V rating ({src}){words} - {cure}"
                + RING_TRUST, scenario=run["scenario"], peak_v=v,
                rated_v=rated, past_rating=past))


def judge_fets(fwd, rev, fets, rating, vc, vios, unknowns):
    """Entry-path FETs: the plug-in's peak drain current against IDM, and
    the reversed plug-in's |Vds| against BVdss."""
    for e in fets:
        ref, r = e["ref"], rating[e["ref"]]
        hit = _worst(fwd, lambda x: x["fets"][ref]["id_peak_a"])
        if hit and r["idm"] is None:
            unknowns.append({"ref": ref, "what": "FET pulsed current", "why":
                             "no IDM row in an extraction: its "
                             f"{hit[1]:.3g} A hot-plug peak is not judged"})
        elif hit and hit[1] > r["idm"]:
            run, i = hit
            vios.append(_vio(
                "hotplug_fet_idm", "error", [ref], run["entry"],
                f"{_how(run)} drives {i:.3g} A peak through {ref}, over its "
                f"{r['idm']:g} A IDM ({r['source']}) - a FET with a higher "
                "pulsed rating, less bulk behind it, or an inrush limiter",
                scenario=run["scenario"], peak_a=i, idm_a=r["idm"]))
        hit = _worst(rev, lambda x: x["fets"][ref]["vds_peak_v"])
        if hit and r["bvdss"] is None:
            unknowns.append({"ref": ref, "what": "FET BVdss", "why":
                             "no VDS row in an extraction or fet_power.yaml: "
                             f"its {hit[1]:.3g} V reversed-plug peak is not "
                             "judged"})
        elif hit and hit[1] > r["bvdss"]:
            run, v = hit
            bv = r["bvdss"]
            # what the cable's inductance gives an avalanching FET, the
            # source adding to it: LI^2/2 x BV / (BV - V); a source at or
            # over BV never lets it end
            energy = 0.5 * run["cable_l_h"] * run["src_peak_a"] ** 2 * \
                bv / (bv - vc) if bv > vc else None
            rides = energy is not None and (r["ear_j"] or 0.0) > energy
            past, words = _past(run, v, bv)
            tail = "a source at or over BVdss: the avalanche does not end" \
                if energy is None else \
                f"the ring holds {energy * 1e3:.3g} mJ, " + (
                    "no EAR in its extraction" if r["ear_j"] is None else
                    f"{'under' if rides else 'over'} its "
                    f"{r['ear_j'] * 1e3:g} mJ EAR")
            vios.append(_vio(
                "hotplug_reverse_overvoltage",
                "warning" if rides else "error", [ref], run["entry"],
                f"{_how(run)} puts {v:.3g} V across {ref}'s drain-source, "
                f"over its {bv:g} V BVdss ({r['source']}){words}; {tail} - a "
                "higher-voltage FET, or a bidirectional TVS or damping on "
                "the connector side", scenario=run["scenario"], peak_v=v,
                abs_max_v=bv, ring_energy_j=energy, ear_j=r["ear_j"],
                past_rating=past))


def held_text(run: dict) -> str | None:
    """One plain line on a run whose entry stayed under its source."""
    vc = abs(run["source_v"])
    if not _under(run):
        return None
    h = run["held"]
    if h:
        by = " and ".join(f"{p['ref']} ({p['kind']}, {p['a']:.3g} A)"
                          for p in h["by"])
        return (f"settles at {h['v']:.4g} V, {vc - h['v']:.2g} V under the "
                f"source: held by {by}")
    return (f"not settled after {run['run_s'] * 1e3:.3g} ms: its peak is "
            "not known")


def note_holds(runs, unknowns):
    """What no rating here judges: a clamp that carries current for as long
    as the source stays connected, and a run that ended too soon."""
    clamps: dict[tuple, tuple] = {}
    for run in runs:
        h = run["held"] or {"v": 0.0, "by": []}
        for p in h["by"]:
            k = (p["ref"], run["source_v"] < 0)
            if p["a"] * h["v"] < CLAMP_IDLE_W:
                continue
            if p["kind"] in ("TVS", "diode") and (
                    k not in clamps or p["a"] > clamps[k][1]["a"]):
                clamps[k] = (run, p)
    for (ref, _r), (run, p) in clamps.items():
        unknowns.append({"ref": ref, "what": "clamp's steady current", "why":
                         f"{_how(run)}: {ref} carries {p['a']:.3g} A for as "
                         "long as the source stays connected; a clamp is "
                         "rated for a pulse, and this is not judged"})
    for run in runs:
        if _cut_short(run):
            unknowns.append({"ref": None, "what": "plug-in run", "why":
                             f"{_how(run)}: the simulator gave up at "
                             f"{run['quit_s'] * 1e6:.3g} us of "
                             f"{run['asked_s'] * 1e6:g}, so its peaks are "
                             "not to be relied on"})
        elif _again(run):
            nets = ", ".join(run["climbing"]) or run["entry"]
            unknowns.append({"ref": None, "what": "plug-in peak", "why":
                             f"{_how(run)}: {nets} still moving after "
                             f"{run['run_s'] * 1e3:g} ms, so the peak may "
                             "read low"})


def judge_reversed_pins(fwd, rev, rated, vios):
    """IC pins the reversed plug-in takes over their abs max in magnitude
    where the right way round does not (hotplug_overvoltage names those)."""
    low: dict[tuple, dict] = {}
    for p in rated:
        k = (p["ref"], p["net"])
        if k not in low or p["max_v"] < low[k]["max_v"]:
            low[k] = p
    for (ref, net), p in low.items():
        hit = _worst(rev, lambda r: r["peak_abs_v"].get(net))
        ok = _worst(fwd, lambda r: r["peak_v"].get(net))
        if not hit or hit[1] <= p["max_v"] or (ok and ok[1] > p["max_v"]):
            continue
        run, v = hit
        past, words = _past(run, v, p["max_v"])
        vios.append(_vio(
            "hotplug_reverse_overvoltage", "error", [ref], net,
            f"{_how(run)} takes {net} to {v:.3g} V in magnitude, over {ref} "
            f"{p['fn']}'s {p['max_v']:g} V abs max ({p['source']}){words} - "
            "put "
            "reverse protection ahead of it" + RING_TRUST,
            scenario=run["scenario"], peak_v=v, abs_max_v=p["max_v"], pin=p["pin"],
            past_rating=past))


def plug_in(plug, a, ctx, vios, unknowns) -> dict:
    """One entry plugged in - and, a reversible input, the wrong way round -
    run and judged. -> {runs, reversed, rated, fets}."""
    import check_ratings
    board, parts, model, table = (ctx[k] for k in (
        "board", "parts", "model", "table"))
    entry, vc = plug["entry"], plug["v"]
    nets, fets, undriven = plug_path(board, model, entry)
    back = "0"
    if plug.get("return"):     # the source's minus lead is not on ground
        group = _clusters(model, SOURCE_SIDE_OHMS)
        back = model["node"][plug["return"]]
        nets |= {n for n in group if group[n] == group[plug["return"]]}
        fets = fets + plug["guards"]
    one = len(ctx["plugs"]) == 1
    tag = "" if one else "_" + re.sub(r"\W+", "", entry)
    common = {"ohms": plug["cable"][0], "inds": plug["cable"][1],
              "nets": nets, "fets": fets}
    meter = {e["ref"] for e in fets}

    def sim(v, prefix):
        # nothing powers the board before the plug does, so no rail is held:
        # a rail held at its running voltage feeds the ring or takes it up
        # (+3V3 held through a regulator's diode hid 1.8 V on PCB-0022-A)
        b = build(board, parts, {}, model, ctx["switches"], entry, vc,
                  table, ctx["loads"], free=nets, meter=meter,
                  swing=True, dead=True) | {"back": back}
        setups.append((model, b, nets))
        return b, hotplug(model, b, entry, v, ctx["dll"], a.timeout,
                          prefix=prefix + tag, **common)

    setups: list[tuple] = []
    b, fwd = sim(vc, "hotplug")
    rev = sim(-vc, "hotplug_reversed")[1] if plug["reversible"] else []
    contacts = [r for r in sorted(model["contacts"], key=sim_board._natural)
                if set(model["contacts"][r]) <= nets]
    for run in fwd + rev:
        run["past_rating"] = past_rating(run, board, parts)
        run["contacts"] = contacts
    rated, unrated = pin_abs_max(board, parts, ctx["parts_dir"],
                                 b["side"] | nets)
    # an ESD array conducts over its working voltage: that is its job
    from check_esd import CLAMP_RE
    for u in unrated:
        c = board["comps"][u["ref"]]
        if CLAMP_RE.search(f"{c['value']} {c.get('mpn') or ''}"):
            u.pop("rec_max_v", None)
            u["why"] = "a clamp, made to conduct over its working voltage"
    # a pin with only an allowed range is held to its top, as a warning
    allowed = [dict(u, max_v=u["rec_max_v"], level="rec")
               for u in unrated if "rec_max_v" in u]
    unrated = [u for u in unrated if "rec_max_v" not in u]
    setup = (fwd, rev, entry, vc, setups, plug["cable"], fets, ctx["dll"],
             a.timeout)
    damper = try_dampers(limits(rated, fwd + rev, board, parts), *setup)
    cure = cure_text(damper)
    judge_hotplug(fwd, rated, vc, vios, cure)
    # a damper named for the hard limits was not tried against these
    if damper is None and any(
            (peak_at({"net": p["net"]}, fwd) or 0) > p["max_v"]
            for p in allowed):
        damper = try_dampers(
            limits(rated + allowed, fwd + rev, board, parts), *setup)
        judge_hotplug(fwd, allowed, vc, vios, cure_text(damper))
    else:
        judge_hotplug(fwd, allowed, vc, vios, cure_text(None))
    judge_reversed_pins(fwd, rev, rated, vios)
    judge_caps(fwd + rev, board, parts, vios, unknowns, cure)
    note_holds(fwd + rev, unknowns)
    rating = {}
    for e in fets:
        comp = e.get("comp", e["ref"])
        rating[e["ref"]] = fet_ratings(
            e["ref"], record_key(board, parts, comp, [
                d for d in (ctx["parts_dir"], check_ratings.LIBRARY_DIR)
                if d]), ctx["parts_dir"],
            fet_row(board, parts, comp, table))
    judge_fets(fwd, rev, fets, rating, vc, vios, unknowns)
    unknowns += [u for u in b["unknowns"] if u not in unknowns]
    unknowns += [{"ref": u["ref"], "what": "pin abs max", "why":
                  f"{u['fn']} on {u['net']}: " + (u.get("why") or "no "
                  "extraction or reference/pin_ratings.yaml row")
                  + ", hot-plug peak not judged"}
                 for u in unrated]
    unknowns += [{"ref": r, "what": "hot-plug past a switch or jumper",
                  "why": f"{c['why']}: what lies behind it is not plugged in"}
                 for r, c in model["open_contacts"].items()
                 if c["nets"] & nets and not c["nets"] <= nets]
    unknowns += [{"ref": e["ref"], "what": "hot-plug through a driven FET",
                  "why": "an IC drives its gate: its peak current and "
                         "voltage at plug-in are not judged"}
                 for e in undriven]
    return {"runs": fwd, "reversed": rev, "rated": rated, "damper": damper,
            "thin": thin_plug(fwd, rev, rated + allowed, fets, rating, board,
                              parts),
            "allowed": allowed, "contacts": contacts, "gates_off": b["gates_off"],
            "fets": [
        {"ref": e["ref"], "entry": entry, **rating[e["ref"]],
         "id_peak_a": max((r["fets"][e["ref"]]["id_peak_a"] or 0.0
                           for r in fwd), default=None)} for e in fets]}


def limits(rated, runs, board, parts) -> list[dict]:
    """What a damper has to keep under: each rated pin's net and each rated
    capacitor the plug-in reaches, {ref, limit_v, net | None}."""
    out = [{"ref": p["ref"], "net": p["net"], "limit_v": p["max_v"]}
           for p in rated]
    for ref in sorted({r for run in runs for r in run["caps"]},
                      key=sim_board._natural):
        v = sim_board.cap_rating(board["comps"][ref], parts.get(ref))[0]
        if v is not None:
            out.append({"ref": ref, "net": None, "limit_v": v})
    return out


def peak_at(lim: dict, runs: list[dict]) -> float | None:
    """The most the runs put on one limit's pin or capacitor: a pin the right
    way round is judged on its positive peak, reversed on its magnitude."""
    return max((v for r in runs if (v := r["caps"].get(lim["ref"])
                if lim["net"] is None else
                r["peak_v" if r["source_v"] > 0 else "peak_abs_v"].get(
                    lim["net"])) is not None), default=None)


def tightest(lims: list[dict], runs: list[dict]) -> tuple[float, dict] | None:
    """(peak / limit, limit) of the one nearest to or furthest over it."""
    return max(((v / x["limit_v"], x) for x in lims
                if (v := peak_at(x, runs)) is not None),
               key=lambda p: p[0], default=None)


def try_dampers(lims, fwd, rev, entry, vc, setups, cable, fets, dll,
                timeout) -> dict | None:
    """The smallest part of reference/dampers.yaml that keeps every limit
    dampers.MARGIN over the peak; None when nothing is over its limit bare.

    `setups` is [(model, build, nets)], the right way round and, a
    reversible input, reversed; `cable` is (ohms, [henries]). Every candidate gets one short run on the
    bare board's worst cable; those that pass it are run in full, smallest
    first, until one passes there too."""
    bare = tightest(lims, fwd + rev)
    if bare is None or bare[0] <= 1:
        return None
    cands = dampers.candidates(abs(vc), bool(rev))
    ind = max(fwd + rev, key=lambda r: tightest(lims, [r])[0])["cable_l_h"]
    ohms, inds = cable
    volts = [vc, -vc][:len(setups)]

    def wired(cand):
        return [dampers.attach(cand, model, b, entry, nets)
                for model, b, nets in setups]

    jobs = [_plug_job(m, b, entry, v, ohms, ind, nets, fets,
                      "damper", HOTPLUG_TSTOP, 0.0)
            for c in cands for (m, b, nets), v in zip(wired(c), volts)]
    short = _run_jobs(jobs, dll, timeout) if jobs else []
    n = len(setups)

    def row(cand, runs):
        own = [{"ref": cand["mpn"], "net": dampers.NET,
                "limit_v": cand["rated_v"]}] if "rated_v" in cand else []
        ratio, lim = tightest(lims + own, runs)
        return {"part": cand["name"], "kind": cand["kind"],
                "area_mm2": cand["area_mm2"],
                "entry_peak_v": max(r["peak_abs_v"].get(entry, 0.0)
                                    for r in runs),
                "peak_over_limit": ratio, "tightest": lim["ref"],
                "passes": ratio * dampers.MARGIN <= 1}

    tried = [row(c, short[k * n:k * n + n]) for k, c in enumerate(cands)]
    named = None
    # of two parts the same size, the one that leaves more margin goes first
    order = sorted(range(len(cands)), key=lambda k: (
        tried[k]["area_mm2"], tried[k]["peak_over_limit"]))
    for k in order:
        if not tried[k]["passes"]:
            continue
        c = cands[k]
        runs = [r for (m, b, nets), v in zip(wired(c), volts)
                for r in hotplug(m, b, entry, v, dll, timeout, ohms=ohms,
                                 inds=inds, nets=nets, fets=fets,
                                 prefix="damper")]
        tried[k] = row(c, runs) | {"all_cables": True}
        if tried[k]["passes"] and not any(map(_cut_short, runs)):
            named = tried[k]
            break
    low = min(lims, key=lambda x: x["limit_v"])
    return {"entry": entry, "source_v": abs(vc),
            "bare_peak_v": max(r["peak_abs_v"].get(entry, 0.0)
                               for r in fwd + rev),
            "named": named, "tried": [tried[k] for k in order],
            "lowest": min(tried, key=lambda t: t["peak_over_limit"],
                          default=None),
            "limit_too_low": low if low["limit_v"] < abs(vc) * dampers.MARGIN
            else None}


def cure_text(d: dict | None) -> str:
    """What the trial says to do about an entry that rings."""
    over = f"{(dampers.MARGIN - 1) * 100:.0f} %"
    if d is None:
        return "damp the entry or add an inrush-limited switch"
    if d["named"]:
        return (f"fit {d['named']['part']} across {d['entry']}: the smallest "
                f"of {len(d['tried'])} dampers tried that keeps every limit "
                f"{over} over the peak ({d['entry']} then peaks at "
                f"{d['named']['entry_peak_v']:.3g} V)")
    why, low = "", d["limit_too_low"]
    if low:
        why = (f": {low['ref']}'s {low['limit_v']:g} V is not {over} over "
               f"the {d['source_v']:g} V source itself")
    best = "" if not d["lowest"] else (
        f"; the best, {d['lowest']['part']}, still lets {d['entry']} reach "
        f"{d['lowest']['entry_peak_v']:.3g} V")
    return (f"none of {len(d['tried'])} dampers tried keeps every limit "
            f"{over} over the peak{why}{best} - use higher-rated parts or an "
            "inrush-limited switch")


def judge_hotplug(runs, rated, vc, vios, cure):
    """One finding per IC and net: its lowest-rated pin there."""
    by: dict[tuple, dict] = {}
    for p in rated:
        k = (p["ref"], p["net"])
        q = by.get(k)
        fns = sorted(set((q["fn"].split("/") if q else []) +
                         p["fn"].split("/")))
        if q is None or p["max_v"] < q["max_v"]:
            q = dict(p)
        by[k] = q | {"fn": "/".join(fns)}
    for p in by.values():
        worst = max(runs, key=lambda r: r["peak_v"].get(p["net"], 0.0))
        v = worst["peak_v"].get(p["net"])
        if v is None or v <= p["max_v"]:
            continue
        if p.get("level") == "rec":
            past, words = _past(worst, v, p["max_v"])
            vios.append(_vio(
                "hotplug_over_allowed", "warning", [p["ref"]], p["net"],
                f"{_how(worst)} rings {p['net']} to {v:.3g} V, over the "
                f"{p['max_v']:g} V top of {p['ref']} {p['fn']}'s allowed "
                f"range ({p['source']}); its extraction gives no abs max, so "
                f"what it stands is not known{words} - {cure}" + RING_TRUST,
                scenario=worst["scenario"], peak_v=v, rec_max_v=p["max_v"],
                pin=p["pin"], past_rating=past))
            continue
        past, words = _past(worst, v, p["max_v"])
        vios.append(_vio(
            "hotplug_overvoltage", "error", [p["ref"]], p["net"],
            f"{worst['scenario']}: a {vc:g} V source plugged in through "
            f"{worst['cable_l_h'] * 1e6:g} uH of cable{_with(worst)} rings "
            f"{p['net']} to "
            f"{v:.3g} V, over {p['ref']} {p['fn']}'s {p['max_v']:g} V abs "
            f"max ({p['source']}){words} - {cure}" + RING_TRUST,
            scenario=worst["scenario"],
            peak_v=v, abs_max_v=p["max_v"], pin=p["pin"], past_rating=past))


# ------------------------------------------- passes with too little room

def _thin(kind, rule, refs, net, scenario, value, limit, what) -> list[dict]:
    """[the entry] when `value` holds `limit` by less than margins.yaml's
    `rule` asks for, else []."""
    want = margins.thin(rule, value, limit)
    if want is None:
        return []
    rnd = checklib.rnd
    return [{"kind": kind, "refs": refs, "net": net, "scenario": scenario,
             "value": rnd(value, 4), "limit": limit, "want": rnd(want, 4),
             "msg": f"{scenario}: {what.format(f'{value:.3g}')}, under the "
                    f"limit of {limit:g} but over {want:.3g}: this simulation "
                    f"needs {margins.room(rule) - 1:.0%} of room over its "
                    "number (eng/sim/MEASURED.md). Measure it, or leave more"}]


def thin_plug(fwd, rev, rated, fets, rating, board, parts) -> list[dict]:
    """The plug-in peaks that pass with too little room: per IC and net its
    lowest-rated pin, the capacitors (those with one peak and one limit in one
    entry), a FET's |Vds| reversed and its drain current."""
    low: dict[tuple, dict] = {}
    for lim in limits(rated, fwd + rev, board, parts):
        k = (lim["ref"], lim["net"])
        if k not in low or lim["limit_v"] < low[k]["limit_v"]:
            low[k] = lim
    alike: dict[tuple, list[str]] = {}     # a bank of capacitors is one entry
    for (ref, net), lim in low.items():
        v = peak_at(lim, fwd + rev)
        if v is not None:
            run = next(r for r in fwd + rev if peak_at(lim, [r]) == v)
            alike.setdefault((net, run["scenario"], v, lim["limit_v"]),
                             []).append(ref)
    out = []
    for (net, scenario, v, limit), refs in alike.items():
        on = ", ".join(refs)
        out += _thin("hotplug_pin" if net else "hotplug_cap", "plug", refs,
                     net, scenario, v, limit, f"{on} on {net} see {{}} V"
                     if net else f"{on} see {{}} V")
    for e in fets:
        ref, bv = e["ref"], rating[e["ref"]]["bvdss"]
        hit = _worst(rev, lambda r, k=ref: r["fets"][k]["vds_peak_v"])
        if hit and bv is not None:
            out += _thin("hotplug_fet_vds", "plug", [ref], None,
                         hit[0]["scenario"], hit[1], bv,
                         f"{ref} sees {{}} V from drain to source")
        hit = _worst(fwd, lambda r, k=ref: r["fets"][k]["id_peak_a"])
        idm = rating[ref]["idm"]
        if hit and idm is not None:
            out += _thin("hotplug_fet_idm", "plug_current", [ref], None,
                         hit[0]["scenario"], hit[1], idm,
                         f"{ref} carries {{}} A at plug-in")
    return out


def thin_contract(results, contract_a) -> list[dict]:
    """The source's largest peak current, when it holds the contract with too
    little room."""
    hit = _worst(results, lambda r: r["src_peak_a"])
    return [] if hit is None or contract_a is None else _thin(
        "pd_current", "switch_inrush", sorted(hit[0]["switches"]), None,
        hit[0]["scenario"], hit[1], contract_a, "the source delivers {} A")


# ------------------------------------------------------------- judging

def _series(plot: dict, nd: str) -> list[float] | None:
    if nd == "0":
        return None
    return plot.get(nd.lower())


def measure(plot, model, b, sc, switches, contract_a, ta) -> dict:
    t = plot.get("time") or []
    i_src = [-x for x in plot.get("vpd#branch") or []]
    k0 = next((k for k, x in enumerate(t) if x >= sc["judge_from"]), 0)
    tw, iw = t[k0:], i_src[k0:]
    above = sum(tw[k + 1] - tw[k] for k in range(len(tw) - 1)
                if min(iw[k], iw[k + 1]) > contract_a) \
        if contract_a else 0.0
    res = {"scenario": sc["name"], "src_peak_a": max(iw) if iw else 0.0,
           "t_above_contract_s": above, "switches": {}}
    node = model["node"]
    for s in switches:
        vin = _series(plot, node[s["in"]]) or [0.0] * len(t)
        vout = _series(plot, node[s["out"]]) or [0.0] * len(t)
        vg = _series(plot, node[s["gate"]]) or [0.0] * len(t)
        ids = [abs(x) for x in plot.get(f"vsw_{s['ref'].lower()}#branch")
               or [0.0] * len(t)]
        vsrc = vin if s["type"] == "pmos" else vout
        ps = [abs(a - c) * i for a, c, i in zip(vin, vout, ids)]
        row = {"out_peak_v": max(vout[k0:]) if vout[k0:] else 0.0,
               "out_final_v": vout[-1] if vout else 0.0,
               "i_peak_a": max(ids[k0:]) if ids[k0:] else 0.0,
               "vgs_peak_v": max((abs(g - x) for g, x in
                                  zip(vg[k0:], vsrc[k0:])), default=0.0)}
        if s["row"]:
            j = soa.junction(s["row"], t[k0:], ps[k0:], ta,
                             vds=[abs(a - c) for a, c in
                                  zip(vin[k0:], vout[k0:])])
            row.update(p_peak_w=j["p_peak_w"], energy_j=j["energy_j"],
                       tj_peak_c=j["tj_peak_c"], width_s=j["width_s"])
        else:
            pk = max(ps[k0:]) if ps[k0:] else 0.0
            row.update(p_peak_w=pk, energy_j=sum(
                0.5 * (ps[k] + ps[k + 1]) * (t[k + 1] - t[k])
                for k in range(k0, len(t) - 1)))
        if not sc["fw_off"] and vout:
            fin = row["out_final_v"]
            t10 = next((x for x, v in zip(t[k0:], vout[k0:])
                        if v >= 0.1 * fin), None)
            t90 = next((x for x, v in zip(t[k0:], vout[k0:])
                        if v >= 0.9 * fin), None)
            row["rise_10_90_s"] = (t90 - t10) if t10 is not None and \
                t90 is not None and fin > 1 else None
        res["switches"][s["ref"]] = row
    return res


def judge(results, switches, contract_v, contract_a, vios):
    for r in results:
        name = r["scenario"]
        pk, above = r["src_peak_a"], r["t_above_contract_s"]
        if contract_a is None:
            pass
        elif above > pdsource.OCP_S or pk > pdsource.OCP_PEAK_X * contract_a:
            vios.append(_vio(
                "pd_overcurrent", "error", sorted(r["switches"]), None,
                f"{name}: the source delivers {pk:.3g} A peak, above the "
                f"{contract_a:g} A contract for {above * 1e3:.3g} ms - a "
                "source's OCP trips here and hard-resets", scenario=name,
                src_peak_a=pk, t_above_s=above))
        elif pk > contract_a:
            vios.append(_vio(
                "pd_overcurrent", "warning", sorted(r["switches"]), None,
                f"{name}: the source delivers {pk:.3g} A peak, briefly above "
                f"the {contract_a:g} A contract ({above * 1e3:.3g} ms)",
                scenario=name, src_peak_a=pk, t_above_s=above))
        for s in switches:
            m = r["switches"][s["ref"]]
            if r.get("fw_off"):
                v = m["out_peak_v"]
                if v > 0.5 * contract_v or v > FW_OFF_WARN_V:
                    sev = "error" if v > 0.5 * contract_v else "warning"
                    vios.append(_vio(
                        "switch_on_fw_off", sev, [s["ref"]], s["out"],
                        f"{name}: {s['ref']} passes current with firmware "
                        f"off: {s['out']} rises to {v:.3g} V "
                        f"({m['i_peak_a']:.3g} A peak through it)",
                        scenario=name, out_peak_v=v, i_peak_a=m["i_peak_a"]))
            row = s["row"]
            if row and "tj_peak_c" in m:
                sev, why = soa.judge(row, {"tj_peak_c": m["tj_peak_c"]})
                if sev:
                    vios.append(_vio(
                        "fet_soa", sev, [s["ref"]], s["out"],
                        f"{name}: {s['ref']} {why} ({m['p_peak_w']:.3g} W "
                        f"peak, {m['energy_j']:.3g} J"
                        f"{', generic package data' if row.get('generic') else ''})",
                        scenario=name, tj_peak_c=m["tj_peak_c"],
                        p_peak_w=m["p_peak_w"], energy_j=m["energy_j"]))
            vmax = (row or {}).get("vgs_max")
            if vmax and m["vgs_peak_v"] > vmax:
                vios.append(_vio(
                    "fet_vgs_transient", "error", [s["ref"]], s["gate"],
                    f"{name}: {s['ref']} |Vgs| reaches {m['vgs_peak_v']:.3g} V"
                    f", over its {vmax:g} V rating", scenario=name,
                    vgs_peak_v=m["vgs_peak_v"]))


def run(a) -> dict:
    inp = sim_board.resolve_inputs(a)
    dll = env.find_ngspice_dll()
    if dll is None:
        raise checklib.CheckError(
            "no ngspice shared library found - install KiCad 10 with its "
            "simulator or set HWDE_NGSPICE_DLL")
    board = sim_board.load_board(inp["net"])
    parts = sim_board.load_parts(inp["parts"], board)
    cons = checklib.load_json(inp["constraints"], "constraints") \
        if inp["constraints"] else {}
    rails = sim_board.resolve_rails(board, parts, cons, inp["power_tree"],
                                    sim_board._pairs(a.rail, "--rail"))
    model = sim_board.build_model(board, parts, rails)
    table = soa.load()
    # the supply reaches the board through its fuse, in every run
    model = plug_model = with_fuses(board, model, rails)
    entry = entry_net(board, model, [], a.entry, cons)
    switches = find_switches(board, parts, rails, model, table, entry)
    entry = entry or entry_net(board, model, switches, None)
    inputs, skipped = ([], []) if a.no_hotplug else \
        plug_inputs(board, plug_model, rails, cons)
    unjudged = [] if a.no_hotplug else \
        unknown_inputs(board, plug_model, rails)
    skipped = skipped + unjudged
    left = [f"a supply plugged into {'/'.join(refs)}: {why}"
            for why in dict.fromkeys(u["why"] for u in unjudged)
            if (refs := [u["connector"] for u in unjudged
                         if u["why"] == why])]
    if entry is None and not inputs:
        return checklib.report(SCRIPT, inp["net"], [], switches=[],
                               **sim_board.left_out(board),
                               inputs_skipped=skipped,
                               nothing_to_judge="; ".join(left),
                               note="no load switch with bulk, no "
                                    "connector VBUS entry and no "
                                    "power input found")
    pd = (cons or {}).get("pd_source") or {}
    vc = a.contract_v or pd.get("contract_v") or \
        max((v for n, (v, _s) in rails.items()
             if n in {s["in"] for s in switches} or n == entry),
            default=None)
    if vc is None and not inputs:
        return checklib.report(SCRIPT, inp["net"], [], switches=[],
                               **sim_board.left_out(board),
                               entry=entry, note=f"{entry} has no voltage: "
                               "give --contract-v or a --rail")
    # only a USB source has a contract to default to: a bench supply, a jack
    # or a battery gives what it gives, so its current is judged when stated
    usb = usb_fed(board, model, entry)
    ia = a.contract_a or pd.get("contract_a") or (
        DEFAULT_CONTRACT_A if usb else None)
    loads = sim_board._pairs(a.load, "--load")
    for n in loads:
        if n not in model["node"]:
            raise checklib.CheckError(f"--load {n}: no such net")
    vios: list[dict] = []
    plugs = [dict(p) for p in inputs]
    # what the source gives the entry: its own rail, not that of a switch
    # another connector feeds
    vp = vc
    if entry in rails and not (a.contract_v or pd.get("contract_v")):
        side = _clusters(model, SOURCE_SIDE_OHMS)
        path = plug_path(board, plug_model, entry)[0]
        if not any(s["in"] in path or side[s["in"]] == side[entry]
                   for s in switches):
            vp = rails[entry][0]
    va = vp                       # ... and in the switches' runs
    same = next((p for p in plugs if p["entry"] == entry), None)
    vp = at_attach(board, rails, entry, vp,
                   same["connectors"] if same else ())
    if same:
        same["v"] = max(same["v"], vp or 0.0)
    elif entry and vp and not a.no_hotplug and not (
            a.entry is None and any(entry in plug_path(
                board, plug_model, p["entry"])[0] for p in plugs)):
        # (an entry a 2-net input feeds is plugged at that connector)
        plugs.insert(0, {"entry": entry, "connectors": [], "v": vp,
                         "reversible": False})
    ctx = {"board": board, "parts": parts, "model": plug_model,
           "table": table, "rails": rails, "switches": switches, "loads": loads, "dll": dll,
           "parts_dir": inp["parts"], "plugs": plugs}
    stated = [] if a.no_hotplug else state_supplies(plugs, cons)
    hp_unknowns: list[dict] = []
    hps, thin = [], []
    accepted = [] if a.no_hotplug else accept_plugs(plugs, cons)
    for p in plugs:
        found: list[dict] = []
        hps.append(plug_in(p, a, ctx, found, hp_unknowns))
        row = next((r for r in accepted if r["net"] == p["entry"]), None)
        if row:
            row["findings"] = found
        else:
            vios += found
            thin += hps[-1]["thin"]

    def shown(runs):
        rnd = checklib.rnd
        return [{"scenario": r["scenario"], "entry": r["entry"],
                 "source_v": r["source_v"], "cable_l_h": r["cable_l_h"],
                 "src_peak_a": rnd(r["src_peak_a"], 4),
                 "run_us": rnd(r["run_s"] * 1e6, 1),
                 "still_climbing": r["climbing"],
                 "quit_at_us": rnd(r["quit_s"] * 1e6, 1)
                 if r["quit_s"] is not None else None,
                 "held_under_source": held_text(r),
                 "past_rating": sorted(r["past_rating"],
                                       key=sim_board._natural),
                 "peak_v": {n: rnd(v, 4) for n, v in r[
                     "peak_v" if r["source_v"] > 0 else "peak_abs_v"].items()}}
                for r in runs]

    def rounded(d):
        if isinstance(d, dict):
            return {k: rounded(v) for k, v in d.items()}
        if isinstance(d, list):
            return [rounded(v) for v in d]
        return checklib.rnd(d, 4) if isinstance(d, float) else d

    hp_facts = {
        "source_v": plugs[0]["v"], "cable_r_ohm": plugs[0]["cable"][0],
        "runs": shown(r for h in hps for r in h["runs"]),
        "reversed": shown(r for h in hps for r in h["reversed"]),
        "pins_judged": [p for h in hps for p in h["rated"]],
        "pins_held_to_range": [p for h in hps for p in h["allowed"]],
        "contacts_closed": sorted({r for h in hps for r in h["contacts"]},
                                  key=sim_board._natural),
        "fets": [f for h in hps for f in h["fets"]],
        "gates_off": sorted({r for h in hps for r in h["gates_off"]},
                            key=sim_board._natural),
        "inputs": [{"connector": c, "rail": p["entry"], "source_v": p["v"],
                    "reversible": p["reversible"]}
                   for p in plugs for c in p["connectors"]],
        "supplies": [rounded(s) for s in stated],
        "accepted": accepted,
        "dampers": [rounded(h["damper"]) for h in hps if h["damper"]],
        "inputs_skipped": skipped} if hps else None
    if not switches or vc is None:
        return checklib.report(
            SCRIPT, inp["net"], vios, switches=[], entry=entry,
            source_side=sorted({n for h in hps for r in h["runs"]
                                for n in r["peak_v"]}), hotplug=hp_facts,
            note="no load switch with bulk found: hot-plug only"
            if not switches else f"{entry} has no voltage (--contract-v or "
            "--rail): the switches are not simulated, hot-plug only",
            not_judged=left, known_unknowns=hp_unknowns,
            **sim_board.left_out(board), **({"thin": thin} if thin else {}))
    at_entry = next((s["source_v"] for s in stated if s["net"] == entry), None)
    fed = plug_path(board, plug_model, entry)[0]
    if at_entry and not usb and not (a.contract_v or pd.get("contract_v")) \
            and all(s["in"] in fed for s in switches):
        # the supply's own voltage, not the peak its rail is rated for
        vc = va = at_entry
    others = {p["entry"] for p in inputs or
              plug_inputs(board, plug_model, rails, cons)[0]}
    idle = fed_by_entry(board, model, rails, entry, switches, others)
    back = reverse_fets(model, entry)
    if back:
        idle = idle | (fed & set(model["node"]))
    gates = driven_gates(board, model, rails, switches) | {
        ref: dict(g, on_v=None) for ref, g in driven_gates(
            board, model, rails, back).items()}
    b = build(board, parts, rails, model, switches, entry, vc, table, loads,
              free=idle, va=va, gates=gates)
    slews = tuple(float(x) for x in a.slews.split(","))
    scs = pdsource.scenarios(va, slews, a.window_ms * 1e-3)
    runs = [(sc, None) for sc in scs]
    fast = next((sc for sc in scs if sc["name"] == f"step_{max(slews):g}"),
                None)
    for s in switches:
        vth = (s["row"] or {}).get("vth")
        if fast and s["ref"] in b["cards"] and vth:
            for v in (vth[0], vth[-1]):
                runs.append((dict(fast, name=f"{fast['name']}_{s['ref']}"
                                  f"_vth{v:g}"), (s["ref"], v)))
    decks = [deck(model, b, entry, sc, corner) for sc, corner in runs]
    plots, version = sim_board.run_engine(decks, dll, a.timeout)
    results = []
    for (sc, _c), plot in zip(runs, plots):
        m = measure(plot, model, b, sc, switches, ia, a.ta)
        m["fw_off"] = sc["fw_off"]
        results.append(m)
    judge(results, switches, vc, ia, vios)
    thin += thin_contract(results, ia)
    caps = ground_caps(model)
    side_c = sum(derated(e, board, parts, b["volts"]) for e in model["elems"]
                 if e["kind"] == "C" and set(e["nets"]) & b["side"]
                 and set(e["nets"]) & model["grounds"])
    if usb and side_c > CSNKBULKPD_F:
        vios.append(_vio("sink_bulk_over_pd", "error", [], entry,
                         f"{sim_board._f(side_c, 'F')} effective on the "
                         f"source side of the switches, over USB PD's "
                         f"cSnkBulkPd {sim_board._f(CSNKBULKPD_F, 'F')}",
                         c_f=side_c))
    unknowns = list(b["unknowns"]) + [u for u in hp_unknowns
                                      if u not in b["unknowns"]]
    if ia is None:
        unknowns.append({"ref": None, "what": "source current", "why":
                         f"{entry} is no USB VBUS and no pd_source.contract_a"
                         " is stated: the source's current is not judged"})
    for s in switches:
        if s["row"] is None:
            unknowns.append({"ref": s["ref"], "what": "thermal data",
                             "why": "no fet_power.yaml row or generic "
                                    "package: no Tj judged"})
        elif s["row"].get("generic"):
            unknowns.append({"ref": s["ref"], "what": "thermal data",
                             "why": f"generic {s['row']['match']} row"})
        elif not s["row"].get("verified"):
            unknowns.append({"ref": s["ref"], "what": "thermal data",
                             "why": "fet_power.yaml row not verified "
                                    "against the datasheet"})
    ics = sorted(u["ref"] for u in model["unmodelled"]
                 if u["why"].startswith("IC/"))
    if ics and not loads:
        unknowns.append({"ref": None, "what": "IC loads", "why":
                         "ICs are open: no regulator or amplifier input "
                         "current is drawn (add --load NET=ohms)"})
    rnd = checklib.rnd
    return checklib.report(
        SCRIPT, inp["net"], vios,
        engine={"dll": str(dll), "ngspice_version": version},
        entry=entry, source_side=sorted(b["side"]), hotplug=hp_facts,
        contract={"v": va, "a": ia, "source": "--contract" if a.contract_v
                  or a.contract_a else "constraints pd_source" if pd else
                  "entry rail voltage, 3 A default" if usb else
                  "constraints hotplug.supplies" if va == at_entry else
                  "entry rail voltage"},
        source_side_c_eff_f=rnd(side_c, 9),
        csnkbulk_over_10uf=side_c > CSNKBULK_F,
        switches=[{"ref": s["ref"], "type": s["type"], "in": s["in"],
                   "out": s["out"], "gate": s["gate"],
                   "bulk_nom_f": rnd(s["bulk_f"], 9),
                   "fet_data": (s["row"] or {}).get("source"),
                   "model": "fet_power.yaml" if s["ref"] in b["cards"]
                   else "generic"} for s in switches],
        held_rails=sorted(b["held"]),
        scenarios=[{k: (rnd(v, 6) if isinstance(v, float) else v)
                    for k, v in r.items() if k != "switches"} |
                   {"switches": {ref: {k: rnd(v, 6) if isinstance(v, float)
                                       else v for k, v in m.items()}
                                 for ref, m in r["switches"].items()}}
                   for r in results],
        caps_seen=len(caps), not_judged=left, known_unknowns=unknowns,
        **sim_board.left_out(board), **({"thin": thin} if thin else {}))


def main(argv: list[str] | None = None) -> int:
    checklib.utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workspace")
    ap.add_argument("--net")
    ap.add_argument("--constraints")
    ap.add_argument("--parts")
    ap.add_argument("--power-tree")
    ap.add_argument("--rail", action="append", default=[])
    ap.add_argument("--entry", help="the net the PD source drives")
    ap.add_argument("--contract-v", type=float)
    ap.add_argument("--contract-a", type=float)
    ap.add_argument("--load", action="append", default=[],
                    help="NET=ohms, a resistive load (a regulator's input)")
    ap.add_argument("--ta", type=float, default=25.0)
    ap.add_argument("--slews", default=",".join(
        f"{s:g}" for s in pdsource.STEP_SLEWS))
    ap.add_argument("--window-ms", type=float,
                    default=pdsource.WINDOW * 1e3)
    ap.add_argument("--no-hotplug", action="store_true",
                    help="skip the hot-plug runs (source closed onto the "
                         "entry through the cable)")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    return checklib.cli_wrap(SCRIPT, lambda: (run(a), a.out))


if __name__ == "__main__":
    sys.exit(main())
