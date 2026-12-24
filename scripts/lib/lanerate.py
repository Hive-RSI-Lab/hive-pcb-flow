"""lanerate - a connector's rated data rate against the lane it carries (#2153).

A connector is sold by speed class: the same family comes rated for 28, 56 or
112 Gb/s per lane, often with a different host pad layout per class. One rated
under its lane passes every geometry check and fails on the bench, and a swap
after layout moves the pads.

The lane is constraints `diff_pairs[]`: `data_rate_mbps`, and `modulation`
(nrz | pam4) when it is known. The part is its extraction's `lane_rating`:
{rated_gbps_per_lane, rated_gbd, modulation, source}. Both the bit rate and
the symbol rate are compared, because a "56G" part may mean 56 Gb/s PAM4,
which is 28 GBd, and a 56 Gb/s NRZ lane is 56 GBd.

`compare(lane, ext)` gives one verdict: ok, low, unread (no rating, on a lane
over UNREAD_OVER_GBPS), unclear (the symbol rates can't be compared until the
lane states its modulation) or quiet (no rating, on a slow lane).

Used by check_ratings (P8, from the board's copper nets) and
layoutimpl.screen (P3, from diff_pairs[].connectors).
"""
from __future__ import annotations

import re

# Speed classes are named a little under the line rates they are made for:
# 25G parts carry 25.78 Gb/s, 100G ones 106.25 (6.25 % over, the widest).
CLASS_SLACK = 1.07
# Under this a missing rating is not worth a warning.
UNREAD_OVER_GBPS = 5.0
# No serial standard runs NRZ over this: a faster lane is PAM4, said or not.
NRZ_MAX_GBPS = 64.0
BITS_PER_SYMBOL = {"nrz": 1, "pam4": 2}
CONN_RE = re.compile(r"^(?:J|P|CN|CON|X)\d")
FIELD = ("add `lane_rating` {rated_gbps_per_lane, rated_gbd, modulation, "
         "source} to its extraction, from the datasheet's rated data rate")
SWAP = ("a faster part of the same family can have different host pads, so "
        "change it before layout")


def _pos(v) -> float | None:
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
    return float(v) if ok else None


def _bits(doc: dict) -> int | None:
    return BITS_PER_SYMBOL.get(str(doc.get("modulation") or "").lower())


def lanes(constraints: dict | None) -> list[dict]:
    """The diff_pairs that state a data rate: {p, n, gbps, bits, connectors};
    bits (per symbol) is None when the pair does not state its modulation and
    its rate does not settle it."""
    out = []
    pairs = (constraints or {}).get("diff_pairs")
    for d in pairs if isinstance(pairs, list) else []:
        rate = _pos(d.get("data_rate_mbps")) if isinstance(d, dict) else None
        if rate:
            out.append({"p": d.get("p"), "n": d.get("n"),
                        "gbps": rate / 1000.0, "bits": _bits(d) or
                        (2 if rate / 1000.0 > NRZ_MAX_GBPS else None),
                        "connectors": list(d.get("connectors") or [])})
    return out


def rating(ext: dict | None) -> dict | None:
    """The extraction's lane rating as {gbps, gbd, src}, else None. A symbol
    rate alone gives the bit rate when the modulation is stated, and the
    other way round."""
    r = (ext or {}).get("lane_rating") or {}
    gbps, gbd = _pos(r.get("rated_gbps_per_lane")), _pos(r.get("rated_gbd"))
    bits = _bits(r)
    if bits:
        gbps, gbd = gbps or (gbd and gbd * bits), gbd or (gbps and gbps / bits)
    if not gbps and not gbd:
        return None
    return {"gbps": gbps, "gbd": gbd,
            "src": str(r.get("source") or "the extraction's lane_rating")}


def compare(lane: dict, ext: dict | None) -> dict:
    """{verdict, why, rated} for one lane through one part."""
    rated, gbps = rating(ext), lane["gbps"]
    if rated is None:
        if gbps <= UNREAD_OVER_GBPS:
            return {"verdict": "quiet", "why": "", "rated": None}
        return {"verdict": "unread", "rated": None,
                "why": f"rate not read: the lane runs at {gbps:g} Gb/s and "
                       "nothing says what the part is rated for"}
    if rated["gbps"] and gbps > rated["gbps"] * CLASS_SLACK:
        return {"verdict": "low", "rated": rated,
                "why": f"rated {rated['gbps']:g} Gb/s per lane "
                       f"({rated['src']}), the lane runs at {gbps:g} Gb/s"}
    if rated["gbd"] and gbps / (lane["bits"] or 1) > rated["gbd"] * CLASS_SLACK:
        # too fast as NRZ; as PAM4 it is half the symbol rate
        if lane["bits"] is None and \
                gbps / 2 <= rated["gbd"] * CLASS_SLACK:
            return {"verdict": "unclear", "rated": rated,
                    "why": f"rated {rated['gbd']:g} GBd ({rated['src']}): "
                           f"enough for {gbps:g} Gb/s as PAM4, not as NRZ, "
                           "and the pair does not state its `modulation`"}
        return {"verdict": "low", "rated": rated,
                "why": f"rated {rated['gbd']:g} GBd ({rated['src']}), the "
                       f"lane runs at {gbps / (lane['bits'] or 2):g} GBd"}
    return {"verdict": "ok", "rated": rated, "why": ""}


RANK = {"low": 0, "unclear": 1, "unread": 2, "ok": 3, "quiet": 4}


def worst(items: list[tuple[dict, dict]]) -> tuple[dict, dict]:
    """Of (lane, compare() result) pairs, the worst verdict, fastest first."""
    return min(items, key=lambda x: (RANK[x[1]["verdict"]], -x[0]["gbps"]))
