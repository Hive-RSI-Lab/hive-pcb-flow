"""check_calcs.py - the board's design ledger (design/calcs.yaml) still
backs every chosen value (the calc gate, D3).

The ledger is eng/ledger.py's eng-ledger/1: one entry per decision, with
the requirement, the eng/calcs calc, its args, the refdes values it sets
and the limits its result must meet. This check is the thin pcb-flow
adapter: it reads each part's value from the netlist, reruns every entry
with eng.ledger.check and reports each finding as a violation:

  value_drift       error  a part's value is not the one its entry sets
  value_missing     error  a part that needs a calc has no calc, fixed or
                           exempt entry
  margin_negative   error  a result breaks a limit (info when the entry
                           overrides it with a written reason)
  value_off_calc    error  a set value is off the calc's own pick (same)
  calc_error, override_without_reason, entry_invalid    error
  target_missing, result_stale, value_unreadable        warning

Parts that need a calc: fitted R, L, F and FB parts that are not 0R, and
C parts that are not a supply cap (one kicad/decoupling.json lists, or a
capacitor from a ground net to a net with a power pin or a rail name:
decoupling and bulk, sized by rule; an entry may still set them, and then
they are checked). A board without a
ledger has nothing to judge (not a pass).

The ledger is design/calcs.yaml plus any design/calcs.d/*.yaml (one per
parallel writer, such as a schematic sheet), found beside the board or the
netlist, else one level up (a workspace's design/ beside its kicad/ and
reports/). --ledger takes a file or a folder of them.

CLI: (--pcb board.kicad_pcb | --netlist board.net) [--netlist N]
     [--ledger calcs.yaml] [--decoupling decoupling.json] [--out report.json];
     exit 0 pass / 1 violations / 2 error (SPEC 6). At the schematic stage,
     before a board exists: --netlist reports/top.net.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import engcalc  # noqa: E402,F401  (puts the repo root on sys.path)
from check_straps import find_netlist  # noqa: E402
from netlist_audit import _is_ground_name, parse_netlist  # noqa: E402

from eng import ledger as eng_ledger  # noqa: E402
from eng.units import parse_value  # noqa: E402

SCRIPT = "check_calcs"
SEV = {"error": "error", "warn": "warning", "info": "info"}
_REF = re.compile(r"^(FB|R|L|C|F)\d")
_RAIL = re.compile(r"^\+|^[+-]?\d+V\d*|^(A|D|P)?V(CC|DD|IN|BUS|BAT|SYS|OUT|"
                   r"REG|MOT|M|S)|VDD|VCC|VBUS|VBAT|VIN$|_\d+V\d*$")


def _ledger_files(path: Path) -> list[Path]:
    """A ledger file and its <stem>.d/*.yaml parts (calcs.yaml with
    calcs.d/), or a design/ folder's calcs.yaml and calcs.d/, or a folder's
    yaml files."""
    if path.is_file():
        return [path] + sorted((path.parent / f"{path.stem}.d").glob("*.y*ml"))
    main = path / "calcs.yaml"
    files = _ledger_files(main) if main.is_file() else sorted(
        (path / "calcs.d").glob("*.y*ml"))
    return files or sorted(path.glob("*.y*ml"))


def ledger_files(near: Path) -> tuple[Path, list[Path]]:
    """(the design/ folder, its ledger files): beside `near`, else in its
    parent folder (the workspace root when `near` is kicad/x.kicad_pcb or
    reports/top.net)."""
    here = near.parent / "design"
    for d in (here, near.parent.parent / "design"):
        if d.is_dir() and _ledger_files(d):
            return d, _ledger_files(d)
    return here, []


def _supply_cap(ref: str, nets: dict) -> bool:
    """A C whose two pins join a ground net and a supply net."""
    on = [n for n, mem in nets.items() if any(m["ref"] == ref for m in mem)]
    gnd = [n for n in on if _is_ground_name(n)]
    rest = [n for n in on if n not in gnd]
    if not gnd or len(rest) != 1:
        return False
    n = rest[0]
    name = n.rsplit("/", 1)[-1].upper()
    return bool(_RAIL.search(name)) or any(
        m.get("pintype") in ("power_in", "power_out") for m in nets[n])


def decoupling_caps(path: Path | None) -> set:
    if path is None or not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise checklib.CheckError(f"decoupling {path}: {exc}") from exc
    return {str(a.get("cap")) for a in data.get("associations") or []
            if isinstance(a, dict)}


def actuals_and_required(nl: dict, decoupling: set = frozenset()
                         ) -> tuple[dict, list, list]:
    """(refdes -> value or None, the refs that need a calc, unreadable)."""
    actuals, required, unreadable = {}, [], []
    for ref, c in sorted(nl["components"].items()):
        v = parse_value(c.get("value"))
        actuals[ref] = v
        if c.get("dnp") or not _REF.match(ref):
            continue
        if v is None:
            unreadable.append(ref)
            continue
        if v == 0 or (ref.startswith("C") and not ref.startswith("CN") and (
                ref in decoupling or _supply_cap(ref, nl["nets"]))):
            continue
        required.append(ref)
    return actuals, required, unreadable


def check(pcb: Path | None, netlist: Path | None = None,
          ledger: Path | None = None, decoupling: Path | None = None
          ) -> tuple[list[dict], dict]:
    if ledger is not None:
        where, files = ledger, _ledger_files(ledger)
    else:
        where, files = ledger_files(pcb or netlist)
    if not files:
        return [], {"nothing_to_judge": f"no design ledger at {where}: "
                    "write one (eng/README.md) for every value a calc "
                    "sets"}
    netlist = netlist or find_netlist(pcb)
    if netlist is None:
        return [], {"nothing_to_judge": f"no netlist beside {pcb.name}: "
                    "export it (kicad-cli sch export netlist)"}
    try:
        led = eng_ledger.load_all(files)
    except Exception as exc:  # noqa: BLE001 - any parse failure is an error
        raise checklib.CheckError(f"ledger {where}: {exc}") from exc
    actuals, required, unreadable = actuals_and_required(
        parse_netlist(netlist), decoupling_caps(decoupling))
    out = eng_ledger.check(led, actuals, required)
    viols = []
    for f in out["findings"]:
        refs = [f["target"]] if f.get("target") in actuals else []
        extra = {k: v for k, v in f.items()
                 if k not in ("kind", "severity", "msg", "target")}
        viols.append(checklib.violation(
            SCRIPT, SEV[f["severity"]], None, None, None, refs,
            f"{f.get('id') or 'ledger'}: {f['msg']}", SCRIPT, kind=f["kind"],
            target=f.get("target"), **extra))
    for ref in unreadable:
        viols.append(checklib.violation(
            SCRIPT, "warning", None, None, None, [ref],
            f"{ref}: value {actuals.get(ref)!r} is not a number the gate "
            "can read", SCRIPT, kind="value_unreadable"))
    return viols, {"ledger": [str(f) for f in files], "netlist": str(netlist),
                   "summary": out["summary"], "entries": out["entries"],
                   "checked": len(required)}


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb")
    ap.add_argument("--netlist", help="kicadsexpr netlist (alone at the "
                    "schematic stage; else <stem>.net beside the board)")
    ap.add_argument("--ledger")
    ap.add_argument("--decoupling")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    if not args.pcb and not args.netlist:
        raise checklib.CheckError("give --pcb or --netlist")
    pcb = Path(args.pcb) if args.pcb else None
    if pcb is not None and not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    nl = Path(args.netlist) if args.netlist else None
    if nl is not None and not nl.is_file():
        raise checklib.CheckError(f"netlist not found: {nl}")
    led = Path(args.ledger) if args.ledger else None
    if led is not None and not led.exists():
        raise checklib.CheckError(f"ledger not found: {led}")
    dec = Path(args.decoupling) if args.decoupling else None
    viols, facts = check(pcb, nl, led, dec)
    return checklib.report(SCRIPT, pcb or nl, viols, **facts), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
