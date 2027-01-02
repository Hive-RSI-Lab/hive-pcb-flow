"""pad_chain.py - a supply that leaves the board only through a small part's pad.

A track that ends on a capacitor's pad, and another that starts there and runs
on to a connector, make one net. The pad is the only thing between them. When
that part cracks, lifts, or is taken off to be changed, everything behind the
connector loses its supply, while the board itself looks fine.

`supply_through_pad` (warning, one per net and the connectors it cuts off): on a
supply net, without one soldered pad of a two-pad capacitor or resistor the net's
copper falls in two, with a connector on one side, something other than one lone
chip on each side, and broad copper (a pour of POUR_MM2, or a track of WIDE_MM)
meeting the pad on both.

Left alone:

- a chip behind its own capacitor, or a regulator that feeds the board through
  its output capacitor: the chip makers draw the capacitor first;
- thinner tracks from pad to pad: that is how most boards feed small parts. They
  are listed in the facts, as `thin`;
- two tracks or pours that touch each other under the pad;
- a connector that has the net on the other side too;
- a resistor of SHUNT_OHM or less (a shunt, a 0 ohm link), whose pad is where the
  current goes in, and a resistor whose value can't be read;
- a pad over PAD_MAX_MM2, as on a bulk capacitor;
- ground, which has its own checks (check_current's necks, dfm_net_open).

A net with an unfilled zone isn't judged, and is named in `not_judged`.

dfm_check.py runs it as the `pad_chain` family. Millimetres, board frame.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1]
for _p in (_SCRIPTS, _SCRIPTS / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import check_current  # noqa: E402
import check_testpoints  # noqa: E402
import checklib  # noqa: E402
import geom  # noqa: E402

CHECK = "dfm"
SOURCE = "check.dfm"
KINDS = ("supply_through_pad",)
PAD_MAX_MM2 = 3.0       # a 1206's pad is about 2, a 1210's about 3.1
SHUNT_OHM = 1.0
POUR_MM2 = 4.0          # a smaller fill is a teardrop or a scrap
WIDE_MM = 0.5           # a track from here on is drawn to carry a supply
_SMALL = re.compile(r"^(C|R)\d")
_CONN = re.compile(r"^(J|P|CN|CON|X|K|TB|H)\d")
_USER = re.compile(r"^(J|P|CN|CON|X|K|TB|H|U|IC|Q|L|D|F|FB|T|TR|M|BT)\d")
_CHIP = re.compile(r"^(U|IC)\d")
_GROUND = re.compile(r"GND|VSS|GROUND|EARTH", re.I)


def small_part(bg, pads_by_ref: dict, pad) -> bool:
    """Is PAD a soldered pad of a small two-pad capacitor or resistor?"""
    if (not isinstance(pad, geom.Pad) or pad.drill is not None
            or not _SMALL.match(pad.ref or "") or len(pads_by_ref[pad.ref]) != 2
            or pad.poly.area > PAD_MAX_MM2):
        return False
    if pad.ref[0] == "R":
        ohms = check_current.parse_ohms(
            bg.footprints.get(pad.ref, {}).get("value"))
        return ohms is not None and ohms > SHUNT_OHM
    return True


def _broad(item) -> bool:
    """Is ITEM a pour, or a track wide enough to carry a supply?"""
    if item[3] is None:                 # a fill part; a teardrop is one too
        return item[1].area >= POUR_MM2
    return (isinstance(item[3], geom.Track)
            and item[3].width >= WIDE_MM - 1e-6)


def _one_chip(refs: set) -> bool:
    """Nothing but one chip and its small parts."""
    users = [r for r in refs if _USER.match(r)]
    return len(users) == 1 and bool(_CHIP.match(users[0]))


def cut_off(items: list, adj: list, i: int) -> tuple[set, bool] | None:
    """Without item I: (the connectors left alone on one side, is the copper
    broad on both sides), or None when no connector is cut from a user."""
    pieces, left = [], set(adj[i])
    while left:
        piece = check_current._reach(adj, next(iter(left)), {i})
        near = left & piece
        left -= piece
        refs = {items[j][2] for j in piece
                if items[j][2] and items[j][2] != items[i][2]}
        if any(_USER.match(r) for r in refs) and not _one_chip(refs):
            pieces.append((refs, any(_broad(items[j]) for j in near)))
    out = []
    for k, (refs, broad) in enumerate(pieces):
        others = [p for n, p in enumerate(pieces) if n != k]
        conns = {r for r in refs if _CONN.match(r)}.difference(
            *(r for r, _b in others))
        if conns and others:
            out.append((sum(bool(_USER.match(r)) for r in refs), sorted(conns),
                        broad and any(b for _r, b in others)))
    if not out:
        return None
    _n, conns, broad = min(out)
    return set(conns), broad


def check(bg) -> tuple[list[dict], dict]:
    """-> (violations, {"not_judged": [...]})."""
    pads_by_ref: dict[str, list] = {}
    for p in bg.pads_of():
        pads_by_ref.setdefault(p.ref, []).append(p)
    unfilled = {z.net for z in bg.unfilled_zones() if z.net}
    vios, left, thin = [], [], []
    for net in sorted({p.net for p in bg.pads_of() if p.net}):
        name = net.rsplit("/", 1)[-1]
        if not check_testpoints.is_power(net) or _GROUND.search(name):
            continue
        pads = bg.pads_of(net)
        if (not any(_CONN.match(p.ref or "") for p in pads)
                or not any(small_part(bg, pads_by_ref, p) for p in pads)):
            continue
        if net in unfilled:
            left.append(f"{name}: a zone on it isn't filled")
            continue
        items, adj = check_current._item_graph(bg, net)
        found: dict[tuple, list] = {}
        for i in sorted(check_current._blocks(adj)[1]):
            pad = items[i][3]
            if not small_part(bg, pads_by_ref, pad):
                continue
            cut = cut_off(items, adj, i)
            if cut and not cut[1]:
                thin.append(f"{name} at {pad.ref}")
            elif cut:
                found.setdefault(tuple(sorted(cut[0])), []).append(pad)
        for conns, rows in found.items():
            pad = rows[0]
            refs = sorted({p.ref for p in rows})
            one = len(refs) == 1
            vios.append(checklib.violation(
                CHECK, "warning", pad.center, pad.layers[0], net,
                [*refs, *conns],
                f"the only {name} copper between {' and '.join(conns)} and the "
                f"rest of the net is {'the pad' if one else 'a pad each'} of "
                f"{', then '.join(refs)}: if {'it' if one else 'one of them'} "
                f"cracks, lifts or is taken off, {' and '.join(conns)} "
                f"{'loses' if len(conns) == 1 else 'lose'} {name}. Join the copper "
                "on its two sides beside the pad",
                SOURCE, kind="supply_through_pad", pads=refs,
                connectors=list(conns)))
    return vios, {"not_judged": left, "thin": sorted(set(thin))}
