"""sim_due.py - a board with analog content has a testbench before it leaves
P4 (the P4 `sim_due` gate).

Parent: requirement completeness lint
Domains: analog, power

The P8 `sim` gate runs the testbenches in kicad/sims/, but a board owes it
only when that folder exists: a run that never spawned sim-analyst owed no
simulation at all and still passed every gate. Two of five design-bench runs
on main shipped a regulator or an analog front end with no sim that way.
This check closes the gap at P4, where a wrong value is cheapest to fix: it
reads the schematic's netlist, names what on the board is due a simulation,
and fails when that is something and kicad/sims/ holds no *.cir testbench.

Due a simulation (fitted parts only; a DNP part is skipped):
  - regulator: a part with a converter pin (SW, LX, FB, VFB, BOOT, BST), or
    with both a supply-in pin (VIN, PVIN, IN) and a supply-out pin (VOUT,
    OUT): its compensation, soft start and output ripple are values a sim
    checks and ERC can't
  - amplifier: a part with two or more op-amp input pins (+/-, IN+, -INA ...)
  - analog_input: a thermistor (TH/RT/NTC refs, or an R whose value or
    description says NTC/thermistor); a part with an ADC/AIN pin on a
    connected, non-rail net (a pin that is also a GPIO counts only with a
    front end on its net; a VREF/REFP pin never); a net named for a sensed
    signal (NTC, TEMP, ADC, AIN, SENSE, SNS, VMON, IMON) with a front end on
    it: a divider (two R), an RC filter, a series coupling C or a
    thermistor. A lone pull-up or a decoupling C to a rail is not one.
A board with none of these is purely digital: the report's status_note
starts `n/a` and the gate passes. Passive refs (R, C, L, D, J, SW ...) are
never a regulator or amplifier on their own.

A board due a sim passes once every due part is named by a testbench in
kicad/sims/ (the folder beside the schematic, or --sims): its refdes as a
whole word in a *.cir or its .bounds.json, perhaps behind one SPICE element
letter (XU3, RTH1), or in the header's `* covers: U3 R7` line when the
bench models it under another name. An analog net's entry is met by its
net name or any of its R and C. One bench for one regulator no longer
covers the other regulator, the op-amp and the NTC input; the P8 `sim`
gate then runs them all. The gate is owed whether or not kicad/sims/
exists (state.applicable_gate_order). A board
whose analog part truly needs no sim (a fixed LDO run well inside its
datasheet table) takes a human-approved waiver (gate.py --waivers, reason +
approved), not a dummy bench.

Each bench's own copy of a part value is also held to the netlist
(lib/simvalues.py): `R76 a b 1.0` for a schematic R76 of 3.3 is a
`bench_value_drift` warning with both values, so a value changed in the
schematic doesn't leave a bench passing for the old board. It never fails
the gate. A value meant to differ says so on its line (`; not schematic:
<why>`), and a derated capacitor has its `vdc` in the bounds sidecar. A
number typed into a .meas or a behavioural expression isn't read:
sim-analyst writes those as `{R76}` parameters.

A current sink or source whose load plugs into a connector runs its
loop through the wiring to that load. When a bench's `* covers:` line names
the op-amp or transistor of such a loop and no bench of it has an inductor on
the output net (lib/loadwiring.py), that is a `load_wiring_missing` warning
naming the net. It never fails the gate.

Usage:
  sim_due.py <board.kicad_sch | board.net> [--sims DIR] [--out report.json]
Exit codes (SPEC): 0 pass, 1 violations, 2 error (JSON on stdout).
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402

SCRIPT = "sim_due"
CHECK = "sim_not_run"
DRIFT = "bench_value_drift"
WIRING = "load_wiring_missing"

_PASSIVE_REF = re.compile(r"^(R|RN|C|L|FB|F|D|LED|TP|JP|SJ|H|MH|J|P|CN|X|SW|K|Y|NT)\d")
_CONVERTER_PIN = re.compile(r"^(SW\d*|LX\d*|FB\d*|VFB|BOOT|BST)$")
_SUPPLY_IN_PIN = re.compile(r"^(P?VIN\d*|IN\d?)$")
_SUPPLY_OUT_PIN = re.compile(r"^(VOUT\d*|OUT\d?)$")
_ADC_PIN = re.compile(r"(^|[/_])(ADC\d*|AIN\d*)(_|\d|$)", re.I)
_THERMISTOR = re.compile(r"NTC|thermistor", re.I)
_THERMISTOR_REF = re.compile(r"^(TH|RT|NTC)\d")
_RC_REF = re.compile(r"^(R|C)\d")
# an analog net by its name (a sensor off-board on a connector: the divider
# and filter on the board are the front end)
_ANALOG_NET = re.compile(r"(^|[/_])(NTC|PTC|THERM\w*|TEMP|ADC\d*|AIN\d*|"
                         r"[IV]?SENSE|[IV]?SNS|VMON|IMON)(\d|[_+-]|$)", re.I)

WHY = {
    "regulator": "a regulator's compensation, soft start and output ripple",
    "amplifier": "an amplifier's gain, bandwidth and stability",
    "analog_input": "an analog input's divider, filter and range",
}


def _is_thermistor(ref: str, comp: dict) -> bool:
    text = " ".join(str(x) for x in (comp.get("value"), comp.get("libdesc"),
                                     *(comp.get("libsource") or ())) if x)
    return bool(_THERMISTOR_REF.match(ref)
                or (ref[:1] == "R" and _THERMISTOR.search(text)))


def _fixed_nets(nl: dict) -> set[str]:
    """Ground and supply nets: a part's end on one of these is a pull-up,
    a pull-down or a decoupling cap, not a signal path."""
    import netlist_audit as na  # noqa: PLC0415
    rails = na._rail_volts({}, nl["nets"])
    return {n for n, ms in nl["nets"].items()
            if na._is_ground_name(n) or na._supply_net(n, ms, rails)}


def _front_end(net: str, nl: dict, fixed: set[str],
               comp_nets: dict[str, set]) -> bool:
    """True when the passives on NET make an analog front end: a thermistor,
    a divider (two or more R), an RC filter (an R and a C) or a series
    coupling C (neither end on a rail). A lone pull-up R or a shunt
    decoupling C is not one."""
    if net in fixed:
        return False
    rs = cs = 0
    for m in nl["nets"][net]:
        ref = m.get("ref") or ""
        comp = nl["components"].get(ref, {})
        if comp.get("dnp"):
            continue
        if _is_thermistor(ref, comp):
            return True
        if ref[:1] == "R" and _RC_REF.match(ref):
            rs += 1
        elif ref[:1] == "C" and _RC_REF.match(ref):
            cs += 1
            if not (comp_nets.get(ref, set()) - {net}) & fixed:
                return True          # series C: AC coupling
    return rs >= 2 or (rs >= 1 and cs >= 1)


def _connected(net: str, members: list) -> bool:
    return len(members) >= 2 and not net.lower().startswith("unconnected")


def due(nl: dict) -> dict[str, list[str]]:
    """{regulator|amplifier|analog_input: [refs]} for a parsed netlist
    (netlist_audit.parse_netlist); empty when nothing on the board is due a
    simulation. An analog net's entry reads NET(R1,C2).

    An ADC/AIN pin counts only on a connected net that is not a rail; a
    pin that is also a GPIO (PA0/ADC1_IN0, GPIO26_ADC0) counts only when
    its net has an analog front end (_front_end), so an MCU whose ADC-capable
    pins drive LEDs or buttons is not analog. A reference pin (VREF, REFP)
    is never an input. A sensed-signal net name (NTC, SENSE, VMON ...)
    counts only with a front end on it, never for a pull-up or a
    decoupling cap alone."""
    from netlist_audit import _AMP_IN_RE  # noqa: PLC0415 - one op-amp pin rule
    fixed = _fixed_nets(nl)
    pins: dict[str, set] = {}
    adc_nets: dict[str, list[tuple[str, str]]] = {}
    comp_nets: dict[str, set] = {}
    for net, members in nl["nets"].items():
        for m in members:
            ref = m.get("ref")
            if not ref:
                continue
            comp_nets.setdefault(ref, set()).add(net)
            if m.get("pinfunction"):
                pf = str(m["pinfunction"]).upper()
                pins.setdefault(ref, set()).add(pf)
                adc_nets.setdefault(ref, []).append((pf, net))
    fe = {n: _front_end(n, nl, fixed, comp_nets) for n in nl["nets"]}

    def adc_input(ref: str) -> bool:
        for pf, net in adc_nets.get(ref, ()):
            if not _ADC_PIN.search(pf) or "REF" in pf:
                continue
            members = nl["nets"][net]
            if not _connected(net, members) or net in fixed:
                continue
            alts = [a for a in re.split(r"[/,]", pf) if a]
            dedicated = all(_ADC_PIN.search(a) for a in alts)
            if dedicated or fe[net]:
                return True
        return False

    out: dict[str, list[str]] = {}
    for ref, comp in sorted(nl["components"].items()):
        if comp.get("dnp"):
            continue
        if _is_thermistor(ref, comp):
            out.setdefault("analog_input", []).append(ref)
            continue
        if _PASSIVE_REF.match(ref):
            continue
        ps = pins.get(ref, set())
        if any(_CONVERTER_PIN.match(p) for p in ps) or (
                any(_SUPPLY_IN_PIN.match(p) for p in ps)
                and any(_SUPPLY_OUT_PIN.match(p) for p in ps)):
            out.setdefault("regulator", []).append(ref)
        if sum(1 for p in ps if _AMP_IN_RE.match(p)) >= 2:
            out.setdefault("amplifier", []).append(ref)
        if adc_input(ref):
            out.setdefault("analog_input", []).append(ref)
    for net, members in sorted(nl["nets"].items()):
        if not (_ANALOG_NET.search(net) and fe[net]):
            continue
        rc = sorted({m["ref"] for m in members if _RC_REF.match(m.get("ref") or "")
                     and not nl["components"].get(m["ref"], {}).get("dnp")})
        if rc:
            out.setdefault("analog_input", []).append(
                f"{net.lstrip('/')}({','.join(rc)})")
    return out


def _named(names: list[str], text: str) -> bool:
    """True when TEXT names one of NAMES as a whole word. A refdes may carry
    one SPICE element letter in front (XU3 a subckt instance, RTH1 a
    thermistor as a resistor)."""
    return any(re.search(rf"(?<![A-Za-z0-9_])[BCDEFGHIJKLMQRSVWX]?"
                         rf"{re.escape(n)}(?![A-Za-z0-9_])", text, re.I)
               for n in names if n)


def _names(entry: str) -> list[str]:
    """What may name a due entry in a bench: a ref, or an analog net's
    NET(R1,C2) by its net name or any of its parts."""
    if "(" not in entry:
        return [entry]
    net = entry[:entry.index("(")]
    return [net, net.rsplit("/", 1)[-1],
            *entry[entry.index("(") + 1:-1].split(",")]


def bench_text(sims: Path) -> str:
    """Every *.cir and *.bounds.json in SIMS, joined (what names a part)."""
    if not sims.is_dir():
        return ""
    out = []
    for p in sorted([*sims.glob("*.cir"), *sims.glob("*.bounds.json")]):
        try:
            out.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return "\n".join(out)


def benches(sims: Path) -> list[str]:
    """The *.cir testbenches the P8 sim gate would run (sim_run's glob)."""
    if not sims.is_dir():
        return []
    return sorted(p.name for p in sims.glob("*.cir") if p.is_file())


def _eng(value: float, ref: str) -> str:
    """1e-05 for C3 -> '10 uF': a value in the unit a schematic writes."""
    unit = {"C": "F", "L": "H"}.get(ref[:1].upper(), "ohm")
    for scale, prefix in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"),
                          (1e-6, "u"), (1e-9, "n"), (1e-12, "p")):
        if abs(value) >= scale * 0.9999:
            return f"{value / scale:.4g} {prefix}{unit}"
    return f"{value:.4g} {unit}"


def drift_findings(sims: Path, nl: dict) -> list[dict]:
    """bench_value_drift warnings: one for each part a bench carries another
    value for, and one per bench for the capacitors that look derated."""
    import simvalues  # noqa: PLC0415 - engcalc pulls eng/ in
    out, biased = [], {}
    for d in simvalues.drift(sims, nl["components"], _is_thermistor):
        if d["maybe_bias"]:
            biased.setdefault(d["bench"], []).append(d)
            continue
        out.append(checklib.violation(
            DRIFT, "warning", None, None, None, [d["ref"]],
            f"{d['bench']}: {d['name']} is {_eng(d['bench_value'], d['ref'])} "
            f"but the schematic's {d['ref']} is {d['schematic']}: the bench "
            "checks another value than the board has. Take the netlist's value "
            "and run it again, rename it if it isn't the board's "
            f"{d['ref']}, or end the line with `; not schematic: <why>`",
            "sim.due", testbench=d["bench"],
            bench_value=d["bench_value"],
            schematic_value=d["schematic_value"]))
    for bench, ds in sorted(biased.items()):
        out.append(checklib.violation(
            DRIFT, "warning", None, None, None, [d["ref"] for d in ds],
            f"{bench}: " + ", ".join(
                f"{d['name']} is {_eng(d['bench_value'], d['ref'])} (schematic "
                f"{d['ref']} {d['schematic']})" for d in ds)
            + ": if this is DC bias, end each line with `; not schematic: "
            "<why>` or give the capacitor its `vdc` in the bounds sidecar; "
            "if not, take the netlist's value and run it again",
            "sim.due", testbench=bench))
    return out


def wiring_findings(sims: Path, nl: dict) -> list[dict]:
    """load_wiring_missing warnings: one for each loop closed through a
    connector that is simulated without its load's wiring."""
    import loadwiring  # noqa: PLC0415 - netlist_audit pulls sexpdata in
    return [checklib.violation(
        WIRING, "warning", None, None, lp["net"], [*lp["refs"], *lp["connectors"]],
        f"{', '.join(lp['benches'])}: {' and '.join(lp['refs'])} drive a load "
        f"on {', '.join(lp['connectors'])} through {lp['net']}, and the bench "
        "has no inductor on that net. The wiring is inside the loop, about "
        "1 uH per metre of wire pair, and can make a loop that reads stable "
        "oscillate. Put an inductor in series with the load, run it at 0, "
        "300 nH and 1 uH (or the stated length), and name the figures in the "
        "header; a bench that needs none says "
        "`* load wiring: not needed: <why>`",
        "sim.due", testbench=", ".join(lp["benches"]))
        for lp in loadwiring.missing(sims, nl, _fixed_nets(nl), _named)]


def _netlist_for(path: Path) -> tuple[Path, Path | None]:
    """(netlist, scratch dir to remove) for a .net or a .kicad_sch input."""
    if path.suffix == ".net":
        return path, None
    if path.suffix != ".kicad_sch":
        raise checklib.CheckError(
            f"input must be a .kicad_sch or a .net, got {path.name}")
    import netlist_audit  # noqa: PLC0415 - kicad-cli export lives there
    net = netlist_audit._export_netlist(path)
    return net, net.parent


def check(path: Path, sims: Path | None = None) -> dict:
    """The sim_due report for a schematic or netlist."""
    path = Path(path)
    if not path.is_file():
        raise checklib.CheckError(f"no such file: {path}")
    sims = Path(sims) if sims else path.parent / "sims"
    import netlist_audit  # noqa: PLC0415 - sexpdata: only the venv has it
    net, scratch = _netlist_for(path)
    try:
        nl = netlist_audit.parse_netlist(net)
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
    owed = due(nl)
    have = benches(sims)
    text = bench_text(sims) if have else ""
    vios, uncovered = [], {}
    for cls, refs in sorted(owed.items()):
        left = [r for r in refs if not _named(_names(r), text)]
        if not left:
            continue
        uncovered[cls] = left
        # an analog net's entry NET(R1,C2) names its R and C
        plain = [x for r in left
                 for x in (r[r.index("(") + 1:-1].split(",") if "(" in r else [r])]
        where = (f"no testbench in {sims.name}/ names it" if have else
                 f"{sims.name}/ has no *.cir testbench")
        vios.append(checklib.violation(
            CHECK, "error", None, None, None, plain,
            f"{cls} {', '.join(left)} is due a simulation and {where}: "
            f"spawn sim-analyst to check {WHY[cls]} before P4 closes (the "
            "P8 sim gate then runs the bench; a bench that models the part "
            "under another name lists it in a `* covers: REF` header line); "
            "a part that truly needs none takes a human-approved waiver",
            "sim.due", due_class=cls))
    vios += drift_findings(sims, nl)
    if have:
        vios += wiring_findings(sims, nl)
    facts = {"input": str(path), "due": owed, "sims": str(sims),
             "benches": have, "uncovered": uncovered}
    if not owed:
        facts["status_note"] = ("n/a: no regulator, amplifier or analog "
                                "input, so the board owes no simulation")
    return checklib.report(SCRIPT, path, vios, **facts)


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", help="board .kicad_sch (netlist exported via "
                                  "kicad-cli) or a .net")
    ap.add_argument("--sims", help="testbench folder (default: sims/ beside "
                                   "the input, the kicad/sims convention)")
    ap.add_argument("--out", help="write the report JSON here")
    args = ap.parse_args(argv)
    return check(Path(args.input), Path(args.sims) if args.sims else None), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
