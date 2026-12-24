"""Whether a person can reach an MCU's boot-select pin and its reset pin on
the finished board, for check_straps.py (#1633).

boot_entry_unreachable  the pin the ROM bootloader is entered by (GPIO0 or
                        GPIO9 on an ESP32, BOOT0 on an STM32, the flash
                        chip select on an RP2040) reaches no switch, jumper,
                        connector, test point or auto-reset transistor, and
                        no debug port that loads the chip without it is
                        reachable either.
reset_unreachable       none of the chip's reset or enable pins reaches one.

A pin reaches a part on its own net, or one series resistor or diode away.
The search stops at a supply or ground, so a pull-up's rail isn't a way in.
It goes on through a transistor to a USB-UART's DTR or RTS, through a
capacitor to the same (an Arduino's reset), and through a reset supervisor
to its manual-reset input. Another MCU on the pin counts: it can hold it.

Which pins: `way_in` in reference/reset_states.yaml. A family with none is
in the facts as not_judged; `way_in: onboard` is a module with the buttons
or the USB socket on it.
"""
import re

import checklib

SCRIPT = "check_straps"
SOURCE = SCRIPT
SWITCH = re.compile(r"^(SW|S|BTN|PB|KEY|DIP)\d", re.I)
JUMPER = re.compile(r"^(JP|SJ|SB)\d", re.I)
PLUG = re.compile(r"^(J|P|CN|CON|X)\d", re.I)
TEST = re.compile(r"^TP\d", re.I)
CLOCK = re.compile(r"\d ?[MK]HZ|oscillator|crystal|resonator|xtal", re.I)
# a switch, jumper, plug or test point by its value, symbol or footprint,
# whatever its ref says ("boot1" is a button on one board)
NAMED = (
    ("switch", re.compile(r"(^|[:_\s-])(SW_|SW$|Push_?Button|Button|Switch:"
                          r"|TactSwitch|Tactile)", re.I)),
    ("jumper", re.compile(r"(^|:)(Solder)?Jumper", re.I)),
    ("test point", re.compile(r"Test_?Point", re.I)),
    ("connector", re.compile(r"(^|:)(Conn_|PinHeader|PinSocket|Tag-?Connect)"
                             r"|^Connector", re.I)))
IC = re.compile(r"^(U|IC|M|MOD|A|MCU|CPU)\d", re.I)
SUPPLY_PIN = re.compile(r"^(V(CC|DD|BAT|IN|OUT|SS|EE|BUS|REF)\w*|A?GND\w*"
                        r"|3V3|3\.3V|5V|EP|PAD|EPAD)$", re.I)
SUPPLY_NET = re.compile(r"^(\+|V(CC|DD|BAT|SS|EE|IN|SYS)|[AD]?GND)", re.I)
MODEM = re.compile(r"(^|[^A-Z])N?(DTR|RTS)(?![A-Z])", re.I)
MANUAL_RESET = re.compile(r"^N?(MR|MRST|RSTI|RSTIN|RESIN|RESETIN)[BN]?$",
                          re.I)


def names_of(board, ref: str) -> list[str]:
    comp = board.comps.get(ref) or {}
    return [comp.get(k) or "" for k in ("value", "lib_id", "footprint")]


def supply(board, g: str) -> bool:
    """A rail or a ground: reaching it is not reaching the pin."""
    if board.rail(g) is not None:
        return True
    if any(SUPPLY_NET.match(n.rsplit("/", 1)[-1])
           for n in board.names.get(g, [])):
        return True
    return any(IC.match(r) and SUPPLY_PIN.match(board.pins[r][p]["name"])
               for r, p in board.nodes.get(g, []))


def handle(board, ref: str) -> str | None:
    """What a person or a cable can take hold of, or None."""
    names = names_of(board, ref)
    if any(CLOCK.search(n) for n in names):
        return None     # X1, an oscillator
    for what, rx in (("switch", SWITCH), ("jumper", JUMPER),
                     ("test point", TEST), ("connector", PLUG)):
        if rx.match(ref):
            return what
    if IC.match(ref):
        return None     # an analog switch's symbol sits in a Switch library
    return next((what for what, rx in NAMED
                 if any(rx.search(n) for n in names)), None)


def others(board, ref: str, g: str) -> list[str]:
    """The nets of a part's other pins."""
    return sorted({board.net(ref, p) for p in board.pins[ref]} - {g})


def beside(board, g: str, kinds: str) -> list[str]:
    """The nets one two-pin part of these ref prefixes away, supplies out."""
    rx = re.compile(rf"^({kinds})\d", re.I)
    out = []
    for ref, _ in board.nodes.get(g, []):
        if rx.match(ref) and len(board.pins[ref]) == 2:
            out += [n for n in others(board, ref, g) if not supply(board, n)]
    return out


def modem(board, g: str) -> str | None:
    """The DTR or RTS line on this net or one resistor on, by the name of
    the net or of a chip's pin."""
    if supply(board, g):
        return None
    for n in [g] + beside(board, g, "R"):
        for name in board.names.get(n, []):
            if MODEM.search(name.rsplit("/", 1)[-1]):
                return name
        for ref, pin in board.nodes.get(n, []):
            if MODEM.search(board.pins[ref][pin]["name"]):
                return f"{ref} {board.pins[ref][pin]['name']}"
    return None


def reach(board, mcu_ref: str, pin: str, hosts=()) -> str | None:
    """What reaches this MCU pin from outside, in words, or None."""
    g = board.net(mcu_ref, pin)
    if supply(board, g):
        return None
    nets = [g] + beside(board, g, "R|D")
    for n in nets:
        for ref, _ in sorted(board.nodes.get(n, [])):
            what = handle(board, ref) if ref != mcu_ref else None
            if what:
                return f"{what} {ref}"
            if ref in hosts and ref != mcu_ref:
                return f"the other MCU {ref}"
        line = modem(board, n)
        if line:
            return line
    for n in nets:
        for ref, p in sorted(board.nodes.get(n, [])):
            if ref == mcu_ref:
                continue
            if re.match(r"^Q\d", ref, re.I):
                for o in others(board, ref, n):
                    line = modem(board, o)
                    if line:
                        return f"{ref} from {line}"
                    if supply(board, o):
                        continue
                    for far in [o] + beside(board, o, "R"):
                        for r, _ in sorted(board.nodes.get(far, [])):
                            what = handle(board, r)
                            if what:
                                return f"{ref} from {what} {r}"
            elif IC.match(ref):
                for q, meta in sorted(board.pins[ref].items()):
                    if q == p or not MANUAL_RESET.match(meta["name"]):
                        continue
                    mr = board.net(ref, q)
                    if supply(board, mr):
                        continue
                    for far in [mr] + beside(board, mr, "R|D"):
                        for r, _ in sorted(board.nodes.get(far, [])):
                            what = handle(board, r)
                            if what:
                                return f"{ref} {meta['name']} from {what} {r}"
    for n in beside(board, g, "C"):
        line = modem(board, n)
        if line:
            return line
    return None


def check(board, mcu: dict, pins: dict, bg, pad_pos, hosts=()) -> tuple:
    """(violations, facts) for one MCU; `pins` is mcu_pins' map."""
    row, ref = mcu["row"], mcu["ref"]
    spec = row.get("way_in")
    if spec == "onboard":
        return [], [{"mcu": ref, "onboard": True}]
    if not spec:
        return [], [{"mcu": ref, "name": "boot and reset pins", "not_judged":
                     f"reset_states.yaml's {row['family']} row has no way_in"}]
    viols, facts = [], []

    def finding(kind: str, pin: str, text: str):
        g = board.net(ref, pin)
        viols.append(checklib.violation(
            SCRIPT, "warning", pad_pos(bg, ref, pin), None, board.label(g),
            [ref], text, SOURCE, kind=kind, pin=pin))

    reset = [(n, pins[n]) for n in spec["reset"] if n in pins]
    held = [reach(board, ref, p, hosts) for _, p in reset]
    if reset:
        by = next((h for h in held if h), None)
        facts.append({"mcu": ref, "name": reset[0][0], "by": by})
        if by is None:
            name, pin = reset[0]
            finding("reset_unreachable", pin,
                    f"{ref} {name} (pin {pin}, "
                    f"{board.label(board.net(ref, pin))}) reaches no switch, "
                    "connector, test point or auto-reset circuit, so on the "
                    "bench only cutting the power resets the chip"
                    + (", and a debugger can't connect under reset once "
                       "firmware has taken the debug pins" if spec.get("debug")
                       else "") + ": bring it to a button, a header pin or a "
                    "test point")
    name = spec.get("boot")
    pin = pins.get(name) if name else None
    if pin is None:
        return viols, facts
    by = reach(board, ref, pin, hosts)
    port = spec.get("debug") or []
    if by is None and port and all(
            n in pins and reach(board, ref, pins[n], hosts) for n in port):
        by = f"the debug port ({' and '.join(port)})"
    facts.append({"mcu": ref, "name": name, "by": by})
    if by is None:
        usb = spec.get("usb") or []
        on_usb = usb and all(n in pins and reach(board, ref, pins[n], hosts)
                             for n in usb)
        finding("boot_entry_unreachable", pin,
                f"{ref} {name} (pin {pin}, "
                f"{board.label(board.net(ref, pin))}) reaches no switch, "
                "jumper, connector, test point or auto-reset circuit"
                + (f", nor do its debug pins {' and '.join(port)}"
                   if port else "")
                + (", so once firmware that stops the chip's own USB is on "
                   "it, nothing can load another" if on_usb else
                   ", so the bootloader can't be entered and a board with "
                   "bad firmware on it can't be loaded again")
                + ": bring it to a button, a header pin or a test point")
    return viols, facts
