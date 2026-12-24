"""check_pin_caps.py - capacitors a chip's own pins need close by, listed or
not (issues #2124, #1624), and where a driver's one returns to (#2126).

check_decoupling judges the pairs in decoupling.json, so a capacitor nobody
listed is measured by nothing: a built charger has its driver supply's 1 uF
34 mm from the pin, and strict verify was silent. This check finds the pins by
name in the netlist and measures pad to pad (Manhattan) to the nearest
capacitor on the same net:

  role       pin names                                        warn   error
  supply     VCC, INTVCC, BIAS, VREG, VDRV, VCAP, DVDD ...,   5 mm   10 mm
             BST/BOOT; the net joins this chip, capacitors
             and test points only, so the chip makes it
  timing     COFF, CT, CSS, SS, TIMER, CDLY; the net joins    8 mm   -
             this chip and passives only, cap to ground
  filter     AIN*, ADC*, INA+/-, IN+/-; cap to ground         7.5 mm -

A supply pin fed through a resistor or a bead is a filtered rail and
decoupling.json's business. A pin with several functions (GPIO3/ADC1_CH3) may
not be an analog input here, and is listed in `not_judged`. A pair in
decoupling.json with its own "max_dist_mm" is judged there, against that. Any
other listed pair is judged here too, because the class limit for 1 uF
(20 / 30 mm) is a rail reservoir's.

Some drivers' supply capacitor returns to another pin than ground, and which
one depends on the FET: an LM3409 with a FET over 30 nC trips its peak current
comparator falsely when the VCC capacitor returns to VIN. reference/
cap_returns.yaml holds the parts, pins and limit. The gate charge is Qg in the
FET's datasheet record (parts/<LCSC>.json), else the `Gate Charge(Qg)` attribute
of its parts.json row, the largest one given. A FET with neither is listed in
`not_judged`.

Kinds: pin_cap_far (with the pin's `role`), pin_cap_return.

The netlist is the board's own `<board>.net` beside the .kicad_pcb, or
--netlist; without one the pin names stored in the board are used.

CLI: --pcb board.kicad_pcb [--netlist board.net] [--decoupling
     decoupling.json] [--parts parts/] [--out report.json]; exit 0/1/2 per
     SPEC section 6.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import yaml  # noqa: E402

import checklib  # noqa: E402
import check_ratings  # noqa: E402
import geom  # noqa: E402
import simlib  # noqa: E402
from check_straps import find_netlist  # noqa: E402

SCRIPT = "check_pin_caps"
SOURCE = "check_pin_caps"

SUPPLY_RE = re.compile(
    r"^(P?VCC\d*|INTVCC|EXTVCC_?OUT|BIAS|VREG\d*|V?REG_?OUT|VDRV|DRVCC|"
    r"VCAP_?\d*|VCORE|DVDD|BP\d+|VL|BST\d?|BOOT\d?|CBOOT|CBST)$", re.I)
# a chip's boot-strap input is BOOT0/BOOT1 on an MCU, a bootstrap capacitor's
# pin on a converter: the capacitor's other end tells them apart (not ground)
BOOT_RE = re.compile(r"^(BST\d?|BOOT\d?|CBOOT|CBST)$", re.I)
TIMING_RE = re.compile(r"^(COFF|CT|CSS|SS|TIMER|CDLY|CDELAY)$", re.I)
FILTER_RE = re.compile(r"^(AIN\w*[+-]?|ADC(_?IN)?_?\d*[+-]?|IN[AP]?\d?[+-])$", re.I)
CHIP_RE = re.compile(r"^(U|IC)\d")
CAP_RE = re.compile(r"^C\d")
TESTPOINT_RE = re.compile(r"^TP\d")
PASSIVE_RE = re.compile(r"^(C|R|RN|RV|TP|JP|NT)\d")
FET_RE = re.compile(r"^(Q|M|T)\d")
GATE_RE = re.compile(r"^(G\d?|GATE\d?)$", re.I)
QG_RE = re.compile(r"([\d.]+)\s*nC(?:\s*@\s*([\d.]+)\s*V)?", re.I)
# "Qg 5.6 nC at 4.5 V, 12.3 nC at 10 V" up to the clause's end
QG_NOTE_RE = re.compile(r"\bQg\b[^;\n]*?nC(?:[^;\n]*?nC)*", re.I)
TABLE = HERE.parent / "reference" / "cap_returns.yaml"
GND_RE = re.compile(r"(^|[/_])(\w?GND\w*|VSS\w?|0V)$", re.I)

# role: (warn mm, error mm or None, what the pin does)
LIMITS = {
    "supply": (5.0, 10.0, "makes its own supply on"),
    "timing": (8.0, None, "sets a time or a ramp on"),
    "filter": (7.5, None, "measures"),
}
WHY = {
    "supply": "The pin draws its switching current from this capacitor in "
              "nanoseconds, and the track between them is inductance",
    "timing": "The node is high impedance: the longer it is, the more "
              "switching noise moves the time it sets",
    "filter": "Noise picked up between the capacitor and the pin is not "
              "filtered",
}


def pin_names(netlist: Path | None) -> dict:
    """{(ref, pad number): the symbol pin's name} from the netlist."""
    if netlist is None:
        return {}
    nets = simlib.parse_netlist(netlist)["nets"]
    return {(n["ref"], str(n["pin"])): n.get("pinfunction") or ""
            for nodes in nets.values() for n in nodes}


def clean(name: str, number: str) -> str:
    """KiCad 10 writes a pin's name as NAME_NUMBER."""
    return name.removesuffix(f"_{number}")


def manhattan(a, b) -> float:
    return abs(a.center[0] - b.center[0]) + abs(a.center[1] - b.center[1])


def role_of(name: str, refs: set, ref: str) -> str | None:
    others = refs - {ref}
    if SUPPLY_RE.match(name):
        return "supply" if all(CAP_RE.match(r) or TESTPOINT_RE.match(r)
                               for r in others) else None
    if TIMING_RE.match(name):
        return "timing" if all(PASSIVE_RE.match(r) for r in others) else None
    if FILTER_RE.match(name):
        return "filter"
    return None


def check(pcb: Path, netlist: Path | None = None, assocs=()):
    bg = geom.load_board(pcb)
    bg.assert_fresh()
    names = pin_names(netlist)
    own_limit = {(a.get("ic"), str(a.get("pin"))) for a in assocs
                 if a.get("max_dist_mm") is not None}
    listed = {(a.get("cap"), a.get("ic"), str(a.get("pin"))) for a in assocs}
    by_net: dict[str, list] = {}
    cap_nets: dict[str, set] = {}
    for p in bg.pads_of():
        if p.net:
            by_net.setdefault(p.net, []).append(p)
            if CAP_RE.match(p.ref):
                cap_nets.setdefault(p.ref, set()).add(p.net)
    viols, checked, not_judged = [], [], []
    for net, pads in sorted(by_net.items()):
        if GND_RE.search(net):
            continue
        refs = {p.ref for p in pads}
        grounded = {r for r in refs if CAP_RE.match(r)
                    and any(GND_RE.search(n) for n in cap_nets[r])}
        pins: dict[tuple, list] = {}
        for p in pads:
            if CHIP_RE.match(p.ref):
                pins.setdefault((p.ref, p.number), []).append(p)
        for (ref, number), at in sorted(pins.items()):
            name = clean(names.get((ref, number)) or at[0].pinfunction or "",
                         number)
            role = role_of(name, refs, ref)
            if role is None:
                if "/" in name and any(FILTER_RE.match(x)
                                       for x in name.split("/")) and grounded:
                    not_judged.append({"pin": f"{ref}.{number}", "name": name,
                                       "why": "several functions: may not be "
                                              "an analog input here"})
                continue
            if role == "supply" and BOOT_RE.match(name):
                caps = {r for r in refs if CAP_RE.match(r)} - grounded
            elif role == "supply":
                caps = {r for r in refs if CAP_RE.match(r)}
            else:
                caps = grounded
            pairs = [(manhattan(p, c), c.ref, p) for p in at for c in pads
                     if c.ref in caps]
            if not pairs:
                continue
            dist, cap, pin_pad = min(pairs, key=lambda t: t[:2])
            warn, error, what = LIMITS[role]
            known = (cap, ref, number) in listed
            fact = {"pin": f"{ref}.{number}", "name": name, "role": role,
                    "net": net, "cap": cap, "dist_mm": checklib.rnd(dist, 2),
                    "listed": known}
            checked.append(fact)
            if (ref, number) in own_limit:
                fact["judged_by"] = "check_decoupling (max_dist_mm)"
                continue
            if dist <= warn:
                continue
            sev = "error" if error is not None and dist > error else "warning"
            limit = error if sev == "error" else warn
            viols.append(checklib.violation(
                SCRIPT, sev, pin_pad.center, pin_pad.layers[0], net,
                [cap, ref],
                f"{ref} {what} pin {number} ({name}, {net}), and the nearest "
                f"capacitor {cap} is {dist:.1f} mm away (limit {limit:g} mm). "
                f"{WHY[role]}. Move {cap} beside the pin"
                + ("" if known else
                   ", and list the pair in decoupling.json so its loop and "
                   "copper are judged too"),
                SOURCE, kind="pin_cap_far", role=role, pin=f"{ref}.{number}",
                dist_mm=checklib.rnd(dist, 2), limit_mm=limit))
    return viols, checked, not_judged


def load_table(path: Path = TABLE) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["returns"]


def _nc(text: str) -> list[tuple[float, str]]:
    return [(float(m[1]), m[0].strip()) for m in QG_RE.finditer(text)]


def _record_qg(doc) -> list[tuple[float, str]]:
    """Qg in a datasheet record: rows {param: "Qg ...", value, unit: nC} and
    notes ("Qg 8.6 nC typ; Ciss ..."), never Qgs or Qgd."""
    if isinstance(doc, str):
        return [q for m in QG_NOTE_RE.finditer(doc) for q in _nc(m[0])]
    if isinstance(doc, list):
        return [q for d in doc for q in _record_qg(d)]
    if not isinstance(doc, dict):
        return []
    if re.match(r"Qg\b", str(doc.get("param") or "")) \
            and doc.get("unit") == "nC":
        return [(float(doc["value"]), f"{doc['value']} nC")] \
            if isinstance(doc.get("value"), (int, float)) else []
    return [q for d in doc.values() for q in _record_qg(d)]


def gate_charge(row: dict | None, record: dict | None = None
                ) -> tuple[float, str] | None:
    """(nC, as given): the datasheet record's, else the parts.json row's; the
    largest one given."""
    listed = [q for a in (row or {}).get("attributes") or []
              if str(a.get("name") or "").lower().startswith("gate charge")
              for q in _nc(str(a.get("value") or ""))]
    return max(_record_qg(record) or listed, default=None)


def fets_on(gate_net: str, board: list[dict], names: dict):
    """The FETs whose gate is on the net, or behind one resistor from it."""
    nets = {gate_net}
    for b in board:
        if re.match(r"^R\d", b["ref"]) and not b["dnp"] \
                and gate_net in b["pads"].values() and len(b["pads"]) == 2:
            nets |= {n for n in b["pads"].values() if not GND_RE.search(n)}
    for b in board:
        if not FET_RE.match(b["ref"]) or b["dnp"]:
            continue
        for num, net in b["pads"].items():
            name = clean(names.get((b["ref"], num)) or b["fns"].get(num)
                         or "", num)
            # an unnamed pin counts; a named one must be the gate, which
            # leaves out a turn-off transistor's emitter or base
            if net in nets and (not name or name == num
                                or GATE_RE.match(name)):
                yield b
                break


def cap_returns(pcb: Path, netlist: Path | None, parts_dir: Path | None):
    """#2126: a driver's supply capacitor returned to the pin its datasheet
    says it must not go to with a FET of this gate charge."""
    comps = simlib.parse_netlist(netlist, fields=True)["components"] \
        if netlist else {}
    board = check_ratings.load_parts_on_board(pcb)
    drivers = []
    for b in board:
        c = comps.get(b["ref"]) or {}
        texts = (b["value"], b["mpn"], c.get("value") or "",
                 (c.get("lib_id") or "").rpartition(":")[2])
        for row in load_table():
            if CHIP_RE.match(b["ref"]) and not b["dnp"] and any(
                    re.search(row["match"], t, re.I) for t in texts):
                drivers.append((b, row))
                break
    if not drivers:
        return [], [], []
    names = pin_names(netlist)
    rows = []
    if parts_dir and (parts_dir / "parts.json").is_file():
        data = checklib.load_json(parts_dir / "parts.json", "parts.json")
        rows = data.get("parts") or [] if isinstance(data, dict) else data
    by_code = {str(p["lcsc"]).strip(): p for p in rows if p.get("lcsc")}
    mpns = check_ratings.key_by_mpn(board, rows, parts_dir, by_code) \
        if rows else {}
    centers = {p.ref: p for p in geom.load_board(pcb).pads_of()}
    viols, checked, not_judged = [], [], []
    for b, row in drivers:
        pins: dict[str, tuple] = {}
        for num, net in b["pads"].items():
            name = clean(names.get((b["ref"], num)) or b["fns"].get(num)
                         or "", num).upper()
            pins.setdefault(name, (num, net))
        need = [row["pin"], row["gate_pin"], row["not_to"], row["return_to"]]
        if missing := [p for p in need if p not in pins]:
            not_judged.append({"pin": f"{b['ref']} {row['pin']}",
                               "name": row["pin"],
                               "why": "no pin named " + ", ".join(missing)
                                      + " on it, so the capacitor's return "
                                      "is not judged"})
            continue
        (number, net), (_, gate), (_, bad), (_, good) = (pins[p]
                                                         for p in need)
        caps = sorted(c["ref"] for c in board
                      if CAP_RE.match(c["ref"]) and not c["dnp"]
                      and set(c["pads"].values()) == {net, bad})
        pin = f"{b['ref']}.{number}"
        for fet in sorted(fets_on(gate, board, names),
                          key=lambda f: f["ref"]):
            code = fet["lcsc"] or mpns.get(fet["ref"])
            record = check_ratings.load_extraction(parts_dir, code) \
                if parts_dir and code else None
            qg = gate_charge(by_code.get(code), record)
            if qg is None:
                if caps:
                    not_judged.append({
                        "pin": pin, "name": row["pin"], "fet": fet["ref"],
                        "why": f"{fet['ref']} has no gate charge in "
                               f"parts/, so {caps[0]}'s return to "
                               f"{row['not_to']} is not judged (it is wrong "
                               f"over {row['qg_limit_nc']} nC)"})
                continue
            checked.append({"pin": pin, "name": row["pin"], "role": "return",
                            "net": net, "fet": fet["ref"], "qg_nc": qg[0],
                            "caps_to_" + row["not_to"].lower(): caps})
            if qg[0] <= row["qg_limit_nc"]:
                continue
            for cap in caps:
                at = centers[cap]
                viols.append(checklib.violation(
                    SCRIPT, "warning", at.center, at.layers[0], net,
                    [cap, b["ref"], fet["ref"]],
                    f"{cap} takes {b['ref']}'s {row['pin']} pin back to "
                    f"{row['not_to']} ({bad}), and {fet['ref']}'s gate charge "
                    f"is {qg[1]}, over the {row['qg_limit_nc']} nC up to "
                    f"which the datasheet allows that ({row['source']}). The "
                    f"FET's charging current can then trip the current "
                    f"comparator early. Return {cap} to {row['return_to']} "
                    f"({good}) instead; {row['side_effect']}",
                    SOURCE, kind="pin_cap_return", pin=pin, fet=fet["ref"],
                    qg_nc=qg[0], limit_nc=row["qg_limit_nc"],
                    return_to=row["return_to"]))
    return viols, checked, not_judged


def run(argv=None):
    ap = argparse.ArgumentParser(
        description="Capacitors a chip's supply, timing and analog input "
                    "pins need close by.")
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--netlist", help="netlist (default: beside the board)")
    ap.add_argument("--decoupling",
                    help="decoupling.json, for the pairs already listed")
    ap.add_argument("--parts", help="parts dir (parts.json and "
                                    "the datasheet records), for a FET's "
                                    "gate charge")
    ap.add_argument("--out", help="write JSON report here instead of stdout")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    netlist = Path(args.netlist) if args.netlist else find_netlist(pcb)
    assocs = []
    if args.decoupling:
        assocs = checklib.load_json(args.decoupling, "decoupling metadata"
                                    ).get("associations", [])
    viols, checked, not_judged = check(pcb, netlist, assocs)
    for have, more in zip((viols, checked, not_judged), cap_returns(
            pcb, netlist, Path(args.parts) if args.parts else None)):
        have.extend(more)
    extra = {} if checked else {"nothing_to_judge": "no pin named as a "
                                "chip's own supply, timing or analog input "
                                "with a capacitor on it"}
    payload = checklib.report(SCRIPT, args.pcb, viols, checked=checked,
                              not_judged=not_judged, **extra)
    return payload, args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
