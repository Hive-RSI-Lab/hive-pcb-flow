"""vbus_bulk.py - netlist_audit's rule for the capacitance a USB device
hangs straight on VBUS.

USB 2.0 7.2.4.1 (reference/interfaces/usb-fs.md) lets a device put at most
10 uF across VBUS when it is plugged in; more needs its inrush limited.
Without that the host's port droops or trips as the capacitors fill.

Summed: the capacitors to ground on a USB device connector's VBUS net and on
the nets behind its fuse, bead, inductor, small resistor or diode, which all
let the inrush through. A load switch, a FET or a regulator ends the walk.
A connector is a device's when it is type B, mini or micro, a plug, or type
C with a pull-down on CC. A type-A receptacle and a type-C port with
pull-ups give power, and a port with a USB PD controller has its own rules,
so none of them are judged; neither is a net another connector also feeds.

A nominal 10 uF part with its small bypass capacitors is over the figure
only on paper (a ceramic loses capacitance at 5 V), so the finding starts at
GRACE above it, and it is a warning.
"""
from __future__ import annotations

import re

LIMIT_F = 10e-6  # USB 2.0 7.2.4.1
GRACE = 1.2
_CONN = re.compile(r"^(J|P|CN|X|CON|USB)\d", re.I)
_VBUS = re.compile(r"^\+?(USB_?)?VBUS(_?[AB]?\d*)?$", re.I)
_CC = re.compile(r"^(USB_?)?CC[12]?$", re.I)
_USB = re.compile(r"USB|TYPE[-_ ]?C", re.I)
_DEVICE = re.compile(r"MICRO|MINI|USB[ _\-\d.]*(TYPE[ _-]?)?B(?![A-Z])|"
                     r"PLUG", re.I)
_THROUGH = re.compile(r"^(F|FB|L|D|R|JP|SB|NT)\d", re.I)
_ANODE = re.compile(r"^(A|ANODE)\d?$", re.I)
_PD = re.compile(r"(?<!\w)(STUSB|FUSB30|TPS2575|TPS2577|TPS6598|TPS2573|CYPD|"
                 r"HUSB2|CH22[14]|IP27|AP3377|RT17[12]\d|TCPP0|PTN5110|"
                 r"MAX7795\d|BQ2589|BQ2579|FUSB302)", re.I)


def findings(nets, comps, comp_pins, h):
    """Yield a hit per connector, then {"checked": device ports summed}."""
    checked = 0

    def text(ref):
        c = comps.get(ref) or {}
        lib = c.get("libsource") or ("", "")
        return " ".join(str(x) for x in (c.get("value"), c.get("mpn"),
                                         lib[1], c.get("footprint")) if x)

    def fitted(net):
        return [m for m in nets[net] if not m["ref"].startswith("#")
                and not (comps.get(m["ref"]) or {}).get("dnp")]

    pd = any(_PD.search(text(r)) for r in comps)
    for conn in sorted(comps):
        if pd or not _CONN.match(conn) or not _USB.search(text(conn)) \
                or comps[conn].get("dnp"):
            continue
        vbus = {n for n in comp_pins.get(conn, {}).values()
                if any(m["ref"] == conn and _VBUS.match(
                    m.get("pinfunction") or "") for m in nets[n])}
        if len(vbus) != 1 or not _device(conn, text(conn), nets, comp_pins,
                                         h):
            continue
        start = vbus.pop()
        if h["is_ground"](start) or start.startswith("unconnected-"):
            continue
        seen, todo, caps, fed, unread = {start}, [start], [], False, []
        while todo:
            net = todo.pop()
            for m in fitted(net):
                ref = m["ref"]
                far = set(comp_pins.get(ref, {}).values()) - {net}
                if ref != conn and _CONN.match(ref) \
                        and not re.match(r"TP\d", ref):
                    fed = True
                elif h["part_kind"](ref) == "C":
                    val = h["farads"](ref)
                    if any(h["is_ground"](n) for n in far):
                        if val is None:
                            unread.append(ref)
                        else:
                            caps.append((val, ref))
                elif len(far) == 1 and _THROUGH.match(ref):
                    nxt = next(iter(far))
                    if h["is_ground"](nxt) or nxt in seen:
                        continue
                    if re.match(r"D\d", ref, re.I) and not _ANODE.match(
                            m.get("pinfunction") or ""):
                        continue
                    if re.match(r"R\d", ref, re.I) and not (
                            h["ohms"](ref) is not None
                            and h["ohms"](ref) <= 1):
                        continue
                    if re.match(r"L\d", ref, re.I) and any(
                            re.match(r"(U|IC)\d", x["ref"], re.I)
                            and (x.get("pintype") or "").split("+")[0]
                            != "power_in" for x in fitted(nxt)):
                        continue  # a boost's switch node
                    seen.add(nxt)
                    todo.append(nxt)
        if fed:
            continue
        checked += 1
        caps = sorted(set(caps), key=lambda c: (-c[0], c[1]))
        total = sum(v for v, _ in caps)
        if total > LIMIT_F * GRACE:
            yield {"kind": "vbus_bulk_cap", "conn": conn, "net": start,
                   "caps": caps, "total_f": total, "unread": sorted(unread),
                   "nets": sorted(seen)}
    yield {"checked": checked}


def _device(conn, text, nets, comp_pins, h):
    """Does this connector take VBUS in?"""
    down = up = False
    for net in set(comp_pins.get(conn, {}).values()):
        if not any(m["ref"] == conn and _CC.match(m.get("pinfunction") or "")
                   for m in nets[net]):
            continue
        for m in nets[net]:
            if h["part_kind"](m["ref"]) != "R":
                continue
            for far in set(comp_pins.get(m["ref"], {}).values()) - {net}:
                if h["is_ground"](far):
                    down = True
                elif h["supply"](far):
                    up = True
    if down or up:
        return down and not up
    return bool(_DEVICE.search(text)) and not re.search(
        r"TYPE[-_ ]?C|USB[-_ ]?C", text, re.I)
