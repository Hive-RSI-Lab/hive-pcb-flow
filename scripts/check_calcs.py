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
  ledger_missing                                       error (only with
                           --require-ledger: parts need a calc and there
                           is no ledger or no netlist)
  target_missing, result_stale, value_unreadable        warning
Only an error fails (status violations, exit 1); warnings and info are
listed in a passing report.

Parts that need a calc: fitted R, L, C, F and FB parts that are not 0R
(not RV, RT, crystals or connectors), except a supply cap: a capacitor of
at most 1 uF from a ground net to a supply net (a power pin on it, or a
rail name such as +3V3, VDD, VBUS_5V; not a SENSE, ADC, FB, DIV or MON
net), or to the supply pin its kicad/decoupling.json association names
(ic + pin: the listing alone exempts nothing, the netlist must show that
pin, typed power or named like VDD or AVDD, on the cap's net). Bulk caps above 1 uF need
a calc or a fixed entry with its value and a why (fixed: {C1: 47u} is
drift-checked). An entry may still set an exempt part, and then it is
checked. A part whose value the gate cannot read (even a listed
decoupling cap) still needs its entry (and warns). A board without a ledger has nothing to
judge (not a pass) unless --require-ledger makes that an error: the
schematic stages pass it, the board-wide verify does not (golden and
older boards have no ledger).

The ledger is design/calcs.yaml plus any design/calcs.d/*.yaml (one per
parallel writer, such as a schematic sheet), found beside the board or the
netlist, else one level up (a workspace's design/ beside its kicad/ and
reports/). --ledger takes such a file or design/ folder.

A `sim:` entry is rerun with eng/sim's benches when eng/sim and ngspice
are there, else it reports not_rerun.

CLI: (--pcb board.kicad_pcb | --netlist board.net) [--netlist N]
     [--ledger calcs.yaml] [--decoupling decoupling.json]
     [--require-ledger] [--out report.json];
     exit 0 pass / 1 violations / 2 error (SPEC 6). At the schematic stage,
     before a board exists: --netlist kicad/<top>.net.

Parent: eng/ledger.py (the design ledger rerun) over a KiCad netlist.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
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
from eng.units import num, parse_value  # noqa: E402

SCRIPT = "check_calcs"
SEV = {"error": "error", "warn": "warning", "info": "info"}
_REF = re.compile(r"^(FB|R|L|C|F)\d")
_RAIL = re.compile(r"^(\+[A-Z0-9_.]+|[+-]?\d+V\d*(_[A-Z0-9_]+)?"
                   r"|(A|D|P)?V(CC|DD|IN|BUS|BAT|SYS|OUT|REG|MOT|M|S)"
                   r"(A|IO|\d+)?(_[A-Z0-9_]+)?"
                   r"|[A-Z0-9_]+_(VCC|VDD|VBUS|VBAT|VIN|\d+V\d*))$")
_SIGNAL = re.compile(r"(^|_)(SENSE|SNS|MEAS|ADC|FB|DIV|MON)(\d*)(_|$)")
SUPPLY_CAP_MAX = 1e-6      # F: a supply cap above this is bulk, sized by calc


def sim_runner():
    """eng/sim's bench runner for `sim:` entries, or None (each such entry
    is then not_rerun) when eng/sim is not installed or ngspice is absent."""
    try:
        from eng import units
        from eng.sim.blocks import ledger_runner
    except ImportError:
        return None
    if shutil.which("ngspice") is None:
        return None
    return ledger_runner(num=units.num)


def _ledger_files(path: Path) -> list[Path]:
    """A ledger file and its <stem>.d/*.yaml parts (calcs.yaml with
    calcs.d/), or a design/ folder's calcs.yaml and calcs.d/*.yaml (no
    other yaml there is a ledger)."""
    if path.is_file():
        return [path] + sorted((path.parent / f"{path.stem}.d").glob("*.y*ml"))
    main = path / "calcs.yaml"
    return _ledger_files(main) if main.is_file() else sorted(
        (path / "calcs.d").glob("*.y*ml"))


def ledger_files(near: Path) -> tuple[Path, list[Path]]:
    """(the design/ folder, its ledger files): beside `near`, else in its
    parent folder (the workspace root when `near` is kicad/x.kicad_pcb or
    kicad/top.net)."""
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
    if _SIGNAL.search(name):
        return False
    return bool(_RAIL.match(name)) or any(
        m.get("pintype") in ("power_in", "power_out") for m in nets[n])


def decoupling_caps(path: Path | None) -> dict:
    """cap refdes -> its decoupling.json associations."""
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise checklib.CheckError(f"decoupling {path}: {exc}") from exc
    out: dict = {}
    for a in data.get("associations") or []:
        if isinstance(a, dict) and a.get("cap"):
            out.setdefault(str(a["cap"]), []).append(a)
    return out


def _listed_decoupler(ref: str, assocs, nets: dict) -> bool:
    """A decoupling.json listing is the agent's own claim, so it exempts a
    cap only when the netlist bears it out: one pin on a ground net, the
    other on a net that is not a signal net (SENSE, ADC, FB, ...) and that
    holds the IC pin the association serves (ic + pin), a supply pin (a
    power pin type, or a name such as VDD, AVDD, VCCIO). A soft-start, RC
    filter or feedforward cap listed there still needs its entry."""
    if not assocs:
        return False
    on = [n for n, mem in nets.items() if any(m["ref"] == ref for m in mem)]
    rest = [n for n in on if not _is_ground_name(n)]
    if len(on) != 2 or len(rest) != 1:
        return False
    net = rest[0]
    if _SIGNAL.search(net.rsplit("/", 1)[-1].upper()):
        return False
    for a in assocs:
        ic, pin = a.get("ic"), a.get("pin")
        for m in nets[net]:
            if (ic and pin is not None and m["ref"] == ic
                    and str(m.get("pin")) == str(pin)
                    and (m.get("pintype") in ("power_in", "power_out")
                         or _RAIL.match(str(m.get("pinfunction") or "")
                                        .upper()))):
                return True
    return False


def _value(ref: str, text) -> float | None:
    """The part's value as a number, or None. A fuse is named by its current
    ("0.5A", "500mA", "1.1A 6V"), which parse_value, the reader of R, L and C
    values, does not take."""
    v = parse_value(text)
    if v is None and re.match(r"F\d", ref) and str(text or "").strip():
        try:
            v = num(re.split(r"[\s/,;]+", str(text).strip())[0])
        except ValueError:
            return None             # a part number: still unreadable
    return v


def actuals_and_required(nl: dict, decoupling: dict | None = None
                         ) -> tuple[dict, list, list]:
    """(refdes -> value or None, the refs that need a calc, unreadable)."""
    actuals, required, unreadable = {}, [], []
    for ref, c in sorted(nl["components"].items()):
        v = _value(ref, c.get("value"))
        actuals[ref] = v
        if c.get("dnp") or not _REF.match(ref):
            continue
        if v is None:
            unreadable.append(ref)      # still needs its entry: drift
        elif v == 0 or (ref.startswith("C") and v <= SUPPLY_CAP_MAX * 1.001
                        and (_listed_decoupler(ref, (decoupling or {})
                                               .get(ref), nl["nets"])
                             or _supply_cap(ref, nl["nets"]))):
            continue
        required.append(ref)
    return actuals, required, unreadable


def _missing(msg: str, require: bool, refs=()) -> tuple[list, dict]:
    """No ledger or no netlist: nothing to judge, or an error when the
    stage requires a ledger."""
    if not require:
        return [], {"nothing_to_judge": msg}
    return [checklib.violation(SCRIPT, "error", None, None, None,
                               sorted(refs)[:20], msg, SCRIPT,
                               kind="ledger_missing", target=None)], {}


def check(pcb: Path | None, netlist: Path | None = None,
          ledger: Path | None = None, decoupling: Path | None = None,
          require: bool = False) -> tuple[list[dict], dict]:
    netlist = netlist or find_netlist(pcb)
    if netlist is None:
        return _missing(f"no netlist beside {pcb.name}: export it "
                        "(kicad-cli sch export netlist)", require)
    actuals, required, unreadable = actuals_and_required(
        parse_netlist(netlist), decoupling_caps(decoupling))
    if ledger is not None:
        where, files = ledger, _ledger_files(ledger)
        if not files:
            raise checklib.CheckError(
                f"--ledger {ledger}: no calcs.yaml or calcs.d/*.yaml there")
    else:
        where, files = ledger_files(pcb or netlist)
    if not files:
        if not required:
            return [], {"nothing_to_judge": f"no design ledger at {where} "
                        "and no part that needs a calc"}
        return _missing(f"no design ledger at {where}, and {len(required)} "
                        "parts need a calc: write design/calcs.yaml "
                        "(eng/README.md) for every value a calc sets",
                        require, required)
    try:
        led = eng_ledger.load_all(files)
    except Exception as exc:  # noqa: BLE001 - any parse failure is an error
        raise checklib.CheckError(f"ledger {where}: {exc}") from exc
    out = eng_ledger.check(led, actuals, required, sim_runner=sim_runner())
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
    ap.add_argument("--require-ledger", action="store_true",
                    help="no ledger (or netlist) while parts need a calc "
                    "is an error, not nothing to judge")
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
    viols, facts = check(pcb, nl, led, dec, args.require_ledger)
    payload = checklib.report(SCRIPT, pcb or nl, viols, **facts)
    # warnings and info (an override with its reason) are listed, but only
    # an error fails the gate (check_fw does the same)
    payload["status"] = ("violations" if any(
        v["severity"] == "error" for v in viols) else "pass")
    return payload, args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
