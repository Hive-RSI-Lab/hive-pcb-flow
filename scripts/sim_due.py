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
    description says NTC/thermistor); a part with an ADC/AIN pin; an R or C
    on a net named for a sensed signal (NTC, TEMP, ADC, AIN, SENSE, SNS,
    VMON, IMON): the divider or filter in front of a sensor off the board
A board with none of these is purely digital: the report's status_note
starts `n/a` and the gate passes. Passive refs (R, C, L, D, J, SW ...) are
never a regulator or amplifier on their own.

A board due a sim passes once kicad/sims/ (the folder beside the schematic,
or --sims) holds a *.cir testbench; the P8 `sim` gate then runs it. A board
whose analog part truly needs no sim (a fixed LDO run well inside its
datasheet table) takes a human-approved waiver (gate.py --waivers, reason +
approved), not a dummy bench.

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


def due(nl: dict) -> dict[str, list[str]]:
    """{regulator|amplifier|analog_input: [refs]} for a parsed netlist
    (netlist_audit.parse_netlist); empty when nothing on the board is due a
    simulation. An analog net's entry reads NET(R1,C2)."""
    from netlist_audit import _AMP_IN_RE  # noqa: PLC0415 - one op-amp pin rule
    pins: dict[str, set] = {}
    for members in nl["nets"].values():
        for m in members:
            if m.get("ref") and m.get("pinfunction"):
                pins.setdefault(m["ref"], set()).add(str(m["pinfunction"]).upper())
    out: dict[str, list[str]] = {}
    for ref, comp in sorted(nl["components"].items()):
        if comp.get("dnp"):
            continue
        text = " ".join(str(x) for x in (comp.get("value"), comp.get("libdesc"),
                                         *(comp.get("libsource") or ())) if x)
        if _THERMISTOR_REF.match(ref) or (ref[:1] == "R" and _THERMISTOR.search(text)):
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
        if any(_ADC_PIN.search(p) for p in ps):
            out.setdefault("analog_input", []).append(ref)
    for net, members in sorted(nl["nets"].items()):
        rc = sorted({m["ref"] for m in members if _RC_REF.match(m.get("ref") or "")
                     and not nl["components"].get(m["ref"], {}).get("dnp")})
        if rc and _ANALOG_NET.search(net):
            out.setdefault("analog_input", []).append(
                f"{net.lstrip('/')}({','.join(rc)})")
    return out


def benches(sims: Path) -> list[str]:
    """The *.cir testbenches the P8 sim gate would run (sim_run's glob)."""
    if not sims.is_dir():
        return []
    return sorted(p.name for p in sims.glob("*.cir") if p.is_file())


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
    vios = []
    if owed and not have:
        for cls, refs in sorted(owed.items()):
            # an analog net's entry NET(R1,C2) names its R and C
            plain = [x for r in refs
                     for x in (r[r.index("(") + 1:-1].split(",") if "(" in r else [r])]
            vios.append(checklib.violation(
                CHECK, "error", None, None, None, plain,
                f"{cls} {', '.join(refs)} is due a simulation and "
                f"{sims.name}/ has no *.cir testbench: spawn sim-analyst to "
                f"check {WHY[cls]} before P4 closes (the P8 sim gate then "
                "runs the bench); a part that truly needs none takes a "
                "human-approved waiver", "sim.due", due_class=cls))
    facts = {"input": str(path), "due": owed, "sims": str(sims),
             "benches": have}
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
