"""usb_entry.py - what a USB socket says about a board's power inputs.

A board that takes its power from a USB socket often carries a 2-pin header
or terminal on the same VBUS net. That is where the power leaves the board (a
PD trigger's output, a tap for a fan), so the checks that plug a supply into
every 2-pin power connector, both ways round, leave it alone. It is an input
when it looks like one (a barrel jack, a battery) or when constraints.json
names it: {"hotplug": {"inputs": ["J2"]}}.

A USB-C socket is plugged in at 5 V whatever contract follows: the charger
gives VBUS 5 V once it sees the sink's CC pull-downs, and only a contract
raises it (Microchip AN1953, sections on VBUS and power delivery; the ramp to
the contract is lib/pdsource.py's).

Parts are check_ratings' board items: {"ref", "value", "footprint",
"pads": {pad: net}, "fns": {pad: pin function, or a list of them}}.
"""
from __future__ import annotations

import re

from checklib import CheckError
from pdsource import SAFE5V

CONN_RE = re.compile(r"^(?:J|USB|CN|P|CON|X)\d")
LINK_RE = re.compile(r"^(?:F|FU|FB)\d")       # carries the supply on
USB_C_RE = re.compile(r"(?:USB|TYPE)[-_ ]?C(?![A-Za-z])", re.I)
USB_A_RE = re.compile(r"(?:USB|TYPE)[-_ ]?A(?![A-Za-z])", re.I)
CC_RE = re.compile(r"CC[12]?$")
# a 2-pin part that takes power in whatever else is on its net
SUPPLY_RE = re.compile(r"barrel|jack|\bDC[-_ ]?0\d\d|batt|18650|LIPO", re.I)


def _text(b: dict) -> str:
    return f"{b.get('value') or ''} {b.get('footprint') or ''}"


def _nets(b: dict, want) -> set[str]:
    """The nets on pads with a pin function `want` accepts."""
    out = set()
    for pad, fn in (b.get("fns") or {}).items():
        fns = [fn] if isinstance(fn, str) else fn or []
        if pad in b["pads"] and any(want(f) for f in fns):
            out.add(b["pads"][pad])
    return out


def _host(b: dict, board: list[dict], volts: dict, is_ground) -> bool:
    """A socket the board powers: a USB-A receptacle, or a CC pin with a
    resistor up to a rail and none down to ground."""
    if USB_A_RE.search(_text(b)):
        return True
    cc = _nets(b, CC_RE.match)
    far = [n for r in board if re.match(r"R\d", r["ref"])
           and set(r["pads"].values()) & cc
           for n in set(r["pads"].values()) - cc]
    return any((volts.get(n) or 0) > 0 for n in far) and \
        not any(is_ground(n) for n in far)


def sockets(board: list[dict], volts: dict, is_ground
            ) -> dict[str, list[dict]]:
    """{VBUS net: [{ref, usb_c}]} of the USB sockets that feed the board;
    volts: {net: V} of its rails."""
    out: dict[str, list[dict]] = {}
    for b in board:
        if not CONN_RE.match(b["ref"]):
            continue
        for net in _nets(b, lambda f: f.startswith("VBUS")):
            if not _host(b, board, volts, is_ground):
                out.setdefault(net, []).append({
                    "ref": b["ref"], "usb_c": bool(
                        USB_C_RE.search(_text(b)) or _nets(b, CC_RE.match))})
    return out


def declared_inputs(cons: dict | None, refs=None) -> set[str]:
    """constraints hotplug.inputs: connectors a supply is plugged into; one
    that is not among `refs`, when given, is an error."""
    v = ((cons or {}).get("hotplug") or {}).get("inputs")
    v = [] if v is None else v
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise CheckError("constraints hotplug.inputs: a list of connector "
                         "references wanted")
    gone = sorted(set(v) - set(v if refs is None else refs))
    if gone:
        raise CheckError("constraints hotplug.inputs: no such part on the "
                         f"board: {', '.join(gone)}")
    return set(v)


def is_supply(b: dict, declared: set[str]) -> bool:
    """A connector a supply is plugged into, whatever else feeds its net: one
    hotplug.inputs names, a battery or a jack."""
    return b["ref"] in declared or b["ref"].startswith("BT") \
        or bool(SUPPLY_RE.search(_text(b)))


def past_fuses(feeds: dict[str, list[dict]], board: list[dict]
               ) -> dict[str, list[dict]]:
    """`feeds` with the nets a fuse or a bead away: the socket feeds those
    too, so a header behind the fuse is an output like one before it."""
    out = dict(feeds)
    links = [set(b["pads"].values()) for b in board if LINK_RE.match(b["ref"])]
    todo = list(feeds)
    while todo:
        net = todo.pop()
        for far in (n for x in links if len(x) == 2 and net in x
                    for n in x - {net} - set(out)):
            out[far] = out[net]
            todo.append(far)
    return out


def output_of(b: dict, net: str, feeds: dict[str, list[dict]],
              declared: set[str]) -> str | None:
    """Why the connector `b` on `net` is an output, else None."""
    usb = [s["ref"] for s in feeds.get(net) or []]
    if not usb or b["ref"] in usb or is_supply(b, declared):
        return None
    return (f"USB socket {', '.join(usb)} feeds {net} (name it in "
            "constraints hotplug.inputs if a supply is plugged in here)")


def attach_v(net: str, board: list[dict], feeds: dict[str, list[dict]],
             others=()) -> float | None:
    """The volts a plug-in puts on `net` when only USB-C sockets take power
    in there; None when something else can bring more: `others` (connector
    references), a jack or battery on the net, another kind of USB socket."""
    here = feeds.get(net) or []
    more = set(others) | {
        b["ref"] for b in board if net in b["pads"].values()
        and (b["ref"].startswith("BT") or CONN_RE.match(b["ref"])
             and SUPPLY_RE.search(_text(b)))}
    if not here or not all(s["usb_c"] for s in here) \
            or more - {s["ref"] for s in here}:
        return None
    return SAFE5V
