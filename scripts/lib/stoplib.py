"""stoplib.py - the two points where a board waits for the person.

The person asked (2026-12-21) to be more involved because finished layouts
looked weird to them. So human checkpoints 3 and 4 are stops, not reports:

  3  placement   after the place gate, before routing. state.py set-phase
                 refuses P7 and later from P6 and earlier without an answer.
  4  routing     after the drc_routed gate, before an order. order_submit.py
                 calls the package not_order_ready without an answer.

picture_stop.py makes the pictures (log/stops/<n>/), `state.py human` records
the answer, and this module decides whether an answer still stands.

An answer is about the board that was in the pictures. The packet carries a
snapshot of it (where each part sits; for 4 also the tracks, vias and pours),
approving copies that snapshot to log/stops/<n>-answer.json, and state.json
binds the copy by hash. A layout that has since changed needs a new look:

  a part moved over PART_MM, turned over TURN_DEG, changed side, came or went;
  the board outline changed; for 4 also a net with over TRACK_MM of track, or
  a via, more than NEAR_MM from any it had, or a pour that changed by a
  twentieth. Smaller edits (a widened track, silkscreen, a nudge) keep the
  answer. Ground and other pour nets get stitching vias late, so a new via on
  a net with a pour does not count.

`skipped` needs a note saying who let the stop go and why (a scripted or
benchmark run with nobody to ask). It holds for the board as it is and as it
becomes, and stays in state.json's history.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import statelib

STOPS = {
    "3": {"name": "placement", "phase": "P6",
          "asks": "before the board is routed"},
    "4": {"name": "routing", "phase": "P8",
          "asks": "before the board is ordered"},
}
ROUTING_PHASE = "P7"        # the first phase stop 3 holds back
MARK_KIND = "person_mark"   # open_issues kind of a mark on a picture

PART_MM = 1.0
TURN_DEG = 1.0
NEAR_MM = 1.0
TRACK_MM = 2.0
POUR_FRACTION = 0.05
POUR_MM2 = 5.0


def stop_dir(ws: Path, cp: str) -> Path:
    return Path(ws) / "log" / "stops" / cp


def answer_path(ws: Path, cp: str) -> Path:
    return Path(ws) / "log" / "stops" / f"{cp}-answer.json"


def board_path(ws: Path, data: dict) -> Path:
    return Path(ws) / statelib.kind_path(
        "pcb", data.get("board") or "", statelib.load_map(),
        data.get("artifacts"), Path(ws))


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------- snapshot
def snapshot(bg, cp: str) -> dict:
    """What the person is judging at stop `cp`, off a geom.BoardGeom."""
    parts: dict[str, list] = {}
    rows = sorted(bg.placements, key=lambda p: (p["ref"], p["at"], p["side"]))
    for p in rows:
        key, n = p["ref"], 2
        while key in parts:            # REF** copies share a ref
            key, n = f"{p['ref']} #{n}", n + 1
        parts[key] = [round(p["at"][0], 3), round(p["at"][1], 3),
                      round(p["angle"] % 360, 2), p["side"], p["lib"]]
    out = {"parts": parts,
           "outline": {"bounds": [round(v, 2) for v in bg.outline.bounds],
                       "area": round(bg.outline.area, 1)}}
    if cp != "4":
        return out
    tracks: dict[str, dict] = {}
    for t in bg.tracks_of():
        tracks.setdefault(t.net or "", {}).setdefault(t.layer, []).append(
            [[round(x, 2), round(y, 2)] for x, y in t.shape.coords])
    vias: dict[str, list] = {}
    for v in bg.vias_of():
        vias.setdefault(v.net or "", []).append(
            [round(v.at[0], 2), round(v.at[1], 2)])
    pours: dict[str, dict] = {}
    for z in bg.zones_of():
        if z.teardrop:
            continue
        for layer in z.layers:
            per = pours.setdefault(z.net or "", {})
            per[layer] = round(per.get(layer, 0.0) + z.fill_area(layer), 1)
    out.update(tracks=tracks, vias=vias, pours=pours)
    return out


def _part_changes(old: dict, new: dict) -> list[str]:
    a, b = old.get("parts") or {}, new.get("parts") or {}
    out = [f"{r} was added" for r in sorted(b.keys() - a.keys())]
    out += [f"{r} was removed" for r in sorted(a.keys() - b.keys())]
    for r in sorted(a.keys() & b.keys()):
        (ax, ay, aa, aside, alib), (bx, by, ba, bside, blib) = a[r], b[r]
        moved = math.hypot(bx - ax, by - ay)
        turn = abs((ba - aa + 180) % 360 - 180)
        if aside != bside:
            out.append(f"{r} moved to the {bside}")
        elif moved > PART_MM:
            out.append(f"{r} moved {moved:.1f} mm")
        elif turn > TURN_DEG:
            out.append(f"{r} turned {turn:.0f} degrees")
        elif alib != blib:
            out.append(f"{r} changed footprint")
    oa, ob = old.get("outline") or {}, new.get("outline") or {}
    corners = [abs(p - q) for p, q in zip(oa.get("bounds") or [],
                                          ob.get("bounds") or [])]
    area = abs((oa.get("area") or 0) - (ob.get("area") or 0))
    if len(corners) != 4 or max(corners) > PART_MM or area > POUR_MM2:
        out.append("the board outline changed")
    return out


def _away(lines: list, other: list) -> float:
    """mm of `lines` more than NEAR_MM from every line of `other`."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    mine = unary_union([LineString(c) for c in lines]) if lines else None
    if mine is None:
        return 0.0
    if not other:
        return mine.length
    theirs = unary_union([LineString(c) for c in other]).buffer(NEAR_MM)
    return mine.difference(theirs).length


def _route_changes(old: dict, new: dict) -> list[str]:
    out = []
    ot, nt = old.get("tracks") or {}, new.get("tracks") or {}
    ov, nv = old.get("vias") or {}, new.get("vias") or {}
    op, np_ = old.get("pours") or {}, new.get("pours") or {}
    for net in sorted(ot.keys() | nt.keys() | ov.keys() | nv.keys()):
        a, b = ot.get(net) or {}, nt.get(net) or {}
        moved = 0.0
        if a != b:
            moved = max(sum(_away(p.get(ly) or [], q.get(ly) or [])
                            for ly in p.keys() | q.keys())
                        for p, q in ((a, b), (b, a)))
        va, vb = ov.get(net) or [], nv.get(net) or []
        hop = 0
        if va != vb and net not in op and net not in np_:
            hop = sum(1 for p, q in ((va, vb), (vb, va)) for v in p
                      if not any(math.dist(v, w) <= NEAR_MM for w in q))
        name = net or "copper with no net"
        if moved > TRACK_MM:
            out.append(f"{name} was rerouted ({moved:.0f} mm of it)")
        elif hop:
            out.append(f"{name} changes layer somewhere else")
    for net in sorted(op.keys() | np_.keys()):
        a, b = op.get(net) or {}, np_.get(net) or {}
        for ly in sorted(a.keys() | b.keys()):
            x, y = a.get(ly, 0.0), b.get(ly, 0.0)
            if abs(x - y) > max(POUR_MM2, POUR_FRACTION * max(x, y)):
                out.append(f"the {net or 'unnamed'} pour on {ly} changed")
    return out


def changes(old: dict, new: dict, cp: str) -> list[str]:
    """What would make the person want to look again; [] when nothing."""
    out = _part_changes(old, new)
    if cp == "4":
        out += _route_changes(old, new)
    return out


def _few(items: list[str], n: int = 4) -> str:
    more = len(items) - n
    return "; ".join(items[:n]) + (f"; and {more} more" if more > 0 else "")


# ------------------------------------------------------------------ answer
def load_packet(ws: Path, cp: str) -> dict | None:
    """The last packet made for stop `cp`, or None if it is not whole."""
    try:
        d = json.loads((stop_dir(ws, cp) / "packet.json")
                       .read_text(encoding="utf-8"))
        pics = d["pictures"]
        if not isinstance(d["snapshot"], dict) or not pics:
            return None
        for p in pics:
            if _sha(Path(ws) / p["path"]) != p["sha256"]:
                return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return d


def _current(ws: Path, data: dict, cp: str) -> dict:
    import geom
    return snapshot(geom.load_board(board_path(ws, data)), cp)


def bind_answer(ws: Path, data: dict, cp: str, status: str,
                note: str | None) -> dict:
    """Check an answer to stop `cp` and return what its record adds.
    Raises ValueError saying what is missing."""
    name = STOPS[cp]["name"]
    if not (note or "").strip():
        raise ValueError(
            f"checkpoint {cp} ({name}) is the person's: put their words in "
            "--note" + (" - for a skip, who let it go and why"
                        if status == "skipped" else ""))
    if status == "skipped":
        return {}
    packet = load_packet(ws, cp)
    if packet is None:
        if status == "rejected":
            return {}
        raise ValueError(
            f"no pictures on record for the {name} stop, so nothing shows "
            "what was approved: run scripts/picture_stop.py --workspace "
            f"{ws} --checkpoint {cp}, show them, then record the answer")
    if status == "approved":
        diff = changes(packet["snapshot"], _current(ws, data, cp), cp)
        if diff:
            raise ValueError(
                f"the board changed after its {name} pictures were made "
                f"({_few(diff)}): make new ones with scripts/picture_stop.py "
                "and ask again")
    out = answer_path(ws, cp)
    out.write_text(json.dumps({"checkpoint": cp, "status": status,
                               "shown": packet.get("made"),
                               "snapshot": packet["snapshot"]},
                              separators=(",", ":")) + "\n", encoding="utf-8")
    return {"shown": packet.get("made"), "answer_sha256": _sha(out)}


def last_answer(ws: Path, data: dict, cp: str) -> dict | None:
    """The snapshot behind the recorded answer, or None."""
    rec = (data.get("human") or {}).get(cp) or {}
    path = answer_path(ws, cp)
    try:
        if not rec.get("answer_sha256") or _sha(path) != rec["answer_sha256"]:
            return None
        return json.loads(path.read_text(encoding="utf-8"))["snapshot"]
    except (OSError, ValueError, KeyError):
        return None


def standing(ws: Path, data: dict, cp: str) -> dict:
    """{"ok", "why"}: does the person's answer to stop `cp` hold for the board
    as it is now? Anything unreadable is a no."""
    s = STOPS[cp]
    how = (f"run scripts/picture_stop.py --workspace {ws} --checkpoint {cp}, "
           "show the person the pictures, and record what they say with "
           f"scripts/state.py human --checkpoint {cp}")
    rec = (data.get("human") or {}).get(cp)
    if not isinstance(rec, dict):
        return {"ok": False, "why": f"the person has not seen the {s['name']} "
                f"yet, and is asked {s['asks']}: {how}"}
    if rec.get("status") == "rejected":
        return {"ok": False, "why": f"the person turned the {s['name']} down "
                f"({rec.get('note') or 'no note'}): fix that, then {how}"}
    if rec.get("status") == "skipped":
        if (rec.get("note") or "").strip():
            return {"ok": True, "why": f"skipped: {rec['note']}"}
        return {"ok": False, "why": f"the {s['name']} stop was skipped with no "
                f"word on who let it go: {how}"}
    if rec.get("status") != "approved":
        return {"ok": False, "why": f"checkpoint {cp} reads "
                f"{rec.get('status')!r}: {how}"}
    old = last_answer(ws, data, cp)
    if old is None:
        return {"ok": False, "why": f"the {s['name']} approval does not say "
                f"which board it was for: {how}"}
    try:
        diff = changes(old, _current(ws, data, cp), cp)
    except Exception as exc:  # noqa: BLE001 - an unread board is not approved
        return {"ok": False, "why": f"could not compare the board with the "
                f"one approved ({type(exc).__name__}: {exc})"}
    if diff:
        return {"ok": False, "why": f"the {s['name']} changed since the person "
                f"approved it ({_few(diff)}): {how}"}
    return {"ok": True, "why": f"approved {rec.get('ts')}"}
