"""The supply pin of an SWD debug header against the MCU its data and clock
pins reach, for check_pinouts.py (#1626).

A probe reads the target's logic level on that pin (VTref, VCC on a TC2030)
and sets its own drivers to it, so the pin must be on the rail that powers
the MCU's debug pins.

debug_vtref_open  the pin is unwired, or its net reaches nothing on the
                  board but connectors, test points and capacitors: most
                  probes then say "no target voltage" and won't connect.
debug_vtref_rail  the pin is on another rail than the MCU's IO supply: an
                  error when the two are known to differ by more than 5 %,
                  a warning when a net's volts can't be read.

The MCU is the IC whose SWDIO and SWCLK pins the header reaches, straight or
through one two-pin part. A pin says so by its function name, or by its port
where the symbol gives only that (PORTS). Two rails at the same volts are
fine, and so is the MCU's rail through resistors of 1 k or less, beads,
diodes, fuses and jumpers. What was not judged, and why, is in the
connector's `vtref` entry.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import checklib  # noqa: E402

SCRIPT = "check_pinouts"
SOURCE = "pinouts"
IC = re.compile(r"^(U|IC|MCU|M|MOD|A)\d", re.I)
WORDS = {"SWDIO": {"SWDIO", "SWD", "TMS", "SWDAT"},
         "SWCLK": {"SWCLK", "SWDCLK", "TCK", "SWCK"}}
# the debug pins of families whose KiCad symbols name only the port
PORTS = ((re.compile(r"(STM32|GD32|AT32|APM32|PY32|HK32|MM32)", re.I),
          {"SWDIO": "PA13", "SWCLK": "PA14"}),
         (re.compile(r"SAM(D|L|C|E)\d", re.I),
          {"SWDIO": "PA31", "SWCLK": "PA30"}))
# the supply the debug pins swing to: an IO supply if the chip names one,
# else its main supply. Never VDDA, VBAT, VDDH, a core supply or VDDIO2.
IO_PIN = re.compile(r"^(IOVDD|VDD_?IO|VCC_?IO|VDD_?GPIO)(_?[01]?|_\d+)$", re.I)
MAIN_PIN = re.compile(r"^(V(DD|CC)(IN|_?MCU|_?NRF|_?3V3|33)?(_?\d|_\d+)?"
                      r"|\+?3V3|\+?3\.3V)$", re.I)
SERIES = re.compile(r"^(R|FB|L|D|F|JP|SB|SJ|NT)\d", re.I)
PASSED = re.compile(r"^(J|P|CN|CON|X|XS|XP|TP|C)\d", re.I)
SERIES_OHMS = 1000.0
SAME = 0.05
HOPS = 2


def roles(row: dict) -> dict[str, str]:
    """{role: pin} of a header row that has both SWD signals and a supply
    with no volts of its own; {} for any other row."""
    got = {s: p for p, s in row["pinout"].items() if isinstance(s, str)}
    return got if {"SWDIO", "SWCLK", "SUPPLY"} <= set(got) else {}


def _wired(board, pins: dict, pin: str) -> str | None:
    net = pins.get(pin)
    return None if net is None or net.startswith("unconnected-") else net


def _beyond(board, net: str) -> list[tuple[str, str]]:
    """(part, far net) for each two-pin part in series on `net`."""
    from check_current import parse_ohms  # noqa: PLC0415
    out = []
    for m in board.nets.get(net, ()):
        ref = m["ref"] or ""
        if not SERIES.match(ref) or len(board.pins.get(ref, {})) != 2:
            continue
        if ref[0] in "Rr" and (parse_ohms(
                board.comps.get(ref, {}).get("value")) or 0) > SERIES_OHMS:
            continue
        out += [(ref, n) for p, n in board.pins[ref].items()
                if p != str(m["pin"]) and n != net and not board.is_ground(n)
                and not n.startswith("unconnected-")]
    return out


def _debug_pin(board, ref: str, pin: str, role: str) -> bool:
    words = set(re.split(r"[^A-Z0-9]+",
                         (board.func.get((ref, pin)) or "").upper()))
    if words & WORDS[role]:
        return True
    value = board.comps.get(ref, {}).get("value") or ""
    return any(rx.search(value) and port[role] in words for rx, port in PORTS)


def _targets(board, net: str, role: str) -> set[str]:
    """The ICs whose `role` pin is on `net`, or one series part away."""
    def on(n):
        return {m["ref"] for m in board.nets.get(n, ())
                if IC.match(m["ref"] or "")
                and _debug_pin(board, m["ref"], str(m["pin"]), role)}
    return on(net) or {r for _, far in _beyond(board, net) for r in on(far)}


def io_rails(board, ref: str) -> list[str]:
    """The nets on the supply pins an IC's debug pins swing to."""
    found: dict[str, set] = {"io": set(), "main": set()}
    for pin, net in board.pins.get(ref, {}).items():
        if net.startswith("unconnected-") or board.is_ground(net):
            continue
        for name in (board.func.get((ref, pin)) or "").split("/"):
            if IO_PIN.match(name):
                found["io"].add(net)
            elif MAIN_PIN.match(name):
                found["main"].add(net)
    return sorted(found["io"] or found["main"])


def _reach(board, net: str) -> set[str]:
    seen, edge = {net}, {net}
    for _ in range(HOPS):
        edge = {far for n in edge for _, far in _beyond(board, n)} - seen
        seen |= edge
    return seen


def _viol(kind, refs, net, msg, severity="error", **extra):
    return checklib.violation(SCRIPT, severity, None, None, net, refs, msg,
                              SOURCE, kind=kind, **extra)


def judge(board, ref: str, pins: dict, name: str, row: dict, volts,
          cite: str) -> tuple[list[dict], str | None]:
    """(violations, what the connector's entry says) for one header.
    `volts(net)` is a net's volts or None."""
    at = roles(row)
    if not at:
        return [], None
    nets = {r: _wired(board, pins, at[r]) for r in ("SWDIO", "SWCLK")}
    if None in nets.values():
        return [], "not judged: SWDIO or SWCLK isn't wired"
    both = set.intersection(*(_targets(board, n, r) for r, n in nets.items()))
    if len(both) != 1:
        return [], ("not judged: no IC with a pin named for SWDIO and one "
                    "for SWCLK on these nets" if not both else
                    f"not judged: it reaches {', '.join(sorted(both))}")
    mcu = both.pop()
    rails = io_rails(board, mcu)
    if not rails:
        return [], f"not judged: no supply pin of {mcu} was read"
    pin, net = at["SUPPLY"], _wired(board, pins, at["SUPPLY"])
    want = " or ".join(rails)
    what = f"{ref} pin {pin}, the {name} supply the probe reads its level from"
    if net is None:
        return [_viol("debug_vtref_open", [ref, mcu], None,
                      f"{what}, isn't wired: most probes then report no "
                      f"target and won't connect. Put it on {want}, which "
                      f"powers {mcu} ({cite})", pin=pin, standard=name,
                      want=rails)], None
    if board.is_ground(net):
        return [], None                 # pinout_mismatch says so
    reach = _reach(board, net)
    if reach & set(rails):
        return [], f"{mcu} on {min(reach & set(rails))}"
    got = volts(net)
    have = {r: volts(r) for r in rails}
    known = [v for v in have.values() if v]
    if got and any(abs(got - v) <= SAME * v for v in known):
        return [], f"{mcu} on {want}, {net} at the same {got:g} V"
    if got is None and all(PASSED.match(m["ref"] or "") or SERIES.match(
            m["ref"] or "") for n in reach for m in board.nets.get(n, ())):
        return [_viol("debug_vtref_open", [ref, mcu], net,
                      f"{what}, is on {net}, which reaches no supply on this "
                      f"board: put it on {want}, which powers {mcu} ({cite})",
                      pin=pin, standard=name, want=rails)], None
    sure = got is not None and len(known) == len(rails)
    level = (f"{got:g} V against {'/'.join(f'{v:g}' for v in known)} V"
             if sure else "a net whose volts can't be read"
             if got is None else f"{got:g} V")
    return [_viol("debug_vtref_rail", [ref, mcu], net,
                  f"{what}, is on {net} ({level}), but {want} powers {mcu}: "
                  "the probe drives and reads SWDIO and SWCLK at the wrong "
                  f"level ({cite})" if sure else
                  f"{what}, is on {net} ({level}) and {mcu} is on {want}: "
                  "they aren't joined and can't be compared, so check that "
                  f"they are the same level ({cite})",
                  "error" if sure else "warning", pin=pin, standard=name,
                  want=rails)], None
