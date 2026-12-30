#!/usr/bin/env python
"""check_pinouts.py - is an off-board connector wired to its standard? (#1027)

Reads the board's netlist and judges each connector that an off-board mate
plugs into against reference/connector_pinouts.yaml (each row cites the
document that fixes the pinout):

 - pinout_mismatch: a pin of a standard connector carries the wrong role.
     jtag (found by the IC pins named TCK/TMS/TDI/TDO its nets reach, and
       the row's ground and supply pins): a header pin meets an IC pin of
       another JTAG function, judged at the IC end, as net names can agree
       with the header while the IC end is wrong (sizif rev.C: U6's TDO on
       pin 1, TCK).
     audio_jack (a part with pins named T, R/R1/R2, S): ground or common on
       the tip, left or right off T and R1, or ground on R1 of a headset
       (TRRS) jack, which neither CTIA nor OMTP allows (echoplayer rev2: the
       common on the tip).
     header (a part whose footprint and value fit the row's `shape`, found
       by its name (Qwiic, Pmod, SWD), by the row's signals on its nets
       (SWDIO and SWCLK, SDA and SCL: the IC pin function, else the net
       name) or by its ground and supply pins (a Pi 40-pin header): a GND
       pin off ground, a SUPPLY pin on ground or another rail's volts, or a
       signal pin on a rail or carrying another of the standard's signals
       (a Qwiic port with SDA and SCL crossed; a Cortex SWD header with
       SWCLK on the SWDIO pin).
     stated (constraints.json "pinouts": [{"ref", "standard"}], a mate with
       no standard of its own): a GND pin off ground, a SUPPLY pin on ground
       or a signal pin on a ground or supply rail (bed-lift v0.2: the hall
       supply and GND swapped on pins 2 and 3).
     power (#1190): a power-entry connector's + contact on ground, or its -
       contact on a positive rail (a named rail, or a VIN/VBAT/VBUS/VCC
       name; not one a current shunt joins to ground, as a pack's BAT_N is):
       the supply reversed. An XT30 on a stock AMASS_XT30 footprint
       is judged by its marked polarity; a barrel jack on a stock
       Connector_BarrelJack footprint only when its polarity is stated
       (constraints.json "pinouts" barrel-centre-positive/-negative, or a
       Value such as "centre positive"). A barrel jack with no stated
       polarity, an XT30 or barrel jack on a footprint whose pad numbering
       no source fixes, and a JST-PH 2-pin on a battery net (no maker
       pinout found; state one) are listed in `connectors` with not_judged.
 - pinout_supply_volts: the supply the board feeds on the connector's power
   pins sits at other volts than the mate needs (bed-lift v0.2: the hall
   sensors' VHALL is U4's output, U4 on +3.3V, where they want 5 V). A
   net's volts come from its name (+5V, 3V3), else from the one IC driving
   it: the highest rail on that IC's other pins.
 - debug_vtref_open, debug_vtref_rail (#1626, scripts/lib/debug_vtref.py):
   the supply pin of an SWD header (cortex-swd-10, tc2030-swd) that is
   unwired or reaches no supply, or sits on another rail than the MCU its
   SWDIO and SWCLK reach: the probe takes its signal level from that pin.
   The entry's `vtref` says what it was held to, or why it wasn't judged.
 - jack_contact_open: a barrel jack whose centre or sleeve contact is
   unwired, by the jack_part row that says which pad is which; a net with no
   other part on it counts as unwired. A supply on the switch contact works
   on the bench with no plug in and never through one, whatever the
   polarity. jack_contacts_joined: both contacts on one net, or the switch
   contact on the centre's net with the sleeve wired: with no plug in, the
   switch rests on the sleeve and shorts the supply.
 - pinout_unknown (warning): a barrel jack no jack_part row covers.
 - connector_over_current: a power-entry connector asked for more amps
   (constraints.json power[].loads for it, else the net's current_a) than
   its rating: the jack_part row's rated_a (the whole jack), or "pinouts":
   [{"ref", "rated_a", "source"}] (per contact, times the contacts on that
   net). The ground contacts must carry it all back: the supplies coming
   in add up there and so do those going out, a negative rail counting
   the other way; the larger of the two sums is what they are held to.
   A net whose power entry has no "loads" doesn't say which way it goes
   here: an error only if the ground is over whichever way it goes, else a
   warning if it is over with every such supply coming in.
   connector_unrated (warning): 2 A or more through one with no rating
   recorded, on one supply or on the ground of several.
 - pinout_unresolved (warning): a ref or standard named in "pinouts" that
   the board or the table doesn't have.
 - wired_or_push_pull (#1087, scripts/mate_needs.py): a push-pull output on
   a line every device pulls low against a pull-up (I2C SDA/SCL, UM10204
   3.1.1; the Apple II slot's open-collector lines): a bus transceiver
   whose OE and DIR are tied so its side on the line drives (byte-hamr
   Rev 2: U14, a 74LVC8T245, on the slot's IRQ, NMI, DMA, INH and RES), or
   a TXB01xx whose
   OE is not grounded. Drivers are found by value in
   reference/mate_needs.yaml; one whose OE or DIR is driven by logic is
   listed, not judged.
 - pulsed_load_no_bulk (#1090, scripts/mate_needs.py): a connector to a
   load that draws in pulses (a LIDAR-Lite, a GSM module) with no capacitor
   of bulk_uf_min or more on its named supply nets, or with --pcb none
   within bulk_mm of its pad (identidem v7.5: J7, a ToF LiDAR on /3.3V
   with none).
 - bus_driver_contention (scripts/mate_needs.py): two outputs on one net,
   one always on (a push-pull gate, or a 3-state part with OE tied on),
   such as a Z80 bus strobe also driven by a 74HC gate. Output kinds come
   from the datasheets, listed in reference/mate_needs.yaml bus_drivers.
 - i2c_single_master (scripts/mate_needs.py): a master that cannot
   arbitrate (TUSB8041 in master mode) sharing its I2C bus with an IC that
   is not its EEPROM, with no mux or isolator between them.

    check_pinouts.py --pcb B.kicad_pcb [--netlist B.net] [--constraints C]
    check_pinouts.py --sch B.kicad_sch [--constraints C]

With --pcb alone it reads <stem>.kicad_sch beside the board (KiCad 4/5:
<stem>.sch), else <stem>.net. A board with no such connector is
nothing_to_judge.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

import yaml  # noqa: E402

import check_current  # noqa: E402
import checklib  # noqa: E402
import debug_vtref  # noqa: E402

SCRIPT = "check_pinouts"
SOURCE = "pinouts"
TABLE = Path(__file__).resolve().parent.parent / "reference" / "connector_pinouts.yaml"
JTAG = ("TCK", "TMS", "TDI", "TDO")
CONN_RE = re.compile(r"^(J|P|CN|X|XS|XP)\d", re.I)
# the refs a supply comes in on: those, and a terminal block, USB socket,
# DC jack or battery holder named as one
ENTRY_RE = re.compile(r"^(J|P|CN|X|XS|XP|CON|TB|USB|DC|BT)\d", re.I)
IC_RE = re.compile(r"^(U|IC)\d", re.I)
ROLE_WORDS = {
    "LEFT": {"L", "LEFT", "HPL", "LOUT", "OUTL", "LO"},
    "RIGHT": {"R", "RIGHT", "HPR", "ROUT", "OUTR", "RO"},
    "GND": {"GND", "AGND", "COM", "COMMON", "SLEEVE"},
    "MIC": {"MIC", "MICIN", "MIC_IN"},
}
# header rows: the words (of an IC pin function, else a net name) that
# carry each signal role; a role not listed here is its own word.
# power rows: a net is a positive rail by its volts, a leading +, or one of
# these words in its name
POWER_WORDS = {"VIN", "VBAT", "BAT", "BATT", "VBATT", "LIPO", "VBUS", "VCC",
               "VDD", "VSYS", "VPWR", "PWR", "VDC", "DCIN", "VMOT", "VM"}
BATTERY_WORDS = {"BAT", "VBAT", "BATT", "VBATT", "LIPO"}
BARREL_RE = re.compile(
    r"barrel|dc[_ -]?jack|PJ-0\d\d|DCJ\d|(?<![a-z])DC-?00\d|DC-IN[-_]TH",
    re.I)
# a connector carrying less than this needs no recorded rating to be quiet
UNRATED_A = 2.0
XT30_RE = re.compile(r"XT30", re.I)
JST_PH2_RE = re.compile(r"[SB]2B-PH", re.I)
SIGNAL_WORDS = {
    "SWDIO": {"SWDIO", "TMS", "SWD_IO"},
    "SWCLK": {"SWCLK", "TCK", "SWD_CLK"},
    "SWO": {"SWO", "TDO", "TRACESWO"},
    "NRESET": {"NRST", "NRESET", "RESET", "RST", "XRES"},
    "SDA": {"SDA"},
    "SCL": {"SCL"},
}


def load_table(path: Path = TABLE) -> dict:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(
        "standards", {})


def _role(spec) -> tuple[str, float | None]:
    if isinstance(spec, dict):
        return str(spec.get("role")), spec.get("volts")
    return str(spec), None


def _volts_from_name(net: str) -> float | None:
    from check_ratings import volts_from_name  # noqa: PLC0415
    if net.startswith("Net-(") or net.startswith("unconnected-"):
        return None
    return volts_from_name(net)


class Board:
    """The netlist, indexed: ref -> {pin: net}, and net -> members."""

    def __init__(self, parsed: dict):
        self.comps = parsed["components"]
        self.nets = parsed["nets"]
        self.pins: dict[str, dict[str, str]] = {}
        self.func: dict[tuple[str, str], str] = {}
        for net, members in self.nets.items():
            for m in members:
                self.pins.setdefault(m["ref"], {})[str(m["pin"])] = net
                self.func[m["ref"], str(m["pin"])] = m.get("pinfunction") or ""
        self._volts: dict[str, float | None] = {}

    def is_ground(self, net: str) -> bool:
        return _volts_from_name(net) == 0.0

    def volts(self, net: str) -> float | None:
        """Named rail volts, else the one IC driving it: the highest rail on
        that IC's other pins (a logic buffer's output sits at its VCC)."""
        if net in self._volts:
            return self._volts[net]
        v = _volts_from_name(net)
        if v is None:
            ics = {m["ref"] for m in self.nets.get(net, ())
                   if IC_RE.match(m["ref"] or "")}
            if len(ics) == 1:
                ic = next(iter(ics))
                rails = [_volts_from_name(n) for p, n in
                         self.pins.get(ic, {}).items() if n != net]
                rails = [r for r in rails if r is not None and r > 0]
                v = max(rails) if rails else None
        self._volts[net] = v
        return v

    def driver(self, net: str) -> str | None:
        ics = sorted({m["ref"] for m in self.nets.get(net, ())
                      if IC_RE.match(m["ref"] or "")})
        return ics[0] if len(ics) == 1 else None

    def jtag_at(self, net: str) -> list[tuple[str, str, str]]:
        """IC pins with a JTAG function on `net`, or one 2-pin resistor
        beyond it (a series resistor) when the net itself has none."""
        def on(n):
            out = []
            for m in self.nets.get(n, ()):
                if not IC_RE.match(m["ref"] or ""):
                    continue
                words = set(re.split(r"[^A-Z0-9]+",
                                     (m.get("pinfunction") or "").upper()))
                for f in JTAG:
                    if f in words:
                        out.append((f, m["ref"], str(m["pin"])))
            return out
        hits = on(net)
        if hits:
            return hits
        for m in self.nets.get(net, ()):
            ref = m["ref"] or ""
            if ref.upper().startswith("R") and len(self.pins.get(ref, {})) == 2:
                far = [n for p, n in self.pins[ref].items() if p != str(m["pin"])]
                if far and far[0] != net:
                    hits += on(far[0])
        return hits


def _cite(row: dict) -> str:
    """The source's title: its text up to the first comma, colon or '('."""
    return re.split(r"[,(:]", row.get("source", ""))[0].strip()


def _viol(kind, ref, net, msg, severity="error", **extra):
    return checklib.violation(SCRIPT, severity, None, None, net, [ref], msg,
                              SOURCE, kind=kind, **extra)


def judge_jtag(board: Board, ref: str, pins: dict, name: str, row: dict):
    """(violations, judged?) for one connector against a jtag row."""
    n = int(row.get("pins", 0)) or None
    if n and not all(p.isdigit() and 1 <= int(p) <= n for p in pins):
        return [], False  # unconnected pins drop out of the netlist
    at = {p: board.jtag_at(n) for p, n in pins.items()}
    funcs = {f for hits in at.values() for f, _, _ in hits}
    if len(funcs) < 3:
        return [], False
    if not all(p in pins and board.is_ground(pins[p]) for p in row["ground"]):
        return [], False
    if any(p in pins and board.is_ground(pins[p]) for p in row.get("supply", ())):
        return [], False
    out = []
    for p, spec in row["pinout"].items():
        role, _ = _role(spec)
        if role not in JTAG or p not in pins:
            continue
        hits = at[p]
        got = sorted({f for f, _, _ in hits})
        if hits and role not in got:
            ic = ", ".join(f"{r} pin {n} ({f})" for f, r, n in hits)
            out.append(_viol(
                "pinout_mismatch", ref, pins[p],
                f"{ref} pin {p} is {role} in the {name} pinout "
                f"({_cite(row)}), but its net "
                f"{pins[p]} meets {ic}: the programmer's {role} lands on the "
                f"IC's {'/'.join(got)}", pin=p, standard=name,
                expected=role, got=got))
    return out, True


def _jack_role(net: str, board: Board) -> str | None:
    if board.is_ground(net):
        return "GND"
    if net.startswith("Net-(") or net.startswith("unconnected-"):
        return None
    words = set(re.split(r"[^A-Z0-9]+", net.rsplit("/", 1)[-1].upper())) - {""}
    found = [r for r, ws in ROLE_WORDS.items() if words & ws]
    return found[0] if len(found) == 1 else None


def is_jack(board: Board, ref: str, pins: dict) -> bool:
    names = set(pins)
    return {"T", "S"} <= names and bool(names & {"R", "R1"})


def judge_jack(board: Board, ref: str, pins: dict, rows: dict):
    """(violations, standards it fits) for a 3.5 mm phone jack."""
    roles = {p: _jack_role(n, board) for p, n in pins.items()}
    trrs = {"R1", "R2"} <= set(pins)
    probs = []
    if roles.get("T") == "GND":
        probs.append(f"tip T is on {pins['T']}, the ground/common: every "
                     "headphone puts left on the tip")
    for p, r in roles.items():
        if r == "LEFT" and p != "T":
            probs.append(f"left ({pins[p]}) is on {p}, not the tip T")
        if r == "RIGHT" and p not in ("R", "R1"):
            probs.append(f"right ({pins[p]}) is on {p}, not ring 1")
    if trrs and roles.get("R1") == "GND":
        probs.append(f"ring 1 is on {pins['R1']}: a headset jack has ground "
                     "on ring 2 (CTIA) or the sleeve (OMTP)")
    fits = []
    for name, row in rows.items():
        known = [p for p in row["pinout"] if p in pins and roles.get(p)]
        if known and all(roles[p] == _role(row["pinout"][p])[0] for p in known):
            fits.append(name)
    if not probs:
        return [], fits
    want = "audio-trrs-ctia" if trrs else "audio-trs"
    msg = (f"{ref} is a 3.5 mm jack wired against the standard headphone "
           f"pinout ({_cite(rows[want])}): "
           + "; ".join(probs))
    gnd = next((pins[p] for p, r in roles.items() if r == "GND"), None)
    return [_viol("pinout_mismatch", ref, gnd, msg, standard=want,
                  roles={p: r for p, r in roles.items() if r})], fits


def judge_stated(board: Board, ref: str, pins: dict, name: str, row: dict):
    out = []
    want_v = None
    for p, spec in row["pinout"].items():
        role, volts = _role(spec)
        if role == "SUPPLY" and volts is not None:
            want_v = float(volts)
        if role == "NC" or p not in pins:
            continue
        net = pins[p]
        gnd = board.is_ground(net)
        rail = _volts_from_name(net)
        bad = None
        if role == "GND" and not gnd:
            bad = f"is GND for the mate but carries {net}"
        elif role == "SUPPLY" and gnd:
            bad = f"is the mate's supply but sits on ground ({net})"
        elif role not in ("GND", "SUPPLY") and (gnd or rail is not None):
            bad = f"is the mate's {role} but carries the rail {net}"
        if bad:
            out.append(_viol("pinout_mismatch", ref, net,
                             f"{ref} pin {p} {bad} ({name}: "
                             f"{_cite(row)})",
                             pin=p, standard=name, expected=role))
    if want_v is not None:
        power_pins = [p for p, s in row["pinout"].items()
                      if _role(s)[0] in ("GND", "SUPPLY") and p in pins]
        for p in power_pins:
            net = pins[p]
            if board.is_ground(net):
                continue
            v = board.volts(net)
            if v is None or abs(v - want_v) <= 0.05 * abs(want_v):
                continue
            how = ("" if _volts_from_name(net) is not None else
                   f", the output of {board.driver(net)} on its "
                   f"{v:g} V rail")
            out.append(_viol(
                "pinout_supply_volts", ref, net,
                f"{ref} feeds the mate's supply on pin {p} from {net} at "
                f"{v:g} V{how}, where {name} needs {want_v:g} V",
                pin=p, standard=name, volts=v, want_volts=want_v))
    return out


def _words(text: str) -> set[str]:
    return set(re.split(r"[^A-Z0-9]+", text.upper())) - {""}


def _positive(net: str) -> bool:
    """A positive supply rail, by its name: volts above 0, a leading +, or
    a POWER_WORDS word. An unnamed net is not one."""
    if net.startswith("Net-(") or net.startswith("unconnected-"):
        return False
    v = _volts_from_name(net)
    if v is not None:
        return v > 0
    name = net.rsplit("/", 1)[-1]
    return name.startswith("+") or bool(_words(name) & POWER_WORDS)


def _return_shunt(board: Board, net: str) -> str | None:
    """The current shunt that joins `net` to ground, or None: a battery's
    minus is often sensed there (BAT_N - 1 mOhm - GND), so its net is the
    return, whatever its name says."""
    from check_kelvin import SHUNT_OHMS  # noqa: PLC0415
    from engcalc import part_value  # noqa: PLC0415
    for m in board.nets.get(net, ()):
        ref = m["ref"] or ""
        # any pin on ground: a four-terminal shunt has two sense nets besides
        if not re.match(r"RS?\d", ref) or not any(
                n and board.is_ground(n)
                for n in board.pins.get(ref, {}).values()):
            continue
        ohms = part_value(board.comps.get(ref, {}).get("value"), "R")
        if ohms is not None and 0 < ohms <= SHUNT_OHMS:
            return ref
    return None


def judge_power(board: Board, ref: str, pins: dict, name: str, row: dict):
    """Violations of a power-entry connector against a power row: its +
    (SUPPLY) contact on ground, or its - (GND) contact on a positive rail.
    A net a current shunt joins to ground is the return for the - contact.
    Other nets (unnamed, or behind a protection diode) are not judged."""
    out = []
    for p, spec in row["pinout"].items():
        role, _ = _role(spec)
        if p not in pins or role not in ("GND", "SUPPLY"):
            continue
        net = pins[p]
        bad = None
        if role == "SUPPLY" and board.is_ground(net):
            bad = f"is + in {name} but sits on ground ({net})"
        elif role == "GND" and _positive(net) \
                and not _return_shunt(board, net):
            bad = f"is - in {name} but carries the rail {net}"
        if bad:
            out.append(_viol("pinout_mismatch", ref, net,
                             f"{ref} pin {p} {bad}: the supply comes in "
                             f"reversed ({_cite(row)})",
                             pin=p, standard=name, expected=role))
    return out


def _on_contacts(row: dict, part: dict) -> dict:
    """A barrel polarity row (centre on pin 1, sleeve on pin 2) moved to the
    pads a jack_part row names."""
    want = {"CENTRE": row["pinout"]["1"], "SLEEVE": row["pinout"]["2"]}
    return dict(row, pinout={p: want.get(r, "NC")
                             for p, r in part["contacts"].items()})


def jack_part(comp: dict, parts: dict) -> tuple[str, dict] | None:
    """The jack_part row for a barrel jack: by its part number, else by a
    footprint whose pad numbering a source fixes."""
    texts = {"lcsc": [comp.get("lcsc")],
             "mpn": [comp.get("mpn"), comp.get("value")]}
    for key, vals in texts.items():
        for name, row in parts.items():
            if row.get(key) and any(
                    re.search(row[key], v.strip(), re.I) for v in vals if v):
                return name, row
    fp = comp.get("footprint") or ""
    for name, row in parts.items():
        if row.get("footprint") and re.search(row["footprint"], fp, re.I):
            return name, row
    return None


def judge_contacts(board: Board, ref: str, pins: dict, row: dict):
    """A barrel jack with a current-carrying contact left unwired, or both
    on one net. The switch contact stands in for neither: a plug lifts it
    off the sleeve. A net no other part is on is a label, not a wire."""
    def wired(role):
        return {p: pins[p] for p, r in row["contacts"].items() if r == role
                and not pins.get(p, "unconnected-").startswith("unconnected-")
                and any(m["ref"] != ref for m in board.nets.get(pins[p], ()))}
    centre, sleeve, switch = (wired(r) for r in ("CENTRE", "SLEEVE", "SWITCH"))
    out = []
    both = set(centre.values()) & set(sleeve.values())
    if both:
        net = min(both)
        out.append(_viol("jack_contacts_joined", ref, net,
                         f"{ref}'s centre and sleeve contacts are both on "
                         f"{net}: a plug shorts its supply ({_cite(row)})"))
    elif sleeve and (rest := {n: p for p, n in switch.items()
                              if n in centre.values()}):
        net = min(rest)
        out.append(_viol("jack_contacts_joined", ref, net,
                         f"{ref}'s switch contact (pin {rest[net]}) is on "
                         f"{net} with the centre: with no plug in it rests on "
                         f"the sleeve and shorts {net} to "
                         f"{min(sleeve.values())} ({_cite(row)})",
                         pin=rest[net]))
    if all(n.startswith("unconnected-") for n in pins.values()):
        return out      # on the sheet and not used
    for role, got in (("CENTRE", centre), ("SLEEVE", sleeve)):
        if got:
            continue
        pad = next(p for p, r in row["contacts"].items() if r == role)
        msg = (f"{ref}'s {role.lower()} contact (pin {pad}) isn't wired, so "
               "no current can come in through the plug")
        net = None
        if switch and role == "SLEEVE":
            p, net = next(iter(switch.items()))
            msg += (f"; {net} is on pin {p}, the switch contact, which opens "
                    "as the plug goes in")
        out.append(_viol("jack_contact_open", ref, net,
                         f"{msg} ({_cite(row)})", pin=pad, expected=role))
    return out


def _power(constraints: dict) -> list[dict]:
    """The power entries; check_power_path refuses a list it can't read."""
    power = constraints.get("power")
    return [e for e in power if isinstance(e, dict)] \
        if isinstance(power, list) else []


def pin_current(constraints: dict, ref: str, net: str) -> float | None:
    """The amps constraints.json gives `ref` on `net`: power[].loads for
    the part, else the whole net's current_a (a 0 load is a sense tap)."""
    best = None
    for e in _power(constraints):
        if e.get("net") != net:
            continue
        loads = e.get("loads")
        a = loads.get(ref) if isinstance(loads, dict) else None
        a = e.get("current_a") if a is None else a
        a = check_current._amps(a)      # as the copper checks read it
        if a:
            best = max(best or 0.0, a)
    return best


def _left_out(constraints: dict, ref: str, net: str) -> bool:
    """The net has loads and they don't list `ref`: it feeds the net."""
    return any(e.get("net") == net and isinstance(e.get("loads"), dict)
               and ref not in e["loads"] for e in _power(constraints))


def _is_load(constraints: dict, ref: str, net: str) -> bool:
    return any(e.get("net") == net and isinstance(e.get("loads"), dict)
               and ref in e["loads"] for e in _power(constraints))


def _ground_return(board: Board, constraints: dict, ref: str, amps
                   ) -> tuple[float, float, list[str]]:
    """What the ground contacts carry back for the (amps, net) in `amps`:
    (at least, if every supply that doesn't say comes in here, those nets).
    Supplies in and supplies out return in opposite directions, and so do a
    positive and a negative rail; either side may be idle, so the larger sum
    is what the ground must take. A net's loads say which way it goes; one
    without loads may go either way, so the least is over both."""
    way, open_ = [0.0, 0.0], []
    for a, n in amps:
        below = (board.volts(n) or 0) < 0
        out = _is_load(constraints, ref, n)
        if out or _left_out(constraints, ref, n):
            way[out != below] += a
        else:
            open_.append((a, below, n))
    splits = {(way[0], way[1])}
    for a, _below, _n in open_:
        splits = {(round(x, 4), round(y, 4)) for s, t in splits
                  for x, y in ((s + a, t), (s, t + a))}
    for a, below, _n in open_:
        way[below] += a
    return min(max(s) for s in splits), max(way), sorted(n for *_, n in open_)


def _taken_as_source(constraints: dict, ref: str, net: str) -> str:
    """Says that `ref` got the net's whole current because the net's loads
    don't list it."""
    if _left_out(constraints, ref, net):
        return (f"; {net}'s loads don't list {ref}, so it is taken as "
                "where the supply comes in: list it if it is a load")
    return ""


def judge_rating(board: Board, ref: str, pins: dict, constraints: dict,
                 rated: float | None, source: str, whole: bool = False):
    """The current a power-entry connector is asked to carry against its
    rating per contact, out and back through ground; a warning when it
    carries UNRATED_A or more with none known. `whole`: the rating is the
    part's own (a barrel jack), so its pads don't add up."""
    amps = [(a, n) for n in set(pins.values()) if not board.is_ground(n)
            and (a := pin_current(constraints, ref, n)) is not None]
    if not amps:
        return []
    a, net = max(amps)
    ground = sorted(p for p, n in pins.items() if board.is_ground(n))
    least, likely, open_ = _ground_return(board, constraints, ref, amps)
    gnd = pins[ground[0]] if ground else None
    if rated is None:
        if ground and likely > a:
            a, net = likely, gnd
        return [] if a < UNRATED_A else [_viol(
            "connector_unrated", ref, net,
            f"{ref} is asked for {a:g} A on {net} and its rating isn't "
            "recorded: read it from the maker's drawing and state it in "
            "constraints.json pinouts {ref, rated_a, source}"
            + _taken_as_source(constraints, ref, net), "warning",
            current_a=a)]
    asked = [(a, n, sum(m == n for m in pins.values())) for a, n in amps]
    if ground:                          # it all comes back here
        asked.append((least, gnd, len(ground)))
    if whole:
        asked = [(a, net, 1)]
    a, net, ways = max(asked, key=lambda x: x[0] / x[2])
    if a <= rated * ways + 1e-9:
        if whole or not ground or likely <= rated * len(ground) + 1e-9:
            return []
        return [_viol(
            "connector_over_current", ref, gnd,
            f"{ref} is rated {rated:g} A a contact and {gnd} brings back "
            f"{likely:g} A on {len(ground)} if {' and '.join(open_)} all come "
            f"in here ({source}). Where {ref} passes one on to another board, "
            f"list it in that net's power entry: \"loads\": {{\"{ref}\": A}}",
            "warning", current_a=likely, rated_a=rated,
            contacts=len(ground))]
    per = f" on {ways} contacts" if ways > 1 else ""
    return [_viol("connector_over_current", ref, net,
                  f"{ref} is rated {rated:g} A{'' if whole else ' a contact'} "
                  f"and {net} asks it for {a:g} A{per} ({source})"
                  + _taken_as_source(constraints, ref, net),
                  current_a=a, rated_a=rated, contacts=ways)]


def _enters(board: Board, ref: str, pins: dict, rows: dict,
            constraints: dict) -> bool:
    """A connector supply comes in on: one of the power kinds, a part with
    only ground and one other net (a screw terminal, a 2-pin plug), or one
    with ground and nothing but supplies constraints.json states."""
    nets = {n for n in pins.values() if not n.startswith("unconnected-")}
    live = {n for n in nets if not board.is_ground(n)}
    return bool(find_power(board, ref, pins, rows)[1]) or (
        len(live) == 1 and len(nets) == 2) or (
        0 < len(live) < len(nets) and all(
            pin_current(constraints, ref, n) is not None for n in live))


def find_power(board: Board, ref: str, pins: dict, rows: dict,
               part: dict | None = None):
    """(violations, judged entry or None) for a power-entry connector not
    named in constraints (module doc)."""
    comp = board.comps.get(ref, {})
    fp, value = comp.get("footprint") or "", comp.get("value") or ""
    for name, row in rows.items():
        if not re.search(row["footprint"], fp, re.I):
            continue
        if row.get("auto"):
            return (judge_power(board, ref, pins, name, row),
                    {"ref": ref, "standard": name, "by": "footprint"})
        if row.get("value") and re.search(row["value"], value, re.I):
            return (judge_power(board, ref, pins, name, row),
                    {"ref": ref, "standard": name, "by": "value"})
    text = f"{fp} {value}"
    if part or BARREL_RE.search(text):
        # a known part on another footprint: its contacts say which pad the
        # stated polarity's centre and sleeve are
        for name, row in rows.items() if part else ():
            if row.get("value") and re.search(row["value"], value, re.I):
                return (judge_power(board, ref, pins, name,
                                    _on_contacts(row, part)),
                        {"ref": ref, "standard": name, "by": "value"})
        stock = part is not None
        why = ("no polarity stated (constraints.json pinouts "
               "barrel-centre-positive/-negative, or a Value such as "
               "\"centre positive\")" if stock else
               "footprint is not a stock Connector_BarrelJack one: no "
               "source fixes which pad is the centre pin")
        return ([] if stock else [_viol(
            "pinout_unknown", ref, None,
            f"{ref} ({value or fp}) is a barrel jack nobody has read the "
            "drawing of: which pin is the centre, the sleeve and the switch "
            "isn't recorded, so its wiring wasn't checked. Add a jack_part "
            "row to connector_pinouts.yaml from the maker's drawing",
            "warning")],
                {"ref": ref, "standard": "barrel_jack", "not_judged": why})
    if XT30_RE.search(text):
        return [], {"ref": ref, "standard": "xt30", "not_judged":
                    "footprint is not a stock AMASS_XT30 one: no source "
                    "fixes which pad is +"}
    if JST_PH2_RE.search(fp) and any(
            _words(n.rsplit("/", 1)[-1]) & BATTERY_WORDS for n in pins.values()):
        return [], {"ref": ref, "standard": "jst_ph_battery", "not_judged":
                    "no maker pinout found for which JST-PH pad is +; "
                    "state one in constraints.json pinouts"}
    return [], None


def _signal_roles(board: Board, net: str, roles: set[str]) -> set[str]:
    """The roles among `roles` a net carries: from the function of the IC
    pins on it (or one series resistor beyond), else from its name."""
    if net.startswith("Net-(") and not board.nets.get(net):
        return set()

    def of(words):
        return {r for r in roles if words & SIGNAL_WORDS.get(r, {r})}

    def ic_words(n):
        return [_words(m.get("pinfunction") or "")
                for m in board.nets.get(n, ()) if IC_RE.match(m["ref"] or "")]
    found = set()
    for w in ic_words(net):
        found |= of(w)
    if not found:
        for m in board.nets.get(net, ()):
            ref = m["ref"] or ""
            if ref.upper().startswith("R") and len(board.pins.get(ref, {})) == 2:
                for p, far in board.pins[ref].items():
                    if p != str(m["pin"]) and far != net:
                        for w in ic_words(far):
                            found |= of(w)
    if found or net.startswith("Net-(") or net.startswith("unconnected-"):
        return found
    return of(_words(net.rsplit("/", 1)[-1]))


def _header_fits(board: Board, ref: str, pins: dict, row: dict) -> str | None:
    """How a connector is found to be this header row (name, signals or
    anchors), or None when it is not."""
    comp = board.comps.get(ref, {})
    text = f"{comp.get('footprint') or ''} {comp.get('value') or ''}"
    if not re.search(row["shape"], text, re.I):
        return None
    n = int(row["pins"])
    nums = [p for p in pins if p.isdigit() and 1 <= int(p) <= n]
    extra = [p for p in pins if p not in nums]
    # other pads (numbered past the pinout, MP, SH) are mounting pads:
    # unwired or ground
    if not nums or any(not (pins[p].startswith("unconnected-")
                            or board.is_ground(pins[p])) for p in extra):
        return None
    if row.get("name") and re.search(row["name"], text, re.I):
        return "name"
    sigs = {_role(s)[0] for s in row["pinout"].values()} - {"GND", "SUPPLY", "NC", "IO"}
    if row.get("signals"):
        seen = set()
        for p in nums:
            seen |= _signal_roles(board, pins[p], sigs)
        if len(seen) >= int(row["signals"]):
            return "signals"
    if row.get("anchors"):
        # its wired ground and supply pins, most of them where the row
        # puts them (byte-hamr's 2x20 card edge has a few by chance)
        good, wrong = [], 0
        for p, spec in row["pinout"].items():
            role, want = _role(spec)
            if (p not in pins or role not in ("GND", "SUPPLY")
                    or pins[p].startswith("unconnected-")):
                continue
            gnd = board.is_ground(pins[p])
            v = _volts_from_name(pins[p])
            if (role == "GND" and gnd) or (
                    role == "SUPPLY" and v and (
                        v > 0 if want is None else
                        abs(v - float(want)) <= 0.05 * abs(float(want)))):
                good.append(role)
            else:
                wrong += 1
        if (len(good) >= int(row["anchors"]) and "SUPPLY" in good
                and len(good) > wrong):
            return "anchors"
    return None


def judge_header(board: Board, ref: str, pins: dict, name: str, row: dict):
    """Violations of one connector against a header row."""
    sigs = {_role(s)[0] for s in row["pinout"].values()} - {"GND", "SUPPLY", "NC", "IO"}
    out = []
    for p, spec in row["pinout"].items():
        role, volts = _role(spec)
        if role == "NC" or p not in pins:
            continue
        net = pins[p]
        if net.startswith("unconnected-"):
            continue
        gnd = board.is_ground(net)
        rail = _volts_from_name(net)
        bad = None
        if role == "GND" and not gnd:
            bad = f"is GND in {name} but carries {net}"
        elif role == "SUPPLY" and gnd:
            bad = f"is the {name} supply but sits on ground ({net})"
        elif role not in ("GND", "SUPPLY"):
            if gnd or (rail is not None and rail > 0):
                bad = f"is {role} in {name} but carries the rail {net}"
            elif role != "IO":
                got = _signal_roles(board, net, sigs)
                if got and role not in got:
                    bad = (f"is {role} in {name} but its net {net} carries "
                           f"{'/'.join(sorted(got))}")
        if bad:
            out.append(_viol("pinout_mismatch", ref, net,
                             f"{ref} pin {p} {bad} ({_cite(row)})",
                             pin=p, standard=name, expected=role))
            continue
        if role == "SUPPLY" and volts is not None:
            v = board.volts(net)
            want = float(volts)
            if v is not None and abs(v - want) > 0.05 * abs(want):
                how = ("" if _volts_from_name(net) is not None else
                       f", the output of {board.driver(net)} on its "
                       f"{v:g} V rail")
                out.append(_viol(
                    "pinout_supply_volts", ref, net,
                    f"{ref} pin {p} is the {want:g} V supply in {name} "
                    f"({_cite(row)}) but carries {net} at {v:g} V{how}",
                    pin=p, standard=name, volts=v, want_volts=want))
    return out


def judge_headers(board: Board, ref: str, pins: dict, rows: dict):
    """(violations, judged entry or None): every header row the connector
    fits is tried, rows found by name before the others, and it is clean
    when one row is; else the first row's faults are reported."""
    fits = {}
    for name, row in rows.items():
        how = _header_fits(board, ref, pins, row)
        if how:
            fits[name] = how
    if any(h == "name" for h in fits.values()):
        fits = {k: h for k, h in fits.items() if h == "name"}
    if not fits:
        return [], None
    first = None
    for name in fits:
        v = judge_header(board, ref, pins, name, rows[name])
        if not v:
            return [], {"ref": ref, "standard": name, "by": fits[name]}
        first = first or (name, v)
    return first[1], {"ref": ref, "standard": first[0], "by": fits[first[0]]}


def _vtref(board: Board, constraints: dict, viols: list, entry: dict,
           row: dict) -> None:
    """Adds what debug_vtref finds on a judged SWD header."""
    ref, declared = entry["ref"], check_current._declared_volts(constraints)

    def volts(net):
        v = declared.get(net)
        return _volts_from_name(net) if v is None else v
    found, said = debug_vtref.judge(board, ref, board.pins[ref],
                                    entry["standard"], row, volts, _cite(row))
    viols += found
    if said:
        entry["vtref"] = said


def check(parsed: dict, constraints: dict, table: dict | None = None,
          mates: dict | None = None, pcb: str | None = None):
    import mate_needs  # noqa: PLC0415
    table = load_table() if table is None else table
    mates = mate_needs.load_table() if mates is None else mates
    board = Board(parsed)
    viols: list[dict] = []
    judged: list[dict] = []
    v, j = mate_needs.judge_wired_or(board, mates)
    viols += v
    judged += [dict(x, standard="wired_or") for x in j]
    v, j = mate_needs.judge_bus_drivers(board, mates)
    viols += v
    judged += [dict(x, standard="bus_drivers") for x in j]
    v, j = mate_needs.judge_i2c_master(board, mates)
    viols += v
    judged += [dict(x, standard="i2c_single_master") for x in j]
    v, j = mate_needs.judge_pulsed(board, mates, pcb)
    viols += v
    judged += [dict(x, standard="pulsed_load") for x in j]
    stated: dict[str, str] = {}
    rated: dict[str, tuple[float, str]] = {}
    for ent in constraints.get("pinouts", []) or []:
        if not isinstance(ent, dict):
            raise checklib.CheckError(
                f"constraints.json pinouts entry {ent!r}: want {{ref, ...}}")
        ref, std = ent.get("ref"), ent.get("standard")
        if ent.get("rated_a") is not None and ref in board.pins:
            a = ent["rated_a"]
            if (isinstance(a, (int, float)) and not isinstance(a, bool)
                    and 0 < a < float("inf")):
                rated[ref] = (float(a), ent.get("source") or "no source given")
            else:
                viols.append(_viol(
                    "pinout_unresolved", ref, None,
                    f"pinouts entry {ent}: rated_a is amps above 0, not {a!r}",
                    "warning"))
            if std is None:
                continue
        if ref not in board.pins or std not in table:
            what = (f"standard {std!r} is not in connector_pinouts.yaml"
                    if std not in table else f"{ref} is not in the netlist")
            viols.append(_viol("pinout_unresolved", ref, None,
                               f"pinouts entry {ent}: {what}", "warning"))
            continue
        stated[ref] = std
    jacks = {k: r for k, r in table.items() if r.get("kind") == "audio_jack"}
    headers = {k: r for k, r in table.items() if r.get("kind") == "header"}
    powers = {k: r for k, r in table.items() if r.get("kind") == "power"}
    parts = {k: r for k, r in table.items() if r.get("kind") == "jack_part"}
    for ref in sorted(board.pins):
        pins = board.pins[ref]
        got = jack_part(board.comps.get(ref, {}), parts)
        part = got[1] if got else None
        if part:
            viols += judge_contacts(board, ref, pins, part)
        if part or ref in rated or (ENTRY_RE.match(ref) and _enters(
                board, ref, pins, powers, constraints)):
            amps, src = rated.get(ref) or (
                part.get("rated_a") if part else None,
                _cite(part) if part else "")
            viols += judge_rating(board, ref, pins, constraints, amps, src,
                                  whole=bool(part))
        if ref in stated:
            name = stated[ref]
            row = table[name]
            if row["kind"] == "stated":
                viols += judge_stated(board, ref, pins, name, row)
            elif row["kind"] == "jtag":
                viols += judge_jtag(board, ref, pins, name, row)[0]
            elif row["kind"] == "audio_jack":
                viols += judge_jack(board, ref, pins, {name: row})[0]
            elif row["kind"] == "header":
                viols += judge_header(board, ref, pins, name, row)
            elif row["kind"] == "power":
                if part and name.startswith("barrel-"):
                    row = _on_contacts(row, part)
                viols += judge_power(board, ref, pins, name, row)
            judged.append({"ref": ref, "standard": name, "stated": True})
            if row["kind"] == "header":
                _vtref(board, constraints, viols, judged[-1], row)
            continue
        v, got = find_power(board, ref, pins, powers, part)
        if got:
            viols += v
            judged.append(got)
            continue
        if is_jack(board, ref, pins):
            v, fits = judge_jack(board, ref, pins, jacks)
            viols += v
            judged.append({"ref": ref, "standard": "audio_jack",
                           "fits": fits})
            continue
        v, got = judge_headers(board, ref, pins, headers)
        if got:
            viols += v
            judged.append(got)
            _vtref(board, constraints, viols, got, headers[got["standard"]])
            continue
        if not CONN_RE.match(ref):
            continue
        for name, row in table.items():
            if row.get("kind") != "jtag":
                continue
            v, ok = judge_jtag(board, ref, pins, name, row)
            if ok:
                viols += v
                judged.append({"ref": ref, "standard": name})
                break
    return viols, judged


def _netlist_for(args) -> tuple[Path | None, str | None]:
    from netlist_audit import (_export_netlist, _have_kicad_cli,  # noqa: PLC0415
                               _modern_netlist)
    from lib import legacy_net  # noqa: PLC0415
    if args.netlist:
        return _modern_netlist(Path(args.netlist)), None
    sch = Path(args.sch) if args.sch else None
    if sch is None:
        pcb = Path(args.pcb)
        own_sch, own_net = pcb.with_suffix(".kicad_sch"), pcb.with_suffix(".net")
        legacy = pcb.with_suffix(".sch")
        if not own_sch.is_file() and legacy_net.is_legacy(legacy):
            sch = legacy
        elif own_sch.is_file() and _have_kicad_cli():
            sch = own_sch
        elif own_net.is_file():
            return _modern_netlist(own_net), None
        else:
            return None, (f"no readable {own_sch.name} or {own_net.name} "
                          "beside the board")
    return _export_netlist(sch), None


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb")
    ap.add_argument("--sch")
    ap.add_argument("--netlist")
    ap.add_argument("--constraints")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    if not (args.pcb or args.sch or args.netlist):
        raise checklib.CheckError("give --pcb, --sch or --netlist")
    board = args.pcb or args.sch or args.netlist
    netlist, why = _netlist_for(args)
    if why:
        return checklib.report(SCRIPT, board, [], nothing_to_judge=why), args.out
    from netlist_audit import parse_netlist  # noqa: PLC0415
    constraints = (checklib.load_json(args.constraints, "constraints")
                   if args.constraints else {})
    viols, judged = check(parse_netlist(netlist), constraints, pcb=args.pcb)
    return checklib.report(
        SCRIPT, board, viols, connectors=judged,
        nothing_to_judge=None if any("not_judged" not in j for j in judged)
        else "no connector the pinout table knows (JTAG or SWD header, "
        "Tag-Connect, Pmod, Qwiic, Arduino or Raspberry Pi header, 3.5 mm "
        "jack, XT30, barrel jack of stated polarity, or one named in "
        "constraints.json pinouts)"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
