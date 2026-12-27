"""netlist_age.py - verify_all's rule for a .net beside the board that no
longer matches it.

The netlist checks (straps, USB, backfeed and the rest) read the .net beside
the board when there is one. If the schematic and the board moved on after it
was exported, they judge wiring the board no longer has and say nothing:
hc-power's .net was older than two nets of its power stage, and its
schematic and board agreed with each other.

Compared: which pins sit together, never the names of the nets, so a renamed
net is quiet. Only pins the netlist lists and the board has a pad for count;
a pad with no net on the board is a pin on its own. A part with pads on two
or more nets that the netlist doesn't list counts too.
"""
from __future__ import annotations

import checklib


def _split(groups, other):
    """[(pin, the pin it is parted from)]: pins that share a group in
    `groups` and not in `other`. The biggest part of a group is taken as its
    home, so one moved pin is one hit."""
    out = []
    for pins in groups:
        parts = {}
        for p in sorted(pins):
            parts.setdefault(other[p], []).append(p)
        if len(parts) > 1:
            home, *rest = sorted(parts.values(), key=lambda x: (-len(x), x))
            out += [(p, home[0]) for part in rest for p in part]
    return out


def _groups(of):
    by = {}
    for pin, net in of.items():
        by.setdefault(net, set()).add(pin)
    return by.values()


def compare(parsed, pads):
    """{"apart": pins the netlist joins and the board doesn't, "joined": pins
    the board joins and the netlist doesn't, "parts": refs the netlist
    lacks}, or None when the board has no nets to compare."""
    listed = {(n["ref"], str(n["pin"])): name
              for name, nodes in parsed["nets"].items() for n in nodes}
    board, nets_of = {}, {}
    for p in pads:
        if p.ref and p.number:
            board.setdefault((p.ref, str(p.number)), set()).add(p.net or None)
        if p.ref and p.net and not p.net.startswith("unconnected-("):
            nets_of.setdefault(p.ref, set()).add(p.net)
    # one pin whose pads are on two nets is another check's fault
    here = {pin: next(iter(nets)) or ("", pin)
            for pin, nets in board.items() if len(nets) == 1 and pin in listed}
    if not any(isinstance(n, str) for n in here.values()):
        return None
    there = {pin: listed[pin] for pin in here}
    return {"apart": _split(_groups(there), here),
            "joined": _split(_groups(here), there),
            "parts": sorted(r for r, nets in nets_of.items()
                            if len(nets) > 1 and r not in parsed["components"])}


def finding(path, parsed, pads):
    """The netlist_stale warning, or None when the two agree."""
    hit = compare(parsed, pads)
    if not hit or not any(hit.values()):
        return None

    def pin(p):
        return f"{p[0]}.{p[1]}"

    items = [f"{pin(a)} is on the net of {pin(b)} in {path.name}, not on "
             "the board" for a, b in hit["apart"]]
    items += [f"{pin(a)} is on the net of {pin(b)} on the board, not in "
              f"{path.name}" for a, b in hit["joined"]]
    items += [f"{r} is on the board, not in {path.name}"
              for r in hit["parts"]]
    refs = sorted({a[0] for a, _ in hit["apart"] + hit["joined"]}
                  | set(hit["parts"]))
    more = f", and {len(items) - 3} more" if len(items) > 3 else ""
    return checklib.violation(
        "verify_all", "warning", None, None, None, refs,
        f"{path.name} doesn't match the board: {'; '.join(items[:3])}{more}. "
        "The netlist checks read that file, so they judged old wiring. "
        "Export it again (kicad-cli sch export netlist) and rerun; if it "
        "still differs, the board is behind its schematic",
        "verify_all", kind="netlist_stale", netlist=str(path),
        items=[{"msg": m, "pos": None} for m in items])
