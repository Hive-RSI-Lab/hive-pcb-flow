"""wide_track.py - a track wider than the fine-pitch pad it runs into.

A 0.4 mm supply track drawn straight into a 0.2 mm pad covers the pad's end
and hangs over both sides of it. The mask opening, a little larger than the
pad, then bares the track beside the pad as well: that pad grows wider than
its neighbours, takes solder from its own joint and pulls more heat than
they do, so a small sensor can sit skewed or lift at one side, and the gap
to the next pad is smaller than the footprint drew it. The cure is a track
necked to the pad's width just before the pad (#1659).

Judged: an SMD part with three or more copper pads, two of them PITCH_MM or
less apart (centre to centre). A 2-pad chip is check_tombstone's. For each
of its pads, a track on the pad's layer and net whose centreline enters the
pad and whose width is over RATIO times the pad's narrow side (the short
side of the smallest box round a custom pad). A pad a solid pour of its own
net covers is left out: necking the track there would change nothing.

One `dfm_track_over_pad` warning per part, its pads as `items`. dfm_check.py
runs it as the `wide_track` family. Millimetres, board frame.
"""
from __future__ import annotations

import itertools
import math

import checklib

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "dfm_track_over_pad"
PITCH_MM = 0.5
RATIO = 1.2
TOL_MM = 0.005     # a pitch or a width this near its limit meets it
INSIDE_MM = 0.01   # how far a centreline runs into a pad to count
SHOWN = 6          # pads named in one finding


def narrow_mm(pad) -> float:
    """The pad's short side. A custom pad's `size` is only its anchor's, so
    its copper is measured."""
    if pad.custom is None:
        return min(pad.size)
    c = list(pad.poly.minimum_rotated_rectangle.exterior.coords)
    return min(math.dist(c[0], c[1]), math.dist(c[1], c[2]))


def fine_parts(bg) -> dict[str, tuple[float, list]]:
    """{ref: (pitch, its SMD copper pads)} of the parts judged."""
    by_ref: dict[str, list] = {}
    for p in bg.pads_of():
        if p.kind == "smd" and p.layers and p.number:
            by_ref.setdefault(p.ref, []).append(p)
    out = {}
    for ref, pads in by_ref.items():
        gaps = [math.dist(a.center, b.center)
                for a, b in itertools.combinations(pads, 2)
                if a.number != b.number]
        if len({p.number for p in pads}) > 2 and gaps \
                and min(gaps) <= PITCH_MM + TOL_MM:
            out[ref] = (min(gaps), pads)
    return out


def _poured(bg, pad) -> bool:
    layer = pad.layers[0]
    return any(z.fill_on(layer).covers(pad.poly)
               for z in bg.zones_of(net=pad.net, layer=layer)
               if not z.teardrop)


def check(bg) -> tuple[list[dict], dict]:
    """-> (violations, {"wide_track": {"parts": n, "pads": n}})."""
    vios, parts = [], fine_parts(bg)
    for ref, (pitch, pads) in sorted(parts.items()):
        hits = []
        for p in pads:
            if not p.net:
                continue
            narrow = narrow_mm(p)
            core = p.poly.buffer(-INSIDE_MM)
            wide = max((t.width for t in bg.tracks_of(net=p.net,
                                                      layer=p.layers[0])
                        if t.width > RATIO * narrow + TOL_MM
                        and t.shape.intersects(core)), default=None)
            if wide is not None and not _poured(bg, p):
                hits.append((p, wide, narrow))
        if not hits:
            continue
        said = [f"{p.number} ({p.net}, {w:.2f} mm into {n:.2f} mm)"
                for p, w, n in hits]
        more = f" and {len(said) - SHOWN} more" if len(said) > SHOWN else ""
        first = hits[0][0]
        v = checklib.violation(
            CHECK, "warning", first.center, first.layers[0], first.net,
            [ref],
            f"{ref} ({pitch:.2f} mm pitch): a track wider than the pad runs "
            f"into pad {', '.join(said[:SHOWN])}{more}. The copper hanging "
            "over the pad takes solder and heat its neighbours don't, so a "
            "small part can skew or lift at one side, and it narrows the "
            "gap to the next pad. Neck the track to the pad's width just "
            "before the pad", SOURCE, kind=KIND,
            pitch_mm=checklib.rnd(pitch, 3),
            pads=[{"pad": p.number, "track_mm": checklib.rnd(w, 3),
                   "pad_mm": checklib.rnd(n, 3)} for p, w, n in hits])
        v["items"] = [{"msg": f"{ref}.{s}",
                       "pos": [checklib.rnd(c) for c in p.center]}
                      for s, (p, _, _) in zip(said, hits)]
        vios.append(v)
    return vios, {"wide_track": {
        "parts": len(parts),
        "pads": sum(len(v["items"]) for v in vios)}}
