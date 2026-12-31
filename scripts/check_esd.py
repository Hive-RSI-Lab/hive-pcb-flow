"""check_esd.py - ESD clamps at external connectors: present, first on the
line, short to ground (reference/ingest/emc-thermal.md, rules ESD-1..5).

One concern: an ESD strike at a connector pin must reach a clamp (TVS / ESD
array) before it reaches anything else, through as little inductance as the
layout allows. TI SLVA680A section 2 models the line as L1/L2 (connector to
clamp), L3 (clamp to ground) and L4 (clamp to the protected IC); what reaches
the IC is

    V = Vclamp + Rdyn * I + (L2 + L3) * dI/dt

and an IEC 61000-4-2 level-4 contact strike (8 kV) rises to 30 A in 0.8 ns,
dI/dt = 3.75e10 A/s (IEC 61000-4-2:2008 Table 3), so every 1 nH of shared
path adds ~37 V. A thin PCB trace's partial inductance is ~1 nH/mm (Grover's
bar formula, reproduced in reference/ingest/emc-thermal/verify.py) and a
1.6 mm through via ~1.2 nH, which turns the layout into a volts estimate.

Which connectors: refs J*, P*, CN*, X*, USB* (not TP*), or constraints.json
{"esd": {"connectors": [...]}}; {"esd": {"internal": [...]}} drops board-to-
board ones nobody touches, and so do FFC / FPC / board-to-board Values and
(#1496) pin header, pin socket and JST ZH / SH / PH footprints, the
programming, board-to-board and in-housing harness families (a small one
with a signal pin straight on an IC still gets one warning, below), and the
board-to-board families by footprint or Value (backplane, module
receptacle, mezzanine, flat-flex: B2B_RE), a connector whose listing
(footprint Description / Datasheet / MPN, or its parts.json row) says FFC,
FPC or flat flex (G13: FFC_LISTING_RE), and (G7) a soldered-on
module's pinout: by the footprint's own name (ProMicro, signpost module:
MODULE_FP_RE), or by castellated pads (this board is the module);
old header library names (Pin_Headers:, PINHEAD: OLD_HEADER_RE) clear a
line only when it does not wire straight to an IC pin; a Tag-Connect
(TC2030 / TC2050 footprint or library: TAGCONNECT_RE, G8) the same, and a
pad of one tied straight to an IC pin is recorded not judged
("programming header"). An X ref whose
Value / footprint / library is a crystal or oscillator (CRYSTAL_RE) is no
connector. A jack's LED leads (pin name, or the footprint's pad map:
JACK_LED_PADS) through a resistor to a driver, and a SHIELD pin whose net
only meets R / C to ground, are recorded and not judged; {"esd":
{"external": [...]}} keeps a ref judged all the same. Which nets: every
pad's net but ground-like (GND, AGND, SHIELD, CHASSIS, EARTH...) and
unconnected ones; {"esd": {"exempt_nets": [...]}} drops more. Which parts
clamp: Value / footprint / MPN matching CLAMP_RE, or {"esd": {"clamps":
[...]}}. A connector with its own isolation transformer (an RJ45 magjack,
BARRIER_RE, or {"esd": {"barriers": [...]}}) has its lines recorded behind
the barrier and not judged, except (#1587) a pin whose net is not a declared
diff-pair or voltage net (constraints diff_pairs, voltages), a pair by name
on the same connector (ETH_TXP / ETH_TXN), nor a supply rail: a magjack's LED leads bypass the transformer, so with no clamp and no
shunt C of 100 pF or more to ground within 10 mm it warns
(magjack_led_unprotected).

Per connector line, the clamp is the clamp pad on the connector's net, or one
two-pin series part (resistor, bead, inductor, fuse) away; a resistor from
a signal line to a rail is a pull-up, not the line going on, so a clamp pin
on that rail does not count. Nor does the clamp on a signal hold the rail its
pull-up (PULL_MIN_OHM or more) comes from. A rail's TVS
behind its input fuse / PPTC (an F ref) is the usual order and passes. A
clamp behind a series blocking diode (a D whose anode faces the connector:
pin named A, else KiCad's pad 2), alone or after a fuse, is found too and
warns as esd_behind_series with the parts named (series_chain): the order
is on purpose on a reverse-polarity input, but the strike crosses them. With
no clamp, a capacitor of at least 1 uF from the line to ground that the
strike reaches before any IC pin is the charge sink (the IEC source's 150 pF
x 8 kV is 1.2 uC, 1.2 V on 1 uF; shunt_c records the estimate).

A clamp behind a series capacitor (an AC-coupled input: SMA, 100 nF, TVS at
the IC's bias) holds when the capacitor survives the strike: the whole
charge crosses it, so it takes STRIKE_F x level / C on top of the clamp's
volts (12 V on 100 nF, 1.2 kV on 1 nF). The line passes when that is within
the capacitor's voltage rating (Value, a footprint field named like
"Voltage", or the parts.json row) and no IC pin sits on the connector side;
with no rating found it is recorded not judged up to CAP_UNRATED_V (50 V,
the usual small chip capacitor), and over either it is esd_unclamped. An IC on the connector side is esd_behind_series. series_c
records the estimate. The capacitor's DC bias and its fall under bias are
not counted.

Distances
are along the routed tracks (Dijkstra over the net's segments, vias and
pads); a net with no routed path falls back to the straight line and says
so.

With no clamp and no charge sink, a line whose only parts are two-pin
resistors of at least HIGH_R_OHMS (100 k) in series and R / C to ground
(G8) is not cleared on the value: an 8 kV strike can arc over the body.
It clears when the resistors' voltage ratings, read from the Value or the
footprint ("10M 6KV") and summed along a plain series chain, reach
esd.level_kv; else it is recorded not judged ("high series R, rating
unknown", or rated below the level). Both kinds of not judged go to the
report's not_judged list as well.

A supply pin (G9): a connector pin on a power rail is not a signal line
going to an IC's input. A rail is a net named like one (POWER_RE, on the
whole name or its sheet leaf), a constraints `power` net, or a net in a
Pwr_* netclass of the .kicad_pro (route_quality's classes); a name alone is
not enough: the rail must also carry a two-pin capacitor of at least
DECOUPLE_MIN_F to ground on the board (its decoupling or bulk C, which
takes the strike's charge with the regulator's output). Such a pin is
recorded not judged ("supply pin, decoupled by C5") and listed in the
report's not_judged; when the net's largest such C is at the floor, the
note says so ("decoupled by C2 10nF, at the 10 nF floor"). A rail-named
net with no C to ground stays judged. Across a jumper (G12): when the pin's
own net has no such C, one hop across a two-pin jumper that its footprint
or Value marks Bridged, Closed or Shorted is taken, onto a supply rail (by
name, the rail classes, or a power_in / power_out pin on it), and that
rail's C counts, with the same floor ("decoupled by C5, across closed JP2
on +3V3"). Never across an open jumper, a resistor, a ferrite or a header.

A two-way TVS (G10): a two-pin D part whose pins are named A1 / A2 (KiCad's
D_TVS symbol, no K) with a voltage in its Value ("20V"), or whose listing
(description or datasheet field) says bidirectional TVS, is a clamp when
one of its pins is on ground. Between two signals it is no clamp. An A1/A2
diode to ground that neither shows to be a TVS leaves the line not judged
("two-way diode D18 to ground, not shown to be a TVS"), not cleared.

Findings:
  esd_unclamped        error: a signal line with no clamp (undecoupled power lines:
                       warning; a power rail is often clamped by its own
                       regulator's input TVS elsewhere)
  esd_header_unclamped warning, one per connector (#1659): a pin header,
                       socket or JST that its footprint name clears as
                       internal, with up to HEADER_MAX_PINS pins, has signal
                       pins wired straight to an IC with no clamp. A cable
                       plugged there by hand carries the strike to the IC's
                       own HBM cells. Not for a programming header (its IC
                       lines are SWD / JTAG / reset, with or without a UART)
                       nor a bigger header (board-to-board): both are named
                       in the headers_not_judged fact. esd.internal says a
                       header stays inside a housing
  esd_behind_series    warning: the clamp sits behind a series part, so the
                       strike crosses that part first (SLVA680 wants the line
                       to run straight to the clamp pin)
  esd_branch_first     warning: another part's pad is reached before the
                       clamp, off the connector-clamp path: the strike splits
                       there (SLVA680 Fig 2-5 case 2, L2)
  esd_via_first        warning: vias between the connector and the clamp
                       (SLVA680 2.3: avoid; each ~1.2 nH)
  esd_clamp_far        warning: clamp more than FAR_MM of track from the pin
                       (judgement: no vendor gives a number; "as close as
                       design rules allow", SLVAEX9)
  esd_ground_far       warning: the clamp's ground pad has no ground via or
                       through pad within GND_VIA_MM (SLVA680 2.4: "one VIA
                       immediately adjacent to the ground pin")

  esd_clamp_after_load warning: on a supply net fed from a connector, through a
                       fuse, a diode or a switch or straight, an IC is
                       reached before the clamp, along tracks and pours
                       (lib/clamp_order.py)

  esd_corridor_coupled warning: another net's track runs in the corridor
                       beside the connector-to-clamp stretch (same or
                       adjacent copper layer) and the strike's dI/dt couples
                       more than the victim's abs max into it (SLVA680 2.2,
                       emc-thermal ESD-9). V = M dI/dt, M summed over every
                       parallel piece. A capacitor to ground at the
                       victim's pin is counted ("terminated", below).

  esd_clamp_cap        error: the clamp's capacitance (datasheet max) is
                       over the line's interface budget (CAP_BUDGET_PF);
                       warning when the sheet gives only a typical figure
  esd_clamp_vrwm       error: the clamp's stand-off voltage (VRWM) is below
                       the line's working voltage, so it conducts in normal
                       use
  esd_pair_mismatch    warning: the two clamps on a USB D+/D- pair differ in
                       capacitance by more than PAIR_TOL (USB 2.0 7.1.6.1)
  esd_clamp_bipolar    error: a line marked bipolar (esd.bipolar_v) swings
                       below ground past a one-way clamp's forward drop
                       while the clamp's ground pin is on ground, so its
                       ground-side diode conducts every negative half-cycle;
                       or a two-way clamp stands off less than the peak
  magjack_led_unprotected
                       warning: a barrier connector's pin that is not a
                       declared transformer line (an LED lead) has no clamp
                       and no shunt C of 100 pF or more within 10 mm

Clamp ratings (#310) come only from reference/esd_clamps.yaml, rows read from
each maker's datasheet (an LCSC row for a second source's own sheet first,
else the maker's row by name). A clamp with no row is not judged, and says
so. The interface: constraints esd.interfaces {net glob: usb_fs | usb_hs |
usb_ss5 | usb_ss10 | usb_cc | none}, else the net's name (USB D+/D- is taken
as full speed; the high-speed budget is reported as a fact, hs_cap). HDMI,
Ethernet, RF and the rest have no cited per-line limit: not judged. The
working voltage: constraints esd.line_v (a number or {net glob: V}), else
USB 2.0 VOH max on D+/D-, VBUS's 5.25 V maximum (USB 2.0 Table 7-7; a PD
contract: pd_source.contract_v), or the volts in a
power rail's name; CC and other signals are not judged. Every clamped line
carries fact["rating"].

A bipolar line (one that swings both sides of ground: E1/T1, RS-232, audio,
a transformer's line side) is marked by constraints esd.bipolar_v (a number
or {net glob: peak V}); no line is taken as bipolar by its name. The row's
polarity (uni: one way, a diode from ground to the line, forward drop vf;
bi: blocks both ways up to its stand-off) is the datasheet's. A one-way
clamp with a pin on ground fails when the negative peak passes vf; one with
no pin on ground (its GND pin left floating, as on a transformer's line
side) clamps only line to line through its diodes and Zener, and is not
judged. A two-way clamp fails when its VRWM is below the peak. No polarity
or no vf in the row: not judged, and it says so.

The corridor (ESD-9): every segment of the routed connector-to-clamp path is
the aggressor. A victim piece is another net's track segment on the same or
an adjacent copper layer, within the corridor, at most 30 degrees off the
aggressor's direction (perpendicular filaments have no partial mutual). M is
Grover's filament mutual (lib/emsolve.filament_mutual, the bars' GMD as d; it
matches FastHenry within 0.2 %, `sim_solve validate --only fasthenry_pair`)
times cos(angle). Over a ground plane (the nearest other layer whose GND fill
covers the aggressor) the strike returns in the plane, so M is the loop
mutual by images, M(d) - M(d_image); with no plane it is the free-space
partial mutual (an upper bound). Ground nets are not victims; another
clamped connector line (the pair partner), power rails (decoupled) and a
net that reaches no IC pin (only connectors, test points, passives and
LEDs, walked across series parts: a USB-C CC line to its 5.1k pull-down)
are listed, not judged. Victim abs max: constraints esd.victim_abs_max_v (a
number or {net glob: V}), else the lowest numeric abs max of the ICs' pins on
that net (sim_inrush.pin_abs_max: the datasheet extractions in --parts, by
default the board's own parts/, then reference/pin_ratings.yaml), else
VICTIM_ABS_MAX_V = 3.6 (judgement: VDD + 0.3 of 3.3 V CMOS; the finding names
which one it used). Tracks only: another net's pour is not a victim. Corridor half-width: constraints
esd.corridor_mm, else (a judgement, like FAR_MM) the lateral gap at which a
neighbour running the stretch's whole length on its layer would pick up
CORRIDOR_V (constraints esd.corridor_v), capped at CORRIDOR_MAX_MM. The
coupled volts are open-circuit volts in the victim's loop: a screen, not a
sign-off.
A victim over its limit is then looked at with the capacitors to ground on
its own net (#1655): when every IC pin it reaches has one within TERM_MM of
track, the pin's volts are those of the pulse (M dI/dt for the strike's rise)
into the lossless loop L_line + L_shunt + C. L_shunt is the capacitor's track
to the pin, its way to the ground via and its body; L_line is the shortest
loop from the capacitor through the coupled track, and the worst longer line
counts too. C is taken at the limit's DC bias (lib/mlcc). No resistance is
assumed, so the figure is an upper bound: a real line rings less. Copper
between the capacitor and the pin keeps its open-circuit volts, and so does a
piece the capacitor's track does not reach. Under the limit there is no
finding (the neighbour's `terminated` fact names the capacitor and the
volts); over it the finding says both. A capacitor behind a series resistor
(an RC at the pin) is not counted: give esd.victim_abs_max_v for that net.

Every line also reports est_extra_v: (shared path + ground path) inductance
times the strike's dI/dt at the level asked ({"esd": {"level_kv": 8}}). It
is an order-of-magnitude screen, not a sign-off: a trace over a solid plane
has less loop inductance than its partial self-inductance, so it errs high.

Runs in the verify suite (scripts/checks.d/check_esd.yaml); by hand:
    bin/hwde check_esd --pcb board.kicad_pcb [--constraints c.json] [--parts D]
CLI exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import fnmatch
import heapq
import math
import re
import sys
from pathlib import Path

from shapely.geometry import Point

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import clamp_order  # noqa: E402
import emsolve  # noqa: E402
import engcalc  # noqa: E402
import geom  # noqa: E402

SCRIPT = "check_esd"
SOURCE = SCRIPT

CONNECTOR_RE = re.compile(r"^(J|P|CN|X|USB)\d", re.I)
CLAMP_RE = re.compile(
    r"SMBJ|SMAJ|SMCJ|SMF\d|P6KE|P4SMA|PESD|ESD\d|ESD[A-Z]|\bESD|TVS|SD05|"
    r"SRV05|USBLC|PRTR5V|TPD\dE|TPD\dS|RCLAMP|SP05\d|SP30\d|SP72\d|SP3012|"
    r"IP4220|NUP\d|CDSOT|LESD|D5V0|ULC\d|SMDA|TPD4S|IP4234|SZESD|"
    r"VARISTOR|\bMOV\b", re.I)
GROUND_RE = re.compile(r"(^|[^A-Z])(A|D|P|S)?GND|GROUND|SHIELD|CHASSIS|EARTH|"
                       r"^VSS|^0V$", re.I)
POWER_RE = re.compile(r"^\+|VBUS|^VCC|^VDD|^VIN|^VSYS|^VBAT|^V\d|PWR|^\d+V\d*",
                      re.I)
SERIES_REF_RE = re.compile(r"^(R|FB|L|F)\d", re.I)
# A solder jumper open by default (G11): its footprint (Jumper:SolderJumper-
# 2_..._Open_...) or Value (SolderJumper_2_Open, "Open") says so. The walk
# in no_victim ends there. Bridged or closed jumpers stay in the line.
JUMPER_RE = re.compile(r"^(JP|SJ)\d|jumper", re.I)
OPEN_RE = re.compile(r"(?<![A-Z])open(?![A-Z])", re.I)
SHUT_RE = re.compile(r"bridged|closed|shorted", re.I)
# board-to-board by their Value: a flat-flex or board-to-board connector
# carries lines between two of the product's own boards, which no finger
# touches once it is built (constraints esd.connectors brings one back).
# B2B followed by a two-letter family (B2B-XH-A, B2B-PH-K, B2B-ZR) is a JST
# part number, not "board-to-board": INTERNAL_FP_RE judges those (#1548).
# Exactly two letters, so a generic Value like B2B-Conn stays internal.
INTERNAL_RE = re.compile(
    r"\bFFC\b|\bFPC\b|B2B(?!-[A-Z]{2}(?![A-Z]))|BOARD.TO.BOARD", re.I)
# internal by footprint (#1496): pin headers and sockets (KiCad
# PinHeader_/PinSocket_, the aiee/EasyEDA HDR- family) and JST's small
# wire-to-board families ZH (1.5 mm), SH (1.0 mm) and PH (2.0 mm) carry
# programming, board-to-board and in-housing harness lines; a cable that
# leaves the product ends in a jack, a USB or RJ receptacle, a terminal
# block or a power-rated housing (JST VH/XH are left judged: they carry
# field wiring as often as a harness). EasyEDA/LCSC footprints name a JST
# part by its part number instead (#1548): SH is SM02B-SRSS / BM02B-SRSS,
# PH is S2B-PH / B2B-PH, ZH is SM02B-ZESS / S2B-ZR / B2B-ZR. A judgement:
# constraints esd.external lists a ref that is user-facing all the same.
INTERNAL_FP_RE = re.compile(
    r"PinHeader_|PinSocket_|:HDR-|JST_(?:ZH|SH|PH)_"
    r"|(?<![A-Z0-9])(?:SM|BM|S|B)\d{1,2}B-(?:SRSS|ZESS|ZR|PH)(?![A-Z])",
    re.I)
# board-to-board by family (G6, #1496 follow-up k2293): a backplane edge
# (DIN 41612 / Eurocard), a module receptacle (TE AMPMODU 5530843), a
# mezzanine or harness header (Hirose DF12, DF14, DF40) and a flat-flex
# socket (Hirose FH12, FH34, any FFC / FPC) mate with another board or a
# part of the same product, not a cable to the outside. Matched on the
# footprint name or the Value; esd.external keeps a ref judged. IDC
# headers and card edges are left judged: both are as often a user port.
B2B_RE = re.compile(
    r"EUROCARD|DIN.?41612|5530843|AMPMODU"
    r"|(?<![A-Z0-9])(?:DF1[24]|DF40|FH12|FH34)(?![0-9])"
    r"|(?<![A-Z])F[FP]C(?![A-Z])", re.I)
# a flat-flex connector by its listing (G13): a connector whose name says
# nothing (Conn_01x20 on a maker footprint) reaches the flat-flex class when
# its listing says FFC / FPC / flat flex: the footprint's Description,
# Datasheet, MPN and other fields (not Reference / Value / Footprint, not
# ki_ keywords), or the parts.json row for its ref (description, category,
# datasheet, attributes: the maker or LCSC listing parts_enrich merges in).
# Never from the ref or the part number's shape. Board-to-board or header
# words in a listing do not clear a line: only flat-flex does.
FFC_LISTING_RE = re.compile(
    r"(?<![A-Z])F[FP]C(?![A-Z])|FLAT.?FLEX|FLEXIBLE.?(?:FLAT|PRINTED)", re.I)
_NOT_LISTING = {"reference", "value", "footprint"}
# a field (or parts.json attribute) that holds a part number: its text is
# the part number's own, which never clears a line (G13 review)
PART_NUMBER_FIELD_RE = re.compile(
    r"mpn|lcsc|jlc|part[\s_#.-]*(?:number|no\b|num\b|#)|^\s*p/?n\s*#?$|"
    r"^\s*mf[gr]?\.?\s*(?:#|pn|no\.?|num)|manufacturer[\s_]*part|"
    r"digi-?key|mouser|farnell|\barrow\b|\btme\b|order[\s_]*(?:code|no)|sku", re.I)


def ffc_listing(fp: dict, row: dict | None) -> str | None:
    """Where a connector's listing says flat-flex ("Description",
    "parts.json description"...), else None."""
    for k, v in (fp.get("props") or {}).items():
        if (k.lower() in _NOT_LISTING or k.startswith("ki_")
                or PART_NUMBER_FIELD_RE.search(k)):
            continue
        if FFC_LISTING_RE.search(str(v)):
            return k
    for k in ("description", "category", "datasheet"):
        if FFC_LISTING_RE.search(str((row or {}).get(k) or "")):
            return f"parts.json {k}"
    for a in (row or {}).get("attributes") or []:
        if (isinstance(a, dict)
                and not PART_NUMBER_FIELD_RE.search(str(a.get("name") or ""))
                and FFC_LISTING_RE.search(str(a.get("value") or ""))):
            return f"parts.json attribute {a.get('name')}"
    return None


def parts_rows(parts_dir: Path | None) -> dict:
    """ref -> its parts.json row (empty without --parts)."""
    pj = parts_dir / "parts.json" if parts_dir else None
    out: dict = {}
    if pj and pj.is_file():
        for row in checklib.load_json(pj, "parts.json").get("parts") or []:
            for r in row.get("refdes") or []:
                out[r] = row
    return out


# old header names (G7, k2307): KiCad 5's Pin_Headers: library and the
# PINHEAD family of older libraries. Matched on the library name only.
# Unlike G1's names, these clear a line only when it does not wire
# straight to an IC pin: a header pin tied to an MCU pin stays judged.
OLD_HEADER_RE = re.compile(r"(?:^|:)Pin_Headers:|(?:^|:)Pin_Header_|PINHEAD",
                           re.I)
# a soldered-on module's own pins (G7): a ProMicro or a signpost module
# footprint is the module's pinout on this board, not a cable. Matched on
# the footprint's own name, never on the ref nor on the library's name: a
# board of a Pro Micro keeps its USB-C socket in a library called
# SparkFun_ProMicro-RP2040, and that hid every connector on it.
MODULE_FP_RE = re.compile(r"ProMicro|SIGNPOST_MODULE", re.I)
# a Tag-Connect programming footprint (G8): TC2030 / TC2050 (and TC2070),
# matched on the footprint or library name, never on the ref or Value. Its
# pads are a programming port: a pad that does not wire straight to an IC
# pin is internal, as G1's header names are; a pad tied straight to an MCU
# pin is recorded not judged ("programming header"), not cleared: the plug
# is an exposed path into the MCU, as a debug header's is. It differs from
# G7 on purpose: an old-name header tied to an IC stays judged, since a
# header can carry a cable in the field, while a Tag-Connect footprint is a
# bare pad pattern touched only by a programmer's pogo plug, so whether it
# needs a clamp is the maker's call (listed in not_judged, not passed).
TAGCONNECT_RE = re.compile(r"Tag-?Connect|TC20[357]0", re.I)
# a high-value series resistor (G8). A >= 100 k resistor on its own does
# not stop an 8 kV discharge: the strike can arc over its body and the pin
# behind it is still exposed. It clears a line only with a cited rating: the
# resistors' voltage (pulse) ratings, read from the Value or footprint
# ("10M 6KV"), summed along a plain series chain, reaching the level asked
# (esd.level_kv). Unrated, it is recorded not judged ("high series R,
# rating unknown"). A known high-impedance input with a documented
# series-R scheme was looked for: the ECG front end in the sample (AD8232)
# documents its input resistors for patient current and dc overload, and
# says extreme transients need GDTs and diode clamps as well (datasheet
# Rev. A, Input Protection, p. 19), so no input kind clears on its own.
HIGH_R_OHMS = 100e3
R_RATING_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(k?)V(?![a-z])", re.I)
# a crystal or oscillator on an X ref (G7) is no connector: matched on the
# Value, footprint or library (Crystal:, Oscillator:, XTAL, a kHz / MHz
# Value). An X jack (an RJ45, a USB-C) matches none of these.
CRYSTAL_RE = re.compile(
    r"(?:^|:)Crystal|(?:^|:)Oscillator|XTAL|\bXO\b|\bTCXO\b"
    r"|^\s*\d+(?:\.\d+)?\s*[kM]Hz\b", re.I)
# a jack's LED leads (G7): pins named for an LED, or the pad numbers the
# footprint's pad map gives its LEDs. KiCad's Amphenol RJHSE538X family
# ("Shielded, 2 LED" per port) numbers each port 8 RJ pins then 4 LED
# pins, so pads 9-12, 21-24, ... (n-1) % 12 >= 8. Cleared only when the
# pin's net runs through a resistor to a driver (an IC or transistor).
LED_PIN_RE = re.compile(r"LED|^(?:L|Y|G|O)(?:[AK+-]|ED)\d?$", re.I)
JACK_LED_PADS = [(re.compile(r"RJHSE538X", re.I),
                  lambda n: n.isdigit() and (int(n) - 1) % 12 >= 8)]
DRIVER_REF_RE = re.compile(r"^(U|IC|Q)\d", re.I)
RES_REF_RE = re.compile(r"^R[N]?\d|^RN\d", re.I)
CAP_OR_RES_RE = re.compile(r"^(R|C)\d", re.I)
SHIELD_PIN_RE = re.compile(r"^(SHIELD|SHLD|SH|CHASSIS)\d*$", re.I)
# a connector whose lines sit behind its own isolation transformer: an RJ45
# with integrated magnetics (HanRun HR911105A, "magjack"); the cable side is
# the transformer's, the board side never sees the strike's common mode.
# constraints esd.barriers adds more
BARRIER_RE = re.compile(r"HR911105|MAG.?JACK|INTEGRATED.MAGNETICS", re.I)
FUSE_REF_RE = re.compile(r"^F\d", re.I)
DIODE_REF_RE = re.compile(r"^D\d", re.I)
LED_RE = re.compile(r"(?<![A-Z])LED", re.I)
IC_REF_RE = re.compile(r"^(U|IC)\d", re.I)
CAP_REF_RE = re.compile(r"^C(?!ONN)[A-Z]*\d", re.I)   # C3, Cin1, CX2
# a shunt capacitor this large soaks the strike's charge: the IEC 61000-4-2
# source is 150 pF at the level's volts (Figure 1), so 8 kV dumps 1.2 uC,
# 1.2 V on 1 uF (a judgement on the threshold: the charge sum, not a
# vendor number)
SHUNT_MIN_F = 1e-6
STRIKE_F = 150e-12
# a rail's decoupling: 10 nF and up to ground (judgement: below it a cap on
# a rail-named net is more likely a signal's RC filter than decoupling; the
# usual decoupling is 100 nF, bulk 1 uF and up)
DECOUPLE_MIN_F = 10e-9

# A two-way TVS (G10): KiCad's D_TVS symbol names its pins A1 / A2 (no K).
# Those pins with a voltage in the Value ("20V", "5V0"), or a part listing
# (description or datasheet field) that says bidirectional TVS, make it a
# clamp, but only when one pin is on ground: the same part between two
# signals clamps nothing to ground.
TWO_WAY_PIN_RE = re.compile(r"^A([12])(?:_\d+)?$", re.I)
VOLT_VALUE_RE = re.compile(r"(?<![A-Z.])\d+(?:[.,]\d+)?V\d*(?![A-Z])", re.I)
BIDIR_TVS_RE = re.compile(
    r"bi-?directional.{0,40}(?:TVS|transient[- ]voltage[- ]suppress)|"
    r"(?:TVS|transient[- ]voltage[- ]suppress).{0,40}bi-?directional", re.I)

# IEC 61000-4-2:2008 Table 3: 3.75 A per kV first peak, 0.8 ns 10-90 rise
AMPS_PER_KV = 3.75
RISE_S = 0.8e-9
NH_PER_MM = 1.0      # thin trace partial self-inductance (verify.py, Grover)
NH_PER_VIA = 1.2     # 1.6 mm through via, 0.3 mm drill (verify.py, Johnson)
FAR_MM = 10.0        # judgement (see docstring)
GND_VIA_MM = 2.0     # judgement: pad edge to the nearest ground via
JOIN_MM = 0.01
VICTIM_ABS_MAX_V = 3.6   # judgement: VDD + 0.3 of 3.3 V CMOS
CORRIDOR_V = 3.6         # judgement: corridor = where a full-length run gets this
CORRIDOR_MAX_MM = 10.0
CORRIDOR_MIN_MM = 0.5
# A shunt capacitor protects the pin when it is this close along the track
# (judgement: 5 mm is about 35 ps of delay, a twentieth of the strike's rise,
# so the pin follows the capacitor)
TERM_MM = 5.0
PARALLEL_COS = math.cos(math.radians(30))


def dI_dt(level_kv: float) -> float:
    return AMPS_PER_KV * level_kv / RISE_S


def is_ground(net: str | None) -> bool:
    return bool(net) and bool(GROUND_RE.search(net))


def is_power(net: str) -> bool:
    return bool(POWER_RE.search(net))


def rail_nets(pcb: Path, constraints: dict | None, nets) -> set:
    """Nets the flow already classes as power apart from the name: the
    constraints `power` list and the .kicad_pro's Pwr_* netclasses (the
    rule route_quality.classify uses)."""
    import json
    from route_quality import _netclass_of
    out = {p.get("net") for p in (constraints or {}).get("power") or []
           if isinstance(p, dict) and p.get("net")}
    pro_p = Path(pcb).with_suffix(".kicad_pro")
    try:
        pro = json.loads(pro_p.read_text(encoding="utf-8")) \
            if pro_p.is_file() else None
    except (OSError, ValueError):
        pro = None
    if pro:
        out |= {n for n in nets
                if (_netclass_of(pro, n) or "").startswith("Pwr_")}
    return out


def decoupling_cap(bg, net: str) -> tuple[str, bool] | None:
    """A two-pin capacitor of at least DECOUPLE_MIN_F from `net` to ground
    (the smallest ref, for a stable report) and whether the net's largest
    such C sits at the floor (the weakest case), or None."""
    from check_decoupling import parse_farads
    refs, biggest = [], 0.0
    for p in bg.pads_of(net):
        if not CAP_REF_RE.match(p.ref):
            continue
        two = bg.pads_of(ref=p.ref)
        if len(two) != 2 or not any(is_ground(q.net) for q in two
                                    if q.number != p.number):
            continue
        f = parse_farads(bg.footprints.get(p.ref, {}).get("value"))
        if f is not None and f >= DECOUPLE_MIN_F:
            refs.append(p.ref)
            biggest = max(biggest, f)
    if not refs:
        return None
    return (min(refs, key=lambda r: (len(r), r)),
            biggest <= DECOUPLE_MIN_F * 1.001)


def fp_text(fp: dict) -> str:
    """Value, library name and the part properties (not the free-text
    description or datasheet link)."""
    props = [str(v) for k, v in (fp.get("props") or {}).items()
             if not re.search(r"descr|datasheet|^ki_", k, re.I)]
    return " ".join([fp.get("value") or "", fp.get("lib") or ""] + props)


def shunt_cap(bg, cp, on_net: list, best: dict) -> dict | None:
    """The line's nearest capacitor of at least SHUNT_MIN_F to ground that
    the strike reaches before any IC pin on the line (along the tracks, or
    the straight line when unrouted): {ref, farads, mm, routed}."""
    from check_decoupling import parse_farads

    def reach(p):
        n = _pad_node(p)
        if n in best:
            return best[n][0], True
        return math.dist(cp.copper_center, p.copper_center), False
    first_ic = min((reach(p)[0] for p in on_net if IC_REF_RE.match(p.ref)),
                   default=math.inf)
    out = None
    for p in on_net:
        if not CAP_REF_RE.match(p.ref):
            continue
        two = bg.pads_of(ref=p.ref)
        if len(two) != 2 or not any(is_ground(q.net) for q in two
                                    if q.number != p.number):
            continue
        f = parse_farads(bg.footprints.get(p.ref, {}).get("value"))
        if f is None or not SHUNT_MIN_F <= f < 1.0:
            continue
        mm, routed = reach(p)
        if mm < first_ic and (out is None or mm < out["mm"]):
            out = {"ref": p.ref, "farads": f, "mm": mm, "routed": routed}
    return out


# With no rating found, a series capacitor the strike charges past this is
# taken to break (judgement: 50 V is the common rating of a small MLCC).
CAP_UNRATED_V = 50.0
VOLT_FIELD_RE = re.compile(r"volt", re.I)


def cap_rated_v(fp: dict, row: dict | None) -> float | None:
    """A capacitor's voltage rating: its Value ("100nF 50V"), a footprint
    field named like Voltage, else its parts.json row (a voltage attribute,
    then the description)."""
    row = row or {}
    texts = [fp.get("value")]
    texts += [v for k, v in (fp.get("props") or {}).items()
              if VOLT_FIELD_RE.search(str(k))]
    texts += [a.get("value") for a in row.get("attributes") or []
              if isinstance(a, dict) and VOLT_FIELD_RE.search(
                  str(a.get("name")))]
    texts += [row.get("value"), row.get("description")]
    return next((v for v in map(engcalc.parse_volts, texts)
                 if v is not None), None)


def series_cap(bg, on_net: list, net: str, clamps: set, level_kv: float,
               prow: dict) -> dict | None:
    """The fitted two-pin capacitor from signal `net` to another signal that
    has a clamp, the largest when there are several: {ref, farads, clamp,
    est_v: the volts the strike's charge leaves on it, rated_v or None}."""
    from check_decoupling import parse_farads
    if is_power(net) or is_power(_leaf(net)):
        return None
    out = None
    for p in on_net:
        fp = bg.footprints.get(p.ref) or {}
        if not CAP_REF_RE.match(p.ref) or "dnp" in (fp.get("attrs") or ()):
            continue
        far = _far_pad(bg, p, net)
        if far is None or is_power(far.net) or is_power(_leaf(far.net)):
            continue
        clamp = next((q.ref for q in bg.pads_of(far.net) if q.ref in clamps),
                     None)
        f = parse_farads(fp.get("value"))
        if clamp is None or not f or f >= 1.0:
            continue
        if out is None or f > out["farads"]:
            out = {"ref": p.ref, "farads": f, "clamp": clamp,
                   "est_v": STRIKE_F * level_kv * 1e3 / f,
                   "rated_v": cap_rated_v(fp, prow.get(p.ref))}
    return out


# A barrier connector's pin that is not one of its transformer's declared
# lines (#1587): a magjack's LED leads, and any other pin wired straight
# through to the board, are not behind the transformer, so the strike lands
# on them. A clamp, or a shunt C of at least BARRIER_SHUNT_MIN_F to ground,
# within BARRIER_GUARD_MM of the pin covers it (judgement: 100 pF is the
# order of the IEC 150 pF source, so it takes a share of the charge; 10 mm
# is FAR_MM).
BARRIER_SHUNT_MIN_F = 100e-12
BARRIER_GUARD_MM = FAR_MM


def declared_nets(constraints: dict | None) -> tuple[set, set]:
    """(diff-pair nets, voltage nets) from constraints.json: diff_pairs
    [{p, n}], voltages [{net, voltage}] and nets [{net, voltage}]."""
    pairs, volts = set(), set()
    for e in (constraints or {}).get("diff_pairs") or []:
        if isinstance(e, dict):
            pairs.update(n for n in (e.get("p"), e.get("n")) if n)
        elif isinstance(e, (list, tuple)):
            pairs.update(n for n in e if isinstance(n, str))
    for key in ("voltages", "nets"):
        for e in (constraints or {}).get(key) or []:
            if isinstance(e, dict) and e.get("net") and "voltage" in e:
                volts.add(e["net"])
    return pairs, volts


_POLE = {"P": "N", "N": "P", "+": "-", "-": "+"}


def named_pairs(nets: set) -> set:
    """The nets among one connector's that pair by name: the same name but
    a last P / N or + / - (ETH_TXP / ETH_TXN), both present."""
    out = set()
    for n in nets:
        last = n[-1:].upper()
        if last in _POLE and len(n) > 1 and any(
                m[:-1] == n[:-1] and m[-1:].upper() == _POLE[last]
                for m in nets):
            out.add(n)
    return out


def barrier_guard(bg, cp, on_net: list, best: dict, clamps: set
                  ) -> dict | None:
    """The nearest clamp pad, or two-pin C of at least BARRIER_SHUNT_MIN_F
    to ground, on the pin's line within BARRIER_GUARD_MM (along the tracks,
    else the straight line): {ref, by, mm, routed}."""
    from check_decoupling import parse_farads
    out = None
    for p in on_net:
        by = None
        if p.ref in clamps:
            by = "clamp"
        elif CAP_REF_RE.match(p.ref):
            two = bg.pads_of(ref=p.ref)
            if len(two) != 2 or not any(is_ground(q.net) for q in two
                                        if q.number != p.number):
                continue
            f = parse_farads(bg.footprints.get(p.ref, {}).get("value"))
            if f is None or not BARRIER_SHUNT_MIN_F <= f < 1.0:
                continue
            by = "shunt_c"
        if by is None:
            continue
        n = _pad_node(p)
        mm, routed = ((best[n][0], True) if n in best else
                      (math.dist(cp.copper_center, p.copper_center), False))
        if mm <= BARRIER_GUARD_MM and (out is None or mm < out["mm"]):
            out = {"ref": p.ref, "by": by, "mm": mm, "routed": routed}
    return out


def open_jumper(fp: dict, ref: str) -> bool:
    """A jumper that its footprint or Value marks open by default (G11),
    never one a board's name or a net suggests."""
    value, lib = fp.get("value") or "", fp.get("lib") or ""
    if not (JUMPER_RE.search(ref) or JUMPER_RE.search(value)
            or JUMPER_RE.search(lib)):
        return False
    marks = [t for t in (value, lib.split(":")[-1])
             if JUMPER_RE.search(t) or OPEN_RE.fullmatch(t.strip())]
    if any(SHUT_RE.search(t) for t in marks):
        return False
    return any(OPEN_RE.search(t) for t in marks)


def shut_jumper(fp: dict, ref: str) -> bool:
    """A jumper that its footprint or Value marks closed: Bridged, Closed or
    Shorted (G12, G11's marking test the other way round); never an open
    one, and never a part with no jumper marking."""
    value, lib = fp.get("value") or "", fp.get("lib") or ""
    if not (JUMPER_RE.search(ref) or JUMPER_RE.search(value)
            or JUMPER_RE.search(lib)):
        return False
    marks = [t for t in (value, lib.split(":")[-1])
             if JUMPER_RE.search(t) or SHUT_RE.fullmatch(t.strip())]
    return any(SHUT_RE.search(t) for t in marks)


SUPPLY_PIN_TYPES = ("power_in", "power_out")


def decoupled_across_jumper(bg, net: str, rails: set
                            ) -> tuple[str, bool, str, str] | None:
    """G12: decoupling one hop away, across a closed two-pin jumper onto a
    supply rail (by name, the rail classes, or a power_in / power_out pin
    on it): (C ref, at the floor, jumper ref, far net), or None. Only a
    jumper marked closed is crossed, never an open one, a resistor, a
    ferrite or a header, and only once."""
    for p in sorted(bg.pads_of(net), key=lambda q: (len(q.ref), q.ref)):
        fp = bg.footprints.get(p.ref) or {}
        two = bg.pads_of(ref=p.ref)
        if len(two) != 2 or not shut_jumper(fp, p.ref):
            continue
        far = next(q.net for q in two if q.number != p.number)
        if not far or far == net or is_ground(far):
            continue
        if not (is_power(_leaf(far)) or far in rails
                or any(q.pintype in SUPPLY_PIN_TYPES
                       for q in bg.pads_of(far))):
            continue
        dcap = decoupling_cap(bg, far)
        if dcap:
            return dcap[0], dcap[1], p.ref, far
    return None


def no_victim(bg, net: str, ref: str, not_victims: set) -> bool:
    """Whether a strike on `net` (entering at connector `ref`) only runs on
    to another connector or an LED, with no part it could damage. The line
    is walked across two-pin resistors, beads, inductors, fuses and LEDs
    (parts in series with it); the pads of connectors and test points are
    not victims, nor is ground. Any other part (an IC, a capacitor, a
    resistor network, a diode that is no LED) is one. A line that ends in a
    resistor to ground and reaches neither (a USB-C CC pull-down) is left
    judged. A solder jumper open by default ends the walk (G11): the
    strike stops at its open pad, as at a connector."""
    seen, todo, onward = {net}, [net], False
    while todo:
        n = todo.pop()
        for p in bg.pads_of(n):
            if p.ref == ref:
                continue
            if p.ref in not_victims:
                onward = True
                continue
            fp = bg.footprints.get(p.ref) or {}
            if open_jumper(fp, p.ref):
                onward = True
                continue
            led = (p.ref.upper().startswith("D")
                   and LED_RE.search(fp_text(fp)))
            two = (bg.pads_of(ref=p.ref)
                   if led or SERIES_REF_RE.match(p.ref) else [])
            if len(two) != 2:
                return False
            onward = onward or bool(led)
            for q in two:
                if (q.number != p.number and q.net and q.net not in seen
                        and not is_ground(q.net)):
                    seen.add(q.net)
                    todo.append(q.net)
    return onward


# Parts on a neighbour net that cannot be hurt by the volts coupled into it:
# connectors, test points, jumpers, buttons and two-pin passives (#1581 item 2).
PASSIVE_REF_RE = re.compile(r"^(R|C|L|FB|F|TP)\d", re.I)


# A button, slide or DIP switch by its ref. A load switch given such a ref is
# still a chip: a pin of it is named VIN, VDD, ON...
SWITCH_REF_RE = re.compile(r"^(SW|S|BTN|PB|KEY|DIP)\d", re.I)
SWITCH_IC_PIN_RE = re.compile(
    r"^(V(IN|OUT|CC|DD|S|BIAS)|IN|OUT|EN|ON|CT)\d*$", re.I)


def mechanical_switch(bg, ref: str) -> bool:
    """Whether `ref` is only contacts: a switch by its ref, and no pin of it
    named as a chip's supply or control."""
    return bool(SWITCH_REF_RE.match(ref)) and not any(
        SWITCH_IC_PIN_RE.match((p.pinfunction or "").strip())
        for p in bg.pads_of(ref=ref))


def past_switch(bg, ref: str, net: str) -> list[str]:
    """The nets a closed mechanical switch joins `net` to, ground and rails
    (a button that pulls a line low or high) left out; [] for any other part."""
    if not mechanical_switch(bg, ref):
        return []
    return sorted({q.net for q in bg.pads_of(ref=ref)
                   if q.net and q.net != net and not is_ground(q.net)
                   and not is_power(q.net)})


def _is_victim(bg, ref: str) -> bool:
    """Whether a part's pin could be hurt by coupled volts: not a connector,
    test point, jumper, button, passive or LED."""
    if (CONNECTOR_RE.match(ref) or JUMPER_RE.search(ref)
            or PASSIVE_REF_RE.match(ref) or mechanical_switch(bg, ref)):
        return False
    return not (ref.upper().startswith("D")
                and LED_RE.search(fp_text(bg.footprints.get(ref) or {})))


def reaches_ic(bg, net: str, skip: tuple = ()) -> bool | None:
    """Whether neighbour `net` reaches a part the coupled volts could hurt
    (an IC, a transistor, a diode that is no LED). The net is walked across
    two-pin series parts (R, FB, L, F) and closed switches onto other nets,
    never into ground; connectors, test points, jumpers, switches, passives
    and LEDs are not victims. A USB-C CC line that reaches only its 5.1k
    pull-down and the connector reaches none. None when the net has no pads
    (a bare track: judged). `skip`: nets the walk stays out of."""
    seen, todo, pads = {net, *skip}, [net], False
    while todo:
        n = todo.pop()
        for p in bg.pads_of(n):
            pads = True
            if _is_victim(bg, p.ref):
                return True
            if CONNECTOR_RE.match(p.ref) or JUMPER_RE.search(p.ref):
                continue
            for far in past_switch(bg, p.ref, n):
                if far not in seen:
                    seen.add(far)
                    todo.append(far)
            two = bg.pads_of(ref=p.ref)
            if SERIES_REF_RE.match(p.ref) and len(two) == 2:
                for q in two:
                    if (q.number != p.number and q.net and q.net not in seen
                            and not is_ground(q.net)):
                        seen.add(q.net)
                        todo.append(q.net)
    return False if pads else None


def _far_pad(bg, sp, net: str):
    """The other pad of two-pin part `sp`, when it leads to another
    net that is not ground; else None."""
    two = bg.pads_of(ref=sp.ref)
    if len(two) != 2:
        return None
    other = next((p for p in two if p.number != sp.number), None)
    if (other is None or not other.net or other.net == net
            or is_ground(other.net)):
        return None
    return other


# The least a pull-up is. A resistor that feeds something from a rail (an RC
# supply filter, a sense resistor, an inrush limiter) is far below it.
PULL_MIN_OHM = 1000.0


def pull_resistor(bg, ref: str) -> bool:
    """Whether `ref` is a resistor whose value reads as PULL_MIN_OHM or more.
    One with no value that reads is not."""
    from check_current import parse_ohms  # noqa: PLC0415
    if not RES_REF_RE.match(ref):
        return False
    ohm = parse_ohms((bg.footprints.get(ref) or {}).get("value") or "")
    return ohm is not None and ohm >= PULL_MIN_OHM


def blocking_diode(bg, sp, net: str):
    """The cathode pad of a two-pin D whose anode `sp` is on `net` (a
    series blocking diode, #1578), else None. The anode is the pad named
    A / anode; with no pin names, KiCad's diode pad order (1 K, 2 A)."""
    if not DIODE_REF_RE.match(sp.ref):
        return None
    other = _far_pad(bg, sp, net)
    if other is None:
        return None
    fn = (sp.pinfunction or "").strip().upper()
    if fn:
        anode = fn in ("A", "ANODE", "+")
    else:
        anode = str(sp.number) == "2" and str(other.number) == "1"
    return other if anode else None


def is_clamp(fp: dict, extra: set, ref: str) -> bool:
    if ref in extra:
        return True
    text = " ".join([fp.get("value") or "", fp.get("lib") or ""] +
                    [str(v) for v in (fp.get("props") or {}).values()])
    return bool(CLAMP_RE.search(text))


def two_way_diode(bg, ref: str) -> dict | None:
    """A two-pin D part read as a two-way TVS (G10): {"to_ground", "a1a2",
    "tvs", "by"}, or None when it is no two-pin diode or shows neither A1/A2
    pins nor a bidirectional-TVS listing. `tvs` is what proves it a TVS:
    the A1/A2 pins with a voltage in the Value, or the listing."""
    if not ref.upper().startswith("D"):
        return None
    two = bg.pads_of(ref=ref)
    if len(two) != 2:
        return None
    fp = bg.footprints.get(ref) or {}
    pins = {m.group(1) for m in (TWO_WAY_PIN_RE.match(p.pinfunction or "")
                                 for p in two) if m}
    a1a2 = pins == {"1", "2"}
    listing = " ".join(str(v) for v in (fp.get("props") or {}).values())
    by = None
    if a1a2 and VOLT_VALUE_RE.search(fp.get("value") or ""):
        by = "A1/A2 pins and a voltage in the Value"
    elif BIDIR_TVS_RE.search(listing):
        by = "the part listing says bidirectional TVS"
    if not a1a2 and not by:
        return None
    return {"to_ground": sum(is_ground(p.net) for p in two) == 1,
            "a1a2": a1a2, "tvs": by is not None, "by": by}


# ----------------------------------------------------------- the net graph

class NetGraph:
    """A net's routed copper as a graph: nodes are pads ("p", ref, num),
    track ends ("t", i, end) and vias ("v", i); edges are segments (their
    length) and zero-length joins where copper touches."""

    def __init__(self, bg, net: str):
        self.adj: dict = {}
        self.pos: dict = {}
        tracks = bg.tracks_of(net)
        self.tracks = tracks
        vias = bg.vias_of(net)
        pads = bg.pads_of(net)
        ends = []
        for i, t in enumerate(tracks):
            a, b = t.shape.coords[0], t.shape.coords[-1]
            na, nb = ("t", i, 0), ("t", i, 1)
            self.pos[na], self.pos[nb] = a, b
            self._edge(na, nb, t.length)
            ends += [(na, a, t.layer, t.width), (nb, b, t.layer, t.width)]
        for j, v in enumerate(vias):
            self.pos[("v", j)] = v.at
            self.adj.setdefault(("v", j), [])
        for p in pads:
            n = ("p", p.ref, p.number)
            self.pos[n] = p.copper_center
            self.adj.setdefault(n, [])
        for k, (na, a, la, wa) in enumerate(ends):
            for nb, b, lb, wb in ends[k + 1:]:
                if la == lb and math.dist(a, b) <= (wa + wb) / 2 + JOIN_MM \
                        and na[1] != nb[1]:
                    self._edge(na, nb, math.dist(a, b))
            for j, v in enumerate(vias):
                if v.spans(la) and math.dist(a, v.at) <= v.diameter / 2 + JOIN_MM:
                    self._edge(na, ("v", j), 0.0)
            for p in pads:
                if p.on(la) and p.poly.buffer(JOIN_MM).contains(Point(a)):
                    self._edge(na, ("p", p.ref, p.number), 0.0)
        for j, v in enumerate(vias):
            for p in pads:
                if any(p.on(l) for l in v.layers) and \
                        p.poly.buffer(JOIN_MM).contains(Point(v.at)):
                    self._edge(("v", j), ("p", p.ref, p.number), 0.0)

    def _edge(self, a, b, w):
        self.adj.setdefault(a, []).append((b, w))
        self.adj.setdefault(b, []).append((a, w))

    def paths_from(self, src):
        """Dijkstra: node -> (distance, previous node)."""
        best = {src: (0.0, None)}
        heap = [(0.0, 0, src)]
        tie = 0
        while heap:
            d, _, n = heapq.heappop(heap)
            if d > best[n][0]:
                continue
            for m, w in self.adj.get(n, []):
                nd = d + w
                if m not in best or nd < best[m][0] - 1e-12:
                    best[m] = (nd, n)
                    tie += 1
                    heapq.heappush(heap, (nd, tie, m))
        return best

    @staticmethod
    def walk(best, dst) -> list:
        out, n = [], dst
        while n is not None:
            out.append(n)
            n = best[n][1]
        return out[::-1]


def _pad_node(p) -> tuple:
    return ("p", p.ref, p.number)


def _line_to(bg, graph, best, src_pad, dst_pad) -> dict:
    """Routed distance, path and via count from src_pad to dst_pad (straight
    line when the net doesn't connect them by track)."""
    dst = _pad_node(dst_pad)
    if dst in best:
        path = NetGraph.walk(best, dst)
        return {"mm": best[dst][0], "routed": True, "path": path,
                "vias": sum(1 for n in path if n[0] == "v")}
    return {"mm": math.dist(src_pad.copper_center, dst_pad.copper_center),
            "routed": False, "path": [], "vias": 0}


def ground_reach(bg, pad) -> float | None:
    """Pad edge to the nearest ground via or through ground pad (mm)."""
    cands = [v.poly for v in bg.vias_of() if is_ground(v.net)]
    cands += [p.poly for p in bg.pads_of() if is_ground(p.net)
              and p.drill is not None and p.ref != pad.ref]
    if not cands:
        return None
    return min(pad.poly.distance(c) for c in cands)


# ------------------------------------------------------------ the corridor

def _z(stack, layer: str) -> float:
    return stack.height_between(stack.copper_layers[0], layer)


def _pieces(track) -> list:
    """(p0, p1) straight pieces of a track's centreline (arcs are polylines)."""
    c = list(track.shape.coords)
    return [(c[i], c[i + 1]) for i in range(len(c) - 1)
            if math.dist(c[i], c[i + 1]) > 1e-6]


def stretch_tracks(graph, path) -> list:
    """The net's tracks the connector-to-clamp path runs along."""
    out, seen = [], set()
    for a, b in zip(path, path[1:]):
        if a[0] == b[0] == "t" and a[1] == b[1] and a[1] not in seen:
            seen.add(a[1])
            out.append(graph.tracks[a[1]])
    return out


def ground_plane(bg, layer: str, pt) -> str | None:
    """The nearest other copper layer whose ground fill covers pt."""
    st = bg.stackup
    i = st.index(layer)
    order = sorted((l for l in st.copper_layers if l != layer),
                   key=lambda l: abs(st.index(l) - i))
    P = Point(pt)
    for l in order:
        for z in bg.zones_of(layer=l):
            if is_ground(z.net) and z.fill_on(l).covers(P):
                return l
    return None


def pair_mutual(p0, p1, layer_a, w_a, q0, q1, layer_v, w_v, stack,
                plane) -> tuple[float, float, float] | None:
    """(M H, parallel mm, lateral gap mm) of victim piece q on aggressor
    piece p, or None when they are not parallel enough."""
    ux, uy = p1[0] - p0[0], p1[1] - p0[1]
    la = math.hypot(ux, uy)
    ux, uy = ux / la, uy / la
    vx, vy = q1[0] - q0[0], q1[1] - q0[1]
    lv = math.hypot(vx, vy)
    cos = (ux * vx + uy * vy) / lv
    if abs(cos) < PARALLEL_COS:
        return None
    b1 = (q0[0] - p0[0]) * ux + (q0[1] - p0[1]) * uy
    b2 = (q1[0] - p0[0]) * ux + (q1[1] - p0[1]) * uy
    mx, my = (q0[0] + q1[0]) / 2 - p0[0], (q0[1] + q1[1]) / 2 - p0[1]
    lat = abs(mx * uy - my * ux)
    overlap = max(0.0, min(la, max(b1, b2)) - max(0.0, min(b1, b2)))
    if overlap <= 0:
        return None
    za, zv = _z(stack, layer_a), _z(stack, layer_v)
    t = stack.copper_thickness.get(layer_a, 0.035)
    w = (w_a + w_v) / 2
    d = emsolve.rect_gmd(w, t, lat, za - zv, n=4) if lat < 5 * w + 1 else \
        math.hypot(lat, za - zv)
    lo, hi = sorted((b1, b2))
    m = emsolve.filament_mutual(0.0, la, lo, hi, d)
    if plane is not None:   # the strike returns in the plane: its image
        zp = _z(stack, plane)
        m -= emsolve.filament_mutual(0.0, la, lo, hi,
                                     math.hypot(lat, 2 * zp - za - zv))
    # summed as magnitudes: a net's pieces are drawn in either direction, so
    # the sign of cos says nothing about its current (an upper bound)
    return abs(cos) * max(m, 0.0), overlap, lat


def corridor_width(length_mm: float, h: float | None,
                   didt: float, volts: float) -> float:
    """Lateral gap (mm) at which a track running the whole stretch beside it
    picks up `volts` (bisection), within [CORRIDOR_MIN_MM, CORRIDOR_MAX_MM]."""
    if length_mm <= 0:
        return CORRIDOR_MIN_MM

    def v(d):
        m = emsolve.filament_mutual(0, length_mm, 0, length_mm, d)
        if h is not None:
            m -= emsolve.filament_mutual(0, length_mm, 0, length_mm,
                                         math.hypot(d, 2 * h))
        return m * didt
    lo, hi = CORRIDOR_MIN_MM, CORRIDOR_MAX_MM
    if v(hi) >= volts:
        return hi
    if v(lo) <= volts:
        return lo
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if v(mid) > volts else (lo, mid)
    return hi


def rated_pins(bg, parts_dir: Path | None, nets: set) -> dict:
    """net -> (lowest numeric abs max of the ICs' pins on it, where from)."""
    import sim_board
    import sim_inrush
    comps = {}
    for p in bg.pads_of():
        if p.net in nets:
            props = bg.footprints.get(p.ref, {}).get("props") or {}
            ref = comps.setdefault(p.ref, {
                "ref": p.ref, "pins": {},
                "value": bg.footprints.get(p.ref, {}).get("value") or "",
                "lcsc": props.get("LCSC") or props.get("LCSC Part") or "",
                "kind": (re.match(r"[A-Za-z]*", p.ref).group(0)).upper()})
            ref["pins"][p.number] = {
                "net": p.net, "fn": sim_board.norm_fn(p.pinfunction, p.number)}
    parts = parts_rows(parts_dir)
    rated, _ = sim_inrush.pin_abs_max({"comps": comps}, parts, parts_dir, nets,
                                      library=True)
    out: dict = {}
    for r in rated:
        if r["net"] not in out or r["max_v"] < out[r["net"]][0]:
            out[r["net"]] = (r["max_v"], f"{r['ref']} pin {r['pin']}: {r['source']}")
    return out


def victim_limit(cfg: dict, net: str, rated: dict) -> tuple[float, str]:
    vm = cfg.get("victim_abs_max_v")
    if isinstance(vm, (int, float)):
        return float(vm), "constraints esd.victim_abs_max_v"
    if isinstance(vm, dict):
        for pat, v in vm.items():
            if fnmatch.fnmatchcase(net, pat):
                return float(v), f"constraints esd.victim_abs_max_v[{pat}]"
    if net in rated:
        return rated[net]
    return VICTIM_ABS_MAX_V, "default (judgement: VDD + 0.3 of 3.3 V CMOS)"


def victim_pads(bg, net: str) -> list:
    """The pads on `net` that stand for a part the coupled volts could hurt:
    the part's own pin, or the near pad of a series part or a switch that
    leads to one."""
    out = []
    for p in bg.pads_of(net):
        if _is_victim(bg, p.ref) or any(
                reaches_ic(bg, far, (net,))
                for far in past_switch(bg, p.ref, net)):
            out.append(p)
        elif SERIES_REF_RE.match(p.ref) and not CONNECTOR_RE.match(p.ref) \
                and not JUMPER_RE.search(p.ref):
            two = bg.pads_of(ref=p.ref)
            if len(two) == 2 and any(
                    q.number != p.number and q.net and q.net != net
                    and not is_ground(q.net)
                    and reaches_ic(bg, q.net, (net,)) for q in two):
                out.append(p)
    return out


def shunt_caps(bg, net: str) -> list[tuple]:
    """[(pad on net, ground pad, farads)] of the fitted two-pad capacitors
    from `net` to ground with a value that reads."""
    from check_decoupling import parse_farads  # noqa: PLC0415
    out = []
    for p in bg.pads_of(net):
        fp = bg.footprints.get(p.ref) or {}
        two = bg.pads_of(ref=p.ref)
        if (not CAP_REF_RE.match(p.ref) or len(two) != 2
                or "dnp" in (fp.get("attrs") or ())):
            continue
        g = two[1] if two[0].number == p.number else two[0]
        c = parse_farads(fp.get("value"))
        if is_ground(g.net) and c and c < 1.0:
            out.append((p, g, c))
    return out


def lc_peak(v: float, l_line: float, l_sh: float, c: float,
            t: float = RISE_S) -> float:
    """Peak volts across l_sh + c when a pulse of v volts and t seconds
    drives l_line + l_sh + c in series, all at rest, with no loss.
    During the pulse v (1 - (1 - k) cos wt), k = l_sh / (l_line + l_sh);
    after it the ringing (1 - k) 2 v sin(wt/2)."""
    l = l_line + l_sh
    k, wt = l_sh / l, t / math.sqrt(l * c)
    during = 1 - (1 - k) * math.cos(min(wt, math.pi))
    after = 2 * (1 - k) * math.sin(min(wt / 2, math.pi / 2))
    return v * max(during, after)


def worst_lc_peak(v: float, l_min: float, l_sh: float, c: float) -> float:
    """lc_peak at the worst line inductance from l_min up (it is not
    monotone: the ringing peaks where the line matches 2 l_sh)."""
    return max(lc_peak(v, l_min * 10 ** (i / 40), l_sh, c)
               for i in range(161))


def _line_nh(length: float, w: float, t: float, h: float | None) -> float:
    """Loop inductance (nH) of a track over its plane at height h (by its
    image), or its partial inductance with no plane."""
    l = emsolve.bar_partial_inductance(length, w, t)
    if h:
        l -= emsolve.filament_mutual(0.0, length, 0.0, length, 2 * h)
    return max(l * 1e9, 1e-3)


def _path_tracks(path: list) -> set:
    """Indices of the tracks a graph path runs along end to end."""
    return {a[1] for a, b in zip(path, path[1:])
            if a[0] == b[0] == "t" and a[1] == b[1]}


def terminated(bg, net: str, m_by_track: dict, didt: float,
               bias_v: float) -> dict | None:
    """The volts at the worst victim pin of `net` with the capacitors to
    ground counted: {ref, farads, c_eff_f, pin, mm, shunt_nh, line_nh, v}.
    None when some pin has none within TERM_MM, or no pin is known.
    m_by_track: {id(track): M in H} of the coupled pieces."""
    import pdnlib  # noqa: PLC0415
    pins, caps = victim_pads(bg, net), shunt_caps(bg, net)
    if not pins or not caps:
        return None
    graph, st = NetGraph(bg, net), bg.stackup
    coupled = {i: m_by_track[id(t)] for i, t in enumerate(graph.tracks)
               if id(t) in m_by_track}
    total = sum(m_by_track.values())
    seen_from = []
    for pad, gpad, c in caps:
        reach = ground_reach(bg, gpad)
        if reach is None:
            continue
        fp = bg.footprints.get(pad.ref) or {}
        props = fp.get("props") or {}
        part = pdnlib.cap_from_part(
            pad.ref, str(fp.get("value") or ""), c, bias_v,
            footprint=fp.get("lib") or "",
            mpn=str(props.get("MPN") or props.get("Part") or ""))
        seen_from.append((pad, c, reach, part,
                          graph.paths_from(_pad_node(pad))))
    worst = None
    for pin in pins:
        best_cap = None
        for pad, c, reach, part, best in seen_from:
            node = _pad_node(pin)
            if node not in best or best[node][0] > TERM_MM:
                continue
            path = NetGraph.walk(best, node)
            between = _path_tracks(path)
            lines, held = [], 0.0
            for i, m in coupled.items():
                ends = [("t", i, 0), ("t", i, 1)]
                if i in between or any(e not in best for e in ends):
                    continue
                held += m
                # on to the nearest pad beyond, else the track's far end
                far = [best[n][0] for n in best if n[0] == "p"
                       and i in _path_tracks(NetGraph.walk(best, n))]
                t = graph.tracks[i]
                mm = max(min(far) if far else max(best[e][0] for e in ends),
                         t.length)
                pt = t.shape.interpolate(0.5, normalized=True).coords[0]
                plane = ground_plane(bg, t.layer, pt)
                h = st.height_between(t.layer, plane) if plane else None
                lines.append(_line_nh(
                    mm, t.width, st.copper_thickness.get(t.layer, 0.035), h))
            vias = sum(1 for n in path if n[0] == "v") + 1
            l_sh = (best[node][0] + reach) * NH_PER_MM + vias * NH_PER_VIA \
                + part.esl_h * 1e9
            v = (total - held) * didt
            if lines:
                v += worst_lc_peak(held * didt, min(lines) * 1e-9,
                                   l_sh * 1e-9, part.c_f)
            if best_cap is None or v < best_cap["v"]:
                best_cap = {
                    "ref": pad.ref, "farads": c, "c_eff_f": part.c_f,
                    "pin": f"{pin.ref}.{pin.number}",
                    "mm": checklib.rnd(best[node][0], 2),
                    "shunt_nh": checklib.rnd(l_sh, 2),
                    "line_nh": checklib.rnd(min(lines), 2) if lines else None,
                    "v": v}
        if best_cap is None:
            return None
        if worst is None or best_cap["v"] > worst["v"]:
            worst = best_cap
    worst["v"] = checklib.rnd(worst["v"], 1)
    return worst


def corridor(bg, cfg: dict, net: str, stretch: list, didt: float,
             clamped_nets: set, parts_dir: Path | None
             ) -> tuple[dict, list[dict]]:
    """Facts for one connector-to-clamp stretch and its neighbours
    [{net, layer, parallel_mm, gap_mm, m_nh, v, limit_v, judged}]."""
    st = bg.stackup
    length = sum(t.length for t in stretch)
    longest = max(stretch, key=lambda t: t.length)
    mid = longest.shape.interpolate(0.5, normalized=True).coords[0]
    plane0 = ground_plane(bg, longest.layer, mid)
    h0 = st.height_between(longest.layer, plane0) if plane0 else None
    if cfg.get("corridor_mm") is not None:
        width, src = float(cfg["corridor_mm"]), "constraints esd.corridor_mm"
    else:
        width = corridor_width(length, h0, didt,
                               float(cfg.get("corridor_v", CORRIDOR_V)))
        src = ("judgement: the gap where a full-length neighbour picks up "
               f"{float(cfg.get('corridor_v', CORRIDOR_V)):g} V")
    fact = {"stretch_mm": checklib.rnd(length, 2),
            "layers": sorted({t.layer for t in stretch}),
            "plane": plane0, "plane_h_mm": None if h0 is None else
            checklib.rnd(h0, 3),
            "model": "loop_over_plane" if plane0 else "partial_free_space",
            "corridor_mm": checklib.rnd(width, 2), "corridor_source": src}
    by_net: dict = {}
    for t in stretch:
        near = [t.layer] + [l for l in st.adjacent(t.layer) if l]
        tm = t.shape.interpolate(0.5, normalized=True).coords[0]
        plane = ground_plane(bg, t.layer, tm)
        zone = t.shape.buffer(width + t.width / 2)
        for l in near:
            for v in bg.tracks_of(layer=l):
                if (not v.net or v.net == net or is_ground(v.net)
                        or not zone.intersects(v.shape)):
                    continue
                vpart = v.shape.intersection(zone)
                for p0, p1 in _pieces(t):
                    for g in getattr(vpart, "geoms", [vpart]):
                        if g.geom_type != "LineString" or g.length < 1e-6:
                            continue
                        c = list(g.coords)
                        for q0, q1 in zip(c, c[1:]):
                            if math.dist(q0, q1) < 1e-6:
                                continue
                            r = pair_mutual(p0, p1, t.layer, t.width, q0, q1,
                                            l, v.width, st, plane)
                            if r is None:
                                continue
                            m, par, lat = r
                            e = by_net.setdefault(v.net, {
                                "net": v.net, "layers": set(), "m": 0.0,
                                "parallel_mm": 0.0, "gap_mm": math.inf,
                                "at": q0, "by_track": {}})
                            e["layers"].add(l)
                            e["m"] += m
                            e["by_track"][id(v)] = \
                                e["by_track"].get(id(v), 0.0) + m
                            e["parallel_mm"] += par
                            gap = max(lat - (t.width + v.width) / 2, 0.0) \
                                if l == t.layer else lat
                            if gap < e["gap_mm"]:
                                e["gap_mm"], e["at"] = gap, q0
    out = []
    rated = rated_pins(bg, parts_dir, set(by_net)) if by_net else {}
    for n, e in sorted(by_net.items()):
        m = abs(e["m"])
        lim, lsrc = victim_limit(cfg, n, rated)
        no_ic = (not (n in clamped_nets or is_power(n))
                 and reaches_ic(bg, n) is False)
        judged = not (n in clamped_nets or is_power(n) or no_ic)
        out.append({"net": n, "layers": sorted(e["layers"]),
                    "parallel_mm": checklib.rnd(e["parallel_mm"], 2),
                    "gap_mm": checklib.rnd(e["gap_mm"], 3),
                    "m_nh": checklib.rnd(m * 1e9, 3),
                    "v": checklib.rnd(m * didt, 1), "limit_v": lim,
                    "limit_source": lsrc, "judged": judged,
                    "why_not": None if judged else
                    ("clamped connector line" if n in clamped_nets
                     else "power rail (decoupled)" if is_power(n)
                     else "reaches no IC pin"),
                    "_at": e["at"]})
        if judged and out[-1]["v"] > lim:
            out[-1]["terminated"] = terminated(bg, n, e["by_track"], didt,
                                               lim)
    return fact, out


# ------------------------------------------------- the clamps' ratings (#310)

# A clamp's capacitance against its interface's per-line budget (pF):
#   usb_fs   50: NXP AN11392 2.6, reference/interfaces/usb-fs.json
#   usb_hs   4: TI SLVAF82 (emc-thermal ESD-10), "< 4 pF"
#   usb_ss5  0.5, usb_ss10 0.3: TI SLVAF82
#   usb_cc   600: USB PD 5.8.6 cReceiver max, via onsemi AN-5086
#            (reference/interfaces/usbc-pd-sink.md)
# HDMI, Ethernet, RF and the rest: no cited per-line limit, not judged.
CAP_BUDGET_PF = {"usb_fs": 50.0, "usb_hs": 4.0, "usb_ss5": 0.5,
                 "usb_ss10": 0.3, "usb_cc": 600.0}
CAP_SOURCE = {"usb_fs": "NXP AN11392 2.6", "usb_hs": "TI SLVAF82",
              "usb_ss5": "TI SLVAF82", "usb_ss10": "TI SLVAF82",
              "usb_cc": "USB PD 5.8.6 cReceiver"}
INTERFACES = set(CAP_BUDGET_PF) | {"none"}
USB_DATA_V = 3.6     # USB 2.0 Table 7-7: VOH max 3.6 V on D+/D-
# USB 2.0 Table 7-7: VBUS at a port is 4.75-5.25 V; with no PD contract the
# clamp must stand off the maximum, not the 5 V nominal (#1587). A PD
# contract: pd_source.contract_v
VBUS_V = 5.25
PAIR_TOL = 0.10      # USB 2.0 7.1.6.1: D+/D- capacitance matched within 10 %
ESD_CLAMPS_YAML = HERE.parent / "reference" / "esd_clamps.yaml"
# the line's leaf name (after the last '/'), fullmatch; group pol = the
# polarity mark a D+/D- pair differs by
_USB_D_RES = [re.compile(p, re.I) for p in (
    r"D(?P<pol>[+-])", r"D_?(?P<pol>[PN])", r"D(?P<pol>M)",
    r"(?:\w*[_-])?USB\w*?[_-]?D(?P<pol>[+-])(?:_[IO])?",
    r"(?:\w*[_-])?USB\w*?[_-]?D_?(?P<pol>[PNM])(?:_[IO])?",
    r"(?:\w*[_-])?USB\d?[_-]?(?P<pol>[PN])",
    r"D_?USB\d?_?(?P<pol>[PN])")]
_CC_RE = re.compile(r"(?:\w*[_-])?CC[12]", re.I)
_SS_RE = re.compile(r"\w*SS_?(?:TX|RX)\w*", re.I)
_RAIL_V_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)V(\d+)?(?!\d)", re.I)
_LCSC_RE = re.compile(r"C\d{2,}")


# #1659: a header its footprint name clears as internal is still judged,
# as one warning, up to this many pins. The headers with signal pins straight
# on an IC on the 42 boards measured were 3-10 pins (cables, breakouts) or
# 16-40 (board-to-board and module sockets).
HEADER_MAX_PINS = 10
_DEBUG_LINE = re.compile(
    r"^(SW_?(CLK|DIO|O|IO|DCLK|DAT)|SWD_?\w*|JTAG_?\w*|J?T(CK|MS|DI|DO|RST)N?|"
    r"N?_?(RST|RESET)_?[NB]?|MCLR|BOOT\d?|UPDI|PGE?[CD]|TRACE\w*)$")
# a module's own enable (ESP32 EN) sits on its programming header beside BOOT
_ENABLE_LINE = re.compile(r"^(EN|CHIP_?(PU|EN))$")
_UART_LINE = re.compile(r"^\w*?(UART|USART|DBG|DEBUG)?\d*_?(TXD?|RXD?)\d?$")


def _debug_name(net: str) -> str:
    return re.sub(r"[~{}/+\-. ]", "", _leaf(net)).upper()


def debug_only(nets) -> bool:
    """NETS are a programming header's: SWD / JTAG / reset / boot lines, with
    or without a UART and an enable beside them."""
    names = [_debug_name(n) for n in nets]
    return any(_DEBUG_LINE.match(n) for n in names) and all(
        _DEBUG_LINE.match(n) or _UART_LINE.match(n) or _ENABLE_LINE.match(n)
        for n in names)


def header_lines(bg, ref: str, exempt: set, rails: set, clamps: set,
                 graph) -> dict | None:
    """The signal pins of internal-looking header REF that sit straight on
    an IC pin: {pins, unclamped: [(pad, net, ic)], clamped: [net]} or
    {why: the reason it is not judged}; None with no such pin."""
    pads = list(bg.pads_of(ref=ref))
    seen, bare, clamped = set(), [], []
    for cp in pads:
        net = cp.net
        if (not net or net in seen or is_ground(net) or net in exempt
                or "unconnected" in net.lower() or is_power(net)
                or is_power(_leaf(net)) or net in rails):
            continue
        seen.add(net)
        on_net = [p for p in bg.pads_of(net) if p.ref != ref]
        ics = sorted({p.ref for p in on_net if IC_REF_RE.match(p.ref)
                      and p.ref not in clamps})
        if not ics:
            continue
        if any(p.ref in clamps for p in on_net) or shunt_cap(
                bg, cp, on_net, graph(net).paths_from(_pad_node(cp))):
            clamped.append(net)
        else:
            bare.append((cp, net, ics[0]))
    if not bare and not clamped:
        return None
    if debug_only([b[1] for b in bare] + clamped):
        return {"why": "programming header"}
    pins = len({p.number for p in pads if p.number})
    if pins > HEADER_MAX_PINS:
        return {"why": f"{pins} pins, read as board-to-board (over "
                       f"{HEADER_MAX_PINS})"}
    return {"pins": pins, "unclamped": bare, "clamped": clamped}


def load_esd_clamps(path: Path = ESD_CLAMPS_YAML) -> list[dict]:
    import yaml
    rows = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(
        "parts") or []
    return [{**r, "_m": re.compile(r["match"], re.I)} for r in rows]


def _leaf(net: str) -> str:
    return net.rsplit("/", 1)[-1]


def usb_data_pol(net: str) -> tuple[str, str] | None:
    """(pair key, polarity) for a USB D+/D- line by its name, else None."""
    leaf = _leaf(net)
    for rx in _USB_D_RES:
        m = rx.fullmatch(leaf)
        if m:
            g = "pol"
            s, e = m.span(g)
            pol = m.group(g).upper()
            return (net[:len(net) - len(leaf)] + leaf[:s] + "*" + leaf[e:],
                    "P" if pol in "+P" else "N")
    return None


def line_interface(net: str, power: bool, cfg: dict) -> tuple[str | None, str]:
    """(interface, where it came from): constraints esd.interfaces
    {glob: kind} first, else the net's name. None: no budget known."""
    for glob, kind in (cfg.get("interfaces") or {}).items():
        if fnmatch.fnmatchcase(net, glob) or fnmatch.fnmatchcase(_leaf(net), glob):
            if kind not in INTERFACES:
                return None, (f"esd.interfaces {glob}: {kind!r} is not one of "
                              f"{', '.join(sorted(INTERFACES))}")
            return (None if kind == "none" else kind), f"esd.interfaces {glob}"
    if power:
        return None, "power rail"
    if usb_data_pol(net):
        return "usb_fs", "name (USB D+/D-; full speed assumed, esd.interfaces sets usb_hs)"
    if _CC_RE.fullmatch(_leaf(net)):
        return "usb_cc", "name (USB-C CC)"
    if _SS_RE.fullmatch(_leaf(net)):
        return "usb_ss5", "name (USB SuperSpeed, 5 Gbps assumed)"
    return None, "no interface known by name (esd.interfaces sets one)"


def working_v(net: str, power: bool, iface: str | None, cfg: dict,
              constraints: dict) -> tuple[float | None, str]:
    lv = cfg.get("line_v")
    if isinstance(lv, (int, float)) and not isinstance(lv, bool):
        return float(lv), "esd.line_v"
    if isinstance(lv, dict):
        for glob, v in lv.items():
            if fnmatch.fnmatchcase(net, glob) or fnmatch.fnmatchcase(_leaf(net), glob):
                return float(v), f"esd.line_v {glob}"
    if iface in ("usb_fs", "usb_hs"):
        return USB_DATA_V, "USB 2.0 Table 7-7 VOH max"
    if not power:
        return None, "not a power rail or a USB 2.0 data line (esd.line_v sets one)"
    if re.search(r"VBUS", net, re.I):
        pd = (constraints.get("pd_source") or {}).get("contract_v")
        if pd:
            return float(pd), "pd_source.contract_v"
        return VBUS_V, ("USB 2.0 Table 7-7 VBUS max, no PD contract "
                        "(a PD contract: pd_source.contract_v)")
    m = _RAIL_V_RE.search(_leaf(net))
    if m:
        v = float(m.group(1)) + (float("0." + m.group(2)) if m.group(2) else 0.0)
        return v, "the rail's name"
    return None, "no voltage in the rail's name (esd.line_v sets one)"


def bipolar_v(net: str, cfg: dict) -> tuple[float | None, str | None]:
    """The peak a line marked bipolar swings to on each side of ground:
    constraints esd.bipolar_v (a number, or {net glob: peak V}), else None."""
    bv = cfg.get("bipolar_v")
    if isinstance(bv, (int, float)) and not isinstance(bv, bool):
        return float(bv), "esd.bipolar_v"
    if isinstance(bv, dict):
        for glob, v in bv.items():
            if fnmatch.fnmatchcase(net, glob) or fnmatch.fnmatchcase(_leaf(net), glob):
                return float(v), f"esd.bipolar_v {glob}"
    return None, None


def clamp_row(fp: dict, rows: list[dict]) -> dict | None:
    """An LCSC row for the part's LCSC code first, else a maker row (no
    lcsc) matching its value or MPN."""
    props = fp.get("props") or {}
    lcsc = next((str(v).strip() for k, v in props.items()
                 if re.search(r"lcsc|jlc", k, re.I)
                 and _LCSC_RE.fullmatch(str(v).strip())), None)
    text = " ".join([fp.get("value") or ""] + [
        str(v) for k, v in props.items() if not k.startswith("ki_")])
    for r in rows:
        if r.get("lcsc") and lcsc and str(r["lcsc"]) == lcsc and r["_m"].search(text):
            return r
    for r in rows:
        if not r.get("lcsc") and r["_m"].search(text):
            return r
    return None


def _rate_bipolar(bg, fact, r, row, vrwm, vfrom, cfg, at) -> list:
    """A line marked bipolar against the clamp's polarity (the row's, from
    its datasheet): r["bipolar_check"] pass / fail / not_judged, or None on
    a line not marked bipolar."""
    bv, bfrom = bipolar_v(fact["net"], cfg)
    r["bipolar_v"], r["bipolar_v_from"] = bv, bfrom
    r["polarity"] = row.get("polarity") if row else None
    if bv is None:
        r["bipolar_check"] = None
        return []
    ref, net = fact["clamp"], fact["net"]
    gnd = sorted({p.net for p in bg.pads_of(ref=ref) if is_ground(p.net)})
    r["ground_pins_on"] = gnd
    pol = r["polarity"]
    if not row:
        r["bipolar_check"] = "not_judged"
        return []
    if pol not in ("uni", "bi"):
        r["bipolar_check"] = "not_judged"
        r["why_not"].append("bipolar: the row gives no polarity")
        return []
    head = (f"{fact['connector']} pin {fact['pin']} ({net}): the clamp {ref} "
            f"({r['part']})")
    if pol == "bi":
        if vrwm is None:
            r["bipolar_check"] = "not_judged"
            r["why_not"].append("bipolar: the row gives no stand-off voltage")
            return []
        r["bipolar_check"] = "fail" if vrwm < bv else "pass"
        if vrwm >= bv:
            return []
        return [checklib.violation(
            SCRIPT, "error", at(fact), None, net, [fact["connector"], ref],
            f"{head} is two-way but stands off only {vrwm:g} V ({vfrom}) on "
            f"a line that swings to +/-{bv:g} V ({bfrom}): it conducts on "
            "both peaks; use a clamp whose VRWM is at least the peak",
            SOURCE, kind="esd_clamp_bipolar", polarity=pol, vrwm=vrwm,
            bipolar_v=bv, bipolar_v_from=bfrom)]
    if not gnd:
        r["bipolar_check"] = "not_judged"
        r["why_not"].append(
            "bipolar: no pin of the one-way clamp is on ground, so it clamps "
            "only line to line (diodes and Zener in series): not judged")
        return []
    vf = row.get("vf")
    if vf is None:
        r["bipolar_check"] = "not_judged"
        r["why_not"].append("bipolar: the row gives no forward drop (vf)")
        return []
    vf = float(vf)
    r["vf"] = vf
    r["bipolar_check"] = "fail" if bv > vf else "pass"
    if bv <= vf:
        return []
    return [checklib.violation(
        SCRIPT, "error", at(fact), None, net, [fact["connector"], ref],
        f"{head} is one-way with its ground pin on {', '.join(gnd)}, and the "
        f"line swings to -{bv:g} V ({bfrom}), past the clamp's {vf:g} V "
        f"forward drop (esd_clamps.yaml, {row.get('vf_kind', 'vf')}): its "
        "ground-side diode conducts every negative half-cycle and clips the "
        "signal; use a two-way clamp rated for the peak, or clamp line to "
        "line with its ground pin left off ground", SOURCE,
        kind="esd_clamp_bipolar", polarity=pol, vf=vf, bipolar_v=bv,
        bipolar_v_from=bfrom, ground_pins_on=gnd)]


def rate_clamps(bg, lines: list, cfg: dict, constraints: dict,
                rows: list[dict]) -> list:
    """Capacitance against the interface's budget, VRWM against the line's
    working voltage, and D+/D- clamps matched; a fact on every line."""
    fps = bg.footprints
    viols = []

    def at(fact):
        cp = next((p for p in bg.pads_of(ref=fact["connector"])
                   if p.number == fact["pin"]), None)
        return cp.copper_center if cp else (0.0, 0.0)

    pairs: dict = {}
    for fact in lines:
        ref = fact.get("clamp")
        if not ref:
            continue
        fp = fps.get(ref, {})
        row = clamp_row(fp, rows)
        net, power = fact["net"], fact["power"]
        iface, ifrom = line_interface(net, power, cfg)
        wv, wfrom = working_v(net, power, iface, cfg, constraints)
        r = {"part": (fp.get("value") or ""), "row": row["source"] if row else None,
             "interface": iface, "interface_from": ifrom, "budget_pf": None,
             "cap_pf": None, "cap_kind": None, "vrwm": None, "vrwm_from": None,
             "working_v": wv, "working_v_from": wfrom, "why_not": []}
        fact["rating"] = r
        vrwm, vfrom = (row.get("vrwm"), f"esd_clamps.yaml ({row.get('vrwm_kind', 'vrwm')})") \
            if row and row.get("vrwm") is not None else (None, None)
        if vrwm is None and power:
            from surgelib import family_clamp
            text = " ".join([fp.get("value") or ""] + [
                str(v) for v in (fp.get("props") or {}).values()])
            fam = family_clamp(text)
            if fam and fam.get("vrwm"):
                vrwm, vfrom = fam["vrwm"], "the TVS family name (stand-off in the part number)"
        r["vrwm"], r["vrwm_from"] = vrwm, vfrom
        if not row:
            r["why_not"].append("no row in reference/esd_clamps.yaml for this part")
        # capacitance
        cap, kind = None, None
        if row:
            if row.get("cap_pf_max") is not None:
                cap, kind = float(row["cap_pf_max"]), "max"
            elif row.get("cap_pf_typ") is not None:
                cap, kind = float(row["cap_pf_typ"]), "typ"
        r["cap_pf"], r["cap_kind"] = cap, kind
        if iface is None:
            r["cap"] = "not_judged"
            r["why_not"].append(f"capacitance: {ifrom}")
        elif cap is None:
            r["cap"] = "not_judged"
        else:
            budget = CAP_BUDGET_PF[iface]
            r["budget_pf"] = budget
            r["cap"] = "fail" if cap > budget else "pass"
            if iface == "usb_fs" and not ifrom.startswith("esd.interfaces"):
                r["hs_budget_pf"] = CAP_BUDGET_PF["usb_hs"]
                r["hs_cap"] = "fail" if cap > CAP_BUDGET_PF["usb_hs"] else "pass"
            if cap > budget:
                sev = "error" if kind == "max" else "warning"
                viols.append(checklib.violation(
                    SCRIPT, sev, at(fact), None, net,
                    [fact["connector"], ref],
                    f"{fact['connector']} pin {fact['pin']} ({net}): the clamp "
                    f"{ref} ({r['part']}) hangs {cap:g} pF ({kind}, its "
                    f"datasheet) on a {iface} line whose budget is "
                    f"{budget:g} pF ({CAP_SOURCE[iface]}): use a lower-"
                    "capacitance clamp", SOURCE, kind="esd_clamp_cap",
                    cap_pf=cap, cap_kind=kind, budget_pf=budget,
                    interface=iface, interface_from=ifrom))
        # working voltage
        if wv is None:
            r["vrwm_check"] = "not_judged"
            r["why_not"].append(f"working voltage: {wfrom}")
        elif vrwm is None:
            r["vrwm_check"] = "not_judged"
            if row:
                r["why_not"].append("the row gives no stand-off voltage")
        else:
            r["vrwm_check"] = "fail" if vrwm < wv else "pass"
            if vrwm < wv:
                viols.append(checklib.violation(
                    SCRIPT, "error", at(fact), None, net,
                    [fact["connector"], ref],
                    f"{fact['connector']} pin {fact['pin']} ({net}): the clamp "
                    f"{ref} ({r['part']}) stands off {vrwm:g} V ({vfrom}) on "
                    f"a line that works at {wv:g} V ({wfrom}): it conducts "
                    "in normal use; use a clamp whose VRWM is at least the "
                    "line's voltage", SOURCE, kind="esd_clamp_vrwm",
                    vrwm=vrwm, working_v=wv, working_v_from=wfrom))
        viols += _rate_bipolar(bg, fact, r, row, vrwm, vfrom, cfg, at)
        pol = usb_data_pol(net) if iface in ("usb_fs", "usb_hs") else None
        if pol:
            pairs.setdefault(pol[0], {})[pol[1]] = fact
    for key, pn in sorted(pairs.items()):
        if set(pn) != {"P", "N"}:
            continue
        fp_, fn_ = pn["P"], pn["N"]
        rp, rn = fp_["rating"], fn_["rating"]
        same = fp_["clamp"] == fn_["clamp"] or (
            rp["part"] and rp["part"] == rn["part"] and rp["row"] == rn["row"])
        verdict, why = "pass", None
        if same:
            why = "one part, or the same part on both lines"
        elif not (rp["row"] and rn["row"]):
            verdict, why = "not_judged", "a clamp of the pair has no row"
        else:
            rowp = clamp_row(bg.footprints.get(fp_["clamp"], {}), rows)
            rown = clamp_row(bg.footprints.get(fn_["clamp"], {}), rows)
            k = "cap_pf_typ" if rowp.get("cap_pf_typ") is not None and \
                rown.get("cap_pf_typ") is not None else "cap_pf_max"
            cp_, cn_ = rowp.get(k), rown.get(k)
            if cp_ is None or cn_ is None:
                verdict, why = "not_judged", "no like-for-like capacitance on both"
            elif abs(cp_ - cn_) > PAIR_TOL * max(cp_, cn_):
                verdict = "fail"
                viols.append(checklib.violation(
                    SCRIPT, "warning", at(fp_), None, fp_["net"],
                    [fp_["clamp"], fn_["clamp"]],
                    f"{fp_['net']} / {fn_['net']}: the clamps differ, "
                    f"{fp_['clamp']} {cp_:g} pF vs {fn_['clamp']} {cn_:g} pF "
                    f"({k[7:]}), more than {PAIR_TOL:.0%} apart (USB 2.0 "
                    "7.1.6.1 wants D+ and D- matched): use the same clamp on "
                    "both lines", SOURCE, kind="esd_pair_mismatch",
                    cap_p_pf=cp_, cap_n_pf=cn_))
        for f in (fp_, fn_):
            f["rating"]["pair"] = verdict
            f["rating"]["pair_with"] = (fn_ if f is fp_ else fp_)["net"]
            if why:
                f["rating"]["pair_why"] = why
    return viols


# --------------------------------------------------------------- the check

def jack_led(bg, fp: dict, cp) -> bool:
    """Whether connector pad `cp` is a jack LED lead (by pin name or the
    footprint's pad map) whose net only meets a resistor whose far side
    reaches a driver (an IC or transistor pin)."""
    lib = fp.get("lib") or ""
    named = bool(cp.pinfunction and LED_PIN_RE.search(cp.pinfunction))
    mapped = any(rx.search(lib) and ok(cp.number or "")
                 for rx, ok in JACK_LED_PADS)
    if not (named or mapped):
        return False
    others = [p for p in bg.pads_of(cp.net) if p.ref != cp.ref]
    if not others or not all(RES_REF_RE.match(p.ref) for p in others):
        return False
    for p in others:
        pads = bg.pads_of(ref=p.ref)
        if len(pads) == 2:
            far = [q for q in pads if q.number != p.number]
        else:
            # a resistor array: element k joins pad k and pad 2N+1-k
            n = len(pads)
            k = int(p.number) if (p.number or "").isdigit() else 0
            far = [q for q in pads if k and q.number == str(n + 1 - k)]
        if not far or not far[0].net or not any(
                DRIVER_REF_RE.match(q.ref) for q in bg.pads_of(far[0].net)):
            return False
    return True


def shield_pin(bg, cp) -> bool:
    """A pad named SHIELD (or SH, CHASSIS) whose net only meets two-pin
    resistors and capacitors to ground: the shell's RC to ground."""
    if not (cp.pinfunction and SHIELD_PIN_RE.match(cp.pinfunction)):
        return False
    others = [p for p in bg.pads_of(cp.net) if p.ref != cp.ref]
    for p in others:
        two = bg.pads_of(ref=p.ref)
        if not CAP_OR_RES_RE.match(p.ref) or len(two) != 2 or not any(
                q.number != p.number and is_ground(q.net) for q in two):
            return False
    return bool(others)


def r_rating_kv(fp: dict) -> float | None:
    """A resistor's voltage rating in kV from its Value, else its footprint
    ("10M 6KV" -> 6.0, "1M 700V" -> 0.7), or None."""
    for text in (fp.get("value"), fp.get("lib")):
        m = R_RATING_RE.search(str(text or ""))
        if m:
            return float(m.group(1)) * (1.0 if m.group(2) else 1e-3)
    return None


def high_series_r(bg, cp, on_net: list) -> dict | None:
    """Whether connector pad `cp` sees only high-value series resistors (and
    resistors / capacitors to ground) on its net: every other pad is a
    two-pin R or C; a C goes to ground; an R not to ground is at least
    HIGH_R_OHMS, and there is one or more. Returns {"refs": [...], "kv": the
    least rated standoff over the series paths, or None when a path has no
    rating}. Each path's standoff sums the rated resistors of a plain chain
    (the next net holds only this R and one more two-pin R)."""
    fps = bg.footprints
    series = []
    for p in on_net:
        two = bg.pads_of(ref=p.ref)
        if not CAP_OR_RES_RE.match(p.ref) or len(two) != 2:
            return None
        far = next((q for q in two if q.number != p.number), None)
        if far is None:
            return None
        if is_ground(far.net):
            continue
        if not RES_REF_RE.match(p.ref):
            return None             # a capacitor not to ground
        ohms = engcalc.part_value(fps[p.ref].get("value"), "R")
        if ohms is None or ohms < HIGH_R_OHMS:
            return None
        series.append((p, far))
    if not series:
        return None
    least, chains = float("inf"), []
    for p, far in series:
        chain, kv, cur, nxt = [p.ref], 0.0, p.ref, far
        while True:
            r = r_rating_kv(fps[cur])
            if r is None:
                kv = None if len(chain) == 1 else kv
                break
            kv += r
            if not nxt.net or is_ground(nxt.net):
                break
            pads = [q for q in bg.pads_of(nxt.net) if q.ref != cur]
            if (len(pads) != 1 or pads[0].ref in chain
                    or not RES_REF_RE.match(pads[0].ref)
                    or len(bg.pads_of(ref=pads[0].ref)) != 2):
                break
            cur = pads[0].ref
            chain.append(cur)
            nxt = next(q for q in bg.pads_of(ref=cur)
                       if q.number != pads[0].number)
        chains.append(chain)
        if kv is None or kv == 0:
            return {"refs": chains, "kv": None}
        least = min(least, kv)
    return {"refs": chains, "kv": round(least, 3)}


def check(pcb: Path, constraints: dict | None = None,
          parts_dir: Path | None = None) -> tuple[list, dict]:
    cfg = (constraints or {}).get("esd") or {}
    level_kv = float(cfg.get("level_kv", 8.0))
    didt = dI_dt(level_kv)
    explicit = set(cfg.get("connectors") or [])
    internal = set(cfg.get("internal") or [])
    external = set(cfg.get("external") or [])
    exempt = set(cfg.get("exempt_nets") or [])
    extra_clamps = set(cfg.get("clamps") or [])
    bg = geom.load_board(pcb)
    rails = rail_nets(pcb, constraints, bg.nets)
    fps = bg.footprints
    clamps = {r for r, fp in fps.items() if is_clamp(fp, extra_clamps, r)}
    two_way, two_way_unproven = {}, set()
    for r in sorted(fps):
        if r in clamps:
            continue
        d = two_way_diode(bg, r)
        if not d or not d["to_ground"]:
            continue    # between two signals it clamps nothing to ground
        if d["tvs"]:
            two_way[r] = d["by"]
            clamps.add(r)
        else:
            two_way_unproven.add(r)
    conns, skipped, by_fp, b2b = [], [], [], []
    ffc_by_listing: dict = {}
    prow = parts_rows(parts_dir)
    old_hdr, modules, crystals, tagconnect = [], [], [], []
    for r in sorted(fps):
        if r in clamps or r in internal:
            continue
        if explicit:
            if r in explicit:
                conns.append(r)
            continue
        if not CONNECTOR_RE.match(r) or r.upper().startswith("TP"):
            continue
        if r not in external and r.upper().startswith("X") and any(
                CRYSTAL_RE.search(fps[r].get(k) or "")
                for k in ("lib", "value")):
            crystals.append(r)
            continue
        if r not in external:
            if INTERNAL_RE.search(fps[r].get("value") or ""):
                skipped.append(r)
                continue
            if INTERNAL_FP_RE.search(fps[r].get("lib") or ""):
                by_fp.append(r)
                continue
            if B2B_RE.search(f'{fps[r].get("lib") or ""} '
                             f'{fps[r].get("value") or ""}'):
                b2b.append(r)
                continue
            by = ffc_listing(fps[r], prow.get(r))
            if by:
                b2b.append(r)
                ffc_by_listing[r] = by
                continue
            if (MODULE_FP_RE.search((fps[r].get("lib") or "").split(":")[-1])
                    or any(p.castellated for p in bg.pads_of(ref=r))):
                modules.append(r)
                continue
            if OLD_HEADER_RE.search(fps[r].get("lib") or ""):
                old_hdr.append(r)
            if TAGCONNECT_RE.search(fps[r].get("lib") or ""):
                tagconnect.append(r)
        conns.append(r)
    not_victims = {r for r in fps
                   if r in conns or r in skipped or r in by_fp or r in b2b
                   or r in modules
                   or r in internal or r.upper().startswith("TP")
                   or (CONNECTOR_RE.match(r) and r not in clamps
                       and r not in crystals)}
    barriers = sorted(r for r in conns if r in set(cfg.get("barriers") or [])
                      or BARRIER_RE.search(fp_text(fps[r])))
    pair_nets, volt_nets = declared_nets(constraints)
    graphs: dict = {}
    viols, lines = [], []
    not_judged = []
    pending = []

    def graph(net):
        if net not in graphs:
            graphs[net] = NetGraph(bg, net)
        return graphs[net]

    for ref in conns:
        seen_nets = set()
        for cp in bg.pads_of(ref=ref):
            net = cp.net
            if (not net or net in seen_nets or is_ground(net) or net in exempt
                    or "unconnected" in net.lower()):
                continue
            seen_nets.add(net)
            on_net = [p for p in bg.pads_of(net) if p.ref != ref]
            if not on_net:
                continue        # a pin wired to nothing else
            # the leaf name too, so a sheet's /12V_IN is a rail (#1578),
            # and the nets the flow already classes as power
            power = is_power(net) or is_power(_leaf(net)) or net in rails
            fact = {"connector": ref, "pin": cp.number, "net": net,
                    "power": power}
            lines.append(fact)
            if ref in barriers:
                fact.update(clamp=None, barrier=ref)
                if net in pair_nets or net in volt_nets or power:
                    continue    # a transformer line, or a supply pin
                if net in named_pairs({p.net for p in bg.pads_of(ref=ref)
                                       if p.net}):
                    fact["barrier_pair_by_name"] = True
                    continue    # TXP / TXN: a transformer pair by its names
                g = graph(net)
                guard = barrier_guard(bg, cp, on_net,
                                      g.paths_from(_pad_node(cp)), clamps)
                if guard:
                    fact["barrier_guard"] = {
                        "ref": guard["ref"], "by": guard["by"],
                        "mm": checklib.rnd(guard["mm"], 2),
                        "routed": guard["routed"]}
                    continue
                fact["barrier_unprotected"] = True
                viols.append(checklib.violation(
                    SCRIPT, "warning", cp.copper_center, None, net, [ref],
                    f"{ref} pin {cp.number} ({net}) is on barrier connector "
                    f"{ref} but not one of its transformer's declared lines "
                    "(constraints diff_pairs / voltages), and has no clamp "
                    f"and no shunt C of {BARRIER_SHUNT_MIN_F * 1e12:g} pF or "
                    f"more to ground within {BARRIER_GUARD_MM:g} mm: a "
                    "magjack's LED leads go straight to the board, so add an "
                    "ESD array or a 100 pF-1 nF C at the pin, or declare the "
                    "net if it is a transformer line", SOURCE,
                    kind="magjack_led_unprotected"))
                continue
            if ref in old_hdr and not any(IC_REF_RE.match(p.ref)
                                          for p in on_net):
                # an old-name pin header whose pin does not wire straight
                # to an IC: internal, as G1's header names are
                fact.update(clamp=None, internal_header=True)
                continue
            if ref in tagconnect:
                if any(IC_REF_RE.match(p.ref) for p in on_net):
                    fact.update(clamp=None, not_judged="programming header")
                    not_judged.append(f"{ref} pin {cp.number} ({net}): "
                                      "programming header")
                else:
                    fact.update(clamp=None, internal_header=True)
                continue
            if jack_led(bg, fps[ref], cp):
                fact.update(clamp=None, jack_led=True)
                continue
            if shield_pin(bg, cp):
                fact.update(clamp=None, shield_rc=True)
                continue
            g = graph(net)
            best = g.paths_from(_pad_node(cp))
            cpads = [p for p in on_net if p.ref in clamps]
            series = None
            chain = []
            if not cpads:
                # one two-pin series part away, or a blocking diode after
                # an optional fuse (#1578: F + reverse-polarity D, the TVS
                # behind the diode so a reversed battery does not drive it)
                for sp in on_net:
                    if SERIES_REF_RE.match(sp.ref):
                        other = _far_pad(bg, sp, net)
                    else:
                        other = blocking_diode(bg, sp, net)
                    if other is None:
                        continue
                    if (RES_REF_RE.match(sp.ref) and not is_power(net)
                            and is_power(other.net)):
                        # a pull-up to a rail is not the line going on: a
                        # clamp pin on the rail (a BAV99's rail leg, the
                        # rail's own TVS) leaves the line itself open
                        continue
                    if (is_power(net) and not is_power(other.net)
                            and pull_resistor(bg, sp.ref)):
                        # the same pull-up from the rail's side: the
                        # signal's clamp holds the signal
                        continue
                    far = [p for p in bg.pads_of(other.net)
                           if p.ref in clamps]
                    if not far and FUSE_REF_RE.match(sp.ref):
                        for dp in bg.pads_of(other.net):
                            beyond = blocking_diode(bg, dp, other.net)
                            if beyond is None or beyond.net == net:
                                continue
                            far = [p for p in bg.pads_of(beyond.net)
                                   if p.ref in clamps]
                            if far:
                                chain = [sp.ref, dp.ref]
                                break
                    elif far and not SERIES_REF_RE.match(sp.ref):
                        chain = [sp.ref]
                    if far:
                        series, cpads = sp.ref, far
                        break
            if not cpads:
                shunt = shunt_cap(bg, cp, on_net, best)
                if shunt:
                    fact.update(clamp=None, shunt_c={
                        "ref": shunt["ref"],
                        "uf": checklib.rnd(shunt["farads"] * 1e6, 3),
                        "mm": checklib.rnd(shunt["mm"], 2),
                        "routed": shunt["routed"],
                        "est_v": checklib.rnd(STRIKE_F * level_kv * 1e3
                                              / shunt["farads"], 3)})
                    continue
                sc = series_cap(bg, on_net, net, clamps, level_kv, prow)
                struck = next((p.ref for p in on_net
                               if IC_REF_RE.match(p.ref)), None)
                over = sc and sc["est_v"] > (sc["rated_v"] or CAP_UNRATED_V)
                if sc:
                    fact["series_c"] = {
                        "ref": sc["ref"], "clamp": sc["clamp"],
                        "nf": checklib.rnd(sc["farads"] * 1e9, 3),
                        "est_v": checklib.rnd(sc["est_v"], 1),
                        "rated_v": sc["rated_v"]}
                if sc and struck and not over:
                    fact["clamp"] = sc["clamp"]
                    viols.append(checklib.violation(
                        SCRIPT, "warning", cp.copper_center, None, net,
                        [ref, struck, sc["ref"], sc["clamp"]],
                        f"{ref} pin {cp.number} ({net}): the clamp "
                        f"{sc['clamp']} sits behind series capacitor "
                        f"{sc['ref']} and {struck} is on the connector side "
                        "of it, so the strike reaches the IC first: put a "
                        "clamp on the connector side", SOURCE,
                        kind="esd_behind_series"))
                    continue
                if sc and not over:
                    fact["clamp"] = sc["clamp"]
                    if sc["rated_v"] is None:
                        why = (f"clamp {sc['clamp']} behind series capacitor "
                               f"{sc['ref']}, which takes "
                               f"{sc['est_v']:.0f} V of the strike, rating "
                               "unknown")
                        fact["not_judged"] = why
                        not_judged.append(
                            f"{ref} pin {cp.number} ({net}): {why}")
                    continue
                if no_victim(bg, net, ref, not_victims):
                    # the line runs on to another connector or an LED
                    # through series parts only: nothing here to hurt
                    fact.update(clamp=None, no_victim=True)
                    continue
                hr = high_series_r(bg, cp, on_net)
                if hr:
                    fact.update(clamp=None, series_r=hr["refs"],
                                series_r_kv=hr["kv"])
                    if hr["kv"] is not None and hr["kv"] >= level_kv:
                        fact["series_r_rated"] = True
                        continue
                    why = ("high series R, rating unknown" if hr["kv"] is None
                           else f"high series R, rated {hr['kv']:g} kV, "
                           f"below the {level_kv:g} kV level")
                    fact["not_judged"] = why
                    not_judged.append(f"{ref} pin {cp.number} ({net}): {why}")
                    continue
                if power:
                    dcap = decoupling_cap(bg, net)
                    via = None
                    if not dcap:
                        across = decoupled_across_jumper(bg, net, rails)
                        if across:
                            dcap, via = across[:2], across[2:]
                    if dcap:
                        dc, floor = dcap
                        why = f"supply pin, decoupled by {dc}"
                        if floor:
                            # the only C is at the floor: say so, so a
                            # reviewer sees the weakest case
                            why += (f" {fps[dc].get('value')}, at the "
                                    f"{DECOUPLE_MIN_F * 1e9:g} nF floor")
                        if via:
                            why += f", across closed {via[0]} on {via[1]}"
                            fact["supply_via"] = list(via)
                        fact.update(clamp=None, supply_pin=dc, not_judged=why)
                        not_judged.append(f"{ref} pin {cp.number} ({net}): "
                                          f"{why}")
                        continue
                d2 = sorted(p.ref for p in on_net
                            if p.ref in two_way_unproven)
                if d2:
                    # an A1/A2 diode to ground with no voltage or listing
                    # that shows it is a TVS: maybe a clamp, not proven
                    why = (f"two-way diode {d2[0]} to ground, not shown to "
                           "be a TVS")
                    fact.update(clamp=None, two_way_diode=d2[0],
                                not_judged=why)
                    not_judged.append(f"{ref} pin {cp.number} ({net}): "
                                      f"{why}")
                    continue
                sev = "warning" if power else "error"
                behind = (f" ({sc['clamp']} sits behind {sc['ref']}, which "
                          f"would take {sc['est_v']:.0f} V of the strike and "
                          + (f"is rated {sc['rated_v']:g} V)" if sc["rated_v"]
                             else "has no rating given)") if over else "")
                viols.append(checklib.violation(
                    SCRIPT, sev, cp.copper_center, None, net, [ref],
                    f"{ref} pin {cp.number} ({net}) leaves the board with no "
                    f"ESD clamp on its line{behind}: add a TVS / ESD array at the "
                    "connector, or list the connector as internal "
                    "(constraints esd.internal) or the net as exempt",
                    SOURCE, kind="esd_unclamped", power=power))
                fact["clamp"] = None
                continue
            if series:
                fact["series"] = series
                sp = next(p for p in on_net if p.ref == series)
                line = _line_to(bg, g, best, cp, sp)
                fact.update(clamp=cpads[0].ref, mm=checklib.rnd(line["mm"], 2),
                            routed=line["routed"])
                if chain:
                    # behind a blocking diode: on purpose (a TVS ahead of
                    # it would conduct forward on a reversed supply), but
                    # the strike still crosses the diode first
                    fact["series_chain"] = chain
                    parts = " + ".join(
                        f"{r} ({'fuse' if FUSE_REF_RE.match(r) else 'blocking diode'})"
                        for r in chain)
                    viols.append(checklib.violation(
                        SCRIPT, "warning", cp.copper_center, None, net,
                        [ref, *chain, cpads[0].ref],
                        f"{ref} pin {cp.number} ({net}): the clamp "
                        f"{cpads[0].ref} sits behind {parts}, so the strike "
                        "crosses them first (the usual order for a "
                        "reverse-polarity input; a bidirectional TVS or "
                        "a second clamp at the connector takes it there)",
                        SOURCE, kind="esd_behind_series"))
                    continue
                if FUSE_REF_RE.match(series) and power:
                    # a rail's input fuse / PPTC ahead of its TVS is the
                    # usual order (the TVS's fault current opens it)
                    fact["series_fuse"] = True
                    continue
                viols.append(checklib.violation(
                    SCRIPT, "warning", cp.copper_center, None, net,
                    [ref, series, cpads[0].ref],
                    f"{ref} pin {cp.number} ({net}): the clamp "
                    f"{cpads[0].ref} sits behind series part {series}, so "
                    "the strike crosses it first: move the clamp to the "
                    "connector side", SOURCE, kind="esd_behind_series"))
                continue
            routes = [(_line_to(bg, g, best, cp, p), p) for p in cpads]
            line, clamp = min(routes, key=lambda r: r[0]["mm"])
            fact.update(clamp=clamp.ref, clamp_pin=clamp.number,
                        mm=checklib.rnd(line["mm"], 2), routed=line["routed"],
                        vias=line["vias"])
            if line["routed"]:
                st_tracks = stretch_tracks(g, line["path"])
                if st_tracks:
                    pending.append((fact, net, st_tracks, clamp))
            # parts reached before the clamp, off its path
            on_path = set(line["path"])
            first = []
            if line["routed"]:
                for p in on_net:
                    n = _pad_node(p)
                    if p.ref in clamps or n in on_path or n not in best:
                        continue
                    if best[n][0] < line["mm"] - JOIN_MM:
                        first.append((best[n][0], p))
            # the clamp's stub off the line onward (the nearest other part
            # past it): (d(c,T) + d(T,X) - d(c,X)) / 2
            stub = 0.0
            if line["routed"]:
                tbest = g.paths_from(_pad_node(clamp))
                for p in on_net:
                    n = _pad_node(p)
                    if p.ref in clamps or n not in best or n not in tbest:
                        continue
                    s = (line["mm"] + tbest[n][0] - best[n][0]) / 2
                    stub = s if stub == 0.0 else min(stub, s)
            fact["stub_mm"] = checklib.rnd(max(stub, 0.0), 2)
            if first:
                d, p = min(first, key=lambda x: x[0])
                viols.append(checklib.violation(
                    SCRIPT, "warning", p.copper_center, None, net,
                    [ref, p.ref, clamp.ref],
                    f"{ref} pin {cp.number} ({net}): {p.ref} pin {p.number} "
                    f"is {d:.1f} mm from the pin, before the clamp "
                    f"{clamp.ref} ({line['mm']:.1f} mm) and off its path: "
                    "route the connector to the clamp pin first, then on "
                    "(SLVA680 2.3)", SOURCE, kind="esd_branch_first"))
            if line["vias"]:
                viols.append(checklib.violation(
                    SCRIPT, "warning", cp.copper_center, None, net,
                    [ref, clamp.ref],
                    f"{ref} pin {cp.number} ({net}): {line['vias']} via(s) "
                    f"between the pin and the clamp {clamp.ref} (~"
                    f"{NH_PER_VIA:g} nH each): keep the line on one layer "
                    "to the clamp", SOURCE, kind="esd_via_first",
                    vias=line["vias"]))
            if line["mm"] > FAR_MM:
                viols.append(checklib.violation(
                    SCRIPT, "warning", clamp.copper_center, None, net,
                    [ref, clamp.ref],
                    f"{ref} pin {cp.number} ({net}): the clamp {clamp.ref} is "
                    f"{line['mm']:.1f} mm of {'track' if line['routed'] else 'straight line'} "
                    f"from the pin (> {FAR_MM:g} mm): the strike's loop "
                    "radiates into everything along it; move the clamp to "
                    "the connector", SOURCE, kind="esd_clamp_far",
                    mm=checklib.rnd(line["mm"], 2)))
            gpads = [p for p in bg.pads_of(ref=clamp.ref) if is_ground(p.net)]
            gmm = None
            if gpads:
                reach = [ground_reach(bg, p) for p in gpads]
                reach = [r for r in reach if r is not None]
                gmm = min(reach) if reach else None
            fact["ground_via_mm"] = None if gmm is None else checklib.rnd(gmm, 2)
            if gpads and (gmm is None or gmm > GND_VIA_MM):
                where = ("no ground via on the board" if gmm is None else
                         f"the nearest ground via is {gmm:.1f} mm away")
                viols.append(checklib.violation(
                    SCRIPT, "warning", gpads[0].copper_center, None,
                    gpads[0].net, [clamp.ref],
                    f"{clamp.ref}: {where} from its ground pad (> "
                    f"{GND_VIA_MM:g} mm): put a via to the ground plane at "
                    "the pad (SLVA680 2.4)", SOURCE, kind="esd_ground_far",
                    ground_via_mm=fact["ground_via_mm"]))
            nh = (max(stub, 0.0) + (gmm or 0.0)) * NH_PER_MM
            fact["est_extra_nh"] = checklib.rnd(nh, 2)
            fact["est_extra_v"] = checklib.rnd(nh * 1e-9 * didt, 1)
    headers, headers_nj = {}, {}
    for ref in by_fp:
        hl = header_lines(bg, ref, exempt, rails, clamps, graph)
        if hl is None:
            continue
        if "why" in hl:
            headers_nj[ref] = hl["why"]
            continue
        bare = hl["unclamped"]
        headers[ref] = {"unclamped": [n for _p, n, _i in bare],
                        "clamped": hl["clamped"]}
        if not bare:
            continue
        what = ", ".join(f"{_leaf(n)} (pin {p.number}, {ic})"
                         for p, n, ic in bare)
        viols.append(checklib.violation(
            SCRIPT, "warning", bare[0][0].copper_center, None, bare[0][1],
            [ref, *sorted({ic for _p, _n, ic in bare})],
            f"{ref}: {len(bare)} signal pin(s) of this header go straight to "
            f"an IC with no ESD clamp: {what}. A cable plugged in by hand "
            "takes a strike there: add an ESD array at the header, or list "
            "it as internal (constraints esd.internal) if it stays inside "
            "a housing", SOURCE, kind="esd_header_unclamped",
            nets=[n for _p, n, _i in bare]))
    clamped = {f["net"] for f in lines if f.get("clamp")}
    for fact, net, st_tracks, clamp in pending:
        cf, neigh = corridor(bg, cfg, net, st_tracks, didt, clamped, parts_dir)
        for nb in neigh:
            at = nb.pop("_at")
            term = nb.get("terminated")
            if nb["judged"] and nb["v"] > nb["limit_v"] \
                    and not (term and term["v"] <= nb["limit_v"]):
                held = "" if not term else (
                    f" (~{term['v']:.1f} V at {term['pin']} with "
                    f"{term['ref']}, {term['farads'] * 1e9:g} nF at "
                    f"{term['mm']:.1f} mm, {term['shunt_nh']:.1f} nH)")
                viols.append(checklib.violation(
                    SCRIPT, "warning", at, None, nb["net"],
                    [fact["connector"], clamp.ref],
                    f"{fact['connector']} pin {fact['pin']} ({net}): "
                    f"{nb['net']} runs {nb['parallel_mm']:.1f} mm beside the "
                    f"connector-to-clamp stretch ({clamp.ref}), "
                    f"{nb['gap_mm']:.2f} mm away on {'/'.join(nb['layers'])}: "
                    f"an {level_kv:g} kV strike couples ~{nb['v']:.1f} V "
                    f"(M {nb['m_nh']:.2f} nH, {cf['model']}){held} against "
                    f"its {nb['limit_v']:g} V abs max "
                    f"({nb['limit_source']}): route it outside the "
                    f"{cf['corridor_mm']:.1f} mm corridor, move the clamp "
                    "to the connector (SLVA680 2.2), or put a capacitor to "
                    "ground right at its pin", SOURCE,
                    kind="esd_corridor_coupled", victim=nb["net"],
                    coupled_v=nb["v"], m_nh=nb["m_nh"],
                    parallel_mm=nb["parallel_mm"], gap_mm=nb["gap_mm"],
                    limit_v=nb["limit_v"], limit_source=nb["limit_source"],
                    corridor_mm=cf["corridor_mm"], terminated=term))
        cf["neighbours"] = neigh
        fact["corridor"] = cf
    for fact in lines:
        if fact.get("clamp") in two_way:
            fact["clamp_two_way"] = two_way[fact["clamp"]]
    viols += rate_clamps(bg, lines, cfg, constraints or {}, load_esd_clamps())
    late, order = clamp_order.judge(
        bg, conns, clamps, sys.modules[__name__],
        lambda n: n not in exempt and (is_power(n) or is_power(_leaf(n))
                                       or n in rails))
    told = {(v.get("net"), r) for v in viols
            if v["kind"] == "esd_branch_first" for r in v["refs"]}
    for f in late:
        clamp, at = f["clamp"], f["entrance"]
        if (f["net"], clamp.ref) in told:
            continue        # the same order, said along the track
        through = " + ".join(f["via"])
        viols.append(checklib.violation(
            SCRIPT, "warning", clamp.copper_center, None, f["net"],
            [clamp.ref, at.ref, *sorted(f["before"])],
            f"{clamp.ref} is at least {f['clamp_mm']:g} mm of copper from "
            f"{at.ref}, where {f['net']} comes in ({through}), and "
            + ", ".join(f"{r} is {d:g} mm" for r, d in
                        sorted(f["before"].items(), key=lambda x: x[1]))
            + f" from it: a surge reaches {'them' if len(f['before']) > 1 else 'it'} "
            f"before the clamp. Move {clamp.ref} next to {at.ref}, ahead of "
            "the parts it protects", SOURCE, kind="esd_clamp_after_load",
            clamp_mm=f["clamp_mm"], ics_mm=f["before"]))
    return viols, {"level_kv": level_kv, "di_dt_a_per_s": didt,
                   "connectors": conns, "internal_by_value": skipped,
                   "internal_by_footprint": by_fp,
                   "headers": headers, "headers_not_judged": headers_nj,
                   "internal_board_to_board": b2b,
                   "flat_flex_by_listing": ffc_by_listing,
                   "internal_module": modules, "old_header_names": old_hdr,
                   "crystals": crystals, "barriers": barriers,
                   "tag_connect": tagconnect, "not_judged": not_judged,
                   "clamps": sorted(clamps),
                   "two_way_tvs": sorted(two_way),
                   "supply_order": order,
                   "lines": lines}


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints")
    ap.add_argument("--parts", help="datasheet extractions and parts.json "
                    "for the victims' abs max (default: the board's parts/)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cons = (checklib.load_json(args.constraints, "constraints")
            if args.constraints else None)
    parts = Path(args.parts) if args.parts else pcb.resolve().parent.parent / "parts"
    viols, facts = check(pcb, cons, parts if parts.is_dir() else None)
    return checklib.report(
        SCRIPT, pcb, viols, checked=[facts],
        not_judged=facts["not_judged"] or None,
        nothing_to_judge=None if viols or facts["connectors"]
        or facts["headers"] else
        "no external connector (a J, P, CN, X or USB ref, or constraints "
        "esd.connectors) on the board"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
