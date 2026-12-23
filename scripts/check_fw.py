"""check_fw.py - the board against the firmware that runs on it.

hive-fw's `fw constraints` (with `fw pins` inside it) reads what the firmware
takes for granted about the hardware: the module (flash, PSRAM, revision),
the 3.3 V supply's peak current for the radio, the GPIOs it drives and the
ESP32's rules for each, I2C addresses and bus speed. This check runs it on
this board and adds what only the board side can check:

 - fw_problem (error): a problem fw itself found, with fw's code (PIN-NET a
   firmware pin on the wrong net, STRAP-0/2/12 a resistor that sets a
   strapping pin wrong at reset, BOARD-* the module's flash or PSRAM, ...).
 - fw_supply_budget (error): the ESP32's supply net is budgeted below the
   firmware's peak current in constraints.json power[] (warning: not
   budgeted at all).
 - fw_input_floating (error): a GPIO 34-39 the firmware reads whose net
   reaches nothing but the ESP32 (no pull-ups inside those pins).
 - fw_i2c_pullup (error): an I2C line the firmware drives with no resistor
   to a supply.
 - fw_module_need (error): requirements.md names an open ESP32 firmware
   (squeezelite-esp32 / AirPlay, cspot / Spotify Connect, a Bluetooth A2DP
   sink) and the ESP32 module can't run it: no PSRAM, or less than the
   firmware needs, from the part number's ordering code (ESP32-WROOM-32E-N4
   has none), or a chip without Bluetooth Classic (an S3 or C3) for A2DP.
   What each firmware needs and each module has is reference/
   esp32_fw_needs.yaml, every row quoted from its page. A part whose name
   gives no ordering code, or a module family the table doesn't hold, goes
   to not_judged.
 - clock_source_absent (error): the firmware, or constraints.json's
   mcu_clocks, runs a microcontroller from an external high-speed (HSE) or
   32.768 kHz (LSE) clock, and the pin that clock comes in on reaches no
   crystal, resonator or oscillator (#1643). Any STM32, ESP32 or nRF, not
   only an ESP32: lib/mcu_clocks.py says what is read (a CubeMX .ioc, an
   sdkconfig, a Zephyr config, STM32 C sources) and how the net is followed.
   The firmware folder is --firmware, else the one found beside the board.
   Every clock judged is listed under "clocks".
 - fw_unavailable (error, exit 2): no fw, or one without `constraints`, on
   a board that needs it. When requirements.md names a firmware the table
   holds, or a clock was judged, that is reported anyway and the fw run
   goes to not_judged.

A board with no ESP32 on it (no part whose value, footprint or symbol
names one, fw's own test) and no --target has no firmware for fw to check:
it reports nothing_to_judge and needs no fw. So does an ESP32 board that no
target in targets.json names; give --target for its firmware.

The board's firmware targets come from fw's targets.json: every target
whose constraints board is this board's netlist (core: hifi-plus and
hifi-ultra), with the firmware read beside the board when the board's
project holds it (an agent's checkout), else from the target's project.
--target names them instead. A board whose firmware is an open project
rather than a hive-fw target (#1569) is judged from requirements.md:
--requirements, else the first requirements.md at or above the netlist
(three levels at most, stopping at the workspace's state.json).
--pcb (the verify suite's run, scripts/checks.d/check_fw.yaml) judges only
that and the clocks, and never runs fw: the netlist beside the board,
nothing to judge when the requirements name no firmware the table holds and
nothing selects an external clock. Needs the board side can't check from a
netlist (antenna keep-out, the crystal's frequency and load, I2C address
straps) come back under "needs" for the agent to weigh.

fw is --fw, else $HWDE_FW, else the module's bin/fw (hive-fw or fw) in
$HIVE_MODULES, in the folder this module is installed in, or in
/hive/modules or /hive/tools. It is standard-library python and takes a few
seconds; nothing here runs KiCad.

CLI:
  check_fw.py --board boards/core [--target hifi-plus ...]
              [--netlist X.net] [--constraints c.json] [--fw PATH] [--out F]
              [--requirements requirements.md] [--firmware DIR ...]
  check_fw.py --pcb kicad/x.kicad_pcb [--netlist X.net] [--requirements R]
              [--constraints c.json] [--firmware DIR ...]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))

import yaml  # noqa: E402

import checklib  # noqa: E402
import mcu_clocks  # noqa: E402
from netlist_audit import _is_ground_name, parse_netlist  # noqa: E402

SCRIPT = "check_fw"
SOURCE = "fw.constraints"
RADIO_PEAK_A = 0.5  # Espressif's module datasheets, when fw's need gives no number
_RAIL_RE = re.compile(r"^\+|^(VDD|VCC)|^3V3$|^5V$", re.I)
NEEDS_TABLE = HERE.parent / "reference" / "esp32_fw_needs.yaml"
SUGGEST = "ESP32-WROVER-E-N8R8 (8 MB PSRAM, Bluetooth Classic)"
# The chip inside a part named for an ESP32: the suffix after ESP32 (S3,
# C3, ...), else the original ESP32 (WROOM-32E, WROVER-E, PICO, D0WD).
_CHIP_RE = re.compile(r"ESP32[-_]?(S31|S2|S3|C2|C3|C5|C61|C6|H2|H4|P4)(?![0-9A-Z])", re.I)
# An Espressif module's ordering code: flash (N4: 4 MB, H: high temperature)
# and the PSRAM in MB after R (N8R2: 2 MB).
_CODE_RE = re.compile(r"[-_]?[NH](\d+)(?:R(\d+))?(?![0-9A-Z])", re.I)


def find_fw(given: str | None) -> Path | None:
    """--fw, $HWDE_FW, else the fw module installed in a modules folder:
    $HIVE_MODULES, the one this module sits in (fw beside hwde), the Hive's
    own. The module is hive-fw in some Hives and fw in others."""
    cands = [given, os.environ.get("HWDE_FW")]
    beside = str(HERE.parent.parent)
    for root in (os.environ.get("HIVE_MODULES"), beside, "/hive/modules", "/hive/tools"):
        if root:
            for name in ("hive-fw", "fw"):
                cands.append(str(Path(root) / name / "bin" / "fw"))
    for c in cands:
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return Path(c).resolve()
    return None


def has_constraints(fw: Path) -> bool:
    try:
        r = subprocess.run([str(fw), "help"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "fw constraints" in r.stdout


def board_files(board: Path) -> tuple[Path | None, Path | None]:
    """(netlist, constraints.json) of a board dir (its kicad/) or a .net file."""
    if board.is_file():
        c = board.parent / "constraints.json"
        return board, c if c.is_file() else None
    kicad = board / "kicad" if (board / "kicad").is_dir() else board
    nets = sorted(kicad.glob("*.net"))
    own = [n for n in nets if n.stem == board.name]
    c = kicad / "constraints.json"
    return (own or nets or [None])[0], c if c.is_file() else None


def esp32_refs(parsed: dict) -> list[str]:
    """The parts that are an ESP32: its name in the value, footprint or
    symbol (fw's pins.is_esp32 reads value and footprint)."""
    out = []
    for ref, c in parsed["components"].items():
        names = [c.get("value") or "", c.get("footprint") or "", *(c.get("libsource") or ())]
        if "ESP32" in " ".join(names).upper():
            out.append(ref)
    return sorted(out)


def targets_for(fw: Path, netlist: Path, names: list[str]) -> list[dict]:
    """[{name, project}] for the board: the named targets, or every target
    whose constraints/pinmap board is this netlist. project is the firmware
    dir beside the board when its project holds one, else None (fw finds
    the target's own)."""
    try:
        targets = json.loads((fw.parent.parent / "targets.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        targets = {}
    net = netlist.resolve()
    out = []
    for name, t in targets.items():
        pins = t.get("pins", {})
        cfg = {**pins.get("pinmap", {}), **pins.get("constraints", {})}
        rels = cfg.get("board") or []
        rels = [rels] if isinstance(rels, str) else rels
        sub = t.get("path", ".")
        match, project = False, None
        for rel in rels:
            # The same board when the path's own parts (boards/core/kicad/core.net)
            # end this netlist's path: an agent's checkout or the project's clone.
            tail = [x for x in Path(rel).parts if x not in ("..", ".")]
            if tail and list(net.parts[-len(tail):]) == tail:
                match = True
                for root in net.parents:
                    fwdir = root / sub
                    if fwdir.is_dir() and (fwdir / rel).resolve() == net:
                        project = fwdir
                        break
        if (name in names) if names else match:
            out.append({"name": name, "project": project})
    for n in names:
        if n not in targets:
            out.append({"name": n, "project": None})
    return out


def find_requirements(given: str | None, start: Path) -> Path | None:
    """--requirements, else requirements.md at start's folder or the two
    above it (<ws>/kicad/x.net: kicad/ then <ws>), stopping at the folder
    holding the workspace's state.json."""
    if given:
        p = Path(given).resolve()
        if not p.is_file():
            raise checklib.CheckError(f"--requirements {given}: no such file")
        return p
    d = start if start.is_dir() else start.parent
    for folder in [d, *d.parents][:3]:
        if (folder / "requirements.md").is_file():
            return folder / "requirements.md"
        if (folder / "state.json").is_file():
            break
    return None


def load_needs(path: Path = NEEDS_TABLE) -> dict:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise checklib.CheckError(f"cannot read {path}: {exc}") from exc
    return doc


def named_firmware(req: Path | None, table: dict) -> list[dict]:
    """[{firmware row, line, text}]: each firmware of the table that
    requirements.md names, with the first line naming it."""
    if req is None:
        return []
    lines = req.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for fwrow in table.get("firmware") or []:
        pats = [re.compile(x, re.I) for x in fwrow.get("says") or []]
        for i, line in enumerate(lines, 1):
            if any(p.search(line) for p in pats):
                out.append({"fw": fwrow, "line": i, "text": line.strip()[:160]})
                break
    return out


def part_text(c: dict) -> str:
    """The part's names that say which ESP32 it is: value first, then
    footprint and symbol."""
    return " ".join(x for x in [c.get("value") or "", c.get("footprint") or "",
                                *(c.get("libsource") or ())] if x)


def chip_of(text: str) -> str:
    """ESP32-S3, ESP32-C3, ... from the first ESP32 name, else ESP32."""
    m = _CHIP_RE.search(text)
    return f"ESP32-{m.group(1).upper()}" if m else "ESP32"


def psram_of(text: str, table: dict) -> tuple[int | str | None, str | None]:
    """(PSRAM, module family): MB from the ordering code, "some" when the
    family always has PSRAM but the part names no code, None when the name
    doesn't say."""
    for row in table.get("modules") or []:
        m = re.search(row["match"], text, re.I)
        if not m:
            continue
        code = _CODE_RE.match(text[m.end():]) if row.get("psram_mb_by_code") else None
        if code:
            return int(code.group(2) or 0), row["family"]
        return ("some" if row.get("psram_default") == "some" else None), row["family"]
    return None, None


def module_needs(parsed: dict, esps: list[str], named: list[dict], req: Path | None,
                 table: dict) -> tuple[list[dict], list[str]]:
    """(violations, not_judged): each ESP32 part against each firmware the
    requirements name (#1569)."""
    v: list[dict] = []
    nj: list[str] = []
    bt_chips = {c.upper() for c in table.get("classic_bt_chips") or []}
    where = req.name if req else "requirements.md"
    for ref in esps:
        c = parsed["components"][ref]
        text = part_text(c)
        part = c.get("value") or c.get("footprint") or ref
        chip = chip_of(text)
        psram, family = psram_of(text, table)
        for n in named:
            f = n["fw"]
            asked = f"{where} line {n['line']} asks for {f['name']} (\"{n['text']}\")"
            need = f.get("psram_mb")
            if need is not None:
                want = "PSRAM" if not need else f"{need} MB of PSRAM or more"
                if isinstance(psram, int) and psram < max(need, 1):
                    has = "no PSRAM" if psram == 0 else f"{psram} MB of PSRAM"
                    v.append(checklib.violation(
                        "fw_module_need", "error", None, None, None, [ref],
                        f"[{f['name']}] {ref} {part} has {has} ({family} ordering code); "
                        f"{asked}, which needs {want}: use a module that has it, "
                        f"e.g. {SUGGEST}", SCRIPT,
                        kind="fw_psram", firmware=f["name"], need_psram_mb=need, psram_mb=psram,
                        requirement_line=n["line"]))
                elif psram is None or (psram == "some" and need):
                    nj.append(f"{ref} {part}: {f['name']} needs {want}, and the part name "
                              + ("gives no ordering code (-N8R8: 8 MB)" if family else
                                 "is no module family in reference/esp32_fw_needs.yaml")
                              + ", so its PSRAM is not known")
            if f.get("classic_bt") and chip.upper() not in bt_chips:
                v.append(checklib.violation(
                    "fw_module_need", "error", None, None, None, [ref],
                    f"[{f['name']}] {ref} {part} is an {chip}, which has no Bluetooth Classic "
                    f"(only {', '.join(sorted(bt_chips))} have it); {asked}, which needs it: "
                    f"use e.g. {SUGGEST}", SCRIPT,
                    kind="fw_classic_bt", firmware=f["name"], chip=chip, requirement_line=n["line"]))
    return v, nj


def _status(payload: dict) -> dict:
    """An error is a violation; warnings alone pass."""
    payload["status"] = ("violations" if any(x["severity"] == "error"
                                             for x in payload["violations"]) else "pass")
    return payload


def run_fw(fw: Path, target: dict, netlist: Path) -> dict:
    cmd = [str(fw), "constraints"]
    if target["project"]:
        cmd.append(str(target["project"]))
    cmd += ["--target", target["name"], "--board", str(netlist), "--json"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError as exc:
        raise checklib.CheckError(
            f"fw constraints --target {target['name']} gave no report (exit {r.returncode}): "
            f"{(r.stderr or r.stdout).strip()[-400:]}") from exc


def _net_of(parsed: dict, name: str | None) -> str | None:
    """The board's net for fw's name: exact, else by its last path part
    (the netlist names a hierarchical label /I2C_SDA)."""
    if not name:
        return None
    if name in parsed["nets"]:
        return name
    hits = [n for n in parsed["nets"] if n.rsplit("/", 1)[-1] == name.rsplit("/", 1)[-1]]
    return hits[0] if len(hits) == 1 else None


def _resistors_to(parsed: dict, net: str) -> list[tuple[str, str]]:
    """[(ref, far net)] of the two-pin resistors on net."""
    pins: dict[str, dict[str, str]] = {}
    for n, members in parsed["nets"].items():
        for m in members:
            if m["ref"] and m["ref"][:1] == "R" and m["ref"][1:2].isdigit():
                pins.setdefault(m["ref"], {})[m["pin"]] = n
    out = []
    for ref, by_pin in pins.items():
        nets = list(by_pin.values())
        if len(by_pin) == 2 and net in nets and nets.count(net) == 1:
            out.append((ref, next(x for x in nets if x != net)))
    return out


def _is_rail(net: str, declared: set[str] = frozenset()) -> bool:
    """A supply: declared in constraints.json power[]/voltages[], or named
    like one (+3V3, VDD_x, 3V3); never a ground."""
    base = net.rsplit("/", 1)[-1]
    if _is_ground_name(base):
        return False
    return net in declared or bool(_RAIL_RE.search(base))


def _peak_a(res: dict) -> float | None:
    radio = (res.get("module") or {}).get("radio") or {}
    for n in res.get("needs", []):
        if n.get("about") == "power":
            m = re.search(r"(\d+(?:\.\d+)?)\s*mA", n.get("need", ""))
            if m:
                return float(m.group(1)) / 1000
    return RADIO_PEAK_A if any(radio.values()) else None


def board_checks(res: dict, parsed: dict, constraints: dict | None, tag: str) -> list[dict]:
    v: list[dict] = []

    def add(check, sev, net, refs, msg, **x):
        v.append(checklib.violation(check, sev, None, None, net, refs, f"[{tag}] {msg}",
                                    SOURCE, **x))

    boards = [b for b in res.get("boards", []) if b.get("ref")]
    esp = boards[0]["ref"] if boards else None
    rows = [r for r in ((boards[0].get("pins") or {}).get("pins") or [])] if boards else []

    # The ESP32's supply against the radio's peak.
    declared = {p.get("net") for k in ("power", "voltages") for p in (constraints or {}).get(k, [])
                if isinstance(p, dict)}
    gpio_nets = {_net_of(parsed, r.get("net")) for r in rows}
    gpio_nets |= {_net_of(parsed, n) for n in ((boards[0].get("pins") or {}).get("unused") or {}).values()} if boards else set()
    peak = _peak_a(res)
    if esp and peak:
        rails = sorted({n for n, ms in parsed["nets"].items()
                        if n not in gpio_nets and _is_rail(n, declared)
                        and any(m["ref"] == esp for m in ms)})
        power = {p.get("net"): p for p in (constraints or {}).get("power", [])}
        for rail in rails:
            p = power.get(rail)
            if p is None:
                add("fw_supply_budget", "warning", rail, [esp],
                    f"{esp}'s supply {rail} has no power[] budget in constraints.json; "
                    f"the firmware's radio peaks at {peak:g} A")
            elif float(p.get("current_a") or 0) < peak:
                add("fw_supply_budget", "error", rail, [esp],
                    f"constraints.json budgets {rail} at {p.get('current_a')} A; the firmware "
                    f"needs {peak:g} A or more at {esp} for the radio's transmit peaks",
                    budget_a=p.get("current_a"), need_a=peak)

    seen = set()
    for r in rows:
        gpio, net = r.get("gpio"), _net_of(parsed, r.get("net"))
        if net is None or (gpio, net) in seen:
            continue
        seen.add((gpio, net))
        refs = [esp] if esp else []
        pulls = _resistors_to(parsed, net)
        ups = [ref for ref, far in pulls if _is_rail(far, declared)]
        if gpio is not None and 34 <= gpio <= 39:
            others = {m["ref"] for m in parsed["nets"][net] if m["ref"] != esp}
            if not others:
                add("fw_input_floating", "error", net, refs,
                    f"GPIO{gpio} ({r.get('name')}, net {net}) is input only with no pull-up "
                    "inside, and nothing on the board drives or pulls it")
        # SDA/SCL as a word of the name (I2C_SCL, SCL0), not inside SCLK
        if re.search(r"(?<![A-Z])(SDA|SCL)(?![A-Z])", str(r.get("name")).upper()) and not ups:
            add("fw_i2c_pullup", "error", net, refs,
                f"I2C line GPIO{gpio} ({r.get('name')}, net {net}) has no pull-up resistor "
                f"to a supply" + (f"; the firmware runs it at {res['peripherals']['i2c_hz'] // 1000} kHz"
                                  if (res.get("peripherals") or {}).get("i2c_hz") else ""))
    return v


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--board", help="the board dir (boards/<name>) or its .net")
    ap.add_argument("--pcb", help="the board's .kicad_pcb (the verify suite): judge only the module "
                    "against the firmware requirements.md names and the clocks the firmware selects, "
                    "from the netlist beside it; no fw")
    ap.add_argument("--netlist", help="the netlist, instead of the board's kicad/*.net")
    ap.add_argument("--constraints", help="constraints.json, instead of the board's")
    ap.add_argument("--target", action="append", default=[], help="a firmware target in fw's targets.json")
    ap.add_argument("--fw", help="hive-fw's bin/fw")
    ap.add_argument("--requirements", help="requirements.md, instead of the one at or above the netlist")
    ap.add_argument("--firmware", action="append", default=[], help="a folder of the board's firmware to "
                    "read its clocks from, instead of the one found beside the board")
    ap.add_argument("--out", help="write the JSON report here")
    a = ap.parse_args(argv)
    if bool(a.board) == bool(a.pcb):
        ap.error("give --board (fw's checks) or --pcb (the requirements' firmware and the clocks only)")

    if a.board:
        board = Path(a.board).resolve()
        netlist, cpath = board_files(board)
    else:
        board = Path(a.pcb).resolve()
        beside = board.with_suffix(".net")
        netlist = beside if beside.is_file() else board_files(board.parent)[0]
        cpath = checklib.find_constraints(board)
    if a.netlist:
        netlist = Path(a.netlist).resolve()
    if a.constraints:
        cpath = Path(a.constraints).resolve()
    if netlist is None or not netlist.is_file():
        if a.pcb:
            return checklib.report(SCRIPT, str(board), [], nothing_to_judge=(
                "no netlist beside the board to read its ESP32 module from")), a.out
        raise checklib.CheckError(f"no netlist for {board} (export one: kicad-cli sch export netlist)")
    parsed = parse_netlist(netlist)
    esps = esp32_refs(parsed)

    table = load_needs()
    req = find_requirements(a.requirements, netlist if not a.pcb else board)
    named = named_firmware(req, table)
    need_v, not_judged = module_needs(parsed, esps, named, req, table)
    facts = {"esp32": esps, "requirements": str(req) if req else None,
             "firmware_named": [{"firmware": n["fw"]["name"], "line": n["line"]} for n in named]}

    constraints = checklib.load_json(cpath, "constraints") if cpath else None
    for d in a.firmware:
        if not Path(d).is_dir():
            raise checklib.CheckError(f"--firmware {d} is not a folder")
    fw_dirs = [Path(d).resolve() for d in a.firmware] or mcu_clocks.firmware_dirs(board)
    clock_v, clock_nj, clocks = mcu_clocks.check(parsed, constraints, fw_dirs, SOURCE)
    need_v = need_v + clock_v
    not_judged = not_judged + clock_nj
    facts["clocks"] = clocks
    # what was judged without fw stands on its own when fw can't run
    judged = bool(named or clocks)

    if a.pcb:
        why = None
        if not esps:
            why = "no ESP32 on the board (no part's value, footprint or symbol names one)"
        elif not named:
            why = (f"{', '.join(esps)}: " + (f"{req} names no firmware in reference/esp32_fw_needs.yaml"
                                             if req else "no requirements.md at or above the netlist"))
        if clocks:
            why = None
        return _status(checklib.report(SCRIPT, str(netlist), need_v, nothing_to_judge=why,
                                       not_judged=not_judged, **facts)), a.out

    if not esps and not a.target:
        none = ("no ESP32 on the board (no part's value, footprint or symbol names one), "
                "so no firmware for fw to check; give --target if one runs here")
        return _status(checklib.report(SCRIPT, str(netlist), need_v,
                                       nothing_to_judge=None if clocks else none,
                                       not_judged=not_judged, **facts)), a.out
    fw = find_fw(a.fw)
    if fw is None or not has_constraints(fw):
        miss = (f"fw_unavailable: {', '.join(esps) or 'the board'} needs fw's checks, and there is no "
                "bin/fw (--fw, $HWDE_FW, hive-fw or fw in $HIVE_MODULES or beside this module)"
                if fw is None else
                f"fw_unavailable: {fw} has no `fw constraints` (hive-fw older than issue #22)")
        if judged:  # from the requirements or the clocks; fw's own checks are left out
            return _status(checklib.report(SCRIPT, str(netlist), need_v,
                                           not_judged=not_judged + [miss], **facts)), a.out
        raise checklib.CheckError(miss)
    targets = targets_for(fw, netlist, a.target)
    if not targets:
        none = (f"{', '.join(esps)}: no firmware target in {fw.parent.parent / 'targets.json'} names "
                f"{netlist.name} as its board: give --target")
        if judged:
            return _status(checklib.report(SCRIPT, str(netlist), need_v, fw=str(fw),
                                           not_judged=not_judged + [none], **facts)), a.out
        return checklib.report(SCRIPT, str(netlist), [], fw=str(fw), nothing_to_judge=none,
                               not_judged=not_judged, **facts), a.out

    violations: list[dict] = list(need_v)
    ran = []
    for t in targets:
        res = run_fw(fw, t, netlist)
        for x in res.get("problems", []):
            violations.append(checklib.violation(
                "fw_problem", "error", None, None, None, [],
                f"[{t['name']}] {x.get('code') or x.get('about')}: {x.get('problem')}", SOURCE,
                where=x.get("from"), code=x.get("code")))
        violations += board_checks(res, parsed, constraints, t["name"])
        ran.append({"target": t["name"], "firmware": str(t["project"] or "the target's project"),
                    "needs": res.get("needs", []), "fw_ok": res.get("ok")})
    payload = checklib.report(SCRIPT, str(netlist), violations, fw=str(fw),
                              constraints=str(cpath) if cpath else None, targets=ran,
                              not_judged=not_judged, **facts)
    return _status(payload), a.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
