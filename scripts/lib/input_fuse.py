"""input_fuse.py - does a power input or a battery reach a load with nothing
in the way that opens or limits on a short? (#1627, check_power_path's
input_unfused)

A short past an unprotected input is fed with all the supply can give: a
bench supply, a USB-C charger's 3 to 5 A or a lithium cell's tens of amps go
through the copper until something burns open.

An input is
  - a battery (refs BT, BAT) on any net but ground;
  - a connector on a net the constraints' power entry says it feeds
    ("source": "J1"), or on a VBUS-named net;
  - a connector on a net with a supply's name (VIN, VBAT, +12V...), or on one
    that reaches a regulator's supply pin, where nothing on the board drives
    that net. A net fed by an on-board regulator is an output: not judged.

From there the walk follows what passes the whole current: inductors, beads,
net ties and closed jumpers, resistors of 0.1 ohm or less, diodes from anode
to cathode, and transistors from drain to source or back (a reverse-polarity
FET, a load switch). It stops at a protector:
  - a fuse or PTC (refs F, FU, PTC, or a value that says so);
  - an eFuse, hot-swap controller or current-limited load switch, by its part
    number (LIMITER_RE), or an IC with both a supply and an output pin and a
    current-limit pin (ILIM, ILM...) but no switch node.
A battery on a board with a cell protection IC (PROTECTOR_RE: DW01, BQ297xx)
is protected by it: those ICs open the cell's ground side.

A connector on a net that a protected input feeds is an output, and so is one
on a rail an on-board regulator drives. A rail named for 3.6 V or less that
comes in on a connector was made by another board's regulator: listed, not
judged.

A load is an IC with a supply pin on the walked copper, a transistor that
passes the rail to something that is no rail (a half-bridge, a coil), a motor
or relay, or another connector. Current sense taps, a USB PD sink controller
and a charger's battery pin are not loads.

Read from the netlist: a board file often has no pin names. With no netlist
beside the board nothing is judged, and the report says so.

What it cannot see: a limit off the board (a bench supply's, a fused cable, a
cell with its own protection board): waive the finding with that reason. An
input wired to bare pads or test points, with no connector, is not found. The
limiter and protection IC part numbers are a list, not read from datasheets: an
eFuse it lacks is still known by its current-limit pin.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engcalc  # noqa: E402

BATTERY = ("BT", "BAT")
CONNECTORS = ("J", "CN", "P", "USB", "TB", "CON", "DC", "X")
FUSES = ("F", "FU", "PTC", "PPTC", "RF")
IC_KINDS = ("U", "IC")
SHUNT_OHMS = 0.1
LOGIC_V = 3.6           # a rail this low is another board's regulator output
MAX_HOPS = 8
RAIL_RE = re.compile(
    r"(?:^|[/_])(?:VBUS|VIN|VBAT|BATT?|VSUP\w*|VMOT|VSYS|PWR|PWR_?IN|DC_?IN|"
    r"\+?VDC|V\+|V?\+?\d+(?:V\d*|\.\d+V))(?:$|[_+\d/])", re.I)
FUSE_VALUE_RE = re.compile(r"\bP?PTC\b|poly-?(?:fuse|switch)|resettable|"
                           r"\bfuse\b|multifuse", re.I)
# TI, Diodes, Silergy, Microchip, MPS, ST, onsemi, ADI and Richtek parts whose
# job is the limit. Whole families only where every member limits: AP21xx and
# AP22xx also hold LDOs (AP2112), MAX1755x buck converters.
LIMITER_RE = re.compile(
    r"(?<![A-Z0-9])(?:e-?fuse|hot.?swap|TPS259[2-8]|TPS266[0-3]|TPS1663|"
    r"TPS255[1-3]|TPS254[69]|TPS20[456][15]|TPS212[01]|AP21[5-9]1|"
    r"AP2280[24]|SY628[08]|MIC20[0-9]\d|MP50\d\d|STEF\d|NIS[56]\d\d\d|"
    r"MAX17523|MAX1756[1-3]|LTC42[1-3]\d|LTC42[68]\d|LTC436[18]|LT4363|"
    r"LM506[0-9]|LM2506\d|FPF2\d\d\d|RT9742|TPS249[0-3])", re.I)
# FS8205 is only the pair of FETs beside a DW01
PROTECTOR_RE = re.compile(
    r"(?<![A-Z0-9])(?:DW0\d|BQ29[78]\d|BQ769\d|BQ779\d|S-?82[0-9]\d|"
    r"AP91\d\d|FS31\d|HY211\d|XB\d{4}|NCP802|R54\d\d|LC0511\d)", re.I)
PD_SINK_RE = re.compile(r"CH22[1-4]|IP27\d\d|HUSB23\d|STUSB4500|TPS2575|"
                        r"TPS2576|FUSB30|CYPD3177|AP3315|FP28202", re.I)
CLAMP_RE = re.compile(r"\bESD|\bTVS|USBLC|SRV05|PRTR|\bTPD\d|IP42\d\d|RCLAMP",
                      re.I)
LIMIT_PIN = re.compile(r"I_?LIM\w*|ILM|IOCP|OCSET|ILIMIT")
IN_PIN = re.compile(r"P?V?IN\d*|PVCC\d*|VS|VCC\w*|VDD\w*|PVDD\w*|AVDD\w*|VBUS\w*|"
                    r"VM\w*|VBB\w*|V\+|VSYS|VSUP\w*|VBAT\w*|BATT?")
OUT_PIN = re.compile(r"P?V?OUT\d*|VO|SYS")
SW_PIN = re.compile(r"SW\d*|LX\d*|PH\d*")


def _kind(ref: str) -> str:
    m = re.match(r"[A-Za-z]+", ref)
    return m.group(0).upper() if m else ""


class Walk:
    """The netlist's nets as the current sees them."""

    def __init__(self, nl: dict):
        import check_backfeed as cb  # noqa: PLC0415
        self.cb = cb
        self.b = cb.Board(nl, {})
        self.is_ground = cb._is_ground
        self.text = self.b.text
        self.on: dict = {}
        self.of: dict = {}
        for ref, pins in self.b.pins.items():
            for pin in pins.values():
                if cb._live(pin["net"]):
                    self.on.setdefault(pin["net"], set()).add(ref)
                    self.of.setdefault(ref, set()).add(pin["net"])

    def pins(self, ref: str, net: str | None = None) -> list[tuple[str, str]]:
        """(name, type) of a part's pins, only those on `net` if given."""
        return [(re.sub(r"_\d+$", "", i["func"]), i["type"])
                for i in self.b.pins.get(ref, {}).values()
                if net is None or i["net"] == net]

    def _has(self, ref: str, rx: re.Pattern, net: str | None = None) -> bool:
        return any(rx.fullmatch(n) for n, _ in self.pins(ref, net))

    def limits(self, ref: str) -> bool:
        """Does the part open, or hold the current, on a short?"""
        k = _kind(ref)
        if k in FUSES or k in ("R", "RT", "TH") and \
                FUSE_VALUE_RE.search(self.text(ref)):
            return True
        return k in IC_KINDS and (
            bool(LIMITER_RE.search(self.text(ref)))
            or self._has(ref, LIMIT_PIN) and self._has(ref, IN_PIN)
            and self._has(ref, OUT_PIN) and not self._has(ref, SW_PIN))

    def through(self, ref: str, net: str) -> set[str]:
        """The nets `ref` passes the current of `net` on to."""
        k = _kind(ref)
        far = {n for n in self.of[ref] - {net} if not self.is_ground(n)}
        if k in ("L", "FB", "NT", "JP", "SB"):
            return far if len(self.of[ref]) == 2 else set()
        if k == "R":
            v = engcalc.parse_value(self.b.comps.get(ref, {}).get("value")
                                    or "")
            return far if len(self.of[ref]) == 2 and v is not None \
                and v <= SHUNT_OHMS else set()
        if k == "D":
            ends = self.cb._diode_ends(self.b, ref)
            return far & {ends[1]} if ends and ends[0] == net else set()
        if k == "Q":
            roles = self.cb._roles(self.b, ref)
            ends = {roles.get("D"), roles.get("S")} - {None}
            return far & ends if net in ends else set()
        return set()

    def _gives(self, ref: str, net: str) -> bool:
        """Is `net` a regulator's or switch's output pin's net?"""
        return _kind(ref) in IC_KINDS and any(
            t == "power_out" or OUT_PIN.fullmatch(n) or SW_PIN.fullmatch(n)
            for n, t in self.pins(ref, net))

    def driven(self, net: str) -> bool:
        """Does an on-board regulator or switch put current into `net`,
        directly or through an inductor, bead, shunt or fuse?"""
        seen, todo = {net}, [net]
        while todo:
            n = todo.pop()
            for ref in self.on[n]:
                if self._gives(ref, n):
                    return True
                k = _kind(ref)
                more = {m for m in self.of[ref] if not self.is_ground(m)} \
                    if k in FUSES else self.through(ref, n) \
                    if k in ("L", "FB", "R", "NT", "JP", "SB") else set()
                todo += more - seen
                seen |= more
        return False

    def is_load(self, ref: str, net: str) -> bool:
        k = _kind(ref)
        if k in ("M", "K") or k in CONNECTORS:
            return True
        text = self.text(ref)
        if k not in IC_KINDS or PD_SINK_RE.search(text) \
                or CLAMP_RE.search(text) or self._gives(ref, net):
            return False
        here = self.pins(ref, net)
        if re.search(r"charger", text, re.I) and all(
                n.startswith("BAT") or n == "VBAT" for n, _ in here):
            return False
        return any(t == "power_in" or t not in ("input", "output") and
                   IN_PIN.fullmatch(n) for n, t in here)

    def reach(self, start: str, source: str) -> tuple[list, list]:
        """([(load, net, [series parts on the way])], protectors)."""
        loads, guards, seen = [], set(), {start}
        todo = [(start, [])]
        while todo:
            net, via = todo.pop(0)
            for ref in sorted(self.on.get(net, ())):
                if ref == source or ref in via:
                    continue
                if self.limits(ref):
                    guards.add(ref)
                    continue
                far = self.through(ref, net)
                if self.is_load(ref, net) or _kind(ref) == "Q" and far \
                        and not any(self._rail(n, ref) for n in far):
                    loads.append((ref, net, via))
                    continue
                for n in sorted(far - seen):
                    if len(via) < MAX_HOPS:
                        seen.add(n)
                        todo.append((n, [*via, ref]))
        return loads, sorted(guards)

    def _rail(self, net: str, ref: str) -> bool:
        """Past a transistor, is `net` a rail, not a switch node or a coil?"""
        rest = self.on[net] - {ref}
        if any(_kind(r) in ("L", "M", "K") for r in rest):
            return False
        return bool(RAIL_RE.search(net)) or any(
            self.limits(r) or self.is_load(r, net) or self.through(r, net)
            for r in rest)


def inputs(w: Walk, cons: dict) -> list[tuple[str, str, str]]:
    """(net, ref, why) for each power input, one per net and connector."""
    named: dict = {}
    for e in cons.get("power") or []:
        src = e.get("source")
        for r in [src] if isinstance(src, str) else src or []:
            named.setdefault(e.get("net"), set()).add(str(r))
    out = []
    for net in sorted(w.on):
        if w.is_ground(net):
            continue
        for ref in sorted(w.on[net]):
            k = _kind(ref)
            if k in BATTERY:
                out.append((net, ref, "battery"))
            elif k not in CONNECTORS:
                continue
            elif ref in named.get(net, ()):
                out.append((net, ref, "constraints source"))
            elif w.driven(net):
                continue
            elif "VBUS" in net.upper():
                out.append((net, ref, "VBUS"))
            elif RAIL_RE.search(net) or any(
                    _kind(r) in IC_KINDS and w._has(r, OUT_PIN)
                    or w._has(r, SW_PIN) for r, _, _ in w.reach(net, ref)[0]):
                out.append((net, ref, "supply net"))
    return out


def _past(w: Walk, net: str, guards: list[str]) -> set[str]:
    """Every net the protected current of input `net` goes on to."""
    seen, todo = {net}, [net]
    while todo:
        n = todo.pop()
        for ref in w.on.get(n, ()):
            more = ({m for m in w.of[ref] if not w.is_ground(m)}
                    if ref in guards and _kind(ref) not in IC_KINDS
                    else {m for m in w.of[ref] if w._has(ref, OUT_PIN, m)}
                    if ref in guards else w.through(ref, n))
            todo += more - seen
            seen |= more
    return seen - {net}


def _low(net: str) -> bool:
    """Is the net named for a voltage a regulator has already made?"""
    import check_ratings  # noqa: PLC0415
    v = check_ratings.volts_from_name(net)
    return v is not None and v <= LOGIC_V


def judge(pcb: Path, cons: dict, netlist: str | None = None
          ) -> tuple[list[dict], dict]:
    """(hits, facts): one hit per input net whose current reaches a load
    unprotected; facts["inputs"] has a row for every input looked at."""
    import netlist_audit  # noqa: PLC0415
    from check_straps import find_netlist  # noqa: PLC0415
    path = Path(netlist) if netlist else find_netlist(Path(pcb))
    if path is None:
        return [], {"netlist": None, "inputs": [],
                    "not_judged": "no netlist beside the board"}
    w = Walk(netlist_audit.parse_netlist(path))
    cell_ic = sorted(r for r in w.of if _kind(r) in IC_KINDS
                     and PROTECTOR_RE.search(w.text(r)))
    rows, first, fed = [], {}, set()
    for net, ref, why in inputs(w, cons):
        if net in first:
            continue
        loads, guards = w.reach(net, ref)
        if why == "battery" and cell_ic:
            loads, guards = [], cell_ic
        if guards and not loads:
            fed |= _past(w, net, guards)
        # name a part of this board before a connector
        first[net] = min(loads, key=lambda x: _kind(x[0]) in CONNECTORS,
                         default=None)
        rows.append({"net": net, "ref": ref, "why": why, "protectors": guards,
                     "unprotected": [r for r, _, _ in loads]})
    # a connector on a net a protected input feeds is an output
    rows = [r for r in rows if r["why"] == "battery" or not r["unprotected"]
            or not fed & w.of[r["ref"]]]
    hits = []
    for r in rows:
        if r["why"] == "supply net" and _low(r["net"]):
            r["not_judged"] = f"{LOGIC_V:g} V or less: a rail another " \
                "board's regulator made"
        elif r["unprotected"]:
            hits.append({**r, "first": first[r["net"]]})
    return hits, {"netlist": path.name, "inputs": rows}
