"""check_reset_drive.py - every FET gate and part enable an MCU pin drives
sits at its off level from power-on until firmware drives the pin, and no
pin the chip glitches during power-up drives one on (P8 verify suite).

The mode: an MCU's GPIOs are inputs (or the chip's own pulls) from reset
until firmware configures them, tens to hundreds of ms on an ESP32 with its
ROM boot and bootloader. A FET gate or a load switch, regulator or driver
enable on such a pin with no pull of its own floats through that window,
and a floating gate turns on with a touch or the drain's dV/dt
(docs/failure-modes.yaml FW-08 shoot-through and motor spin, FW-09 outputs
live at reset; RATE-13 enables undefined at power-up). A pull doesn't help
on a pin the chip itself drives during power-up: Espressif's glitch tables
(the ESP32-S3's GPIO1-17 low for ~60 us, its USB_D+ high for up to
~170 ms) and the ROM boot log on U0TXD switch the load before firmware
runs (docs/ingest/test-fw-mech.md F5, safety-components.md R-FS-1).

How a pin is read: check_straps' resolver, at power-on, with the MCU's
pins undriven (an input, or the chip's reset pull where reset_states.yaml
gives one). For each MCU pin from reset_states.yaml `mcus`, every FET gate
(a Q pin G/GATE), BJT base (B/BASE) and every enable, shutdown or disable
pin of another part on its net or one resistor away is a load. A FET's off
level is its source's rail: source on ground, a gate below VGS(th) min is
off; source on a positive rail, a gate within VGS(th) min of that rail (a
P-FET) is off. A BJT is the same against its emitter and VBE 0.5 V. A
switch whose source or emitter rail can't be named from the net is
skipped. Pins the
chip pulls at reset (straps, reset_pulls) are check_straps'
load_on_at_reset; this check leaves their pull to it.

The general question it answers is the logic level of a driven input
before its driver is configured, for any MCU. Which pins are GPIOs: the
names an MCU's symbol gives its port pins: IOn, GPIOn and GPn
(Espressif, RP2040), PA0..PK15 (STM32, GD32 and the other port-letter
families), P0.13 / P0_13 (nRF and other port-dot-bit names). A pin whose
name carries other functions after a "/", "," or "-" (PB8-BOOT0,
AIN0/P0.02) is read by its port name, after the row's aliases (SWDIO ->
PA13, USB_D- -> IO19); SAM's PA00 is PA0. Other schemes (LPC PIO0_13,
Kinetis PTA0, SoC balls such as GPIO1_IO03) aren't read: the MCU goes to
not_judged.

An MCU not matched to a reset_states.yaml row (check_straps'
mcu_unknown) is judged too: an MCU's GPIOs are inputs or off from reset (STM32 RM0008
9.1.1 floating input, RM0440 analog mode; nRF52 PIN_CNF reset value a
disconnected input), so what holds a load off is the board's own pull.
What isn't known without a row is the chip's own reset pull on a pin (an
STM32's debug pins) and any power-up glitch, so there a gate with no pull
is a warning, not an error, and every finding carries no_row: true; a
pull that holds the load on or between the levels is the board's own and
keeps its severity.

Findings:
  gate_floating       error: a FET gate an MCU pin drives has no pull, so
                      it floats from power-on until firmware drives the pin
                      (warning for a BJT base, which mostly leaks)
  gate_on_at_reset    error: the gate's pulls hold it past VGS(th) min, so
                      the FET conducts before firmware runs (warning when
                      the pull is hard to the on level, which reads as a
                      load meant to start on)
  enable_floating     warning: an enable an MCU pin drives has no pull
                      (fine only if the part's datasheet gives the pin an
                      internal pull to off)
  enable_undefined    error: the enable's pulls sit between VIL and VIH
  enable_on_at_reset  warning: the enable's pulls hold its part on before
                      firmware runs
  drive_glitch        error (warning for a glitch under 1 us): the MCU pin
                      is one the chip glitches or drives during power-up
                      toward the load's on level, which no pull holds off
  enable_driver_unpowered  error (#1597): an IC's enable or shutdown pin
                      whose every driver (an MCU or any other IC, read
                      through 0R links and one series resistor, DNP parts
                      left out) is powered from a rail that can be off
                      while the enabled part's own supply is on, and in
                      that state the pin floats, sits between VIL and VIH,
                      or is pulled so weakly that the pin's bias current
                      lifts it past the threshold. Rails come from
                      check_backfeed's supply tree (net names, regulator
                      inputs and enables); every such power state is
                      judged and the worst one reported. Polarity is read
                      as check_straps reads it (a bar or a low-named pin
                      like ~{EN} is off high; SHDN is on high), so the off
                      level and the pull it needs follow the pin. 0R, JP,
                      FB and other links read as one node. Thresholds are
                      defaults until a part table carries them: VIL 0.4 V,
                      VIH 1.2 V, 1 uA bias. An enable held at its on level is listed in
                      `enables`, not flagged (a part meant to start on);
                      it replaces the same pin's enable_floating warning.
                      A transistor, connector or other part on the node,
                      or a rail whose source isn't read, goes in
                      not_judged

The netlist is the board's own `<board>.net` beside the .kicad_pcb, or
--netlist, read as check_straps reads it (a net tie joins the nets its
copper joins); with none, or with no MCU at all to judge, this check
reports nothing_to_judge. An MCU with no GPIO-named pin (a SoC's ball
names, a dev-board carrier's D0/A0 header pins) goes in not_judged.

CLI: --pcb board.kicad_pcb [--netlist board.net] [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import check_straps as cs  # noqa: E402
import geom  # noqa: E402

SCRIPT = "check_reset_drive"
SOURCE = SCRIPT
# a FET whose VGS(th) min reset_states.yaml doesn't give: the low end of
# the logic-level parts boards use (AO3400 0.65 V, Si2302 0.65 V, DMG2302
# 0.5 V)
DEFAULT_VTH = 0.5
# a glitch shorter than this is unlikely to get through the gate's own RC
GLITCH_ERROR_US = 1.0
# a BJT base this far from its emitter conducts (VBE(on) at low current)
VBE_ON = 0.5
# the canonical GPIO names: IOn (GPIOn and GPn fold onto it), a port
# letter and bit (PA0..PK15), or a port number and bit (P0.13; P1_02 is
# read as P1.02)
PIN_RE = re.compile(r"^(IO\d+|P[A-K]\d{1,2}|P\d\.\d{1,2})$")
# the row an MCU reset_states.yaml has none for is judged with: no straps,
# no reset pulls, no glitch table, no enable pin
NO_ROW = {"enable": [], "verified": False, "no_row": True}


def gpio_name(tok: str) -> str | None:
    """The canonical GPIO name of one pin-name token, or None."""
    tok = tok.strip().upper()
    # GPIO26_ADC0 (RP2040) is GPIO26, but a suffix that is another port
    # index makes it a SoC bank-and-bit ball name (i.MX GPIO1_IO03,
    # Rockchip GPIO0_A1), not a GPIO number: left unread
    if re.match(r"^(?:GPIO|GP)\d+_(?:IO\d|[A-D]\d)", tok):
        return None
    tok = re.sub(r"^(?:GPIO|GP)(\d+)(?:_.*)?$", r"IO\1", tok)
    tok = re.sub(r"^P(\d)[._](\d{1,2})$", r"P\1.\2", tok)
    tok = re.sub(r"^P([A-K])0(\d)$", r"P\1\2", tok)   # SAM's PA00 is PA0
    return tok if PIN_RE.match(tok) else None


def load_glitches(row: dict) -> list[dict]:
    out = []
    for g in row.get("glitch") or []:
        out.append({**g, "_pins": re.compile(g["pins"], re.I)})
    return out


def gpio_pins(board, mcu) -> dict[str, str]:
    """{pin number: canonical GPIO name} for the MCU's GPIOs: each pin by
    the first of its "/", "," or "-" separated names that is a GPIO name,
    after the row's aliases."""
    aliases = {k.upper(): v.upper() for k, v in
               (mcu["row"].get("aliases") or {}).items()}
    out = {}
    for pin, meta in board.pins[mcu["ref"]].items():
        name = None
        # the row's aliases first, on the "/" "," names check_straps reads
        # (USB_D- is a whole name), then a "-" suffix split off what's left
        for tok in re.split(r"[/,]", meta["name"]):
            tok = tok.strip().upper()
            if tok in aliases:
                name = gpio_name(aliases[tok])
            else:
                name = next(filter(None, (
                    gpio_name(aliases.get(t.strip(), t))
                    for t in tok.split("-"))), None)
            if name:
                out[pin] = name
                break
    return out


def reset_pulled(row: dict) -> dict:
    """{IO name: spec} of the pins the chip pulls from reset: check_straps'
    reset-pull set (straps with a pull, then reset_pulls)."""
    out = {}
    for key in ("straps", "reset_pulls"):
        for name, spec in (row.get(key) or {}).items():
            if spec.get("pull") in ("up", "down"):
                out.setdefault(name, spec)
    return out


def fet_source_volts(board, ref: str, gate_pin: str) -> float | None:
    """The rail on the FET's source pin (G1 pairs with S1 on a dual), or
    a BJT's emitter for its base."""
    gname = board.pins[ref][gate_pin]["name"]
    idx = re.sub(r"^(G|GATE|B|BASE)", "", gname)
    src = r"^(E|EMITTER)(\d*)$" if re.match(r"^(B|BASE)", gname) \
        else r"^(S|SOURCE)(\d*)$"
    for pin, meta in board.pins[ref].items():
        m = re.match(src, meta["name"])
        if m and m.group(2) == idx:
            return board.rail(board.net(ref, pin))
    return None


def load_kind(board, ref, rpin):
    meta = board.pins[ref][rpin]
    if cs.prefix(ref) == "Q" and re.match(r"^(G|GATE)\d?$", meta["name"]):
        return "gate"
    if cs.prefix(ref) == "Q" and re.match(r"^(B|BASE)\d?$", meta["name"]):
        return "base"
    if cs.prefix(ref) in cs.PASSIVE_PREFIXES + cs.CONNECTOR_PREFIXES \
            or ref in board.shorts or cs.prefix(ref) == "R":
        return None
    if cs.part_on(meta["name"], meta.get("bar", False), "high") is None:
        return None
    return "enable"


def on_levels(glitch: dict) -> set[str]:
    return {"low": {"low"}, "high": {"high"},
            "both": {"low", "high"}, "toggle": {"low", "high"}}[
        glitch["level"]]


def check_mcu(board, kb, mcu, bg) -> tuple[list, list]:
    viols, facts = [], []
    row = mcu["row"]
    vdd = row.get("vdd", cs.DEFAULT_VDD)
    ohm = row.get("pull_ohm", 45000)
    no_row = bool(row.get("no_row"))
    unverified = "" if row.get("verified", False) or no_row else \
        " (reset_states.yaml: unverified)"
    # no row: a pull of the chip's own on the pin isn't known, so a load
    # with no board pull may still be held off by it
    rowless = (" (MCU not matched to a reset_states.yaml row, so a reset "
               "pull of the chip's own on the pin isn't known)"
               if no_row else "")
    extra = {"no_row": True} if no_row else {}
    pulled = reset_pulled(row)
    names = gpio_pins(board, mcu)
    mpulls = {}
    for pin, name in names.items():
        spec = pulled.get(name)
        if spec:
            mpulls[(mcu["ref"], pin)] = (
                vdd if spec["pull"] == "up" else 0.0, spec.get("ohm", ohm),
                f"{mcu['ref']} {name} internal {spec['pull']}")
    res = cs.Resolver(board, kb, mcu, mcu_pulls=mpulls)
    glitches = load_glitches(row)
    for pin, name in sorted(names.items(), key=lambda kv: kv[0].zfill(4)):
        g = board.net(mcu["ref"], pin)
        if board.unconnected(g) or board.rail(g) is not None:
            continue
        glitch = next((x for x in glitches if x["_pins"].match(name)), None)
        head = f"{mcu['ref']} {name} (pin {pin}, {board.label(g)})"
        seen = set()
        for ref, rpin, gg in cs.near_nodes(board, g):
            if ref == mcu["ref"] or (ref, rpin) in seen:
                continue
            seen.add((ref, rpin))
            kind = load_kind(board, ref, rpin)
            if kind is None:
                continue
            meta = board.pins[ref][rpin]
            pos = cs.pad_pos(bg, ref, rpin)
            refs = sorted({mcu["ref"], ref})
            bjt = kind == "base"
            switch = "base" if bjt else "gate"
            what = (f"{ref} ({board.value(ref)}) {switch} on "
                    f"{board.label(gg)}" if kind in ("gate", "base") else
                    f"{ref} {meta['name']} ({board.value(ref)}) on "
                    f"{board.label(gg)}")
            if kind in ("gate", "base"):
                vs = fet_source_volts(board, ref, rpin)
                if vs is None:
                    continue
                vth = VBE_ON if bjt else \
                    cs.fet_vth(kb, board.value(ref)) or DEFAULT_VTH
                st = res.state(gg, "por", vdd=vdd, vil=cs.IO_VIL,
                               vih=cs.IO_VIH)
                on_level = "high" if vs <= 0 else "low"
                fact = {"mcu": mcu["ref"], "pin": pin, "name": name,
                        "load": ref, "kind": kind, "net": board.label(gg),
                        "source_v": vs, "por": st["text"]}
            else:
                st = res.state(gg, "por", skip={(ref, rpin)},
                               vdd=res.part_vdd(ref), vil=cs.IO_VIL,
                               vih=cs.IO_VIH)
                on_level = "high" if cs.part_on(
                    meta["name"], meta.get("bar", False), "high") else "low"
                fact = {"mcu": mcu["ref"], "pin": pin, "name": name,
                        "load": ref, "kind": "enable",
                        "part_pin": meta["name"], "net": board.label(gg),
                        "por": st["text"]}
            facts.append(fact)
            if glitch and on_level in on_levels(glitch):
                us = float(glitch.get("us") or 0)
                viols.append(checklib.violation(
                    SCRIPT, "error" if us >= GLITCH_ERROR_US else "warning",
                    pos, None, board.label(gg), refs,
                    f"{head} drives {what}, and the chip drives that pin "
                    f"during power-up ({glitch.get('why', glitch['level'])}),"
                    f" toward the level that turns it on: no pull holds it "
                    "off. Move the load to a pin with no power-up glitch"
                    f"{unverified}", SOURCE, kind="drive_glitch", pin=name,
                    part_pin=meta["name"], glitch=glitch["level"],
                    glitch_us=us))
            if st["state"] in ("toggling", "may_toggle", "firmware"):
                continue  # a clock or an expander on the net: check_straps'
            if name in pulled:
                continue  # a pin the chip pulls: check_straps' load_on_at_reset
            if kind in ("gate", "base"):
                rail = "its emitter rail" if bjt else "its source rail"
                to = rail if vs > 0 else "ground"
                if st["volts"] is None:
                    if st["unknown"]:
                        continue  # something else on the net may hold it
                    why = ("leakage and pickup can bias it on" if bjt else
                           "the FET can turn on from a touch or its drain's "
                           "dV/dt")
                    viols.append(checklib.violation(
                        SCRIPT, "warning" if bjt or no_row else "error",
                        pos, None, board.label(gg), refs,
                        f"{head} drives {what} with no pull on it, so the "
                        f"{switch} floats from power-on until firmware "
                        f"drives the pin ({why}): add a pull to {to} at the "
                        f"{switch}{rowless}", SOURCE, kind="gate_floating",
                        pin=name, **extra))
                    continue
                vgs = abs(st["volts"] - vs)
                if vgs < vth:
                    continue
                hard = vgs >= 0.9 * max(abs(vdd - vs), abs(vs))
                limit = (f"VBE {vth:g} V" if bjt else
                         f"its minimum VGS(th) {vth:g} V")
                viols.append(checklib.violation(
                    SCRIPT, "warning" if hard else "error", pos, None,
                    board.label(gg), refs,
                    f"{head} drives {what}, and with the pin undriven the "
                    f"{switch} sits at {st['text']}: {vgs:.2f} V from {rail}, "
                    f"at or above {limit}, so it conducts before firmware "
                    f"runs. Pull the {switch} to {to} unless the load is "
                    "meant to start on", SOURCE,
                    kind="gate_on_at_reset", pin=name,
                    volts=checklib.rnd(st["volts"], 3), vth_min=vth,
                    **extra))
                continue
            if st["state"] == "floating":
                if st["unknown"]:
                    continue
                viols.append(checklib.violation(
                    SCRIPT, "warning", pos, None, board.label(gg), refs,
                    f"{head} drives {what} with no pull on it, so the enable "
                    "floats from power-on until firmware drives the pin: add "
                    f"a pull to {'ground' if on_level == 'high' else 'its supply'}"
                    " (the off level) unless the part's datasheet gives the "
                    f"pin an internal one{rowless}", SOURCE,
                    kind="enable_floating", pin=name, part_pin=meta["name"],
                    load=ref, **extra))
            elif st["state"] == "undefined":
                viols.append(checklib.violation(
                    SCRIPT, "error", pos, None, board.label(gg), refs,
                    f"{head} drives {what}, and with the pin undriven the "
                    f"enable sits at {st['text']}: the part may be on or off "
                    "before firmware runs. Make the pulls agree on the off "
                    "level", SOURCE, kind="enable_undefined", pin=name,
                    part_pin=meta["name"],
                    volts=checklib.rnd(st["volts"], 3), **extra))
            elif st["state"] == on_level:
                viols.append(checklib.violation(
                    SCRIPT, "warning", pos, None, board.label(gg), refs,
                    f"{head} drives {what}, and with the pin undriven the "
                    f"enable reads {st['text']}: the part is on before "
                    "firmware runs. Pull it to the off level unless the "
                    "load is meant to start on", SOURCE,
                    kind="enable_on_at_reset", pin=name,
                    part_pin=meta["name"], **extra))
    return viols, facts


# ------------------------------------------- enables with unpowered drivers

# an enable pin's thresholds and input bias when no part data gives them
# (#1597): the low end of regulator and load-switch EN pins (VIL 0.4 V,
# VIH 1.2 V) and a 1 uA bias, which a pull drops across. Starting points:
# no reference table carries a part's enable bias or VIL yet.
EN_VIL = 0.4
EN_VIH = 1.2
EN_BIAS_UA = 1.0
_DRIVE_TYPES = ("output", "tri_state", "bidirectional", "open_collector",
                "open_emitter", "passive")


def _fitted(nl: dict) -> dict:
    """The netlist with its DNP parts and their pins left out."""
    comps = nl.get("components") or {}
    dnp = {r for r, c in comps.items() if c.get("dnp")}
    if not dnp:
        return nl
    return {**nl, "components": {r: c for r, c in comps.items()
                                 if r not in dnp},
            "nets": {n: [m for m in ms if m["ref"] not in dnp]
                     for n, ms in (nl.get("nets") or {}).items()}}


def _supplies(cb, d, ref) -> set:
    """The rails that power REF: a regulator's inputs, else its supply."""
    if ref in d.regs:
        return {g for r, _o, ins in d._pending if r == ref for g in ins}
    g, _why = cb.part_rail(d, ref, "")
    return {g} if g else set()


def _node(cb, d, net):
    """The nets 0R links and other zero-ohm parts join to NET."""
    b = d.b
    seen, todo = {net}, [net]
    while todo:
        n = todo.pop()
        for m in b.nets.get(n, []):
            r = m["ref"]
            tp = b.two_pin(r)
            if not tp:
                continue
            link = cb._ALIAS_RE.match(r) or (
                re.match(r"^R\d", r) and (cb._ohm(b.comps.get(r, {}))
                                          is not None)
                and cb._ohm(b.comps[r]) <= cb.ALIAS_OHM)
            if not link:
                continue
            far = next(i["net"] for p, i in tp if p != m["pin"])
            if far not in seen and far not in d.power \
                    and not cb._is_ground(far) and cb._live(far):
                seen.add(far)
                todo.append(far)
    return seen


def _read_node(cb, d, nets, skip, series=0.0):
    """(pulls, drivers, branches, why not judged) on a node: pulls
    [(group or 'gnd', ohm, ref)], drivers [(ref, func)], branches [(ref,
    ohm, far net)] through a series resistor to another signal net."""
    b = d.b
    pulls, drivers, branches = [], [], []
    for n in sorted(nets):
        for m in b.nets.get(n, []):
            r, pin = m["ref"], m["pin"]
            if (r, pin) in skip:
                continue
            tp = b.two_pin(r)
            func = cb._norm(m.get("pinfunction"))
            typ = cb._base_type(m.get("pintype"))
            if tp and next(i["net"] for p, i in tp if p != pin) in nets:
                continue  # a link or part inside the node (0R, JP, FB)
            if re.match(r"^(R|RN)\d", r) and tp:
                far = next(i["net"] for p, i in tp if p != pin)
                ohm = cb._ohm(b.comps.get(r, {}))
                if ohm is None:
                    return None, None, None, f"{r} has no value read"
                if cb._is_ground(far):
                    pulls.append(("gnd", ohm + series, r))
                elif far in d.power:
                    pulls.append((d.g(far), ohm + series, r))
                elif cb._live(far):
                    branches.append((r, ohm, far))
            elif re.match(r"^C\d", r) or not cb._live(n):
                continue
            elif cb._IC_RE.match(r):
                if cb._EN.match(func) or typ in ("input", "power_in",
                                                 "no_connect", "free"):
                    continue  # another part's input on the same net
                if typ in _DRIVE_TYPES or not typ:
                    drivers.append((r, func or pin))
            else:
                return None, None, None, (
                    f"{r} on {n} is a driver this check doesn't read")
    return pulls, drivers, branches, None


def _level(cb, d, on, pulls):
    """(volts, thevenin ohm) the pulls hold the pin at, with rails in ON
    live and the rest at 0 V; (None, None) with no pull; why not judged
    as a str."""
    if not pulls:
        return None, None
    gsum = isum = 0.0
    for g, ohm, r in pulls:
        if g == "gnd" or g not in on:
            v = 0.0
        else:
            v = d.volts(g)
            if v is None:
                return f"{r}'s rail {d.label(g)} has no voltage read", None
        ohm = max(ohm, 1e-3)
        gsum += 1 / ohm
        isum += v / ohm
    return isum / gsum, 1 / gsum


def _high_on(cb, name: str, bar: bool) -> bool:
    """Whether an enable pin NAME (bar stripped) is on when high: check_straps'
    reading where it names the pin, else an inhibit or shutdown name is on
    low, and a bar over the name flips it."""
    on = cs.part_on(name, bar, "high")
    if on is not None:
        return on
    return (not cb._EN_LOW.match(name)) != bar


def _judge(cb, d, part, on, pulls, off_low, ref):
    """An enable's level with rails in ON live: (rank, why, what, volts,
    supply volts), rank 0 when it sits at a level that is fine and 1 for a
    finding; or why it can't be read."""
    vdd = max((d.volts(g) or 0.0) for g in part & on) or None
    v, rth = _level(cb, d, on, pulls)
    if isinstance(v, str):
        return v
    if v is None:
        return 1, "floating", (f"no pull holds it, so it floats and {ref} "
                               "may switch on"), v, vdd
    if EN_VIL < v < EN_VIH:
        return 1, "undefined", (f"its pulls hold it at {v:.2f} V, between "
                                f"VIL {EN_VIL:g} V and VIH {EN_VIH:g} V"), \
            v, vdd
    if (v >= EN_VIH) == off_low:
        return 0, None, None, v, vdd  # at the on level: meant to start on
    drop = EN_BIAS_UA * 1e-6 * rth
    worst = v + drop if off_low else v - drop
    if (worst <= EN_VIL) if off_low else (worst >= EN_VIH):
        return 0, None, None, v, vdd
    lim = f"VIL {EN_VIL:g}" if off_low else f"VIH {EN_VIH:g}"
    return 1, "bias", (f"its pull ({rth / 1e3:.3g} kohm) sits at {v:.2f} V, "
                       f"and {EN_BIAS_UA:g} uA of pin bias moves it "
                       f"{drop:.2f} V, past {lim} V"), v, vdd


def check_enable_supply(netlist: Path, bg=None) -> tuple[list, list, list]:
    """enable_driver_unpowered (#1597): every IC enable pin whose drivers
    can all be unpowered while its own part is powered, read in that
    state. (violations, facts, not judged)."""
    import check_backfeed as cb  # noqa: PLC0415
    import netlist_audit as na  # noqa: PLC0415
    nl = _fitted(na.parse_netlist(netlist))
    volts = na._rail_volts({}, nl.get("nets") or {})
    b = cb.Board(nl, volts)
    d = cb.Domains(b)
    raws = {(m["ref"], m["pin"]): m.get("pinfunction") or ""
            for ms in (nl.get("nets") or {}).values() for m in ms}
    viols, facts, left = [], [], []
    for ref in sorted(b.pins):
        if not cb._IC_RE.match(ref):
            continue
        for pin, i in sorted(b.pins[ref].items()):
            func, net = i["func"], i["net"]
            if not cb._EN.match(func) or net in d.power \
                    or cb._is_ground(net) or not cb._live(net):
                continue
            head = f"{ref} {func} ({b.comps.get(ref, {}).get('value')}) on {net}"
            nets = _node(cb, d, net)
            pulls, drivers, branches, why = _read_node(
                cb, d, nets, {(ref, pin)})
            for r, ohm, far in branches or ():
                if why:
                    break
                fn = _node(cb, d, far)
                p2, d2, br2, why = _read_node(cb, d, fn, {(r, p) for p in
                                                          b.pins[r]}, ohm)
                if why is None and br2:
                    why = (f"{far}, behind {r}, leads on through "
                           f"{br2[0][0]}: deeper than one series resistor")
                if why is None:
                    pulls += p2
                    drivers += d2
            if not drivers and why is None:
                continue  # tied or pulled only: no driver to lose power
            if d.too_many:
                why = "too many independent power inputs to work out"
            part = _supplies(cb, d, ref)
            if why is None and not part:
                why = f"{ref}'s supply rail isn't read"
            drails = set()
            for dref, dfunc in drivers or ():
                if why:
                    break
                ds = _supplies(cb, d, dref)
                if not ds:
                    why = f"driver {dref} {dfunc}'s supply rail isn't read"
                drails |= ds
            gs = part | drails | {g for g, _o, _r in pulls or ()
                                  if g != "gnd"}
            if why is None and any(g in d.unknown for g in gs):
                why = "a rail on it has a source this check can't read"
            if why:
                left.append(f"{head}: {why}")
                continue
            if part & drails:
                continue  # a driver shares the part's supply
            states = [(a, on) for a, on in d.states
                      if part & on and not drails & on]
            if not states:
                continue  # its drivers are live whenever the part is
            raw = raws.get((ref, pin), func)
            name = cs.pin_name(raw, pin)
            high_on = _high_on(cb, name, "~{" in raw)
            off_low = bool(high_on)
            drv = ", ".join(f"{r} {f}" for r, f in drivers)
            worst = None  # (rank, finding fields, fact), the worst state
            for assign, on in states:
                got = _judge(cb, d, part, on, pulls, off_low, ref)
                if isinstance(got, str):
                    left.append(f"{head}: {got}")
                    worst = None
                    break
                rank, why, what, v, vdd = got
                fact = {"part": ref, "pin": name, "net": net,
                        "drivers": drv, "state": d.witness(assign),
                        "volts": checklib.rnd(v, 3) if v is not None
                        else None}
                if worst is None or rank > worst[0]:
                    worst = (rank, (why, what, vdd), fact)
            if worst is None:
                continue
            rank, (why, what, vdd), fact = worst
            facts.append(fact)
            if not rank:
                continue
            to = "ground" if off_low else f"{ref}'s own supply"
            viols.append(checklib.violation(
                SCRIPT, "error", cs.pad_pos(bg, ref, pin), None, net,
                sorted({ref} | {r for r, _f in drivers}),
                f"{head} is driven only by {drv}, unpowered while {ref}'s "
                f"supply is on ({fact['state']}): {what}. Pull it to {to} "
                "(the off level) with a resistor small enough that the "
                "pin's bias current can't lift it", SOURCE,
                kind="enable_driver_unpowered", part=ref, part_pin=name,
                why=why, volts=fact["volts"],
                off_level="low" if off_low else "high", supply_v=vdd))
    return viols, facts, left


def check(pcb: Path, netlist: Path | None = None, kb: dict | None = None):
    kb = cs.load_kb() if kb is None else kb
    netlist = netlist or cs.find_netlist(pcb)
    if netlist is None:
        return [], {"netlist": None, "mcus": [],
                    "nothing_to_judge": "no netlist beside the board"}
    bg = geom.load_board(pcb)
    board, _ = cs.netlist_board(netlist, bg)
    viols, loads, left = [], [], []
    mcus = cs.find_mcus(board, kb)
    unknown = cs.unknown_mcus(board, kb, known={m["ref"] for m in mcus})
    # an MCU with no row is judged too, on its GPIO names and board pulls
    rowless = [{"ref": r, "row": NO_ROW, "value": board.value(r)}
               for r in sorted(unknown)]
    judged = []
    for mcu in mcus + rowless:
        if mcu["row"].get("no_straps"):
            # a chip with no boot straps (a Nano's ATmega328): mcu_verdict
            # says "no straps". Its pins come up as inputs with no pull, the
            # floating-gate mode this check is for, so judging it here is
            # open (no_straps should mean no strap check only)
            continue
        if not gpio_pins(board, mcu):
            left.append(f"{mcu['ref']} ({mcu['value']}): no pin with a "
                        "GPIO name (IOn, GPIOn, PA0, P0.13), so nothing it "
                        "drives was read")
            continue
        v, f = check_mcu(board, kb, mcu, bg)
        viols += v
        loads += f
        judged.append(mcu["ref"])
    ev, efacts, eleft = check_enable_supply(netlist, bg)
    # an enable whose driver can be unpowered is the error; the same pin's
    # firmware-window warning says less
    hit = {(v["part"], v["part_pin"]) for v in ev}
    viols = [v for v in viols if v.get("kind") != "enable_floating"
             or (v.get("load"), v.get("part_pin")) not in hit] + ev
    seen = {"netlist": str(netlist), "mcus": [m["ref"] for m in mcus],
            "mcus_unknown": sorted(unknown),
            "mcus_judged_no_row": [r for r in judged if r in unknown],
            "loads": loads, "enables": efacts}
    left += eleft
    if left:
        seen["not_judged"] = left
    why = None if judged or efacts else cs.mcu_verdict(mcus, unknown)
    if why:
        seen["nothing_to_judge"] = why
    return viols, seen


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--netlist")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    nl = Path(args.netlist) if args.netlist else None
    if nl is not None and not nl.is_file():
        raise checklib.CheckError(f"netlist not found: {nl}")
    viols, seen = check(pcb, nl)
    return checklib.report(SCRIPT, pcb, viols, checked=[seen],
                           nothing_to_judge=seen.get("nothing_to_judge"),
                           not_judged=seen.get("not_judged")), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
