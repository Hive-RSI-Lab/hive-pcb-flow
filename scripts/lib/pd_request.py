"""pd_request.py - the voltage a USB-PD sink chip asks for as the board is
built, held against the one the board is designed for (check_straps'
pd_strap_voltage, #1639).

Two tables in reference/reset_states.yaml. `set_pins`: one resistor to ground
picks the voltage (CH224Q CFG1, HUSB238 VSET). `pd_levels`: pins read high,
low or open pick it (CH224K CFG1-3, IP2721 SEL). A chip can have a row in
both: a CH224Q reads CFG2 and CFG3 once CFG1 is tied to ground.

The designed voltage is constraints' pd_source.contract_v, else the volts in
the name of the rail on the chip's supply pin (VBUS_20V, +12V; a bare VBUS
says none).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPTS = str(Path(__file__).resolve().parents[1])
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)
import checklib  # noqa: E402
import power_on  # noqa: E402
from check_ratings import base_net, volts_from_name  # noqa: E402

SCRIPT = "check_straps"
SOURCE = "reference/reset_states.yaml (set_pins, pd_levels)"
LOW_OHM = 1e3       # a tie to ground through more isn't taken as a low
HIGH_OHM = 110e3    # WCH and Injoinic both pull a high pin up with 100 k
HIGH_V = 2.5        # IP2721 VSELH; WCH drives CFG from 3.3 or 5 V
SAME_V = 0.5
OPEN = "open"


def ohm_text(r: float) -> str:
    if r == float("inf"):
        return "open"
    return f"{r / 1000:.3g} kΩ" if r >= 1000 else f"{r:.3g} Ω"


def compile_rows(doc: dict) -> None:
    for row in doc.get("pd_levels") or []:
        row["_match"] = re.compile(row["match"], re.I)


def volts_of(gives: str | None) -> float | None:
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*V\b", gives or "")
    return float(m.group(1)) if m else None


def named_volts(net: str) -> float | None:
    """The volts written in a supply net's name; None for a bare VBUS, which
    volts_from_name reads as 5 V."""
    v = volts_from_name(re.sub(r"VBUS", "", base_net(net), flags=re.I))
    return v or None


def pins_of(board, ref: str, names: list) -> list[str]:
    """The pins that go by one of `names`, alone or beside another function
    (a CH224Q's CFG2/SCL)."""
    names = {n.upper() for n in names}
    return [p for p, m in sorted(board.pins[ref].items())
            if m["name"] in names or names & set(re.split(r"[/_]", m["name"]))]


def pin_of(board, ref: str, name: str) -> str | None:
    return next(iter(pins_of(board, ref, [name])), None)


def supply_nets(board, ref: str, pins: list) -> list[str]:
    """The nets on the chip's supply pins, and past one resistor in series
    (a CH224K takes VBUS through 10 k and VDD through 1 k)."""
    out = []
    for pin in pins_of(board, ref, pins):
        g = board.net(ref, pin)
        groups = [g] + [power_on.far_side(board, r, q)
                        for r, q in board.nodes.get(g, [])
                        if power_on.resistor(board, r)]
        for gg in groups:
            out += [n for n in board.names.get(gg, []) if n not in out]
    return out


def designed(board, ref: str, row: dict, cons: dict):
    """(volts, where that is written) or (None, None)."""
    v = (cons.get("pd_source") or {}).get("contract_v")
    if v:
        return float(v), "constraints pd_source.contract_v"
    for net in supply_nets(board, ref, row.get("supply_pins") or []):
        v = named_volts(net)
        if v:
            return v, f"the name of its supply net {net}"
    return None, None


def level(net: dict, high_nets: set):
    """(1, 0, "open", or the ohms to ground, None) or (None, why) for the
    network `set_network` found on a pin, by its least resistance to a high
    rail and to ground."""
    if net["why"]:
        return None, "; ".join(net["why"])
    dist, todo = {net["start"]: 0.0}, [net["start"]]
    while todo:
        n = todo.pop()
        if n in high_nets or volts_from_name(n) is not None:
            continue
        for g in net["legs"]:
            if not g["closed"] or n not in g["nets"]:
                continue
            for far in g["nets"]:
                d = dist[n] + g["ohm"]
                if far != n and d < dist.get(far, float("inf")):
                    dist[far] = d
                    todo.append(far)
    up = [d for n, d in dist.items()
          if n in high_nets or (volts_from_name(n) or 0) >= HIGH_V]
    down = [d for n, d in dist.items() if volts_from_name(n) == 0]
    other = [n for n in dist if n not in high_nets
             and 0 != (volts_from_name(n) or 0) < HIGH_V]
    if other:
        return None, f"it is pulled to {other[0]}"
    if up and down:
        return None, "it is pulled both up and down"
    if up:
        return (1, None) if min(up) <= HIGH_OHM else (
            None, f"its {ohm_text(min(up))} pull-up is weaker than the "
            "100 kΩ its datasheet uses")
    if down:
        return (0 if min(down) < 1 else min(down)), None
    return OPEN, None


def by_levels(board, bg, ref: str, row: dict, walk):
    """(gives, what the pins read, why it can't be told) from a pd_levels
    row; all None where the first pin is on a resistor (or open) and the
    chip's set_pins row has that."""
    high = {board.pins[ref][p]["net"]
            for p in pins_of(board, ref, row["high_pins"])}
    reads, levels = [], []
    for i, name in enumerate(row["pins"]):
        # a combination the first pins settle doesn't need the rest
        hit = [s for s in row["states"]
               if all(a in (b, "x") for a, b in zip(s["levels"], levels))
               and all(a == "x" for a in s["levels"][len(levels):])]
        if levels and hit:
            break
        pin = pin_of(board, ref, name)
        if pin is None:
            return None, None, f"the netlist names no {name} pin on it"
        lv, why = level(walk(board, bg, ref, pin, {}, high), high)
        if why:
            return None, None, f"{name}: {why}"
        if lv == OPEN:
            reads.append(f"{name} open")
            lv = (row.get("floating") or {}).get(name, OPEN)
        elif lv in (0, 1):
            reads.append(f"{name} {'high' if lv else 'low'}")
        elif i == 0 and row.get("resistor_mode"):
            return None, None, None
        elif lv <= LOW_OHM:
            reads.append(f"{name} low")
            lv = 0
        else:
            return None, None, (f"{name} goes to ground through "
                                f"{ohm_text(lv)}, and its datasheet gives "
                                "no level for that")
        levels.append(lv)
    hit = next((s for s in row["states"]
                if all(a in (b, "x") for a, b in zip(s["levels"], levels))
                and all(a == "x" for a in s["levels"][len(levels):])), None)
    if hit is None:
        if levels == [OPEN] and row.get("resistor_mode"):
            return None, None, None
        return None, None, (f"{', '.join(reads)}: its datasheet lists no "
                            "voltage for that")
    return hit["gives"], ", ".join(reads), None


def by_resistor(board, bg, ref: str, row: dict, walk, ohms):
    """(gives, what the pin reads, why it can't be told, listed?)"""
    pin = pin_of(board, ref, row["pin"])
    if pin is None:
        return None, None, f"the netlist names no {row['pin']} pin on it", True
    net = walk(board, bg, ref, pin, row)
    if net["why"]:
        return None, None, f"{row['pin']}: {'; '.join(net['why'])}", True
    r = ohms(net)
    if r is None:
        return None, None, f"{row['pin']}: a resistor pulls it to a rail", True
    if r < 1:
        if row.get("short"):
            return row["short"], f"{row['pin']} tied to ground", None, True
        return None, None, f"{row['pin']} is tied to ground", True
    if r == float("inf"):
        if row.get("open"):
            return row["open"], f"{row['pin']} open", None, True
        read = f"nothing sets {row['pin']}"
    else:
        read = f"{ohm_text(r)} from {row['pin']} to ground"
        tol = float(row.get("tol", 0.10))
        hit = next((b["gives"] for b in row["bands"]
                    if abs(r / b["ohm"] - 1) <= tol), None)
        if hit:
            return hit, read, None, True
    # with a jumper on it, set_resistor_jumper has said this already
    jumper = any(g["kind"] == "jumper" for g in net["legs"])
    return None, read, None, jumper


def check(board, kb, bg, pad_pos, cons, walk, ohms) -> tuple[list, list]:
    """walk, ohms: check_straps' set_network and set_ohms."""
    viols, facts = [], []
    known = cons is not None
    cons = cons or {}
    for ref in sorted(board.pins):
        lrow = power_on.row_of(board, ref, kb.get("pd_levels") or [])
        srow = power_on.row_of(board, ref, kb.get("set_pins") or [])
        if lrow is None and srow is None:
            continue
        row = {**(srow or {}), **(lrow or {})}
        pin = pin_of(board, ref, (lrow or {}).get("pins", [None])[0]
                              or srow["pin"])
        net = board.pins[ref][pin]["net"] if pin else None
        fact = {"ref": ref, "part": board.value(ref),
                "name": " and ".join((lrow or {}).get("pins")
                                     or [srow["pin"]])}
        facts.append(fact)
        gives = read = why = None
        listed, resistor = True, False
        if lrow is not None:
            gives, read, why = by_levels(board, bg, ref, lrow, walk)
            if gives is None and why is None and srow is None:
                why = lrow["no_values"]
        if gives is None and why is None and srow is not None:
            resistor = True
            gives, read, why, listed = by_resistor(board, bg, ref, srow,
                                                   walk, ohms)
        asks = volts_of(gives)
        want, where = designed(board, ref, row, cons)
        fact.update(reads=read, asks_v=asks, designed_v=want)
        said = f"{ref} ({board.value(ref)})"
        if why:
            fact["skipped"] = why
            if known and want:
                fact["not_judged"] = f"{why}, so the voltage it asks for " \
                                     "isn't known"
            continue
        if asks is None:
            if not listed:
                table = ", ".join(f"{ohm_text(b['ohm'])} {b['gives']}"
                                  for b in srow["bands"])
                viols.append(checklib.violation(
                    SCRIPT, "warning", pad_pos(bg, ref, pin), None, net,
                    [ref], f"{said}: {read}, and its datasheet lists no "
                    f"voltage for that ({table}), so the voltage it asks a "
                    "charger for isn't known. Fit a listed value", SOURCE,
                    kind="pd_strap_voltage", reads=read))
            continue
        if want is None:
            if known:
                fact["not_judged"] = (
                    f"it asks for {asks:g} V ({read}), and nothing says what "
                    "the board is designed for: constraints "
                    "pd_source.contract_v")
            continue
        if abs(asks - want) <= SAME_V:
            continue
        # the chips here take I2C only while a resistor sets the voltage
        host = resistor and power_on.on_bus(
            board, bg, ref, [board.pins[ref][p]["name"] for p in
                             pins_of(board, ref, row.get("host_pins") or [])])
        if asks < want and host:
            fact["not_judged"] = (
                f"it asks for {asks:g} V until {', '.join(host)} asks for "
                f"more over I2C; the board is designed for {want:g} V")
            continue
        harm = ("every part on that rail gets more than it was chosen for"
                if asks > want else
                "the rail never gets to the voltage its load needs")
        viols.append(checklib.violation(
            SCRIPT, "error", pad_pos(bg, ref, pin), None, net, [ref],
            f"{said} asks a charger for {asks:g} V as built ({read}), but the "
            f"board is designed for {want:g} V ({where}): {harm}. Change the "
            "strap to the one the datasheet gives for "
            f"{want:g} V, or correct the stated voltage", SOURCE,
            kind="pd_strap_voltage", asks_v=asks, designed_v=want,
            reads=read))
    return viols, facts
