"""Pin contracts for a parsed netlist: the pcb-flow adapter of eng/contracts.py.

Parent: interface contract checking on a connection graph
Domains: requirements, digital
This file only says what a netlist's parts are in that graph and which
contracts the common control pins carry; the checks are eng's.

The graph: one node per net, with nets a 0-ohm resistor, net tie or
closed jumper (its symbol says Bridged or Closed) joins merged into one; ground and supply nodes from the caller's rails and
ground test (netlist_audit passes its own). IC pins and other active parts
are terminals, their direction from the pin type (a pin the symbol leaves
passive counts as able to drive: the safe side, it hides findings rather
than makes them). Connector and test-point pins are ports. Resistors,
inductors, beads, fuses and capacitors are elements; a diode is a oneway
element from anode to cathode; a switch, button or open solder jumper is
momentary (it may or may not be closed, so it sets no static level). Parts
marked DNP are left out.

The contracts are the ones datasheets state over and over for control pins
of a given name, so they hold without the part's own datasheet:

- an active-low reset (nRESET, RST_N, MCLR, ~MR) must sit high when
  nothing drives it (an error), and should be connected and have a defined
  level (a warning: many have an internal pull-up);
- a plain RESET/RST must be connected and defined (its polarity is the
  datasheet's to say);
- an enable (EN, ENABLE, RUN, ON) must be defined and sit high, or low
  when it is active-low (~EN, ~OE, ~CE); a bare CE or OE must be defined,
  and its level is the datasheet's to say (active-high on a regulator,
  active-low on a '245), so tied straight to ground it is named as info;
- a shutdown/power-down/standby input (SHDN, SD, PD, PWDN, STBY, SLEEP)
  must sit low, or high when active-low;
- a chip select, boot, mode, config, select or address strap must have a
  defined level; a TEST pin must sit low;
- a supply or ground pin must be connected;
- any other control input left open must carry a no-connect flag
  (open_controls: a warning; a flag says open is meant).

A `defined` finding on a node with a momentary element (a button, an open
jumper) is a warning: the part's internal pull, with the button, may be
the datasheet circuit. A reset with only its capacitor or button and no
pull is not flagged at all: that is the usual circuit of a part with an
internal pull-up, and a reset held low is still caught by `level`. A
part whose datasheet says the pin must not float (no internal pull) has
a reference/pin_states.yaml row that forbids `open`, and that row flags
the capacitor-only net as `dc_open`.
No `defined` finding is raised when one solder jumper on the node reaches
both a supply and ground: an address or select pad pair, its level picked
at assembly.

A part's own datasheet row (reference/pin_states.yaml) speaks first: the
caller skips every pin that table has a spec for, whether it flags the pin
or not. Every finding names the contract and why it holds, and says what
would make it wrong (an internal pull the datasheet documents), so the
reviewer can overrule it with a reason.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from eng import contracts as ec  # noqa: E402

import engcalc  # noqa: E402

PORT_RE = re.compile(r"^(J|P|CN|CON|TP|X|USB|H|SH)\d")
TWO_PIN = {"R": "R", "L": "L", "FB": "L", "F": "F", "FUSE": "F",
           "C": "C", "CP": "C"}
NET_ARRAY = {"RN", "RA", "RP", "RV", "VR"}
DIODE = {"D", "LED", "ZD", "TVS", "CR"}
SWITCH = {"SW", "S", "BTN", "KEY", "PB", "BOOT", "RST", "RESET", "BUT",
          "TACT"}
JOIN = {"NT"}
JUMPER = {"JP", "SJ", "SB"}
_CLOSED = re.compile(r"bridged|closed|(?:^|[_:\s])NC(?:_|$)", re.I)
DRIVE_TYPES = {"output": "out", "tri_state": "bidir", "bidirectional": "bidir",
               "open_collector": "bidir", "open_emitter": "bidir",
               "passive": "bidir", "unspecified": "bidir", "": "bidir",
               "input": "in", "power_in": "power", "power_out": "out",
               "no_connect": "passive", "free": "bidir"}


def _kind(ref: str) -> str:
    m = re.match(r"^([A-Z]+)", ref or "")
    return m.group(1) if m else ""


def is_ic(ref: str) -> bool:
    return _kind(ref) in ("U", "IC")


def pin_name(func: str | None, pin: str | None) -> tuple[str, bool]:
    """(name, active_low) of a pin: the first of a '/'-joined name, upper
    case, with its bar read: '~{RESET}', '/RESET', 'nRST', 'RST_N',
    'RESETB', 'RESET#' are RESET/RST, active low."""
    f = func or ""
    if pin and f.endswith(f"_{pin}"):
        f = f[: -len(pin) - 1]
    low = False
    if f.startswith("/") and len(f) > 1:
        low, f = True, f[1:]
    f = f.split("/", 1)[0].strip()
    if "~" in f:
        low = True
    f = f.replace("~{", "").replace("~", "").replace("{", "").replace("}", "")
    if re.match(r"^n[A-Z]", f):
        low, f = True, f[1:]
    f = f.upper().replace(" ", "")
    m = re.match(r"^(.*?)(?:_N|_B|#|_L)$", f)
    if m and m.group(1):
        low, f = True, m.group(1)
    m = re.match(r"^(RESET|RST|SHDN|PD|PWDN|CS|OE|WE|SS)B$", f)
    if m:
        low, f = True, m.group(1)
    m = re.match(r"^N(RESET|RST|MR|SHDN|PD|PDN|PWDN|CS|SS|SCS|OE|EN|CE|"
                 r"STBY|SLEEP|SLP|FAULT|INT|IRQ|HOLD|WP)$", f)
    if m:
        low, f = True, m.group(1)
    if f in ("MCLR", "XRES", "XRST"):
        low = True
    return f, low


def _num(f: str) -> str:
    """The name without a trailing channel number: EN1 -> EN."""
    return re.sub(r"(?<=[A-Z])_?\d{1,2}$", "", f)


_RESET = {"RESET", "RST", "MR", "MCLR", "XRES", "XRST", "SRST", "SYSRST",
          "NRST", "PORST", "RSTN"}
_ENABLE = {"EN", "ENABLE", "CE", "RUN", "ON", "CHIP_EN", "CHIPEN", "OE",
           "PWREN", "LDOEN", "EN_LDO", "ENA", "ENB"}
# CE and OE with no overbar: on buffers, transceivers and memories they
# are active-low all the same (a '245's OE, a flash's CE), so the name
# alone doesn't say which rail is right
_ENABLE_BARE = {"CE", "OE"}
_SHUTDOWN = {"SHDN", "SD", "PD", "PDN", "PWDN", "STBY", "STANDBY", "SLEEP",
             "SLP", "PWRDN", "POWERDOWN"}
_STRAP = re.compile(r"^(?:CS|SS|NSS|SCS|BOOT\d?|BOOTSEL|MODE\d?|M\d|CFG\d?|"
                    r"CONF\d?|SEL\d?|ADDR\d?|AD\d|A[0-2]|ID|PS\d?|MS\d?|"
                    r"STRAP\d?|HOLD|WP)$")
_TEST = {"TEST", "TST", "TESTMODE", "TM", "TE"}
_SUPPLY_FUNC = re.compile(r"^(?:VDD\w*|VCC\w*|AVDD\w*|DVDD\w*|IOVDD\w*|"
                          r"VDDIO\w*|VIO|VBAT|VSS\w*|GND\w*|AGND|DGND|PGND|"
                          r"AVSS|DVSS)$")
_SUPPLY_IN = re.compile(r"^(?:VIN(?![PN]$)\w*|PVIN\w*|VDD\w*|VCC\w*|AVDD\w*|DVDD\w*|"
                        r"VBAT|VBUS|VSYS|VPWR)$")
# short names that are a supply only when the symbol types the pin power_in
# (IN on a comparator or a switch is a signal)
_SUPPLY_IN_TYPED = re.compile(r"^(?:VS|VM|IN)$")
_TX = re.compile(r"^(?:[A-Z]*_)?(?:TXD?|TX_?OUT|UTXD?)\d?$")
_RX = re.compile(r"^(?:[A-Z]*_)?(?:RXD?|RX_?IN|URXD?)\d?$")


_GPIO = re.compile(r"^(?:P[A-Z]\d{1,2}|P\d[._]?\d{1,2}|GPIO_?\d+|IO_?\d+|"
                   r"R[A-Z]\d{1,2})$")
_OPEN_DRAIN = re.compile(r"^(?:PG|PGOOD|POK|PWRGD|PWR_GOOD|INT|IRQ|ALERT|"
                         r"FAULT|FLT|OD|RESET|RST|RESETOUT|RSTOUT|WDO|"
                         r"CHRG|STAT\d?|DONE|READY|RDY)$")
INPUT_TYPES = {"input", "bidirectional", "passive", "unspecified", "", "free"}
_MODULE = re.compile(r"module|rpi_pico|devkit|breakout|arduino|feather",
                     re.I)


def is_module(comp: dict) -> bool:
    """A board-level module (a dev board, a radio or GNSS module): it
    carries its own pulls, regulators and resets, so its pins keep only
    the level contracts (a pin tied the wrong way is wrong on any board)."""
    lib = comp.get("libsource") or ()
    text = " ".join([comp.get("footprint") or "", " ".join(lib),
                     comp.get("libdesc") or ""])
    return bool(_MODULE.search(text))


_CONN = re.compile(r"connector|conn_|edge_?conn|header|receptacle|socket"
                   r"|terminal_?block", re.I)


def is_port(ref: str, comp: dict) -> bool:
    """A connector or test point: by its refdes letter, or, for a part
    named some other way (Z401, a bus edge), by a footprint or symbol
    library that says it is a connector. An IC never is."""
    if PORT_RE.match(ref or ""):
        return True
    if is_ic(ref):
        return False
    lib = comp.get("libsource") or ()
    return bool(_CONN.search(" ".join([comp.get("footprint") or "",
                                        " ".join(lib)])))


def classify(func: str | None, pin: str | None) -> tuple[str, str, bool]:
    """(contract name or '', base name, active_low) for an IC pin."""
    f, low = pin_name(func, pin)
    if _GPIO.match(f):
        return "", f, low
    base = _num(f)
    if base in _RESET or f in _RESET:
        return ("reset_low" if low or base in ("NRST", "MCLR", "XRES", "XRST",
                                               "RSTN", "MR")
                else "reset"), base, low
    if (base in _ENABLE or f in _ENABLE) and not low and \
            base in _ENABLE_BARE:
        return "enable_bare", base, low
    if base in _ENABLE or f in _ENABLE:
        return ("enable_low" if low else "enable_high"), base, low
    if base in _SHUTDOWN or f in _SHUTDOWN:
        return ("shutdown_low" if low else "shutdown_high"), base, low
    if f in _TEST or base in _TEST:
        return "test", base, low
    if _STRAP.match(f) or _STRAP.match(base):
        if base == "HOLD" and low:
            return "hold_low", base, low
        return "strap", base, low
    return "", base, low


# control inputs the contracts above don't judge, because the name alone
# doesn't say which level is right (INH turns a CD4051 off and some
# regulators on) or what an open pin does. Such a pin still needs a level
# from the board or from a pull its datasheet states, so is_control() counts
# it. Not here: S (a transistor's source) and DIS (a 555's discharge).
_CONTROL = re.compile(
    r"^N?(?:INH|INHIBIT|DISABLE|ONOFF|(?:REMOTE|PWR|POWER)_?ON(?:_?OFF)?|"
    r"STB|XSHUT|SD[ZB]|CHIP_PU|EN[PN]|\d{1,2}(?:EN|OE|CE)|SEL|"
    r"S\d|A\d|CTRL|SYNC|FMT|DEMP|GAIN|UVLO|OFF|[SC]?MUTE)$")
# straps by name that are often something else on a part of their own: SS is
# a regulator's soft start, open for its default ramp, and ID a USB port's
_NOT_CONTROL = {"SS", "ID"}


def is_control(func: str | None, pin: str | None) -> bool:
    """An IC pin whose name says it sets what the part does: a reset,
    enable, shutdown, test, select, address or mode input, however the
    symbol writes it (ON/OFF, EN/UVLO, ~{SHDN}, EN1, INH)."""
    f, _ = pin_name(func, pin)
    if _GPIO.match(f) or f in _NOT_CONTROL:
        return False
    return bool(classify(func, pin)[0] or _CONTROL.match(f)
                or _CONTROL.match(_num(f)))


WHY = {
    "reset_low": ("an active-low reset held low, or left with no defined "
                  "level, keeps the part in reset or resets it at random",
                  "unless the datasheet gives the pin an internal pull-up "
                  "(then open is fine)"),
    "reset": ("a reset input with no defined level resets the part at "
              "random", "unless the datasheet gives it an internal pull"),
    "enable_high": ("an enable input held low keeps the part off; a "
                    "floating one turns it on and off with noise",
                    "unless the part is meant to stay off, or the "
                    "datasheet gives it an internal pull"),
    "enable_bare": ("an enable input (CE/OE) left floating turns the part "
                    "on and off with noise", "its level is not judged: "
                    "many parts make CE/OE active-low without drawing "
                    "the bar"),
    "enable_low": ("an active-low enable held high keeps the part off",
                   "unless the part is meant to stay off"),
    "shutdown_high": ("a shutdown/power-down input held high keeps the "
                      "part shut down", "unless the pin is active-low and "
                      "the symbol does not show it"),
    "shutdown_low": ("an active-low shutdown held low keeps the part shut "
                     "down", "unless the part is meant to stay off"),
    "strap": ("a select, boot, mode or address input with no defined level "
              "reads at random", "unless the datasheet gives it an "
              "internal pull and that default is the one wanted"),
    "hold_low": ("an active-low HOLD held low freezes the bus",
                 "unless a controller drives it"),
    "test": ("a factory TEST input not held low can put the part in a test "
             "mode", "unless the datasheet says to tie it otherwise"),
    "supply": ("a supply or ground pin left open leaves part of the die "
               "unpowered", "unless the datasheet marks it NC or the "
               "symbol has it twice"),
    "supply_nc": ("a supply pin the schematic flags no-connect: on some "
                  "parts it is a spare, on others part of the die goes "
                  "unpowered", "unless the datasheet marks it NC"),
}


def contracts() -> list[ec.Contract]:
    """The name-based pin contracts, first match wins (check() walks them
    per terminal). The terminal's `name` is 'PIN:CONTRACT:BASE'."""
    def on(name: str) -> Callable[[ec.Terminal], bool]:
        return lambda t: _parts(t.name)[1] == name

    R = ec.Rule
    rules = {
        # a reset or enable must hold its level with the debug or
        # programming header unplugged, so a port does not define it
        # many resets have an internal pull-up (a capacitor or button alone
        # is then the datasheet circuit): open is a note to check the
        # datasheet (golden boards leave CH340 RST and SHT3x nRESET open on
        # purpose), unpulled on a net is a warning, tied or pulled low is
        # an error
        "reset_low": [R("connected", severity="info"),
                      R("defined", severity="warning"),
                      R("level", want="high", ports=True, rail=True)],
        "reset": [R("connected", severity="info"),
                  R("defined", severity="warning")],
        # an enable or a reset tied straight to the wrong rail is wrong
        # though the rail has drivers of its own (rail=True); a bare
        # SHDN/SD/STBY/PD is active-high on some parts and active-low on
        # others, so those keep the old reading
        "enable_high": [R("defined"),
                        R("level", want="high", ports=True, rail=True)],
        # a bare CE/OE's level isn't judged at all: a '245's OE on GND is
        # right, an LDO's CE on GND is wrong; a pin_states row says which.
        # Tied straight to ground it is still named, as info, so the
        # report isn't silent on it (#1749); tied to a supply it is the
        # datasheet circuit of most regulators and isn't named
        "enable_bare": [R("defined"),
                        R("not_tied", to="ground", severity="info")],
        "enable_low": [R("defined"),
                       R("level", want="low", ports=True, rail=True)],
        "shutdown_high": [R("defined", ports=True),
                          R("level", want="low", ports=True,
                            severity="warning")],
        "shutdown_low": [R("defined", ports=True),
                         R("level", want="high", ports=True)],
        "strap": [R("defined", ports=True, severity="warning")],
        "hold_low": [R("defined", ports=True),
                     R("level", want="high", ports=True, rail=True)],
        "test": [R("level", want="low", ports=True, severity="warning")],
        "supply": [R("connected")],
        "supply_nc": [R("connected", severity="warning")],
    }
    out = []
    for name, rs in rules.items():
        why, unless = WHY[name]
        out.append(ec.Contract(name, on(name), rs, why=f"{why} ({unless})",
                               source="pin-name convention"))
        # a module keeps the level rules, and a bare CE/OE's info on a
        # ground tie, which is about the pin's own level too
        lv = [r for r in rs if r.rule in ("level", "not_tied")]
        if lv:
            out.append(ec.Contract(name + "@module", on(name + "@module"), lv,
                                   why=f"{why} ({unless})",
                                   source="pin-name convention"))
    return out


class _UF:
    def __init__(self):
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def join(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # keep the better-named net as the node's name
            keep, drop = sorted((ra, rb), key=_name_rank)
            self.p[drop] = keep


def _name_rank(n: str) -> tuple:
    return (n.startswith("unconnected-"), n.startswith("Net-("), len(n), n)


def _joins(ref: str, comp: dict, npins: int) -> bool:
    """A 2-pin part that joins its two nets: a net tie, a 0-ohm resistor,
    or a jumper whose symbol is drawn closed (Bridged, Closed)."""
    if npins != 2:
        return False
    k = _kind(ref)
    if k in JOIN:
        return True
    if k == "R":
        return _zero_ohm(comp.get("value"))
    if k in JUMPER:
        lib = " ".join(comp.get("libsource") or ())
        return bool(_CLOSED.search(lib))
    return False


def _zero_ohm(value: str | None) -> bool:
    v = engcalc.parse_value(value)
    return v is not None and v == 0


def _supply_in(m: dict) -> bool:
    """An IC pin whose name and type say it takes a supply from off the
    sheet."""
    ptype = (m.get("pintype") or "").split("+")[0]
    f = pin_name(m.get("pinfunction"), m["pin"])[0]
    if ptype == "power_in" and _SUPPLY_IN_TYPED.match(f):
        return True
    return ptype in ("power_in", "passive", "unspecified", "") and \
        bool(_SUPPLY_IN.match(f))


def build(parsed: dict, rails: dict[str, float],
          is_ground: Callable[[str], bool]) -> tuple[ec.Graph, dict, dict]:
    """(graph, where, contacts) for a parsed netlist; `where[(ref, pin)]`
    is the net the pin really sits on (node names are merged nets);
    `contacts[ref]` maps each numbered pad of a switch to the node it
    sits on (None when unconnected); lettered mounting or shield pads are
    left out."""
    comps = parsed["components"]
    nets = parsed["nets"]
    pins: dict[str, dict[str, dict]] = {}
    where: dict[tuple, str] = {}
    for net, members in nets.items():
        for m in members:
            pins.setdefault(m["ref"], {})[m["pin"]] = {**m, "net": net}
            where[(m["ref"], m["pin"])] = net
    live = {r for r in pins if not (comps.get(r) or {}).get("dnp")}

    uf = _UF()
    for n in nets:
        uf.find(n)
    joined = set()
    for r in live:
        ps = pins[r]
        if _joins(r, comps.get(r) or {}, len(ps)):
            joined.add(r)
            a, b = (p["net"] for p in ps.values())
            if not (a.startswith("unconnected-") or b.startswith("unconnected-")):
                uf.join(a, b)
        elif _kind(r) in JUMPER and len(ps) > 2:
            # a 3-pad jumper drawn bridged (SolderJumper_3_Bridged12): the
            # named pads are one net; the open pad stays a momentary link
            on = [p["net"] for pn, p in ps.items()
                  if pn in _bridged(comps.get(r) or {})
                  and not p["net"].startswith("unconnected-")]
            for a in on[1:]:
                uf.join(on[0], a)

    nodes: dict[str, ec.Node] = {}
    for n, members in nets.items():
        root = uf.find(n)
        node = nodes.setdefault(root, ec.Node(root))
        if n.startswith("unconnected-"):
            continue
        if is_ground(n):
            node.role, node.level = "ground", 0.0
        elif node.role != "ground":
            v = rails.get(n)
            if v is not None and v <= 0 and v > -0.01:
                node.role, node.level = "ground", 0.0
            elif v is not None:
                node.role = "supply"
                node.level = v if node.level is None else node.level
            elif any(m.get("pintype") == "power_out" and is_ic(m["ref"])
                     for m in members if m["ref"] in live):
                node.role = "supply"
            elif any(is_ic(m["ref"]) and _supply_in(m)
                     for m in members if m["ref"] in live):
                node.role = "supply"    # a part's supply pin (VIN, VDD):
                                        # a rail fed from off the sheet

    modules = {r: is_module(comps.get(r) or {}) for r in live if is_ic(r)}
    has_a3 = {r: any(re.match(r"^A([3-9]|1\d)$", pin_name(
        m.get("pinfunction"), pn)[0]) for pn, m in pins[r].items())
        for r in live if is_ic(r)}
    terms: list[ec.Terminal] = []
    elems: list[ec.Element] = []
    for r in sorted(live):
        k = _kind(r)
        ps = pins[r]
        val = (comps.get(r) or {}).get("value")
        if r in joined:
            continue
        if k in TWO_PIN and len(ps) == 2:
            a, b = (uf.find(p["net"]) for p in ps.values())
            elems.append(ec.Element(r, TWO_PIN[k], a, b,
                                    engcalc.parse_value(val)))
            continue
        if k in NET_ARRAY and len(ps) >= 2:
            for a, b in _array_pairs(ps, comps.get(r) or {}):
                a, b = uf.find(a), uf.find(b)
                if a != b:
                    elems.append(ec.Element(r, "R", a, b,
                                            engcalc.parse_value(val)))
            continue
        if k in SWITCH or k in JUMPER:
            ns = sorted({uf.find(p["net"]) for p in ps.values()})
            for i, a in enumerate(ns):
                for b in ns[i + 1:]:
                    elems.append(ec.Element(r, "switch", a, b, momentary=True))
            continue
        if k in DIODE and len(ps) == 2:
            ak = _anode_cathode(ps)
            if ak:
                elems.append(ec.Element(r, "D", uf.find(ak[0]),
                                        uf.find(ak[1]), oneway=True))
            continue
        port = is_port(r, comps.get(r) or {})
        for pn, m in ps.items():
            node = uf.find(m["net"])
            if port:
                d = "port"
            elif _kind(r) == "Q":
                d = "bidir"
            else:
                d = DRIVE_TYPES.get((m.get("pintype") or "").split("+")[0],
                                    "bidir")
            name = pn
            if is_ic(r):
                ptype = (m.get("pintype") or "").split("+")[0]
                c, base, low = classify(m.get("pinfunction"), pn)
                f, _ = pin_name(m.get("pinfunction"), pn)
                if c and ptype not in INPUT_TYPES:
                    c = ""          # the part's own output, not an input
                if c == "strap" and re.match(r"^A[0-2]$", f) and \
                        has_a3.get(r):
                    c = ""          # a data/address bus, not a strap
                if not c and (_SUPPLY_FUNC.match(f) or d == "power"):
                    # a no-connect flag on it is the designer's word that
                    # it is left open: a warning to check, not an error
                    c = "supply_nc" if "no_connect" in (
                        m.get("pintype") or "") else "supply"
                if d == "out" and _OPEN_DRAIN.match(base):
                    d = "bidir"     # open-drain by habit: wired-OR is fine
                if d == "bidir" and _TX.match(f) and ptype == "":
                    d = "out"       # an untyped TX pin drives its line
                if c and modules.get(r):
                    c = "" if c.startswith("supply") else c + "@module"
                name = f"{pn}:{_safe(c)}:{_safe(base)}"
            else:
                name = f"{pn}::"
            alone = m["net"].startswith("unconnected-") and len(
                nets[m["net"]]) == 1
            terms.append(ec.Terminal(r, name, None if alone else node, d))
    g = ec.Graph(nodes, terms, elems)
    # a soft-start or bootstrap pin (SS, BOOT/BST with a capacitor on it)
    # is set by its capacitor, not a strap
    for t in g.terminals:
        pn, c, base = _parts(t.name)
        if c.startswith("strap") and t.node and \
                any(e.kind == "C" for e in g.elements_on(t.node)):
            t.name = f"{pn}::{base}"
    contacts = {r: {pn: None if p["net"].startswith("unconnected-")
                    else uf.find(p["net"])
                    for pn, p in pins[r].items() if pn.isdigit()}
                for r in live if _kind(r) in SWITCH}
    return g, where, contacts


def _safe(s: str) -> str:
    return (s or "").replace(":", "_")


def _parts(name: str) -> tuple[str, str, str]:
    """(pin number, contract, base) of a terminal name 'PIN:CONTRACT:BASE';
    the pin number may hold a ':', the other two never do."""
    pn, c, base = (name.rsplit(":", 2) + ["", ""])[:3]
    return pn, c, base


def _anode_cathode(ps: dict) -> tuple[str, str] | None:
    """(anode net, cathode net) of a 2-pin diode whose symbol names its pins
    A and K. Unnamed or numbered pins say nothing: a bidirectional TVS (A1,
    A2, or pins 1 and 2) has no forward direction, and pin order is not a
    polarity."""
    by = {}
    for pn, m in ps.items():
        f = (m.get("pinfunction") or "").upper()
        f = f[: -len(pn) - 1] if f.endswith(f"_{pn}") else f
        if f in ("A", "ANODE", "+"):
            by["A"] = m["net"]
        elif f in ("K", "C", "CATHODE", "-"):
            by["K"] = m["net"]
    if len(by) == 2:
        return by["A"], by["K"]
    return None


def _array_pairs(ps: dict, comp: dict) -> list[tuple[str, str]]:
    """The (net, net) pairs a resistor array's resistors sit across. An
    isolated pack of 2N pins pairs pin i with pin 2N+1-i, or, in a SIP
    pack, adjacent pins (1-2, 3-4); a bussed network (odd pin count, or
    'network' in its symbol) has pin 1 common to the rest; a 3-pin pot
    joins all three."""
    lib = " ".join(comp.get("libsource") or ()).upper()
    nums = sorted(ps, key=lambda x: (len(x), x))
    if len(nums) <= 3:
        return [(ps[a]["net"], ps[b]["net"]) for i, a in enumerate(nums)
                for b in nums[i + 1:]]
    if "SIP" in lib and "NETWORK" not in lib and not len(nums) % 2:
        # a SIP pack of isolated resistors: adjacent pins, 1-2, 3-4
        return [(ps[nums[i]]["net"], ps[nums[i + 1]]["net"])
                for i in range(0, len(nums), 2)]
    if "NETWORK" in lib or len(nums) % 2:
        common = "1" if "1" in ps else nums[0]
        return [(ps[common]["net"], ps[x]["net"]) for x in nums
                if x != common]
    n = len(nums)
    return [(ps[nums[i]]["net"], ps[nums[n - 1 - i]]["net"])
            for i in range(n // 2)]


def _rail_choice(g: ec.Graph, node: str | None, on_node: list) -> bool:
    """One solder jumper on `node` reaches both a supply and ground: a
    select strap (an address pad pair) whose level is picked at assembly.
    A button or a jumper to one rail only still leaves a floating state."""
    by: dict[str, set[str]] = {}
    for e in on_node:
        if e.momentary and _kind(e.name) in JUMPER:
            other = e.b if e.a == node else e.a
            by.setdefault(e.name, set()).add(g.node(other).role)
    return any({"supply", "ground"} <= roles for roles in by.values())


# plain SPST is left out: generic SW_SPST symbols often sit on tact parts
_LATCHING = re.compile(r"slide|toggle|rocker|latch|SPDT|DPDT|DIP|"
                       r"SS-?\d{2}[A-Z]|SK-?\d{2}[A-Z]|MSS-?\d", re.I)
_PUSHED = re.compile(r"push|tact|button|momentary|micro|lever|limit|"
                     r"\bTS-?\d|PTS\d|KMR|EVQ|B3[A-Z]|SKQ|TL\d{4}", re.I)


# one pole, two throws: "12" in the usual slide-switch part numbers, or SPDT
_ONE_POLE = re.compile(r"SPDT|(?:SS|SK)-?12[A-Z]", re.I)


def _switch_text(comp: dict) -> str:
    """The symbol, footprint and value names of a switch."""
    # library names are dropped: stock footprints live in Button_Switch_*
    src = comp.get("libsource") or ()
    return " ".join([str(src[-1]) if src else "",
                     str(comp.get("footprint") or "").split(":")[-1],
                     str(comp.get("value") or "")])


def _latching(ref: str, comp: dict) -> bool:
    """A switch that holds its position (slide, toggle, rocker, DIP), judged
    from its symbol, footprint or value; push buttons and parts named for
    them (BTN, KEY, RST, BOOT ...) never count, nor does a switch the names
    leave unclear."""
    if _kind(ref) not in ("SW", "S"):
        return False
    text = _switch_text(comp)
    return bool(_LATCHING.search(text)) and not _PUSHED.search(text)


def _switch_sets(g: ec.Graph, node: str, on_node: list, want: str | None,
                 owner: str, latching: set[str],
                 contacts: dict[str, dict],
                 one_pole: set[str] = frozenset()) -> str | None:
    """The latching switch on `node` whose other side is a rail at `want`
    (a supply for `high`, ground for `low`): closed, it gives the pin the
    level its contract wants, so a pull the other way is the off state of a
    switched enable, not a part that never runs. A slide switch's common
    with a pull-down and its throw to the rail is the usual power switch.
    Not taken: push buttons, switches the names leave unclear, a path
    through a mounting pad, a switch with a numbered pad past 3 (more poles
    or numbered shell pads: which pads meet can't be told here) unless its
    name says one pole (SPDT, MSK12C02, SS12D00: #2000), on a
    three-pad switch a path that misses the common (pad 2), a far side that
    is only pulled there, and a far side the part itself drives (its own
    output). A far side fed from the part's output through a ferrite is not
    seen."""
    if want not in ("high", "low"):
        return None
    for e in on_node:
        if not e.momentary or e.name not in latching:
            continue
        pads = contacts.get(e.name, {})
        if e.name in one_pole:  # its contacts are 1-3: the rest is the shell
            pads = {pn: n for pn, n in pads.items() if int(pn) <= 3}
        if any(int(pn) > 3 for pn in pads):
            continue            # more poles, or numbered shell pads
        other = e.b if e.a == node else e.a
        live = set(pads.values())
        if node not in live or other not in live:
            continue            # through a mounting or shield pad
        if "3" in pads and pads.get("2") not in (node, other):
            continue            # throw to throw: never closed
        far = g.node(other)
        if other == node or far.role not in ("supply", "ground"):
            continue
        if ec.static_level(g, other) != want:
            continue
        if any(t.owner == owner and t.direction == "out"
               for t in g.terminals_on(other)):
            continue            # the part's own output: it can't start
        return e.name
    return None


def _other(level: str | None) -> str:
    return {"high": "low", "low": "high"}.get(level or "", "at the other level")


def _bridged(comp: dict) -> set[str]:
    """The pads a multi-pad jumper's symbol draws joined:
    SolderJumper_3_Bridged12 -> {'1', '2'}, Bridged123 -> all three."""
    lib = " ".join(comp.get("libsource") or ())
    m = re.search(r"Bridged(\d{2,})", lib, re.I)
    return set(m.group(1)) if m else set()


_DIR_TOK = {"TX": re.compile(r"^(?:U\d?)?TXD?\d?$|^TX_?OUT$"),
            "RX": re.compile(r"^(?:U\d?)?RXD?\d?$|^RX_?IN$")}


# pins that mark a part as a line driver or PHY: its TXD/RXD are named from
# the controller's side (a transceiver's TXD is an input). CAN, LIN,
# K-line, RS-232 (T1IN/R1OUT), RS-485 (A/B with DE and RE), Ethernet RMII
# or MII (TXEN, CRS_DV, REF_CLK, MDIO, MDC, RXER)
_BUS_PIN = re.compile(
    r"^(?:CAN_?[HL]|LIN|LBUS|K|KLINE|K_LINE|[TR]\d(?:IN|OUT)"
    r"|TX_?EN|CRS_?DV|REF_?CLK|MDIO|MDC|RX_?ER)$")
_RS485 = ({"A", "B"}, {"DE"}, {"RE", "~RE", "~{RE}", "/RE", "NRE", "RE#"})


def _dir_tokens(text: str) -> set[str]:
    """TX/RX tokens in a pin function or net name ('U0TXD/GPIO16' ->
    {'TX'}, '/CONSOLE_RX' -> {'RX'})."""
    toks = re.split(r"[^A-Z0-9]+", (text or "").upper())
    return {d for d, rx in _DIR_TOK.items() for t in toks if rx.match(t)}


def name_direction(parsed: dict) -> list[dict]:
    """TX/RX ends that disagree. A net whose IC ends are all TX (or all
    RX) has one end swapped. Otherwise an IC pin whose function says TX
    (or RX) on a net whose name says only the other is flagged, unless some
    IC end agrees with the name (the net is then named from that end).
    General parent: a label or an endpoint that disagrees with the role of
    the signal it carries (an `_in` signal wired to a block's output). A
    name can come from a connector's side, so both are warnings the
    reviewer weighs against the other end of the link."""
    out = []
    comps = parsed["components"]
    # a CAN or LIN transceiver names TXD/RXD from its controller's side
    # (its TXD is an input), so its pins say nothing about direction
    fn: dict[str, set[str]] = {}
    for ms in parsed["nets"].values():
        for m in ms:
            # the primary name only: 'IO23/MDC' is a GPIO with an
            # Ethernet alternate, not a bus transceiver
            fn.setdefault(m["ref"], set()).add(
                (m.get("pinfunction") or "").upper().split("/")[0])
    relay = {r for r, fs in fn.items()
             if any(_BUS_PIN.match(f) for f in fs)
             or (_RS485[0] <= fs and fs & _RS485[1] and fs & _RS485[2])}
    for net, members in parsed["nets"].items():
        if net.startswith("unconnected-"):
            continue
        ends = []   # (member, its one direction) for each live IC pin
        for m in members:
            if not is_ic(m["ref"]) or m["ref"] in relay \
                    or (comps.get(m["ref"]) or {}).get("dnp"):
                continue
            # the primary name: 'PA9/USART1_TX/TIM1_CH2' is PA9 first; an
            # alternate function says what the pin can be, not what it is
            pt = _dir_tokens((m.get("pinfunction") or "").split("/")[0])
            if len(pt) == 1:
                ends.append((m, next(iter(pt))))
        dirs = {d for _, d in ends}
        if len(ends) >= 2 and len(dirs) == 1:
            # two transmitters (or two receivers) and nothing of the other
            # kind: one end is swapped, whatever the net is called
            (d,) = dirs
            refs = sorted({m["ref"] for m, _ in ends})
            pins = ", ".join(f"{m['ref']} {m.get('pinfunction')}"
                             for m, _ in ends)
            out.append({
                "kind": "pin_net_direction", "severity": "warning",
                "net": net, "refs": refs, "contract": "same_direction",
                "at": sorted(f"{m['ref']}.{m['pin']}" for m, _ in ends),
                "msg": f"'{net}' joins {pins}: every end is {d} and none "
                       f"is {'RX' if d == 'TX' else 'TX'}, so one end is "
                       "swapped (unless a connector off the board carries "
                       "the other side)"})
            continue
        nt = _dir_tokens(net.rsplit("/", 1)[-1])
        if len(nt) != 1 or nt <= dirs:
            # no single direction in the name, or some end agrees with it:
            # the net is named from that end
            continue
        for m, d in ends:
            if {d} != nt:
                own, (other,) = d, nt
                out.append({
                    "kind": "pin_net_direction", "severity": "warning",
                    "net": net, "refs": [m["ref"]], "pin": m.get("pinfunction"),
                    "pin_number": m["pin"], "contract": "name_direction",
                    "at": [f"{m['ref']}.{m['pin']}"],
                    "msg": f"{m['ref']} pin {m['pin']} {m.get('pinfunction')} "
                           f"is a {own} pin on '{net}', a name that says "
                           f"{other}: TX and RX may be swapped (unless the "
                           "net is named from the other end of the link)"})
    return out


def _at(term: str) -> str:
    """'U1.5:out:TXD' (owner.terminal name) -> 'U1.5'."""
    owner, _, name = term.partition(".")
    return f"{owner}.{_parts(name)[0]}"


KIND = {"connected": "pin_open", "defined": "pin_undriven",
        "level": "pin_level", "not_tied": "pin_tied",
        "element": "pin_element", "contention": "pin_contention",
        "forward": "diode_forward_short"}


def open_controls(parsed: dict,
                  skip: set[tuple[str, str]] = frozenset()) -> list[dict]:
    """Control inputs (is_control) left open with no no-connect flag: the
    wire was forgotten, or it stops short of the pin. A flag is the
    designer's word that open is meant, and KiCad writes it into the pin's
    type (input+no_connect), so a flagged pin is quiet. So is a pin whose
    part has a second pin of that name on a net. Resets are the reset
    contracts' to say."""
    comps = parsed["components"]
    pins: dict[str, list[tuple[dict, bool]]] = {}
    for net, members in parsed["nets"].items():
        alone = net.startswith("unconnected-") and len(members) == 1
        for m in members:
            if is_ic(m["ref"]):
                pins.setdefault(m["ref"], []).append(
                    ({**m, "net": net}, alone))
    out = []
    for ref in sorted(pins):
        comp = comps.get(ref) or {}
        if comp.get("dnp") or is_module(comp):
            continue
        wired = {pin_name(m.get("pinfunction"), m["pin"])
                 for m, alone in pins[ref] if not alone}
        for m, alone in pins[ref]:
            func, pin = m.get("pinfunction"), m["pin"]
            ptype = (m.get("pintype") or "").split("+")
            if not alone or (ref, pin) in skip or "no_connect" in ptype \
                    or ptype[0] not in INPUT_TYPES - {"bidirectional"} \
                    or not is_control(func, pin) \
                    or pin_name(func, pin) in wired:
                continue
            contract, base, _ = classify(func, pin)
            if contract.startswith("reset"):
                continue
            out.append({
                "kind": KIND["connected"], "severity": "warning",
                "net": m["net"], "refs": [ref], "pin": base, "pin_number": pin,
                "contract": contract or "control", "at": [f"{ref}.{pin}"],
                "msg": f"{ref} ({comp.get('value')}) pin {pin} {base} is a "
                       "control input left open, with no no-connect flag on "
                       "it: nothing on the board sets its level. Wire it, or "
                       "flag it no-connect if the datasheet gives it an "
                       "internal pull and that default is the one wanted "
                       "[pin-name convention]"})
    return out


def findings(parsed: dict, rails: dict[str, float],
             is_ground: Callable[[str], bool],
             skip: set[tuple[str, str]] = frozenset()) -> tuple[list[dict], int]:
    """(findings, terminals checked). A finding: kind, severity, net, refs,
    msg (claim, why, and what would make it wrong), pin, contract."""
    g, where, contacts = build(parsed, rails, is_ground)
    comps = parsed["components"]
    cs = contracts()
    raw = ec.check(g, [c for c in cs])
    want = {c.name: r.want for c in cs for r in c.rules if r.rule == "level"}
    latching = {r for r, c in comps.items() if _latching(r, c or {})}
    one_pole = {r for r in latching
                if _ONE_POLE.search(_switch_text(comps[r] or {}))}
    checked = sum(1 for t in g.terminals if _parts(t.name)[1])
    out = []
    for f in raw:
        pin, contract, base = _parts(f["terminal"])
        ref = f["owner"]
        if (ref, pin) in skip:
            continue
        net = where.get((ref, pin)) or f["node"]
        val = (comps.get(ref) or {}).get("value")
        sev = f["severity"]
        on_node = g.elements_on(f["node"]) if f["node"] else []
        if f["rule"] == "defined" and contract.startswith("reset") and any(
                e.momentary or e.kind == "C" for e in on_node):
            if contract == "reset_low":
                continue        # an active-low reset with only its capacitor
                                # or button: the datasheet circuit of a part
                                # with an internal pull-up
            sev = "info"        # an active-high one may have no internal
                                # pull: worth a look, not a fault
        if f["rule"] == "level" and f["node"]:
            lv = want.get(f["contract"])
            sw = _switch_sets(g, f["node"], on_node, lv, ref, latching,
                              contacts, one_pole)
            if sw:
                out.append({
                    "kind": KIND["level"],
                    "severity": "info" if sev == "info" else "warning",
                    "net": net, "refs": [ref, sw], "pin": base,
                    "pin_number": pin, "contract": contract,
                    "at": [f"{ref}.{pin}"],
                    "msg": f"{ref} ({val}) pin {pin} {base} sits "
                           f"{_other(lv)} on '{net}' until switch {sw} is "
                           f"closed, which ties it {lv}: the part runs "
                           f"only while {sw} is closed ({f['why']}). Check "
                           f"that {sw} is the control meant [{f['source']}]"})
                continue
        if f["rule"] == "defined" and _rail_choice(g, f["node"], on_node):
            continue            # an open jumper that ties it to a supply or
                                # to ground: a level chosen at assembly
        if f["rule"] == "defined" and any(e.momentary for e in on_node):
            sev = "warning"     # a button or open jumper on it: the part's
                                # internal pull may be the intended circuit
        if f["rule"] == "defined" and contract.startswith("enable") \
                and f["node"] and (
                    any(t.direction == "port" and t.owner != ref
                        for t in g.terminals_on(f["node"]))
                    or ec.reach(g, f["node"], ref).port):
            sev = "warning"     # a connector or header can set it from off
                                # the board: check who drives it there
        if contract.split("@")[0] == "enable_bare" \
                and f["rule"] == "not_tied":
            # its own net joined to ground by a 0 R or net tie: name the
            # ground net it lands on (the node takes any of its nets'
            # names, and a node of three nets may be named for a middle
            # one that isn't ground, so only a ground net is named)
            def _gnd(n: str) -> bool:
                v = rails.get(n)
                return is_ground(n) or (v is not None and -0.01 < v <= 0)
            gnds = [] if _gnd(net) else sorted(
                {n for t in g.terminals_on(f["node"])
                 if (n := where.get((t.owner, _parts(t.name)[0])))
                 and _gnd(n)} | ({f["node"]} if _gnd(f["node"]) else set()))
            via = f" (joined to '{gnds[0]}')" if gnds else \
                "" if _gnd(net) else " (joined to ground)"
            out.append({
                "kind": KIND["not_tied"], "severity": sev, "net": net,
                "refs": [ref], "pin": base, "pin_number": pin,
                "contract": contract, "at": [f"{ref}.{pin}"],
                "msg": f"{ref} ({val}) pin {pin} {base} is tied to ground on "
                       f"'{net}'{via}: its level is not judged (an active-high "
                       "enable tied low keeps the part off; an active-low "
                       "one, as a '245's OE, is right there). Check the "
                       "datasheet's polarity, or state it in a pin_states "
                       f"row [{f['source']}]"})
            continue
        claim = {
            "connected": "is not connected",
            "defined": f"on '{net}' has no defined level (no driver, pull "
                       "or tie)",
            "level": None,
        }.get(f["rule"])
        if claim is None:
            claim = f["msg"].split(" is ", 1)[-1]
            claim = f"is {claim}"
        out.append({
            "kind": KIND[f["rule"]], "severity": sev, "net": net,
            "refs": [ref], "pin": base, "pin_number": pin,
            "contract": contract, "at": [f"{ref}.{pin}"],
            "msg": f"{ref} ({val}) pin {pin} {base} {claim}: {f['why']} "
                   f"[{f['source']}]"})
    for f in ec.contention(g):
        refs = f["owners"]
        out.append({"kind": KIND["contention"], "severity": "warning",
                    "net": f["node"], "refs": refs,
                    "contract": "one_driver",
                    "at": [_at(t) for t in f["terminals"]],
                    "msg": f"{f['node']} is driven by two outputs "
                           f"({', '.join(t.split(':')[0] for t in f['terminals'])})"
                           ": two outputs fight, or a TX meets a TX (unless "
                           "one is tri-stated or open-drain and the symbol "
                           "does not say so)"})
    # a two-pin diode's place is the part itself ('D3', no pin): the fault
    # is its orientation, and both pins move with it
    for f in ec.forward_paths(g):
        out.append({"kind": KIND["forward"], "severity": "error",
                    "net": f["nodes"][0], "refs": [f["owner"]],
                    "contract": "oneway", "at": [f["owner"]],
                    "msg": f"{f['owner']} ({(comps.get(f['owner']) or {}).get('value')}) "
                           f"has its anode on {f['nodes'][0]} and cathode on "
                           f"{f['nodes'][1]}: forward across the rail, it is "
                           "reversed or shorts the supply"})
    out.extend(open_controls(parsed, skip))
    out.extend(name_direction(parsed))
    return out, checked
