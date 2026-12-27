"""check_straps.py - an MCU's strapping pins read the level they need at
power-on and on an MCU-only reset, the pins it pulls at reset leave no load
on, an IO expander's pins come up at a defined level, a solder jumper on a
resistor-set pin leaves it a resistance the part knows, a USB-PD controller's
straps and a charger's sense resistors match what the chip assumes before its
registers are written, and a person can reach the boot and reset pins (P8
verify suite).

The hit: hifi-receiver-2's core passed every gate while its ESP32 GPIO0
strap could latch a 50 MHz clock: the RMII oscillator's OE came from a
TCA9555 pin whose internal 100 k pull-up fought a 100 k pull-down (1.65 V,
mid-band, and the oscillator reads a floating OE as enabled), and once
firmware set that pin, it stayed set through every ESP32 reset (review-2
DIGITAL-1/2). ERC can't see an internal pull-up or what holds through a
reset; this check resolves each net from the netlist and
reference/reset_states.yaml.

How a net resolves (for one event, `por` or `mcu_reset`): every resistor
to a rail is a pull; a resistor to another net brings that net's own pulls
and drivers in series; 0 R, inductors, ferrites and fuses join nets, and so
does a net tie (a bridged solder jumper, a NetTie) whose own copper on the
board joins its pads: the netlist keeps each of its pads on its own net, so
a bridge drawn only on silk joins nothing; a part
in reset_states.yaml adds its pins' internal pulls; an oscillator output
drives a clock while its enable resolves high or floating. An expander's
pins hold whatever firmware set through an MCU-only reset unless its RESET
pin is on the MCU's enable net. The level is the pulls' Thevenin voltage
against the MCU's VIL/VIH (with its own internal pull), taken at the rail on
the row's vdd_pins where it names one (a SoC whose boot pins sit on a 1.8 V
or 3.3 V IO bank) and from the `levels` entry nearest that rail. A strap
wants high, low, any (no level is wrong) or defined (high or low, never
undefined or floating: a boot-mode pin the chip latches with no pull of its
own). Capacitors, diodes,
transistors and switches don't drive at reset (a transistor is taken as
off). Any other IC pin, and any connector pin, is a part whose reset state
the file doesn't know.

Findings:
  strap_level         error (the strap's severity): a strapping pin reads
                      the wrong level, an undefined one, a clock or a level
                      firmware left behind, at power-on or on an MCU reset
                      (for want: defined, any level but high or low)
  strap_unknown       warning: a strap with a wanted level also reaches pins
                      with no known reset state (confirm each is an input or
                      hi-Z at reset, or add the part to reset_states.yaml)
  load_on_at_reset    warning: an MCU pin the chip pulls at reset (a
                      strap's pull, or reset_pulls: the ESP32-C3's JTAG
                      pins) holds a FET gate past its VGS(th) min or a
                      part's enable asserted, so the load is on before
                      firmware runs (minuet v3 GPIO6, the LED strip);
                      not on a host's socket drawn as a part (its VCC
                      feeds the board through a diode's anode)
  reset_pull_offboard warning: a reset_pulls pin's net leaves the board on
                      a connector with no pull but the chip's own (a debug
                      header excepted): whatever is plugged in sees it
  enable_rc           warning: an ESP32-family EN (CHIP_PU, CHIP_EN) has a
                      pull-up, or a straight tie to a rail, with no
                      capacitor to ground or an RC under the row's
                      enable_rc min_ms, and no IC (a reset supervisor)
                      driving it: the chip leaves reset while its supply
                      is still rising (#1571); not on a dev board drawn as one
                      part (a `like:` row), which has its own RC
  io_reset_undefined  error: an expander pin sits between VIL and VIH of its
                      supply at power-on (its pull fights an external one)
  fet_on_at_reset     error: a MOSFET gate on an expander pin (directly or
                      through one resistor) sits at or above the FET's
                      minimum VGS(th) at power-on (reset_states.yaml fets)
  io_reset_floating   warning: an expander pin with no pull at all, and
                      nothing else on its net that could hold it
  io_reset_holds      warning: an expander whose outputs survive an MCU
                      reset (no RESET pin on the MCU's enable)
  set_resistor_jumper warning: a part reads its setting from the resistance
                      on one pin (reset_states.yaml set_pins: CH224A CFG1),
                      solder jumpers choose the resistor, and bridging one
                      with the default resistor still fitted puts the pin
                      outside every band the datasheet lists (24 k beside
                      6.8 k is 5.3 k), or it has no resistor at all until a
                      jumper is bridged (#1600). A switch, connector or
                      transistor on the network is not judged
  boot_entry_unreachable  warning: the pin that enters an MCU's bootloader
                      reaches no switch, jumper, connector, test point or
                      auto-reset transistor, and no debug port that loads
                      the chip without it is reachable (lib/way_in.py, #1633)
  reset_unreachable   warning: none of an MCU's reset or enable pins
                      reaches one
  pd_strap_unlisted   warning: a TPS25750/TPS25751's two ADCIN dividers read
                      a pair its datasheet doesn't list, or one pin has
                      nothing on it (lib/power_on.py, #1659)
  pd_strap_mode       warning: the pair picks a dead-battery mode the
                      datasheet gives for another board than this one (an
                      EEPROM or a charger with NegotiateHighVoltage, no host
                      to run the charger, nothing to end SafeMode)
  pd_strap_voltage    error: the CFG, SEL or VSET strap of a USB-PD sink
                      (CH224, CH221K, HUSB238, IP2721) asks a charger for
                      another voltage than constraints pd_source.contract_v,
                      or than the volts in its supply net's name (VBUS_20V);
                      warning: its resistor is one the datasheet doesn't
                      list. A pin on an MCU or a switch isn't judged, nor a
                      chip that asks for less until firmware raises it over
                      I2C (lib/pd_request.py, #1639)
  sense_default       warning: a BQ257xx charger's sense resistor isn't the
                      value its register assumes from power-on, so its
                      current limits are off by that ratio until firmware
                      writes the register
  mcu_unknown         warning: a part that looks like an MCU has no row, so
                      nothing about it was judged: mcu_like calls its Value,
                      symbol or footprint an MCU, or a chip ref names a
                      family without that row's strap pins, or carries an
                      MCU's boot pins (BOOT0, CHIP_PU, IO0 with EN), or
                      a dev-board carrier's header pins (D0.., RST, VIN,
                      A0.. or RX/TX) under a name no carrier row has

A dev-board carrier (a D1 mini, a NodeMCU, an ESP32-DevKitC, a Nano) drawn
as one part is found by its own row: its header pins map to the chip's
strap pins, and its on-board strap resistors stand in for the chip's pull.
A carrier whose chip has no boot straps (a Nano's ATmega328) is reported
as "no straps", not as "no MCU".
  no_netlist          warning: the board has an MCU from the file but no
                      netlist beside it, so nothing was resolved

The netlist is the board's own `<board>.net` beside the .kicad_pcb (the one
the pipeline exports), or --netlist.

CLI: --pcb board.kicad_pcb [--netlist board.net]
     [--constraints constraints.json] [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import check_net_tie  # noqa: E402
import checklib  # noqa: E402
import engcalc  # noqa: E402
import geom  # noqa: E402
import pd_request  # noqa: E402
import power_on  # noqa: E402
import simlib  # noqa: E402
import way_in  # noqa: E402
from check_ratings import volts_from_name  # noqa: E402
from pd_request import ohm_text  # noqa: E402

SCRIPT = "check_straps"
SOURCE = SCRIPT  # verify_all, gate and the scorecard match a finding to its check by source
RESET_YAML = HERE.parent / "reference" / "reset_states.yaml"
EVENTS = ("por", "mcu_reset")
EVENT_TEXT = {"por": "at power-on", "mcu_reset": "on an MCU-only reset"}
WANT_TEXT = {"defined": "a defined level (high or low)"}
# an expander pin's load is taken as CMOS: VIL 0.3, VIH 0.7 of its supply
IO_VIL, IO_VIH = 0.3, 0.7
DEFAULT_VDD = 3.3
MAX_DEPTH = 4       # series resistors followed from a pin
SHORT_PREFIXES = ("L", "FB", "F", "NT")
PASSIVE_PREFIXES = ("C", "D", "LED", "Q", "SW", "S", "TP", "H", "MH", "BT",
                    "K")
CONNECTOR_PREFIXES = ("J", "P", "CN", "CON", "X")
# a switch named by its job rather than SW ("boot1", "reset1" on oasis v0.2)
# is still a switch: open at reset, no drive and no pull of its own
PASSIVE_VALUE = re.compile(r"^(SW_|SW$|Button|Switch|TestPoint)", re.I)


def load_kb(path: Path = RESET_YAML) -> dict:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    rows = {r["family"]: r for r in doc.get("mcus") or []}
    for row in doc.get("mcus") or []:
        # `like: FAMILY`: a board or module that is that chip (a Pico, an
        # ESP-12F) takes every field it doesn't set from the chip's row
        base = rows.get(row.get("like") or "")
        if base is not None:
            for k, v in base.items():
                if k not in row and k not in ("family", "match", "cite",
                                              "source", "verified"):
                    row[k] = v
        if row.get("carrier") or row.get("onboard_pulls"):
            # a dev-board carrier: its header pins (D3, D8) are the chip's
            # pins (IO0, IO15), and its own strap resistors stand in for
            # the chip's weak pull on those straps. The fields copied from
            # the base are the base's own objects: copy before changing.
            row["aliases"] = {**(row.get("aliases") or {}),
                              **(row.get("carrier") or {})}
            straps = {k: dict(v) for k, v in (row.get("straps") or {}).items()}
            for name, pull in (row.get("onboard_pulls") or {}).items():
                if name in straps:
                    straps[name].update(pull)
            row["straps"] = straps
        row["_match"] = re.compile(row["match"], re.I)
        if row.get("vdd_pins"):
            row["_vdd_pins"] = re.compile(row["vdd_pins"], re.I)
    for row in doc.get("parts") or []:
        row["_match"] = re.compile(row["match"], re.I)
        row["_pins"] = re.compile(row.get("pins") or "$^", re.I)
    for row in doc.get("set_pins") or []:
        row["_match"] = re.compile(row["match"], re.I)
    power_on.compile_rows(doc)
    pd_request.compile_rows(doc)
    osc = doc.get("oscillators") or {}
    for k in ("refs", "output", "enable"):
        osc["_" + k] = re.compile(osc.get(k) or "$^", re.I)
    doc["oscillators"] = osc
    return doc


def pin_name(pinfunction: str, pin: str) -> str:
    """'IO0_25' -> 'IO0', '~{INT}_1' -> 'INT', 'GPIO12' -> 'IO12'."""
    name = (pinfunction or "").strip()
    if pin and name.endswith(f"_{pin}"):
        name = name[: -len(pin) - 1]
    name = re.sub(r"~\{([^}]*)\}", r"\1", name).upper()
    return re.sub(r"^GPIO(\d+)$", r"IO\1", name)


def prefix(ref: str) -> str:
    m = re.match(r"^[A-Za-z]+", ref)
    return m.group(0).upper() if m else ""


class Board:
    """The netlist as nets and pins, with 0 R / inductor joins merged.
    joins: more (net, net) pairs to merge (tie_joins: a net tie's copper);
    ties: refs that join nets but are no part (a net tie), left out of
    the nodes as a 0 R is."""

    def __init__(self, parsed: dict, joins=(), ties=()):
        self.comps = parsed["components"]
        self.pins: dict[str, dict[str, dict]] = {}
        for net, nodes in parsed["nets"].items():
            for nd in nodes:
                self.pins.setdefault(nd["ref"], {})[nd["pin"]] = {
                    "net": net, "name": pin_name(nd.get("pinfunction"),
                                                 nd["pin"]),
                    "bar": "~{" in (nd.get("pinfunction") or "")}
        parent = {n: n for n in parsed["nets"]}

        def find(n):
            while parent[n] != n:
                parent[n] = parent[parent[n]]
                n = parent[n]
            return n
        self.shorts = set()
        for ref, pins in self.pins.items():
            if len(pins) == 2 and self.is_short(ref):
                a, b = (p["net"] for p in pins.values())
                parent[find(a)] = find(b)
                self.shorts.add(ref)
        for a, b in joins:
            if a in parent and b in parent:
                parent[find(a)] = find(b)
        self.ties = set(ties)
        self.group = {n: find(n) for n in parent}
        self.nodes: dict[str, list] = {}
        for net, nodes in parsed["nets"].items():
            for nd in nodes:
                if nd["ref"] in self.shorts or nd["ref"] in self.ties:
                    continue
                self.nodes.setdefault(self.group[net], []).append(
                    (nd["ref"], nd["pin"]))
        self.names: dict[str, list] = {}
        for net in parsed["nets"]:
            self.names.setdefault(self.group[net], []).append(net)

    def value(self, ref: str) -> str:
        return (self.comps.get(ref) or {}).get("value") or ""

    def is_short(self, ref: str) -> bool:
        p = prefix(ref)
        if p in SHORT_PREFIXES:
            return True
        return p == "R" and engcalc.parse_value(self.value(ref)) == 0

    def net(self, ref: str, pin: str) -> str:
        return self.group[self.pins[ref][pin]["net"]]

    def rail(self, g: str) -> float | None:
        for name in self.names.get(g, []):
            v = volts_from_name(name)
            if v is not None:
                return v
        return None

    def label(self, g: str) -> str:
        return sorted(self.names.get(g, [g]), key=len)[0]

    def unconnected(self, g: str) -> bool:
        return all(n.startswith("unconnected-") for n in self.names.get(g, []))


def tie_joins(bg, parsed: dict) -> tuple[list, list, list]:
    """([(net, net)] the board's net ties join, [their refs], [facts]).
    A net tie's pads keep their own nets in the netlist; what joins them is
    the copper its footprint draws, so this reads that copper (check_net_tie's
    pieces) rather than the groups it declares: a bridge moved to silk joins
    nothing, and the pin it fed reads floating."""
    joins, refs, facts = [], [], []
    if bg is None:
        return joins, refs, facts
    pin_net = {(nd["ref"], nd["pin"]): net
               for net, nodes in parsed["nets"].items() for nd in nodes}
    on_copper = set(bg.copper_layers)
    for tie in bg.net_ties:
        ref = tie["ref"]
        copper = [g for g in tie["graphics"] if g["layer"] in on_copper]
        split = check_net_tie.pieces(
            tie["pads"], copper, {p.number for p in tie["pads"] if p.number})
        joined = []
        for piece in split:
            nets = sorted({pin_net[(ref, n)] for n in piece
                           if (ref, n) in pin_net})
            joins += list(zip(nets, nets[1:]))
            if len(nets) > 1:
                joined.append(nets)
        refs.append(ref)
        facts.append({"ref": ref, "pieces": split, "joins": joined})
    return joins, refs, facts


def netlist_board(netlist: Path, bg) -> tuple[Board, list]:
    """The Board for `netlist`, with the net ties on `bg` (the parsed
    .kicad_pcb, or None) joined as their copper joins them."""
    parsed = simlib.parse_netlist(netlist, fields=True)
    joins, refs, facts = tie_joins(bg, parsed)
    return Board(parsed, joins=joins, ties=refs), facts


class Resolver:
    def __init__(self, board: Board, kb: dict, mcu: dict | None,
                 mcu_pulls: dict | None = None):
        self.b, self.kb, self.mcu = board, kb, mcu
        # {(mcu ref, pin): (volts, ohm, label)}: MCU pins whose own reset
        # pull counts (check_reset_pulls); the strap check leaves it empty
        self.mcu_pulls = mcu_pulls or {}
        self.osc = kb["oscillators"]
        self.parts = {}
        for ref in board.pins:
            val = board.value(ref)
            for row in kb.get("parts") or []:
                if row["_match"].search(val):
                    self.parts[ref] = row
                    break
        self.enable_net = None
        if mcu:
            for pin, meta in board.pins[mcu["ref"]].items():
                if meta["name"] in [e.upper() for e in mcu["row"]["enable"]]:
                    self.enable_net = board.net(mcu["ref"], pin)

    def part_vdd(self, ref: str) -> float:
        for meta in self.b.pins.get(ref, {}).values():
            if re.match(r"^(VCC|VDD|VDDIO|VIO|3V3|VDD3P3)", meta["name"]):
                v = self.b.rail(self.b.group[meta["net"]])
                if v:
                    return v
        return DEFAULT_VDD

    def is_osc(self, ref: str) -> bool:
        if not self.osc["_refs"].match(ref):
            return False
        return any(self.osc["_output"].match(m["name"])
                   for m in self.b.pins[ref].values())

    def reset_follows_mcu(self, ref: str, row: dict) -> bool:
        names = [n.upper() for n in (row.get("reset") or [])]
        for pin, meta in self.b.pins[ref].items():
            if meta["name"] in names and self.enable_net \
                    and self.b.net(ref, pin) == self.enable_net:
                return True
        return False

    def contributions(self, g: str, event: str, skip: set, series: float = 0,
                      depth: int = 0, seen: frozenset = frozenset()) -> dict:
        """Pulls, drivers and unknown pins on net group g, seen through
        `series` ohms. skip: (ref, pin) pairs not to count (the observer)."""
        out = {"pulls": [], "drivers": [], "unknown": [], "resistors": []}
        seen = seen | {g}
        v = self.b.rail(g)
        if v is not None:
            out["pulls"].append((v, series, self.b.label(g)))
            return out
        for ref, pin in self.b.nodes.get(g, []):
            if (ref, pin) in skip:
                continue
            meta = self.b.pins[ref][pin]
            p = prefix(ref)
            where = f"{ref}.{pin} ({meta['name'] or self.b.value(ref)})"
            if (ref, pin) in self.mcu_pulls:
                pv, ohm, label = self.mcu_pulls[(ref, pin)]
                out["pulls"].append((pv, series + ohm, label))
                continue
            if self.mcu and ref == self.mcu["ref"]:
                continue  # its other pins are inputs at reset
            if p == "R" and len(self.b.pins[ref]) == 2:
                r = engcalc.parse_value(self.b.value(ref))
                other = [q for q in self.b.pins[ref] if q != pin][0]
                og = self.b.net(ref, other)
                if r is None:
                    out["unknown"].append(f"{ref} (value "
                                          f"{self.b.value(ref)!r})")
                    continue
                if og in seen or depth >= MAX_DEPTH:
                    continue
                sub = self.contributions(og, event, skip, series + r,
                                         depth + 1, seen)
                if sub["pulls"] or sub["drivers"]:
                    out["resistors"].append(ref)
                for k in out:
                    out[k] += sub[k]
                continue
            row = self.parts.get(ref)
            if row is not None:
                if row["kind"] == "expander" and row["_pins"].match(
                        meta["name"]):
                    if event == "mcu_reset" and not \
                            self.reset_follows_mcu(ref, row):
                        out["drivers"].append({
                            "kind": "firmware", "series": series,
                            "where": where})
                    elif row.get("pull"):
                        pv = (self.part_vdd(ref) if row["pull"]["dir"] == "up"
                              else 0.0)
                        out["pulls"].append(
                            (pv, series + row["pull"]["ohm"],
                             f"{where} internal {row['pull']['dir']}"))
                    continue
                if row["kind"] == "input" and row["_pins"].match(
                        meta["name"]):
                    continue
                if row["kind"] == "expander":
                    continue  # INT, SCL/SDA, address pins: no drive at reset
            if self.is_osc(ref):
                if self.osc["_output"].match(meta["name"]):
                    out["drivers"].append(self.osc_drive(ref, event, series,
                                                         where, seen))
                continue
            if p in PASSIVE_PREFIXES or ref in self.b.shorts \
                    or PASSIVE_VALUE.match(self.b.value(ref) or ""):
                continue
            if p in CONNECTOR_PREFIXES:
                out["unknown"].append(f"{where}, a connector")
                continue
            out["unknown"].append(f"{where} {self.b.value(ref)}".strip())
        return out

    def osc_drive(self, ref, event, series, where, seen) -> dict:
        ens = [(pin, m) for pin, m in self.b.pins[ref].items()
               if self.osc["_enable"].match(m["name"])]
        d = {"kind": "clock", "series": series, "where": where}
        if not ens:
            d["why"] = "no enable pin"
            return d
        pin, _ = ens[0]
        eg = self.b.net(ref, pin)
        if self.b.unconnected(eg):
            d["why"] = "enable pin open"
            return d
        st = self.state(eg, event, skip={(ref, pin)},
                        vdd=self.part_vdd(ref), vil=0.3, vih=0.7,
                        seen=seen)
        en = st["state"]
        if en == "low":
            d["kind"] = "off"
        elif en in ("high", "floating"):
            d["why"] = f"enable {self.b.label(eg)} {en}"
        else:
            d["kind"] = "maybe_clock"
            d["why"] = f"enable {self.b.label(eg)} {st['text']}"
        return d

    def state(self, g, event, skip=frozenset(), vdd=DEFAULT_VDD, vil=0.25,
              vih=0.75, internal=None, seen=frozenset()) -> dict:
        """The level of net group g: high | low | undefined | floating |
        toggling | may_toggle | firmware, with the pulls behind it."""
        c = self.contributions(g, event, set(skip), seen=frozenset(seen))
        pulls = list(c["pulls"])
        if internal:
            pulls.append(internal)
        drivers = [d for d in c["drivers"] if d["kind"] != "off"]
        res = {"unknown": c["unknown"], "pulls": [p[2] for p in pulls],
               "drivers": drivers, "resistors": sorted(set(c["resistors"]))}
        for kind, st in (("clock", "toggling"), ("maybe_clock", "may_toggle"),
                         ("firmware", "firmware")):
            hits = [d for d in drivers if d["kind"] == kind]
            if hits:
                d = hits[0]
                text = {"toggling": f"a clock from {d['where']}",
                        "may_toggle": f"maybe a clock from {d['where']}",
                        "firmware": f"whatever firmware left on "
                                    f"{d['where']}"}[st]
                if d.get("why"):
                    text += f" ({d['why']})"
                return {**res, "state": st, "volts": None, "text": text}
        hard = [p for p in pulls if p[1] == 0]
        if hard:
            volts = hard[0][0]
        elif pulls:
            gsum = sum(1 / p[1] for p in pulls)
            volts = sum(p[0] / p[1] for p in pulls) / gsum
        else:
            return {**res, "state": "floating", "volts": None,
                    "text": "floating (no pull)"}
        if volts >= vih * vdd:
            st = "high"
        elif volts <= vil * vdd:
            st = "low"
        else:
            st = "undefined"
        pulls_txt = ", ".join(
            f"{p[2]}{'' if p[1] == 0 else f' {p[1] / 1000:.3g} k'}"
            for p in pulls)
        return {**res, "state": st, "volts": volts,
                "text": f"{volts:.2f} V, {st} (VIL {vil * vdd:.2f} / VIH "
                        f"{vih * vdd:.2f} V; {pulls_txt})"}


# refs a chip or module is drawn with. Only on these is an MCU looked for
# past the start of its Value (after a type word: "WiFi module ESP-12F",
# "MCU, STM32F103C8T6") and in its symbol and footprint names
MODULE_PREFIXES = {"U", "IC", "M", "MOD", "A", "MCU", "MK", "CPU"}
# where a known family name may start inside a Value: after a space, a comma
# or a bracket, never inside a longer word ("PRESP-12F" is no ESP-12F)
VALUE_WORD = re.compile(r"[\s,;(\[]+(?=\S)")
# pins only an MCU's boot logic has; EN counts only beside IO0, since every
# regulator has an EN and every quad-SPI flash an IO0
STRAP_PINS_ALONE = {"BOOT0", "CHIP_PU"}
# a dev board drawn as one part (a D1 mini, a Nano) names its pins as the
# header prints them: D0.., A0.., RX/TX, RST, VIN/3V3/5V
BOARD_D = re.compile(r"^D\d+$")
BOARD_A = re.compile(r"^A\d+$")
BOARD_RST = {"RST", "RESET", "~RESET", "/RESET", "NRST"}
BOARD_PWR = {"VIN", "3V3", "3.3V", "+3V3", "5V", "+5V", "VUSB", "VBUS"}


def board_pin_names(board: Board, ref: str) -> list[str]:
    """The header-style pins that mark a part as a dev-board carrier (at
    least three Dn, an RST and a VIN/3V3/5V pin, and an An or RX/TX), []
    for any other part: a 74HC's D0..D7 or an SRAM's A0.. and D0.. have
    no RST and no supply pin named that way."""
    names = set()
    for meta in board.pins.get(ref, {}).values():
        names.update(t.strip().upper() for t in re.split(r"[/,]",
                                                         meta["name"]))
    d = sorted((n for n in names if BOARD_D.match(n)),
               key=lambda n: int(n[1:]))
    a = sorted((n for n in names if BOARD_A.match(n)),
               key=lambda n: int(n[1:]))
    rst = sorted(names & BOARD_RST)
    pwr = sorted(names & BOARD_PWR)
    uart = sorted(names & {"RX", "TX", "RXD", "TXD"})
    if len(d) < 3 or not rst or not pwr or not (a or uart):
        return []
    span = f"{d[0]}..{d[-1]}"
    return [span] + ([f"{a[0]}..{a[-1]}"] if a else []) + uart + rst + pwr


def part_names(board: Board, ref: str) -> list[tuple[str, str]]:
    """[(where, text)] an MCU family may be read from, in order: the Value;
    then, on a chip or module ref, each word of the Value after a type word
    or comma, the symbol's name (lib_id) and the footprint's name."""
    comp = board.comps.get(ref) or {}
    val = comp.get("value") or ""
    out = [("value", val)]
    if prefix(ref) not in MODULE_PREFIXES:
        return out
    out += [("value", val[m.end():]) for m in VALUE_WORD.finditer(val)]
    for where in ("lib_id", "footprint"):
        name = (comp.get(where) or "").rsplit(":", 1)[-1]
        if name:
            out.append((where, name))
    return out


def strap_pin_names(board: Board, ref: str) -> list[str]:
    """The boot-strap pin names a part carries that mark it as an MCU
    (BOOT0, CHIP_PU, or IO0 with EN), [] for any other part."""
    names = set()
    for meta in board.pins.get(ref, {}).values():
        names.update(t.strip() for t in re.split(r"[/,]", meta["name"]))
    found = sorted(names & STRAP_PINS_ALONE)
    if "IO0" in names and "EN" in names:
        found += ["IO0", "EN"]
    return found


def unknown_mcus(board: Board, kb: dict, known=()) -> dict[str, str]:
    """{ref: what it is} for parts that are an MCU no `mcus` row covers:
    a Value, symbol or footprint name kb mcu_like calls an MCU, a family
    name with none of its row's strap pins, or (on a chip ref) boot-strap
    pin names. Nothing about their straps or reset states can be judged."""
    like = kb.get("mcu_like")
    like = re.compile(like, re.I) if like else None
    out = {}
    for ref in sorted(board.pins):
        if ref in known:
            continue
        val = board.value(ref)
        names = part_names(board, ref)
        hit = next((i for i, (_, txt) in enumerate(names)
                    if any(r["_match"].search(txt)
                           for r in kb.get("mcus") or [])), None)
        if hit is not None:
            if hit:   # a family name past the Value, without its pins
                out[ref] = (f"{val}; {names[hit][0]} {names[hit][1]}, "
                            "but none of that row's strap pins").lstrip("; ")
            continue
        named = next((i for i, (_, txt) in enumerate(names)
                      if like and like.search(txt)), None)
        if named is not None:
            out[ref] = val if not named else \
                f"{val}; {names[named][0]} {names[named][1]}".lstrip("; ")
            continue
        if prefix(ref) in MODULE_PREFIXES:
            pins = strap_pin_names(board, ref)
            if pins:
                out[ref] = f"{val}; strap pins {', '.join(pins)}".lstrip("; ")
                continue
            pins = board_pin_names(board, ref)
            if pins:
                out[ref] = (f"carrier {val or ref}: board-style pins "
                            f"{', '.join(pins)}")
    return out


def mcu_verdict(known: list, unknown: dict[str, str]) -> str | None:
    """Why an MCU check judged nothing (None when it had an MCU to judge):
    the coverage line in place of a pass."""
    if any(not m["row"].get("no_straps") for m in known):
        return None
    if unknown:
        return ("reference/reset_states.yaml has no row for "
                + ", ".join(f"{r} ({v})" for r, v in sorted(unknown.items())))
    if known:
        # every MCU found is one with no boot-strap pin (a Nano's ATmega328)
        return "no straps: " + "; ".join(
            f"{m['ref']} ({m['value']}) {m['row'].get('why') or ''}".strip()
            for m in known)
    return "no MCU on the board"


def find_mcus(board: Board, kb: dict) -> list[dict]:
    """[{ref, row, value}] the parts a `mcus` row matches. The Value comes
    first; past it (a type word first, or the name only in the symbol or
    footprint) a match counts only when the part has one of the row's strap
    pins, else the part is left to unknown_mcus (no row), not guessed."""
    out = []
    for ref in sorted(board.pins):
        val = board.value(ref)
        for i, (where, txt) in enumerate(part_names(board, ref)):
            row = next((r for r in kb.get("mcus") or []
                        if r["_match"].search(txt)), None)
            if row is None:
                continue
            mcu = {"ref": ref, "row": row, "value": val}
            # a carrier row names a whole dev board ("D1 mini", "Arduino
            # Nano"), which no other part is called: its name counts in
            # the symbol or footprint too, pins or none
            if not i or row.get("carrier") or row.get("no_straps") or set(
                    row.get("straps") or {}) & set(mcu_pins(board, mcu)):
                if i:
                    mcu["found_by"] = f"{where} {txt}"
                out.append(mcu)
                break
    return out


def mcu_pins(board: Board, mcu: dict) -> dict[str, str]:
    """{canonical strap name: pin number} for one MCU."""
    aliases = {k.upper(): v.upper() for k, v in
               (mcu["row"].get("aliases") or {}).items()}
    out = {}
    for pin, meta in board.pins[mcu["ref"]].items():
        for tok in re.split(r"[/,]", meta["name"]):
            # GPIO12, GP12 and a Pico's GPIO26_ADC0 are all IO12 / IO26
            tok = re.sub(r"^(?:GPIO|GP)(\d+)(?:_.*)?$", r"IO\1",
                         tok.strip().upper())
            tok = aliases.get(tok, tok)
            out.setdefault(tok, pin)
    return out


def io_levels(board: Board, mcu: dict) -> tuple[float, float, float]:
    """(vdd, vil, vih) for one MCU's straps: the rail on the row's vdd_pins
    (the IO supply its boot pins sit on) where the netlist names one, else
    the row's vdd; VIL/VIH (x vdd) from the row's `levels` entry nearest
    that rail, else its vil/vih."""
    row = mcu["row"]
    vdd = row.get("vdd", DEFAULT_VDD)
    pat = row.get("_vdd_pins")
    if pat is not None:
        for pin, meta in sorted(board.pins[mcu["ref"]].items()):
            if pat.match(meta["name"]):
                v = board.rail(board.net(mcu["ref"], pin))
                if v:
                    vdd = v
                    break
    vil, vih = row.get("vil", 0.25), row.get("vih", 0.75)
    levels = row.get("levels") or []
    if levels:
        near = min(levels, key=lambda lv: abs(lv["vdd"] - vdd))
        vil, vih = near["vil"], near["vih"]
    return vdd, vil, vih


def pad_pos(bg, ref: str, pin: str):
    if bg is None:
        return None
    for p in bg.pads_of(ref=ref):
        if p.number == pin:
            return p.center
    return None


def check_mcu(board, kb, mcu, bg) -> tuple[list, list]:
    viols, facts = [], []
    row = mcu["row"]
    res = Resolver(board, kb, mcu)
    vdd, vil, vih = io_levels(board, mcu)
    pins = mcu_pins(board, mcu)
    unverified = "" if row.get("verified", False) else \
        " (reset_states.yaml: unverified)"
    for strap, spec in row["straps"].items():
        pin = pins.get(strap)
        if pin is None:
            continue
        g = board.net(mcu["ref"], pin)
        internal = None
        if spec.get("pull") in ("up", "down"):
            internal = (vdd if spec["pull"] == "up" else 0.0,
                        spec.get("ohm", row.get("pull_ohm", 45000)),
                        f"{mcu['ref']} internal {spec['pull']}"
                        if "ohm" not in spec else
                        f"{mcu['ref']} on-board {spec['pull']}")
        want = spec.get("want", "any")
        fact = {"mcu": mcu["ref"], "strap": strap, "pin": pin,
                "net": board.label(g), "want": want, "vdd": vdd}
        bad = {}
        floating = False
        unknown = []
        pull_refs = set()
        for event in EVENTS:
            st = res.state(g, event, skip={(mcu["ref"], pin)}, vdd=vdd,
                           vil=vil, vih=vih, internal=internal)
            fact[event] = st["text"]
            unknown = st["unknown"]
            ok = st["state"] == want or (
                want == "any" and st["state"] in ("high", "low", "undefined",
                                                  "floating")) or (
                want == "defined" and st["state"] in ("high", "low"))
            if not ok:
                bad[event] = st["text"]
                floating = floating or st["state"] == "floating"
                pull_refs.update(st["resistors"])
        if bad and floating and row.get("onboard") == "unknown":
            # a module that may pull this strap itself (an ESP-12F): left
            # floating by the board, its level is the module's, which no
            # datasheet here gives
            fact["not_judged"] = (
                f"{strap} is left floating by the board and {mcu['value']} "
                "may pull it on the module; reset_states.yaml doesn't know "
                "the module's own strap resistors")
            bad = {}
        facts.append(fact)
        pos = pad_pos(bg, mcu["ref"], pin)
        if bad:
            events = " and ".join(EVENT_TEXT[e] for e in bad)
            texts = sorted(set(bad.values()))
            viols.append(checklib.violation(
                SCRIPT, spec.get("severity", "error"), pos, None,
                board.label(g), [mcu["ref"]],
                f"{mcu['ref']} {strap} (pin {pin}, {board.label(g)}) must "
                f"read {WANT_TEXT.get(want, want)} at reset, but {events} it "
                "reads "
                f"{' / '.join(texts)}: {spec.get('why', '')}{unverified}",
                SOURCE, kind="strap_level", strap=strap, events=sorted(bad),
                states=bad, pull_refs=sorted(pull_refs)))
        elif unknown and want != "any":
            viols.append(checklib.violation(
                SCRIPT, "warning", pos, None, board.label(g), [mcu["ref"]],
                f"{mcu['ref']} {strap} (pin {pin}, {board.label(g)}) also "
                f"reaches {', '.join(sorted(set(unknown)))}, whose reset "
                "state hwde doesn't know: confirm each is an input or hi-Z "
                f"until the strap latches (or add the part to "
                "reset_states.yaml)", SOURCE, kind="strap_unknown",
                strap=strap, unknown=sorted(set(unknown))))
    return viols, facts


def check_enable_rc(board, mcu, bg) -> tuple[list, list]:
    """An EN pin with a bare pull-up (#1571). Espressif's design guidelines
    want an RC delay on CHIP_PU/CHIP_EN (10 k and 1 uF) so the chip leaves
    reset only after its supply has settled, or a reset chip where the
    supply rises slowly. Judged: the pull-up resistors from the EN net to a
    rail, in parallel, against the capacitors from it to ground; any other
    IC pin on the net (a supervisor, a USB bridge's line) holds EN itself
    and is left alone, a transistor or a button is not."""
    row = mcu["row"]
    spec = row.get("enable_rc")
    if not spec or row.get("carrier") or row.get("like"):
        return [], []   # a dev board (`like:` the chip) has its own RC
    names = [e.upper() for e in row.get("enable") or []]
    pin = next((p for p, m in sorted(board.pins[mcu["ref"]].items())
                if m["name"] in names), None)
    if pin is None:
        return [], []
    g = board.net(mcu["ref"], pin)
    if board.unconnected(g):
        return [], []   # a floating EN is pin_state's (netlist_audit)
    name = board.pins[mcu["ref"]][pin]["name"]
    fact = {"mcu": mcu["ref"], "pin": pin, "name": name,
            "net": board.label(g)}
    min_ms = float(spec.get("min_ms", 1))
    rail = board.rail(g)
    pulls, caps, drivers, cap_refs = [], 0.0, [], []
    if rail is not None:
        if rail <= 0:
            fact["skipped"] = "EN is on ground: the chip is held off"
            return [], [fact]
        pulls.append((0.0, board.label(g), None))
    else:
        for ref, p in board.nodes.get(g, []):
            if ref == mcu["ref"]:
                continue
            pre = prefix(ref)
            two = len(board.pins[ref]) == 2
            if two and pre in ("R", "C"):
                other = [q for q in board.pins[ref] if q != p][0]
                ov = board.rail(board.net(ref, other))
                val = engcalc.parse_value(board.value(ref))
                if pre == "R" and ov and ov > 0 and val:
                    pulls.append((val, board.label(board.net(ref, other)),
                                  ref))
                elif pre == "C" and ov == 0 and val:
                    caps += val
                    cap_refs.append(ref)
                continue
            if pre in PASSIVE_PREFIXES or pre in CONNECTOR_PREFIXES \
                    or pre == "R" or ref in board.shorts \
                    or PASSIVE_VALUE.match(board.value(ref) or ""):
                continue
            drivers.append(f"{ref}.{p} ({board.value(ref)})")
    if drivers:
        fact["driven_by"] = sorted(drivers)
        return [], [fact]
    if not pulls:
        fact["skipped"] = "no pull-up to a rail on EN"
        return [], [fact]
    if pulls[0][2] is None:
        ohm = 0.0
        pulled = f"tied straight to {pulls[0][1]}"
    else:
        ohm = 1 / sum(1 / r for r, _, _ in pulls)
        pulled = " and ".join(
            f"{ref} {board.value(ref)} to {lab}" for _, lab, ref in pulls)
    tau_ms = ohm * caps * 1e3
    fact.update(pull_ohm=ohm, cap_f=caps, rc_ms=round(tau_ms, 3),
                min_ms=min_ms)
    if caps and tau_ms >= min_ms * 0.999:
        return [], [fact]
    have = (f"{' + '.join(cap_refs)} to ground gives RC = {tau_ms:.2g} ms"
            if caps and ohm else
            f"{' + '.join(cap_refs)} to ground has no resistor to charge "
            "through" if caps else "no capacitor to ground")
    viol = checklib.violation(
        SCRIPT, "warning", pad_pos(bg, mcu["ref"], pin), None,
        board.label(g), [mcu["ref"]] + [r for _, _, r in pulls if r]
        + cap_refs,
        f"{mcu['ref']} {name} (pin {pin}, {board.label(g)}) is {pulled}, "
        f"but {have}: the chip leaves reset while its supply is still "
        "rising and may not boot, or loop in brown-out. Espressif's design "
        f"guidelines put an RC delay on it (10 kΩ and 1 µF; at least "
        f"{min_ms:g} ms here) or a reset supervisor driving it",
        SOURCE, kind="enable_rc", pin=pin, rc_ms=round(tau_ms, 3),
        min_ms=min_ms)
    return [viol], [fact]


# a 2-pad solder jumper by its symbol or footprint name, or its JP ref
JUMPER = re.compile(r"(Solder|Pin)?Jumper[-_ ]?2", re.I)
JUMPER_CLOSED = re.compile(r"Bridged|Closed", re.I)
NOT_FITTED = re.compile(r"\b(DNP|DNF|DNI|DO NOT (POPULATE|FIT)|NOT FITTED)\b",
                        re.I)
SET_QUIET = ("C", "TP", "H", "MH")   # no DC path


def set_network(board, bg, ref: str, pin: str, row: dict,
                stops=()) -> dict:
    """The resistors, 0 R links and 2-pad jumpers a resistor-set pin reaches,
    out to the rails: {start, legs: [{ref, kind, nets, ohm, closed}], why}.
    Walked on the netlist's own nets, since Board merges a 0 R link that a
    builder is meant to take off. why: the parts on it whose resistance
    isn't known (a switch, a transistor), which this doesn't look past.
    stops: more nets to end at, as a named rail does."""
    start = board.pins[ref][pin]["net"]
    on_net: dict[str, list] = {}
    for r, pins in board.pins.items():
        for q, m in pins.items():
            on_net.setdefault(m["net"], []).append((r, q))
    own = {n.upper() for n in row.get("own_pins") or []}
    legs, why, seen, todo = {}, [], {start}, [start]
    while todo:
        net = todo.pop()
        if net in stops or volts_from_name(net) is not None:
            continue
        for r, q in on_net.get(net, []):
            if (r, q) == (ref, pin) or r in legs:
                continue
            pins, val = board.pins[r], board.value(r)
            comp = board.comps.get(r) or {}
            drawn = f"{comp.get('lib_id') or ''} {comp.get('footprint') or ''}"
            pre = prefix(r)
            attrs = ((bg.footprints.get(r) or {}).get("attrs") or ()
                     if bg is not None else ())
            if pre in SET_QUIET or (r == ref and net == start
                                    and pins[q]["name"] in own):
                continue
            two = len(pins) == 2
            jumper = two and (pre == "JP" or JUMPER.search(drawn))
            # an open solder jumper is often marked DNP: it has no part to
            # fit, and a builder can still bridge it
            if not jumper and ("dnp" in attrs or NOT_FITTED.search(val)):
                continue
            leg = {"ref": r, "nets": [m["net"] for m in pins.values()],
                   "ohm": 0.0, "closed": True}
            if jumper:
                leg["kind"] = "jumper"
                leg["closed"] = (
                    len({board.group[n] for n in leg["nets"]}) == 1
                    if r in board.ties else
                    bool(JUMPER_CLOSED.search(f"{drawn} {val}")))
            elif two and pre == "R":
                leg["ohm"] = engcalc.parse_value(val)
                if leg["ohm"] is None:
                    why.append(f"{r} has no value this can read ({val!r})")
                    continue
                leg["kind"] = "resistor" if leg["ohm"] else "link"
            elif two and pre in SHORT_PREFIXES:
                leg["kind"] = "short"
                if r in board.ties:
                    leg["closed"] = len({board.group[n]
                                         for n in leg["nets"]}) == 1
            else:
                name = pins[q]["name"]
                why.append(f"{r}.{q} ({name or val}) is on its network")
                continue
            legs[r] = leg
            for n in leg["nets"]:
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
    return {"start": start, "legs": [legs[r] for r in sorted(legs)],
            "why": sorted(set(why))}


def set_ohms(net: dict, flip=()) -> float | None:
    """The resistance from the set pin to ground with the legs in `flip`
    changed over (a jumper bridged, a link or resistor taken off); inf when
    open, None when the pin also reaches a supply rail."""
    parent: dict[str, str] = {}

    def find(n):
        parent.setdefault(n, "GND" if volts_from_name(n) == 0 else n)
        parent.setdefault("GND", "GND")
        while parent[n] != n:
            n = parent[n]
        return n
    fitted = [g for g in net["legs"] if g["closed"] != (g["ref"] in flip)]
    for g in fitted:
        if not g["ohm"]:
            a, b = (find(n) for n in g["nets"])
            if a == "GND":
                a, b = b, a
            parent[a] = b
    pin = find(net["start"])
    if pin == "GND":
        return 0.0
    cond: dict[str, dict[str, float]] = {pin: {}, "GND": {}}

    def add(a, b, s):
        for x, y in ((a, b), (b, a)):
            cond.setdefault(x, {})[y] = cond.get(x, {}).get(y, 0.0) + s
    for g in fitted:
        if g["ohm"]:
            a, b = (find(n) for n in g["nets"])
            if a != b:
                add(a, b, 1 / g["ohm"])
    reach, todo = {pin}, [pin]
    while todo:
        for n in cond[todo.pop()]:
            if n not in reach:
                reach.add(n)
                if n != "GND":
                    todo.append(n)
    if any(volts_from_name(n) for g in net["legs"] for n in g["nets"]
           if find(n) in reach):
        return None
    # star-mesh: drop each inner node, joining its neighbours
    for n in [n for n in cond if n not in (pin, "GND")]:
        arms = list(cond.pop(n).items())
        total = sum(s for _, s in arms)
        for i, (a, sa) in enumerate(arms):
            cond[a].pop(n)
            for b, sb in arms[:i]:
                add(a, b, sa * sb / total)
    s = cond[pin].get("GND")
    return 1 / s if s else float("inf")


def check_set_pins(board, kb, bg) -> tuple[list, list]:
    """A solder jumper that picks a resistor-set pin's resistor (#1600). The
    resistors sit in parallel, so the jumper a builder bridges is right only
    if the default is off, and with the default off and no jumper bridged the
    pin is open. Each state a builder can leave the board in is worked out
    and held against the resistances the part's datasheet lists. Taking the
    default off is judged only where some jumper needs it off."""
    viols, facts = [], []
    rows = kb.get("set_pins") or []
    for ref in sorted(board.pins):
        if prefix(ref) not in MODULE_PREFIXES:
            continue
        lib = ((board.comps.get(ref) or {}).get("lib_id") or "")
        names = (board.value(ref), lib.split(":")[-1])
        row = next((r for r in rows
                    if any(r["_match"].search(n) for n in names)), None)
        if row is None:
            continue
        pin = next((p for p, m in sorted(board.pins[ref].items())
                    if m["name"] == row["pin"].upper()), None)
        if pin is None:
            continue
        label = board.pins[ref][pin]["net"]
        fact = {"ref": ref, "part": board.value(ref), "pin": pin,
                "name": row["pin"], "net": label}
        facts.append(fact)
        net = set_network(board, bg, ref, pin, row)
        legs = net["legs"]
        opens = [g["ref"] for g in legs
                 if g["kind"] == "jumper" and not g["closed"]]
        links = [g["ref"] for g in legs if g["closed"]
                 and g["kind"] in ("jumper", "link")]
        if not any(g["kind"] == "jumper" for g in legs):
            fact["skipped"] = "no solder jumper on it"
            continue
        if net["why"]:
            fact["not_judged"] = "; ".join(net["why"])
            continue
        tol = float(row.get("tol", 0.10))

        def setting(r):
            """The setting a resistance selects, None where the datasheet
            lists none, "" where this doesn't judge it."""
            if r is None or (r < 1 and row.get("ground_ok")):
                return ""
            if r < 1:
                return row.get("short")
            if r == float("inf"):
                return row.get("open")
            return next((b["gives"] for b in row["bands"]
                         if abs(r / b["ohm"] - 1) <= tol), None)
        base = set_ohms(net)
        if base is None:
            fact["not_judged"] = "a resistor pulls it to a supply rail"
            continue
        states = [("as built", base)]
        default = [r for r in links if set_ohms(net, {r}) != base]
        if not default:
            default = [g["ref"] for g in legs if g["kind"] == "resistor"
                       and set_ohms(net, {g["ref"]}) != base]
        kept = f" and {' and '.join(default)} still fitted" if default else ""
        for r in opens:
            ohm = set_ohms(net, {r})
            if ohm != base:
                states.append((f"with {r} bridged{kept}", ohm))
        if default and any(setting(r) is None for _, r in states[1:]):
            states.append((f"with {' and '.join(default)} off and no jumper "
                           "bridged", set_ohms(net, set(default))))
        fact["states"] = {t: "to a rail" if r is None else ohm_text(r)
                          for t, r in states}
        bad = [(t, r) for t, r in states if setting(r) is None]
        if not bad:
            continue
        listed = ", ".join(f"{ohm_text(b['ohm'])} {b['gives']}"
                           for b in row["bands"])
        if row.get("open"):
            listed += f", open {row['open']}"
        if row.get("short"):
            listed += f", tied to ground {row['short']}"
        viols.append(checklib.violation(
            SCRIPT, "warning", pad_pos(bg, ref, pin), None, label,
            [ref] + [g["ref"] for g in legs if g["kind"] != "short"],
            f"{ref} {row['pin']} (pin {pin}, {label}) reads its setting from "
            f"the resistance to ground ({listed}), but that is "
            + "; ".join(f"{ohm_text(r)} {t}" for t, r in bad)
            + ". The datasheet gives no setting for that, so what "
            f"{ref} does is not known. Keep one resistor always fitted and "
            "size the jumpers' resistors so each parallel value is a listed "
            "one, or pick the resistor with one switch", SOURCE,
            kind="set_resistor_jumper", pin=pin,
            states={t: None if r == float("inf") else round(r, 1)
                    for t, r in bad}))
    return viols, facts


def check_expanders(board, kb, mcu, bg) -> tuple[list, list]:
    viols, facts = [], []
    res = Resolver(board, kb, mcu)
    for ref, row in sorted(res.parts.items()):
        if row["kind"] != "expander":
            continue
        vdd = res.part_vdd(ref)
        used = 0
        for pin, meta in sorted(board.pins[ref].items(),
                                key=lambda kv: kv[0].zfill(4)):
            if not row["_pins"].match(meta["name"]):
                continue
            g = board.net(ref, pin)
            if board.unconnected(g):
                continue
            used += 1
            st = res.state(g, "por", vdd=vdd, vil=IO_VIL, vih=IO_VIH)
            facts.append({"part": ref, "pin": pin, "name": meta["name"],
                          "net": board.label(g), "por": st["text"]})
            pos = pad_pos(bg, ref, pin)
            if st["state"] == "undefined":
                viols.append(checklib.violation(
                    SCRIPT, "error", pos, None, board.label(g), [ref],
                    f"{ref} {meta['name']} ({board.label(g)}) comes up at "
                    f"{st['text']} at power-on, before firmware writes it: "
                    "make the pulls agree (one pull, or a part with no "
                    "internal pull-up)", SOURCE, kind="io_reset_undefined",
                    volts=checklib.rnd(st["volts"], 3)))
            for gate in gates_on(board, g):
                gref, gpin, gg = gate
                vth = fet_vth(kb, board.value(gref))
                if vth is None:
                    continue
                gst = res.state(gg, "por", vdd=vdd, vil=IO_VIL, vih=IO_VIH)
                if gst["volts"] is not None and gst["volts"] >= vth:
                    viols.append(checklib.violation(
                        SCRIPT, "error", pad_pos(bg, gref, gpin), None,
                        board.label(gg), [ref, gref],
                        f"{gref} ({board.value(gref)}) gate on "
                        f"{board.label(gg)} sits at {gst['volts']:.2f} V at "
                        f"power-on, from {ref} {meta['name']}, at or above "
                        f"its minimum VGS(th) {vth:g} V: a low-threshold "
                        "part conducts before firmware runs. Hold the gate "
                        "well below VGS(th) min until firmware drives it",
                        SOURCE, kind="fet_on_at_reset",
                        volts=checklib.rnd(gst["volts"], 3), vth_min=vth))
            if st["state"] == "floating" and not st["unknown"]:
                viols.append(checklib.violation(
                    SCRIPT, "warning", pos, None, board.label(g), [ref],
                    f"{ref} {meta['name']} ({board.label(g)}) floats from "
                    "power-on until firmware drives it: add a pull to the "
                    "level its load must see", SOURCE,
                    kind="io_reset_floating"))
        if used and mcu and not res.reset_follows_mcu(ref, row):
            how = ("has no RESET pin" if not row.get("reset")
                   else "its RESET pin isn't on the MCU's enable")
            viols.append(checklib.violation(
                SCRIPT, "warning", pad_pos(bg, ref, "1"), None, None,
                [ref, mcu["ref"]],
                f"{ref} ({board.value(ref)}) {how}, so its outputs keep "
                f"what firmware set through every {mcu['ref']} reset "
                "(watchdog, panic, EN): anything they enable stays on while "
                "the straps latch", SOURCE, kind="io_reset_holds"))
    return viols, facts


# An IC pin that switches its part (a load switch, regulator, LED driver)
# on: asserted means on for an enable, off for a shutdown. An enable is
# active high unless overbarred or n-named; a shutdown, sleep or standby
# pin is active low (the convention even when the symbol drops the bar).
ENABLE_NAMES = re.compile(r"^(N|N_)?(EN|ENA|ENABLE|EN[0-9]|CE|ON|PWR_?EN|"
                          r"LED_?EN|LOAD_?EN)(_?N|B)?$")
SHUTDOWN_NAMES = re.compile(r"^(N|N_)?(SHDN|SHUTDOWN|SLEEP|STBY|STANDBY|SDZ|"
                            r"SDN|SD_N|SDB)"
                            r"(_?N|B)?$")
DISABLE_NAMES = re.compile(r"^(N|N_)?(DIS|DISABLE|OFF|DRVOFF)(_?N|B)?$")
# a connector pin whose net or pin is a debug port: its pull is the point
DEBUG_NAMES = re.compile(r"JTAG|TMS|TCK|TDI|TDO|SWD|SWCLK|SWO", re.I)


def part_on(name: str, bar: bool, level: str) -> bool | None:
    """Whether a pin at `level` (high | low) leaves its part on; None if the
    pin doesn't switch the part."""
    low_named = bool(re.match(r"^N_?[A-Z]", name)
                     and not name.startswith(("NC", "ON"))) \
        or bool(re.search(r"(_N|[^A]B)$", name))
    if ENABLE_NAMES.match(name):
        active = "low" if bar or low_named else "high"
        return level == active
    if SHUTDOWN_NAMES.match(name):
        return level == "high"
    if DISABLE_NAMES.match(name):
        active = "low" if bar or low_named else "high"
        return level != active
    return None


def near_nodes(board, g) -> list[tuple]:
    """(ref, pin, net group) of every pin on net group g or one resistor
    away from it (the far side of that resistor)."""
    out = [(ref, pin, g) for ref, pin in board.nodes.get(g, [])]
    for ref, pin in board.nodes.get(g, []):
        if prefix(ref) == "R" and len(board.pins[ref]) == 2:
            other = [q for q in board.pins[ref] if q != pin][0]
            og = board.net(ref, other)
            if og != g and board.rail(og) is None:
                out += [(r, p, og) for r, p in board.nodes.get(og, [])
                        if r != ref]
    return out


SUPPLY_PIN_NAMES = re.compile(r"^(VCC|VDD|VCCQ?|VDDIO|VIN|V\+)$")
ANODE_NAMES = ("A", "ANODE", "A1", "A2")


def host_socket(board, ref: str) -> bool:
    """A part whose supply pin powers the board, not the other way round:
    its VCC net is no board rail and reaches nothing but diode anodes (the
    board's power input). It is a host's socket drawn as the part that
    plugs into it (a ROM emulator's 27-series EPROM symbol): the host
    drives its enables, so nothing on this board is switched on by them.
    A real memory or load sits on a board rail, or on a diode's cathode."""
    for pin, meta in board.pins[ref].items():
        if not SUPPLY_PIN_NAMES.match(meta["name"]):
            continue
        g = board.net(ref, pin)
        if board.unconnected(g) or board.rail(g) is not None:
            continue
        others = [(r, p) for r, p in board.nodes.get(g, []) if r != ref]
        if others and all(
                prefix(r) == "D"
                and board.pins[r][p]["name"].upper() in ANODE_NAMES
                for r, p in others):
            return True
    return False


def check_reset_pulls(board, kb, mcu, bg) -> tuple[list, list]:
    """Every MCU pin the chip pulls at reset (a strap's pull, or a pin in
    the row's reset_pulls: the ESP32-C3's JTAG pins) holds its net from
    power-on until firmware drives it. Where that net switches a load (a
    FET gate past VGS(th), a part's enable) the load comes up on before
    firmware runs; where it leaves the board on a connector with nothing
    but the MCU's own pull, whatever the connector feeds sees it."""
    viols, facts = [], []
    row = mcu["row"]
    vdd, vil, vih = io_levels(board, mcu)
    ohm = row.get("pull_ohm", 45000)
    pins = mcu_pins(board, mcu)
    unverified = "" if row.get("verified", False) else \
        " (reset_states.yaml: unverified)"
    pulled = {}
    for name, spec in (row.get("straps") or {}).items():
        if spec.get("pull") in ("up", "down"):
            pulled[name] = {**spec, "strap": True}
    for name, spec in (row.get("reset_pulls") or {}).items():
        if spec.get("pull") in ("up", "down"):
            pulled.setdefault(name, {**spec, "strap": False})
    mpulls = {}
    for name, spec in pulled.items():
        pin = pins.get(name)
        if pin is not None:
            mpulls[(mcu["ref"], pin)] = (
                vdd if spec["pull"] == "up" else 0.0, spec.get("ohm", ohm),
                f"{mcu['ref']} {name} internal {spec['pull']}")
    res = Resolver(board, kb, mcu, mcu_pulls=mpulls)
    for name, spec in sorted(pulled.items()):
        pin = pins.get(name)
        if pin is None:
            continue
        g = board.net(mcu["ref"], pin)
        if board.unconnected(g):
            continue
        st = res.state(g, "por", vdd=vdd, vil=vil, vih=vih)
        facts.append({"mcu": mcu["ref"], "pin": pin, "name": name,
                      "net": board.label(g), "pull": spec["pull"],
                      "por": st["text"]})
        if st["state"] in ("toggling", "may_toggle", "firmware"):
            continue
        pos = pad_pos(bg, mcu["ref"], pin)
        head = (f"{mcu['ref']} {name} (pin {pin}, {board.label(g)}) is "
                f"pulled {spec['pull']} by the chip from reset until "
                "firmware drives it")
        why = f" ({spec['why']})" if spec.get("why") else ""
        seen = set()
        for ref, rpin, gg in near_nodes(board, g):
            if ref == mcu["ref"] or (ref, rpin) in seen:
                continue
            seen.add((ref, rpin))
            meta = board.pins[ref][rpin]
            gst = st if gg == g else res.state(gg, "por", vdd=vdd,
                                               vil=IO_VIL, vih=IO_VIH)
            if prefix(ref) == "Q" and meta["name"] in GATE_NAMES:
                vth = fet_vth(kb, board.value(ref))
                if vth is None or gst["volts"] is None \
                        or gst["volts"] < vth:
                    continue
                viols.append(checklib.violation(
                    SCRIPT, "warning", pad_pos(bg, ref, rpin), None,
                    board.label(gg), [mcu["ref"], ref],
                    f"{head}{why}, so {ref} ({board.value(ref)}) gate on "
                    f"{board.label(gg)} sits at {gst['volts']:.2f} V, at or "
                    f"above its minimum VGS(th) {vth:g} V: its load is on "
                    "before firmware runs. Hold the gate off with a pull "
                    "the chip's can't beat, or use a pin with no reset "
                    f"pull{unverified}", SOURCE, kind="load_on_at_reset",
                    pin=name, volts=checklib.rnd(gst["volts"], 3),
                    vth_min=vth))
                continue
            if prefix(ref) in PASSIVE_PREFIXES + CONNECTOR_PREFIXES \
                    or ref in board.shorts or prefix(ref) == "R" \
                    or PASSIVE_VALUE.match(board.value(ref) or ""):
                continue
            if gst["state"] not in ("high", "low"):
                continue
            if host_socket(board, ref):
                continue  # the host's pins, not a load on this board
            on = part_on(meta["name"], meta.get("bar", False),
                         gst["state"])
            if not on:
                continue
            viols.append(checklib.violation(
                SCRIPT, "warning", pad_pos(bg, ref, rpin), None,
                board.label(gg), [mcu["ref"], ref],
                f"{head}{why}, so {ref} {meta['name']} "
                f"({board.value(ref)}) reads {gst['state']} and the part "
                "is on before firmware runs. Hold it off with an external "
                f"pull, or use a pin with no reset pull{unverified}",
                SOURCE, kind="load_on_at_reset", pin=name,
                part_pin=meta["name"]))
        if spec["strap"] or spec.get("offboard") is False:
            continue  # a boot pin on a programming header is meant to be
        ext = [p for p in st["pulls"] if not p.startswith(f"{mcu['ref']} ")]
        conns = [f"{ref}.{rpin}" for ref, rpin in board.nodes.get(g, [])
                 if prefix(ref) in CONNECTOR_PREFIXES]
        if not conns or ext or st["unknown"] and any(
                not u.endswith("a connector") for u in st["unknown"]):
            continue
        names = " ".join(board.names.get(g, [])) + " " + " ".join(
            board.pins[c.split(".")[0]][c.split(".")[1]]["name"]
            for c in conns)
        if DEBUG_NAMES.search(names):
            continue
        viols.append(checklib.violation(
            SCRIPT, "warning", pos, None, board.label(g), [mcu["ref"]],
            f"{head}{why}, and the net leaves the board on "
            f"{', '.join(sorted(conns))} with nothing else holding it: "
            f"whatever is plugged in sees it {st['state']} from power-on "
            "and through every reset (an LED strip or a load switch "
            "comes on early). Add an external pull to the idle level, or "
            f"move the signal to a pin with no reset pull{unverified}",
            SOURCE, kind="reset_pull_offboard", pin=name))
    return viols, facts


GATE_NAMES = ("G", "GATE")


def gates_on(board, g) -> list[tuple]:
    """(ref, pin, gate net group) of every FET gate on net group g or one
    resistor away from it."""
    groups = [g]
    for ref, pin in board.nodes.get(g, []):
        if prefix(ref) == "R" and len(board.pins[ref]) == 2:
            other = [q for q in board.pins[ref] if q != pin][0]
            groups.append(board.net(ref, other))
    out = []
    for gg in groups:
        for ref, pin in board.nodes.get(gg, []):
            if prefix(ref) == "Q" and \
                    board.pins[ref][pin]["name"] in GATE_NAMES:
                out.append((ref, pin, gg))
    return out


def fet_vth(kb: dict, value: str) -> float | None:
    for row in kb.get("fets") or []:
        if re.search(row["match"], value or "", re.I):
            return row["vth_min"]
    return None


def find_netlist(pcb: Path) -> Path | None:
    own = pcb.with_suffix(".net")
    if own.is_file():
        return own
    nets = sorted(pcb.parent.glob("*.net"))
    return nets[0] if len(nets) == 1 else None


def check(pcb: Path, netlist: Path | None = None, kb: dict | None = None,
          cons: dict | None = None):
    kb = load_kb() if kb is None else kb
    bg = geom.load_board(pcb)
    netlist = netlist or find_netlist(pcb)
    if netlist is None:
        mcus = [ref for ref, fp in bg.footprints.items()
                if any(r["_match"].search(fp.get("value") or "")
                       for r in kb.get("mcus") or [])]
        if not mcus:
            return [], {"netlist": None, "mcus": [],
                        "nothing_to_judge": "no netlist beside the board, "
                                            "and no known MCU on it"}
        return [checklib.violation(
            SCRIPT, "warning", None, None, None, mcus,
            f"{', '.join(sorted(mcus))}: no netlist beside {pcb.name} "
            f"({pcb.with_suffix('.net').name}), so the straps and reset "
            "states weren't checked: export it (kicad-cli sch export "
            "netlist)", SOURCE, kind="no_netlist")], {"netlist": None,
                                                      "mcus": mcus}
    board, ties = netlist_board(netlist, bg)
    viols, straps, ios = [], [], []
    mcus = find_mcus(board, kb)
    pulls, enables = [], []
    for mcu in mcus:
        v, f = check_mcu(board, kb, mcu, bg)
        viols += v
        straps += f
        v, f = check_reset_pulls(board, kb, mcu, bg)
        viols += v
        pulls += f
        v, f = check_enable_rc(board, mcu, bg)
        viols += v
        enables += f
    unknown = unknown_mcus(board, kb, known={m["ref"] for m in mcus})
    hosts = {m["ref"] for m in mcus} | set(unknown)
    ways = []
    for mcu in mcus:
        v, f = way_in.check(board, mcu, mcu_pins(board, mcu), bg, pad_pos,
                            hosts)
        viols += v
        ways += f
    v, f = check_expanders(board, kb, mcus[0] if mcus else None, bg)
    viols += v
    ios += f
    v, set_pins = check_set_pins(board, kb, bg)
    viols += v
    v, pd_straps = power_on.check_pd_straps(board, kb, bg, pad_pos)
    viols += v
    v, pd_asks = pd_request.check(board, kb, bg, pad_pos, cons, set_network,
                                  set_ohms)
    viols += v
    v, senses = power_on.check_sense_reset(board, kb, bg, pad_pos)
    viols += v
    for ref, val in sorted(unknown.items()):
        viols.append(checklib.violation(
            SCRIPT, "warning", None, None, None, [ref],
            f"{ref} ({val}) looks like an MCU reference/reset_states.yaml "
            "has no row "
            "for, so its straps and reset pulls weren't judged: add its row "
            "from its datasheet", SOURCE, kind="mcu_unknown"))
    seen = {"netlist": str(netlist),
            "mcus": [m["ref"] for m in mcus],
            "mcus_unknown": sorted(unknown),
            "straps": straps, "reset_pulls": pulls,
            "enables": enables, "set_pins": set_pins,
            "ways_in": ways,
            "pd_straps": pd_straps, "pd_requests": pd_asks, "sense_reset": senses,
            "expander_pins": ios, "net_ties": ties}
    left = [f"{f['mcu']} {f['strap']}: {f['not_judged']}" for f in straps
            if f.get("not_judged")]
    left += [f"{f['ref']} {f['name']}: {f['not_judged']}"
             for f in set_pins + pd_straps + pd_asks + senses
             if f.get("not_judged")]
    if left:
        seen["not_judged"] = left
    no_straps = [m["ref"] for m in mcus if m["row"].get("no_straps")]
    if no_straps:
        seen["no_straps"] = no_straps
    why = mcu_verdict(mcus, unknown)
    judged = (any(f.get("states") for f in set_pins)
              or any("codes" in f or "mohm" in f for f in pd_straps + senses)
              or any(f["asks_v"] and f["designed_v"] for f in pd_asks
                     if "asks_v" in f))
    if why and not ios and not judged:
        seen["nothing_to_judge"] = why
    return viols, seen


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--netlist")
    ap.add_argument("--constraints", help="constraints.json (pd_source)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    nl = Path(args.netlist) if args.netlist else None
    if nl is not None and not nl.is_file():
        raise checklib.CheckError(f"netlist not found: {nl}")
    cons = (checklib.load_json(args.constraints, "constraints")
            if args.constraints else None)
    viols, seen = check(pcb, nl, cons=cons)
    return checklib.report(SCRIPT, pcb, viols, checked=[seen],
                           nothing_to_judge=seen.get("nothing_to_judge"),
                           not_judged=seen.get("not_judged")), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
