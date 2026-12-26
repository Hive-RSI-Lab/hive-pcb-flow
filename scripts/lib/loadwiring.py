"""loadwiring.py - an amplifier loop whose load is on a cable, simulated
without the cable.

A current sink or source holds the current in whatever hangs on its output,
so that load is inside its loop. When that load plugs into a connector, the wiring to it is part of
the loop: about 1 uH per metre of wire pair, which can take all the phase
margin a bench without it reads. missing() lists the loops for sim_due.

A loop, from the netlist (fitted parts only):
  - a transistor whose gate or base an op-amp output drives, directly or
    through resistors, and whose source or emitter comes back to an input of
    that op-amp the same way. Its output is the drain or collector net.
  - an op-amp whose inverting input gets its feedback only from the far end
    of the load: that input and the output meet the same connector, and no
    resistor on the board joins them. Its output is that net.
An output that is held at a voltage (feedback from the output net itself: a
buffer, a gain stage, a regulator) is no such loop. Its wiring sits outside
the feedback, and what the cable adds there is capacitance.
The load is off the board when the output net has a connector on it, straight
or through a fuse, a bead, a net tie or a resistor of 1 ohm or less. Ground
and supply nets are never an output here.

The wiring is in a bench when an inductor of 100 nH to 100 uH (or one whose
value is a parameter) meets the output net's node, straight or through
resistors and 0 V sources. The node is the net's name as sch2spice writes it,
or the bare name. A deck that names the node neither way (a channel written as
a .subckt with its own node names) can't be matched, so any such inductor in it
counts. A bench that needs none says so in its
header: `* load wiring: not needed: <why>`.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import engcalc  # noqa: E402
import netlist_audit as na  # noqa: E402
import simlib  # noqa: E402
import simvalues  # noqa: E402

MIN_WIRING_H = 100e-9       # less than this is a board's own inductance
MAX_WIRING_H = 100e-6       # more is a part, or a coil that opens the loop
SERIES_MAX_OHM = 1.0        # a sense resistor or a link, not a load

_TRANSISTOR = re.compile(r"^(?:Q|M|T)\d")
_CONTROL = re.compile(r"^(?:G|GATE|B|BASE)_?(\d?)$")
_OUTPUT = re.compile(r"^(?:D|DRAIN|C|COLLECTOR)_?(\d?)$")
_RETURN = re.compile(r"^(?:S|SOURCE|E|EMITTER)_?(\d?)$")
_LINK = re.compile(r"^(?:F|FB|NT|JP|SJ)\d")
_NOT_NEEDED = re.compile(r"^\s*\*\s*load wiring:\s*not needed\s*[:,(-]\s*\S",
                         re.I | re.M)


class _Board:
    """The netlist's fitted parts, by net and by part."""

    def __init__(self, nl: dict, fixed: set[str]):
        self.fixed = fixed
        self.comps = {r: c for r, c in nl["components"].items()
                      if not c.get("dnp")}
        self.nets = {n: [m for m in ms if m.get("ref") in self.comps]
                     for n, ms in nl["nets"].items()}
        self.pins: dict[str, list[tuple[str, str]]] = {}
        for n, ms in self.nets.items():
            for m in ms:
                self.pins.setdefault(m["ref"], []).append(
                    (na._norm_pin(m.get("pinfunction")), n))

    def reach(self, net: str, ok) -> set[str]:
        """The signal nets joined to NET through two-pin parts OK accepts."""
        seen, todo = {net}, [net]
        while todo:
            for m in self.nets.get(todo.pop(), ()):
                pins = self.pins[m["ref"]]
                if len(pins) != 2 or not ok(m["ref"]):
                    continue
                for _, far in pins:
                    if far not in seen and far not in self.fixed:
                        seen.add(far)
                        todo.append(far)
        return seen

    def resistor(self, ref: str) -> bool:
        return na._part_kind(ref) == "R"

    def link(self, ref: str) -> bool:
        if _LINK.match(ref):
            return True
        if not self.resistor(ref):
            return False
        ohm = engcalc.parse_value(self.comps[ref].get("value"))
        return ohm is not None and ohm <= SERIES_MAX_OHM

    def connectors(self, net: str) -> list[str]:
        return sorted({m["ref"] for n in self.reach(net, self.link)
                       for m in self.nets[n]
                       if na._CONNECTOR_RE.match(m["ref"])})


def loops(nl: dict, fixed: set[str]) -> list[dict]:
    """[{refs, net, connectors}] for each loop whose load is off the board."""
    b = _Board(nl, fixed)
    out: dict[tuple, dict] = {}

    def add(refs: list[str], net: str) -> None:
        if net in fixed:
            return
        cons = b.connectors(net)
        if cons:
            out[(net, *refs)] = {"refs": refs, "net": net, "connectors": cons}

    for amp, pins in sorted(b.pins.items()):
        ins = {n for f, n in pins if na._AMP_IN_RE.match(f)} - fixed
        invs = {n for f, n in pins if na._AMP_INV_RE.match(f)} - fixed
        if sum(1 for f, _ in pins if na._AMP_IN_RE.match(f)) < 2:
            continue
        for f, net in pins:
            if not na._AMP_OUT_RE.match(f) or net in fixed:
                continue
            driven = b.reach(net, b.resistor)
            if not driven & ins and any(
                    set(b.connectors(net)) & set(b.connectors(n))
                    for n in invs):
                add([amp], net)
            for ref in sorted({m["ref"] for n in driven for m in b.nets[n]
                               if _TRANSISTOR.match(m["ref"])}):
                for unit in {h.group(1) for pf, n in b.pins[ref]
                             if (h := _CONTROL.match(pf)) and n in driven}:
                    def ends(rx, ref=ref, unit=unit):
                        return {n for pf, n in b.pins[ref]
                                if (h := rx.match(pf)) and h.group(1) == unit}
                    if any(b.reach(n, b.resistor) & ins
                           for n in ends(_RETURN) - fixed):
                        for n in sorted(ends(_OUTPUT)):
                            add([amp, ref], n)
    return [out[k] for k in sorted(out)]


def has_wiring(text: str, net: str) -> bool:
    """True when the deck TEXT carries the load wiring of NET."""
    if _NOT_NEEDED.search(text):
        return True
    coils, series, nodes = [], [], set()
    for body, _ in simvalues._lines(text, subckts=True):
        toks = body.split()
        if len(toks) < 3 or toks[0].startswith("."):
            continue
        a, z = toks[1].upper(), toks[2].upper()
        nodes |= {t.upper() for t in toks[1:]}
        kind = toks[0][0].upper()
        if kind == "L":
            val = re.sub(r"^L\s*=\s*", "", " ".join(toks[3:]), flags=re.I)
            num = simvalues.spice_value(val.split()[0]) if val else None
            if num is None or MIN_WIRING_H <= num <= MAX_WIRING_H:
                coils.append({a, z})
        elif kind == "R" or (kind == "V" and re.fullmatch(
                r"(?:DC\s*)?0(?:\.0*)?V?", " ".join(toks[3:]) or "0", re.I)):
            series.append({a, z})
    names = {simlib.spice_net_name(net),
             simlib.spice_net_name(net.rsplit("/", 1)[-1])} - {"0"}
    here = names & nodes
    if not here:
        return bool(coils)
    grown = True
    while grown:
        grown = False
        for ends in series:
            if ends & here and "0" not in ends and not ends <= here:
                here |= ends
                grown = True
    return any(ends & here for ends in coils)


def missing(sims: Path, nl: dict, fixed: set[str], names) -> list[dict]:
    """The loops a bench covers with no bench carrying their wiring, each
    with its `benches`. NAMES(refs, text) says whether TEXT names one."""
    found = loops(nl, fixed)
    if not found or not sims.is_dir():
        return []
    decks = {p.name: p.read_text(encoding="utf-8", errors="replace")
             for p in sorted(sims.glob("*.cir")) if p.is_file()}
    out = []
    for lp in found:
        on = {n: t for n, t in decks.items()
              if names(lp["refs"], " ".join(simvalues._COVERS.findall(t)))}
        if on and not any(has_wiring(t, lp["net"]) for t in on.values()):
            out.append({**lp, "benches": sorted(on)})
    return out
