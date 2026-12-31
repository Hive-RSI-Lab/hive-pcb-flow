"""check_tie_path.py - a net of a net tie stays off the tie's own copper past
its pad (P8 verify suite).

DRC lets every net of a net tie (KiCad's net_tie_pad_groups) touch the copper
the tie draws, anywhere on it. The nets then join where that copper lands and
not at the pad. The hit (hc-power, 2026-12-31): the sense trace from one end of
a 40 mm shunt bar ran along inside the bar and left it by the other end, so the
amplifier would have read about 6 % of the drop, with DRC, check_net_tie and
check_kelvin clean.

One finding per net of a tie, at its farthest point:
  net_tie_crossed  a tied net's track, via or pour lands on the drawn copper
                 more than 1 mm from the net's own pad (geom.NET_TIE_REACH_MM).
                 error where it is nearer another net's pad than its own,
                 warning else
Only the copper of nets the tie joins is judged (DRC holds the others off), and
only against what the footprint draws on a copper layer. check_net_tie judges
the tie itself, before layout too; this one needs the routed board.

The repair takes the net off the copper beside its own pad and runs it round
the tie, or past it on a layer the tie doesn't use. route_finish does so.

CLI: --pcb board.kicad_pcb [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import check_net_tie  # noqa: E402
import checklib  # noqa: E402
import geom  # noqa: E402

SCRIPT = "check_tie_path"
SOURCE = SCRIPT  # verify_all, gate and the scorecard match a finding to its check by source


def crossed(bg) -> tuple[list[dict], int]:
    """(net_tie_crossed findings, nets judged): a tied net's track, via or pour that lands on
    the tie's drawn copper away from the net's own pad. DRC lets every net of
    the group touch that copper anywhere, so it passes. The nets then join
    where the copper lands, not at the pad: a sense trace run along a shunt
    bar reads the end it leaves by."""
    from shapely.geometry import Point  # noqa: PLC0415
    from shapely.ops import unary_union  # noqa: PLC0415
    viols, judged = [], 0
    for tie in bg.net_ties:
        ref, pads = tie["ref"], tie["pads"]
        for group in tie["groups"]:
            mine = [p for p in pads if p.number in group and p.net]
            nets = sorted({p.net for p in mine})
            for net in nets if len(nets) > 1 else ():
                judged += 1
                own = unary_union([p.poly for p in mine if p.net == net])
                other = unary_union([p.poly for p in mine if p.net != net])
                hits = []   # (mm past its own pad, nearer another's, point, layer)
                kinds: dict[str, int] = {}
                for layer in bg.copper_layers:
                    bar = [g["shape"] for g in tie["graphics"] if g["layer"] == layer]
                    if not bar:
                        continue
                    bar = unary_union(bar)
                    items = [("track", t.poly) for t in bg.tracks_of(net=net, layer=layer)]
                    items += [("via", v.poly) for v in bg.vias_of(net=net, layer=layer)]
                    items += [("pour", z.fill_on(layer))
                              for z in bg.zones_of(net=net, layer=layer) if z.filled]
                    for kind, shape in items:
                        on = shape.intersection(bar)
                        pts = [Point(c) for q in getattr(on, "geoms", [on])
                               if q.geom_type == "Polygon" and not q.is_empty
                               for c in q.exterior.coords]
                        far = [(own.distance(q), other.distance(q) < own.distance(q), q)
                               for q in pts if own.distance(q) > geom.NET_TIE_REACH_MM]
                        if far:
                            kinds[kind] = kinds.get(kind, 0) + 1
                            hits += [(*f, layer) for f in far]
                if not hits:
                    continue
                reach, _, at, layer = max(hits, key=lambda h: (h[0], h[3], h[2].x, h[2].y))
                past = any(h[1] for h in hits)
                nums = sorted({p.number for p in mine if p.net == net}, key=check_net_tie._num_key)
                what = ", ".join(f"{n} {k}{'s' if n > 1 else ''}"
                                 for k, n in sorted(kinds.items()))
                viols.append(checklib.violation(
                    SCRIPT, "error" if past else "warning", (at.x, at.y), layer, net, [ref],
                    f"{ref} ({tie['lib']}): {net} lands on the tie's own copper up to "
                    f"{reach:.1f} mm from its pad {', '.join(nums)} ({what})"
                    + (", nearer another net's pad than its own" if past else "")
                    + f". It joins the tie there and not at the pad, and DRC doesn't "
                    f"see it: every net of a tie may touch its copper. Take {net} off "
                    f"the copper beside its pad and run it round the tie, or past it "
                    f"on a layer the tie doesn't use", SOURCE,
                    kind="net_tie_crossed", footprint=tie["lib"], pads=nums,
                    reach_mm=checklib.rnd(reach), copper=kinds,
                    layers=[ln for ln in bg.copper_layers if any(h[3] == ln for h in hits)]))
    return viols, judged


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    viols, judged = crossed(geom.load_board(pcb))
    return checklib.report(
        SCRIPT, pcb, viols, checked=[{"tied_nets": judged}],
        nothing_to_judge=None if judged else
        "no net tie (net_tie_pad_groups) that joins pads of two nets"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
