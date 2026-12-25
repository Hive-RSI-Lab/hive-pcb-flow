"""pin_functions.py - netlist_audit's MCU pin-function rule (#2236).

mcu_pin_function: a net named as a bus line (SDA, SCL, MOSI, MISO, TX, RX)
lands on an STM32 pin that no peripheral brings that line out on. ERC sees a
bidirectional pin on a bidirectional net and passes; the board then needs a
bit-banged bus or a respin.

What a pin offers is read from KiCad's own stock symbol of the part: ST's
symbols (the MCU_ST_* libraries) list each pin's alternate functions. No
other library lists them all, so other MCUs are not judged. The functions
are looked up by port name (PA5), not by pad number, so a part drawn with
an imported symbol is judged too.

Left alone, because the wiring can be right:
 - SDA/SCL with no pull-up, on a pin that is an SPI clock or data output: a
   small TFT module calls its SPI lines SDA and SCL;
 - MOSI/MISO on a USART's TX/RX whose CK carries the same bus's clock (a
   USART in synchronous mode), on a quad-SPI IO0/IO1, or on an SD card
   controller's CMD/D0;
 - TX/RX on a pin that offers the other direction: some designers name the
   net from the far part's side. It is reported only when the far part's own
   pin shows that two inputs or two outputs meet;
 - a net whose name says it is software-driven (SOFT, BITBANG), and a TX/RX
   net named for something that is no serial port (IR_TX, TX_LED);
 - a pin constraints `pin_modes` declares io, output, gpio or od.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

_PORT = re.compile(r"^(P[A-K]\d{1,2})(?![0-9])", re.I)
_TOKEN = re.compile(r"[A-Z0-9]+")
# a last word that only qualifies the line: its number, level or place
_TRAIL = re.compile(r"^(\d+|\d+V\d*|V\d+|[LH]V|MCU|STM32|BUS)$")
_ROLE = re.compile(
    r"^(?:(?:I2C|I3C|SPI|USART|UART|LPUART)\d*)?"
    r"(SDA|SCL|MOSI|MISO|TXD?|RXD?)\d*$")
_SOFT = {"SOFT", "BITBANG", "BB", "SOFTWARE", "SWI2C", "SWSPI"}
# words that make a TX/RX net something other than a serial port's line
_NOT_SERIAL = {"IR", "LED", "RF", "PA", "LNA", "ANT", "OPT", "OPTO", "EN",
               "ACT", "INT", "IRQ", "SEL", "DET", "EMPTY", "FULL", "BUSY",
               "PIO", "MOD", "GATE"}
_SCK = re.compile(r"^(?:SPI\d*)?(SCLK|SCK|CLK)\d*$")
_SOFT_MODES = {"io", "output", "gpio", "od"}
_OFFERS = {
    "SDA": re.compile(r"I[23]C\d*_SDA"),
    "SCL": re.compile(r"I[23]C\d*_SCL"),
    "MOSI": re.compile(r"MOSI|_IO0\b|SD(MMC|IO)\d*_CMD"),
    "MISO": re.compile(r"MISO|_IO1\b|SD(MMC|IO)\d*_D0\b"),
    "TX": re.compile(r"_TXD?\d*(?![A-Z])"),
    "RX": re.compile(r"_RXD?\d*(?![A-Z])"),
}
_OTHER = {"MOSI": "MISO", "MISO": "MOSI", "TX": "RX", "RX": "TX"}
_SPI_OUT = re.compile(r"SPI\d*_(SCK|MOSI)")
_USART_CK = re.compile(r"(USART\d+)_CK")
_FAR_ROLE = re.compile(r"^U?(?:ART\d*_?)?(TX|RX)D?\d*$")


def net_role(net: str) -> tuple[str, str] | None:
    """(role, the words before it) of a net named as a bus line, else None:
    /I2C1_SCL is ("SCL", "I2C1"), GPS_TXD_3V3 is ("TX", "GPS")."""
    tail = net.rsplit("/", 1)[-1].upper()
    if tail.startswith(("NET-(", "UNCONNECTED-")):
        return None
    words = _TOKEN.findall(tail)
    while len(words) > 1 and _TRAIL.match(words[-1]):
        words.pop()
    m = _ROLE.match(words[-1]) if words else None
    if not m:
        return None
    role = m.group(1)
    role = role[:2] if role[:2] in ("TX", "RX") else role
    if set(words) & _SOFT or (role in ("TX", "RX")
                              and set(words) & _NOT_SERIAL):
        return None
    return role, "_".join(words[:-1])


@functools.lru_cache(maxsize=2)
def _st_symbols(symdir: str) -> tuple:
    """((regex for the part number, symbol name, path), ...) of the
    MCU_ST_* stock symbols. STM32G0C1C_C-E_UxN covers flash sizes C and E,
    x is any package letter or temperature digit."""
    out = []
    for lib in sorted(Path(symdir).glob("MCU_ST_*.kicad_symdir")):
        for f in sorted(lib.glob("STM32*.kicad_sym")):
            pat = re.sub(r"_([A-Z0-9](?:-[A-Z0-9])+)_",
                         lambda m: f"[{m.group(1).replace('-', '')}]", f.stem)
            out.append((pat.replace("x", "[A-Z0-9]"), f.stem, str(f)))
    return tuple(out)


@functools.lru_cache(maxsize=64)
def symbol_functions(path: str) -> dict[str, frozenset]:
    """{port: its alternate functions} of one stock symbol file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return {}
    out: dict[str, set] = {}
    port = None
    for name, alt in re.findall(
            r'\(name\s+"([^"]*)"|\(alternate\s+"([^"]*)"', text):
        if name:
            m = _PORT.match(name)
            port = m.group(1).upper() if m else None
            if port:
                out.setdefault(port, set())
        elif port:
            out[port].add(alt)
    if not out:
        m = re.search(r'\(extends\s+"([^"]+)"', text)
        if m:
            base = str(Path(path).with_name(f"{m.group(1)}.kicad_sym"))
            return symbol_functions(base) if base != path else {}
    return {p: frozenset(a) for p, a in out.items()}


def part_functions(names: list[str], symdir: str
                   ) -> tuple[str, dict[str, frozenset]] | None:
    """(stock symbol, {port: functions}) for an STM32 named by NAMES (its
    Value, MPN, symbol). The first name that says which STM32 it is decides:
    a C051 drawn with a C031 symbol has the C051's functions, and with no
    stock symbol for the C051 it is not judged. A name that stops at the
    flash size (STM32F405RG) takes every package of that part; ports drawn
    in several symbols offer what any of them says."""
    for name in names:
        n = (name or "").strip().upper()
        if not n.startswith("STM32") or len(n) < 11:
            continue
        idx = _st_symbols(symdir)
        hits = [(s, p) for rx, s, p in idx
                if s.upper() == n or re.match(rx + r"(?![0-9])", n)]
        if not hits and len(n) == 11:
            hits = [(s, p) for rx, s, p in idx if re.match(_head(rx), n)]
        ports: dict[str, set] = {}
        for _, p in hits:
            for port, alts in symbol_functions(p).items():
                ports.setdefault(port, set()).update(alts)
        return (hits[0][0], {p: frozenset(a) for p, a in ports.items()}) \
            if ports else None
    return None


def _head(rx: str) -> str:
    """The first 11 characters' worth of a part-number regex, anchored."""
    return "^" + "".join(re.findall(r"\[[^\]]*\]|.", rx)[:11]) + "$"


def _pull_up(net, nets, comp_pins, h):
    for m in nets[net]:
        pins = comp_pins.get(m["ref"], {})
        if h["part_kind"](m["ref"]) == "R" and len(pins) >= 2:
            if any(n != net and h["supply"](n) and not h["is_ground"](n)
                   for n in pins.values()):
                return m["ref"]
        elif re.match(r"RN\d", m["ref"]) and any(
                h["supply"](n) and not h["is_ground"](n)
                for n in pins.values()):
            return m["ref"]
    return None


def _far_side(net, nets, ref):
    """[(part, pin, "TX"|"RX")] of the other ICs' pins on NET that their
    symbol names as a serial line and types as a driver or a receiver."""
    out = []
    for m in nets[net]:
        if m["ref"] == ref or not re.match(r"(U|IC)\d", m["ref"]):
            continue
        r = _FAR_ROLE.match((m.get("pinfunction") or "").upper())
        kind = (m.get("pintype") or "").split("+")[0]
        if r and (r.group(1), kind) in (("TX", "output"), ("RX", "input")):
            out.append((m["ref"], str(m["pin"]), r.group(1)))
    return out


def findings(nets, comps, comp_pins, h, symdir, pin_modes=None):
    """Yield a hit per pin, then {"checked": MCUs read}."""
    checked = 0
    for ref in sorted(comps):
        comp = comps[ref]
        lib = comp.get("libsource") or ("", "")
        got = None if comp.get("dnp") else part_functions(
            [comp.get("value"), comp.get("mpn"), lib[1]], symdir)
        if not got:
            continue
        checked += 1
        stock, ports = got
        modes = {str(k).upper(): str(x).lower() for k, x in
                 ((pin_modes or {}).get(ref) or {}).items()}
        mine = {}
        for num, net in comp_pins.get(ref, {}).items():
            func = next((m.get("pinfunction") for m in nets[net]
                         if m["ref"] == ref and m["pin"] == num), "") or ""
            m = _PORT.match(func)
            if m and ports.get(m.group(1).upper()):
                mine[num] = (m.group(1).upper(), net)
        for num, (port, net) in sorted(mine.items()):
            named = net_role(net)
            if not named:
                continue
            role, stem = named
            if modes.get(port) in _SOFT_MODES \
                    or modes.get(str(num)) in _SOFT_MODES:
                continue
            alts = ports[port]
            if any(_OFFERS[role].search(a) for a in alts):
                continue
            pull = None
            if role in ("SDA", "SCL"):
                pull = _pull_up(net, nets, comp_pins, h)
                if not pull and any(_SPI_OUT.search(a) for a in alts):
                    continue
            if role in ("MOSI", "MISO"):
                line = "TX" if role == "MOSI" else "RX"
                cks = {g for p2, n2 in mine.values() for a in ports[p2]
                       for g in _USART_CK.findall(a)
                       if _is_clock(n2, stem)}
                if any(f"{u}_{line}" in alts for u in cks):
                    continue
            other = _OTHER.get(role)
            swapped = bool(other) and any(_OFFERS[other].search(a)
                                          for a in alts)
            far = []
            if swapped and role in ("TX", "RX"):
                far = [f for f in _far_side(net, nets, ref) if f[2] == other]
                if not far:
                    continue
            free = sorted({p for p, _ in mine.values() if p != port and any(
                _OFFERS[role].search(a) for a in ports[p])},
                key=lambda p: (p[:2], int(p[2:])))
            yield {"kind": "mcu_pin_function", "ref": ref, "pin": str(num),
                   "port": port, "net": net, "role": role, "stock": stock,
                   "other": other if swapped else None, "far": far,
                   "pull": pull, "elsewhere": free,
                   "severity": "warning" if role in ("TX", "RX") or swapped
                   else "error"}
    yield {"checked": checked}


def _is_clock(net: str, stem: str) -> bool:
    words = _TOKEN.findall(net.rsplit("/", 1)[-1].upper())
    while len(words) > 1 and _TRAIL.match(words[-1]):
        words.pop()
    return bool(words and _SCK.match(words[-1])
                and "_".join(words[:-1]) == stem)


def message(hit: dict, value: str) -> str:
    """The finding's text."""
    ref, port, role, net = hit["ref"], hit["port"], hit["role"], hit["net"]
    text = (f"'{net}' is on {ref} ({value}) {port} (pin {hit['pin']}), which "
            f"offers no {role} function (alternate functions as KiCad's "
            f"stock symbol {hit['stock']} lists them)")
    if hit["other"]:
        text += f". It does offer {hit['other']}"
    if hit["far"]:
        far = ", ".join(f"{r} pin {p} ({w})" for r, p, w in hit["far"])
        text += (f", and the other end is {far}, so the pair looks crossed "
                 f"(some STM32 USARTs can swap the two in firmware)")
    if hit["elsewhere"]:
        text += f". {ref} pins that offer {role}: " \
                f"{', '.join(hit['elsewhere'][:6])}"
    if hit["pull"]:
        text += f". {hit['pull']} pulls the net up, so it is a bus"
    return text + (". Move the net to a pin that has the function, or, if "
                   "firmware drives it as plain I/O, state the pin in "
                   "constraints `pin_modes` (io)")
