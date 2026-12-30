"""switch_pads.py - netlist_audit's rule for the pads of a 4-pad push switch.

A tactile switch has four pads and two terminals: two pads are joined inside
it. Which two is in the datasheet's contact diagram, and nothing in a netlist
shows it. With the pairs taken the wrong way round the two nets are joined for
good: a reset button that holds the board in reset.

reference/switch_pairs.yaml gives the pairs of the switches somebody has
looked up. A switch with a row is judged:
  split    one terminal's pads are on two different nets, so the switch joins
           them with nobody pressing it
  dead     both terminals are on one net, or only one is wired
A switch with no row, wired to two nets, gives `unverified`, once per part.

Pads wired to nothing are fine: the four pads give two chances to reach each
terminal. A symbol with two pins (SW_Push on a footprint whose pads are
numbered 1 1 2 2) has its pairs in the footprint and isn't judged here. A pin
named as a shield or mounting tab isn't a contact.
"""
from __future__ import annotations

import re
from pathlib import Path

SWITCH_PAIRS = Path(__file__).resolve().parents[2] / "reference" / \
    "switch_pairs.yaml"
_REF = re.compile(r"^(SW|S|BTN|KEY|PB|K)\d", re.I)
_PUSH = re.compile(r"TACT|PUSH|MOMENTARY|BUTTON|SW[-_]SMD_4P|TS-?\d{3,4}|"
                   r"SKR[A-Z]|SKQG|PTS\d{3}|B3[FSU]-|EVQ|KMR\d|TL33\d\d",
                   re.I)
_NOT_PUSH = re.compile(r"ENCODER|EC1[12]|SLIDE|TOGGLE|ROCKER|DIP|ROTARY|DPDT|"
                       r"DPST|SPDT|JOYSTICK|5[-_ ]?WAY|RELAY|[-_ ]LED", re.I)
_TAB = re.compile(r"^(SH|SHIELD|MP|MNT|TAB|GND|G|EP|CASE)\d*$", re.I)


def load(path=SWITCH_PAIRS):
    import yaml  # noqa: PLC0415
    return yaml.safe_load(Path(path).read_text("utf-8"))["switches"]


def text(comp):
    lib = comp.get("libsource") or ("", "")
    return " ".join(str(x) for x in (comp.get("value"), comp.get("mpn"),
                                     lib[1], comp.get("libdesc"),
                                     comp.get("footprint")) if x)


def stays_closed(ref, *names):
    """Whether switch `ref` holds the position it is put in, going by the
    names of its symbol, footprint and value: any switch but a push button.
    A name that doesn't say counts as one that holds."""
    # library names are dropped: stock footprints live in Button_Switch_*
    desc = " ".join(str(n or "").split(":")[-1] for n in names)
    return bool(re.match(r"^SW?\d", ref, re.I)) and (
        bool(_NOT_PUSH.search(desc)) or not _PUSH.search(desc))


def row_for(comp, rows):
    names = [comp.get("value"), comp.get("mpn"),
             (comp.get("libsource") or ("", ""))[1]]
    fp = str(comp.get("footprint") or "").split(":")[-1]
    for r in rows:
        if any(n and re.search(r["match"], str(n), re.I) for n in names) \
                and re.search(r["footprint"], fp, re.I):
            return r
    return None


def findings(nets, comps, comp_pins, rows):
    """Yield a hit per fault, then {"checked": switches with a row}."""
    checked, unknown = 0, {}
    for ref in sorted(comps):
        comp, desc = comps[ref], text(comps[ref])
        if not _REF.match(ref) or comp.get("dnp") or _NOT_PUSH.search(desc) \
                or not _PUSH.search(desc):
            continue
        names = {m["pin"]: m.get("pinfunction") or ""
                 for n in set(comp_pins.get(ref, {}).values())
                 for m in nets.get(n, []) if m["ref"] == ref}
        pads = {p: n for p, n in comp_pins.get(ref, {}).items()
                if not _TAB.match(names.get(p, "")) and not _TAB.match(p)}
        if len(pads) != 4:
            continue
        wired = {p: n for p, n in pads.items()
                 if not n.startswith("unconnected-")
                 and any(m["ref"] != ref for m in nets.get(n, []))}
        row = row_for(comp, rows)
        if row is None or not all(p in pads for t in row["terminals"]
                                  for p in t):
            if len(set(wired.values())) == 2:
                unknown.setdefault(str(comp.get("mpn") or (
                    comp.get("libsource") or ("", ""))[1]
                    or comp.get("value")), []).append(ref)
            continue
        checked += 1
        ends = []
        for pair in row["terminals"]:
            on = {wired[p]: p for p in pair if p in wired}
            if len(on) > 1:
                yield {"kind": "split", "ref": ref, "row": row,
                       "net": sorted(on)[0], "nets": sorted(on),
                       "pins": sorted(on.values())}
            ends.append(set(on))
        if not wired or any(len(e) > 1 for e in ends):
            continue
        if not all(ends) or ends[0] == ends[1]:
            yield {"kind": "dead", "ref": ref, "row": row,
                   "net": sorted(set(wired.values()))[0],
                   "nets": sorted(set(wired.values())),
                   "pins": sorted(wired), "open": not all(ends)}
    for part, refs in sorted(unknown.items()):
        yield {"kind": "unverified", "part": part, "refs": refs,
               "net": sorted(n for n in comp_pins[refs[0]].values()
                             if not n.startswith("unconnected-"))[0]}
    yield {"checked": checked}


def message(hit, comps):
    if hit["kind"] == "unverified":
        return (f"{', '.join(hit['refs'])} ({hit['part']}): two of this "
                f"switch's four pads are joined inside it, and nothing here "
                f"says which two. Wired wrong, the button is pressed for "
                f"good. Look at the contact diagram in the datasheet, then "
                f"add the pairs to reference/switch_pairs.yaml")
    ref, row = hit["ref"], hit["row"]
    head = f"{ref} ({comps[ref].get('value')}): "
    src = " ".join(row["source"].split())
    pairs = " and ".join("+".join(t) for t in row["terminals"])
    if hit["kind"] == "split":
        return (f"{head}pads {' and '.join(hit['pins'])} are joined inside "
                f"the switch, and they are on two nets, "
                f"{' and '.join(repr(n) for n in hit['nets'])}. The switch "
                f"joins those nets with nobody pressing it. Its terminals "
                f"are pads {pairs} [{src}]")
    what = ("only one of its two terminals is wired" if hit["open"] else
            f"both terminals are on '{hit['net']}'")
    return (f"{head}{what}, so pressing it does nothing. Its terminals are "
            f"pads {pairs} [{src}]")
