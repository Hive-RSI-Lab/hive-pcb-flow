"""stoplib.py - the two points where a board has to be good before it goes on.

The person asked (2026-12-21) to be more involved because finished layouts
looked weird to them, and then (2026-12-23) said they have no time to judge a
layout: the tools have to be certain of it, and they look afterwards.

  3  placement   after the place gate, before routing. state.py set-phase
                 refuses P7 and later from P6 and earlier until place_judge.py
                 passes every score on the board as it is, or the person has
                 approved it. Nobody waits for the person.
  4  routing     after the drc_routed gate, before an order. order_submit.py
                 calls the package not_order_ready without their answer.

picture_stop.py makes the pictures (log/stops/<n>/) and at stop 3 runs the
judge, `state.py human` records an answer, and this module decides what stands.

The scores are about one exact board, one constraints file and one decoupling
file: the packet carries their hashes, and any edit means judging again. A
score that could not be worked out ("unjudged") is not a pass.

The person's no outranks the scores. It holds until every mark they made is
closed with what it became, the board has changed from the one they turned
down, and the new one was judged after their answer and passes.

An answer is about the board that was in the pictures. The packet carries a
snapshot of it (where each part sits; for 4 also the tracks, vias and pours),
approving copies that snapshot to log/stops/<n>-answer.json, and state.json
binds the copy by hash. A layout that has since changed needs a new look:

  a part moved over PART_MM, turned over TURN_DEG, changed side, came or went;
  the board outline or a cutout changed; for 4 also a net with over TRACK_MM
  of track, or a via, more than NEAR_MM from any it had; over TRACK_MM of it
  WIDTH_TIMES wider or narrower; the same path made longer by LENGTH_MM or
  with BENDS more straight pieces (zigzags, stubs); a via WIDTH_TIMES bigger
  or smaller; or a pour that changed by a twentieth or whose middle moved over
  PART_MM. Smaller edits (silkscreen, a nudge, a slightly wider track) and
  a tidier version of the same path keep the answer. Ground and other pour
  nets get stitching vias late, so a new via on a net with a pour does not
  count.

The answer is also about one set of pictures: message.md ends with the set's
number, `state.py human --shown` hands it back, and an approval that names an
older set is refused.

`skipped` needs a note saying who let the stop go and why (a scripted or
benchmark run with nobody to ask). It holds for the board as it is and as it
becomes, and stays in state.json's history.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

import statelib

STOPS = {
    "3": {"name": "placement", "phase": "P6", "judged": True,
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
WIDTH_TIMES = 1.5
LENGTH_MM = 1.0             # longer along the same path, per net
BENDS = 4                   # more straight pieces, per net
BOARD_TIMES = 5             # either of those summed over all nets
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
    parts: dict[str, list] = {}        # REF** copies share a ref
    for p in sorted(bg.placements,
                    key=lambda p: (p["ref"], p["at"], p["side"])):
        parts.setdefault(p["ref"], []).append(
            [round(p["at"][0], 3), round(p["at"][1], 3),
             round(p["angle"] % 360, 2), p["side"], p["lib"]])
    out = {"parts": parts,
           "outline": [{"bounds": [round(v, 2) for v in f.bounds],
                        "area": round(f.area, 1)}
                       for f in bg.outline_faces]}
    if cp != "4":
        return out
    tracks: dict[str, dict] = {}
    for t in bg.tracks_of():
        c = [[round(x, 2), round(y, 2)] for x, y in t.shape.coords]
        tracks.setdefault(t.net or "", {}).setdefault(t.layer, []).append(
            [round(t.width, 3), min(c, c[::-1])])
    vias: dict[str, list] = {}
    for v in bg.vias_of():
        vias.setdefault(v.net or "", []).append(
            [round(v.at[0], 2), round(v.at[1], 2), round(v.diameter, 3)])
    # a save that only reorders the file is the same board
    for rows in [*vias.values(), *(r for per in tracks.values()
                                   for r in per.values())]:
        rows.sort()
    pours: dict[str, dict] = {}
    fills: dict[tuple, list] = {}
    for z in bg.zones_of():
        if z.teardrop:
            continue
        for layer in z.layers:
            per = pours.setdefault(z.net or "", {})
            per[layer] = round(per.get(layer, 0.0) + z.fill_area(layer), 1)
            if z.fill_area(layer):
                fills.setdefault((z.net or "", layer), []).append(
                    z.fill_on(layer))
    middles: dict[str, dict] = {}
    for (net, layer), shapes in fills.items():
        mm2 = math.fsum(s.area for s in shapes)
        middles.setdefault(net, {})[layer] = [
            round(math.fsum(s.area * at(s.centroid) for s in shapes) / mm2, 1)
            for at in (lambda c: c.x, lambda c: c.y)]
    out.update(tracks=tracks, vias=vias, pours=pours, pour_middles=middles)
    return out


def set_id(snap: dict, cp: str) -> str:
    """The number of a picture set: the same board gives the same one."""
    raw = json.dumps([cp, snap], sort_keys=True, separators=(",", ":"))
    return f"{cp}-{hashlib.sha256(raw.encode()).hexdigest()[:6]}"


def _pairs(a: list, b: list) -> tuple[list, list, list]:
    """Match parts sharing a ref, nearest first: (pairs, gone, new)."""
    near = sorted((p[3] != q[3], math.dist(p[:2], q[:2]), i, j)
                  for i, p in enumerate(a) for j, q in enumerate(b))
    left, right = set(range(len(a))), set(range(len(b)))
    pairs = []
    for _side, _mm, i, j in near:
        if i in left and j in right:
            left.discard(i)
            right.discard(j)
            pairs.append((a[i], b[j]))
    return pairs, sorted(left), sorted(right)


def _outline_changed(old: list, new: list) -> bool:
    left = list(new)
    for f in old:
        hit = next((g for g in left
                    if max(abs(p - q) for p, q in zip(f["bounds"], g["bounds"]))
                    <= PART_MM and abs(f["area"] - g["area"]) <= POUR_MM2), None)
        if hit is None:
            return True
        left.remove(hit)
    return bool(left)


def _part_changes(old: dict, new: dict) -> list[str]:
    a, b = old["parts"], new["parts"]
    out = []
    for r in sorted(a.keys() | b.keys()):
        pairs, gone, more = _pairs(a.get(r) or [], b.get(r) or [])
        out += [f"{r} was added"] * len(more)
        out += [f"{r} was removed"] * len(gone)
        for (ax, ay, aa, aside, alib), (bx, by, ba, bside, blib) in pairs:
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
    if _outline_changed(old["outline"], new["outline"]):
        out.append("the board outline or a cutout changed")
    return out


def _away(rows: list, other: list, times: float = math.inf) -> float:
    """mm of the tracks `rows` more than NEAR_MM from every track of `other`
    whose width is within `times` of theirs."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    out = 0.0
    groups = {w for w, _c in rows} if times < math.inf else {None}
    for width in groups:
        mine = unary_union([LineString(c) for w, c in rows
                            if width is None or w == width])
        theirs = [LineString(c) for w, c in other
                  if width is None
                  or max(w, width) <= times * min(w, width) + 1e-6]
        out += (mine.difference(unary_union(theirs).buffer(NEAR_MM)).length
                if theirs else mine.length)
    return out


def _path(layers: dict) -> tuple[float, int]:
    """(mm, straight pieces) of a net's tracks. Pieces in one line are one,
    however the file cuts them up; a zigzag or a stub adds pieces."""
    from shapely.geometry import LineString
    from shapely.ops import linemerge, unary_union
    mm, n = 0.0, 0
    for rows in layers.values():
        u = unary_union([LineString(c) for _w, c in rows])
        merged = linemerge(u) if u.geom_type == "MultiLineString" else u
        for g in getattr(merged, "geoms", [merged]):
            mm += g.length
            n += max(0, len(g.simplify(0.03).coords) - 1)
    return mm, n


def _near(v: list, w: list) -> bool:
    return math.dist(v[:2], w[:2]) <= NEAR_MM


def _like(v: list, w: list) -> bool:
    """Vias of about one size; a snapshot from before sizes were kept has
    none to compare."""
    return len(v) < 3 or len(w) < 3 \
        or max(v[2], w[2]) <= WIDTH_TIMES * min(v[2], w[2]) + 1e-6


def _route_changes(old: dict, new: dict) -> list[str]:
    out = []
    ot, nt = old["tracks"], new["tracks"]
    ov, nv = old["vias"], new["vias"]
    op, np_ = old["pours"], new["pours"]
    longer, bends = 0.0, 0
    for net in sorted(ot.keys() | nt.keys() | ov.keys() | nv.keys()):
        a, b = ot.get(net) or {}, nt.get(net) or {}
        moved = wide = more_mm = 0.0
        more_n = 0
        if a != b:
            moved = max(sum(_away(p.get(ly) or [], q.get(ly) or [])
                            for ly in p.keys() | q.keys())
                        for p, q in ((a, b), (b, a)))
            wide = sum(_away(b[ly], a.get(ly) or [], WIDTH_TIMES) for ly in b)
            (m0, n0), (m1, n1) = _path(a), _path(b)
            more_mm, more_n = max(0.0, m1 - m0), max(0, n1 - n0)
        va, vb = ov.get(net) or [], nv.get(net) or []
        hop = 0
        if va != vb and net not in op and net not in np_:
            hop = sum(1 for p, q in ((va, vb), (vb, va)) for v in p
                      if not any(_near(v, w) for w in q))
        # against the vias it had there: a new one is `hop`'s business
        size = sum(1 for v in vb if (was := [w for w in va if _near(v, w)])
                   and not any(_like(v, w) for w in was))
        name = net or "copper with no net"
        if moved > TRACK_MM:
            out.append(f"{name} was rerouted ({moved:.0f} mm of it)")
        elif hop:
            out.append(f"{name} changes layer somewhere else")
        elif wide > TRACK_MM:
            out.append(f"{name} has another width ({wide:.0f} mm of it)")
        elif size:
            out.append(f"{name} has a via of another size")
        elif more_mm > LENGTH_MM or more_n >= BENDS:
            out.append(f"{name} got less tidy ({more_mm:.1f} mm longer, "
                       f"{more_n} more pieces)")
        else:
            longer, bends = longer + more_mm, bends + more_n
    if longer > BOARD_TIMES * LENGTH_MM or bends >= BOARD_TIMES * BENDS:
        out.append(f"the wiring got less tidy in many small places "
                   f"({longer:.1f} mm longer, {bends} more pieces)")
    om, nm = old.get("pour_middles") or {}, new.get("pour_middles") or {}
    for net in sorted(op.keys() | np_.keys()):
        a, b = op.get(net) or {}, np_.get(net) or {}
        if any(a.values()) and b and not any(b.values()):
            out.append(f"the {net or 'unnamed'} pour is not filled in this "
                       "file: refill the zones and check again before asking "
                       "for a new look")
            continue
        for ly in sorted(a.keys() | b.keys()):
            x, y = a.get(ly, 0.0), b.get(ly, 0.0)
            if abs(x - y) > max(POUR_MM2, POUR_FRACTION * max(x, y)):
                out.append(f"the {net or 'unnamed'} pour on {ly} changed")
                continue
            p, q = (m.get(net, {}).get(ly) for m in (om, nm))
            if p and q and math.dist(p, q) > PART_MM:
                out.append(f"the {net or 'unnamed'} pour on {ly} moved")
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
        if d["id"] != set_id(d["snapshot"], cp):
            return None
        for p in pics:
            if _sha(Path(ws) / p["path"]) != p["sha256"]:
                return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return d


def _current(ws: Path, data: dict, cp: str) -> dict:
    import geom
    return snapshot(geom.load_board(board_path(ws, data)), cp)


def bind_answer(ws: Path, data: dict, cp: str, status: str,
                note: str | None, shown: str | None = None) -> dict:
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
            return {"shown": shown} if shown else {}
        raise ValueError(
            f"no pictures on record for the {name} stop, so nothing shows "
            "what was approved: run scripts/picture_stop.py --workspace "
            f"{ws} --checkpoint {cp}, show them, then record the answer")
    if shown != packet["id"]:
        if status == "rejected":    # their no stands, whichever set it was on
            return {"shown": shown or packet["id"]}
        raise ValueError(
            f"--shown {shown or '(missing)'}: say which pictures they "
            "answered, by the picture set number at the end of the message "
            f"they got. The newest set is {packet['id']}; an answer to an "
            "older one doesn't cover it, so show them the new one")
    if status == "approved":
        diff = changes(packet["snapshot"], _current(ws, data, cp), cp)
        if diff:
            raise ValueError(
                f"the board changed after its {name} pictures were made "
                f"({_few(diff)}): make new ones with scripts/picture_stop.py "
                "and ask again")
    out = answer_path(ws, cp)
    out.write_text(json.dumps({"checkpoint": cp, "status": status,
                               "shown": packet["id"],
                               "snapshot": packet["snapshot"]},
                              separators=(",", ":")) + "\n", encoding="utf-8")
    return {"shown": packet["id"], "answer_sha256": _sha(out)}


def judge_inputs(ws: Path, pcb: Path) -> dict:
    """{"constraints", "decoupling"}: the files the placement is judged with,
    beside the board or in the workspace's architecture/, or None."""
    def find(name: str) -> Path | None:
        return next((p for d in (Path(pcb).parent, Path(ws) / "architecture")
                     if (p := d / name).is_file()), None)
    return {"constraints": find("constraints.json"),
            "decoupling": find("decoupling.json")}


def input_hashes(inputs: dict) -> dict:
    return {k: _sha(p) if p else None for k, p in inputs.items()}


def judged(ws: Path, data: dict, cp: str) -> dict:
    """{"ok", "why"}: did the tools pass the board as it is now?"""
    s = STOPS[cp]
    again = (f"run scripts/picture_stop.py --workspace {ws} --checkpoint {cp}")
    packet = load_packet(ws, cp)
    judge = (packet or {}).get("judge")
    if not isinstance(judge, dict):
        return {"ok": False, "why": f"the {s['name']} has not been judged: "
                f"{again}"}
    try:
        same = set_id(_current(ws, data, cp), cp) == packet["id"] \
            and judge.get("inputs") == input_hashes(
                judge_inputs(ws, board_path(ws, data)))
    except Exception as exc:  # noqa: BLE001 - an unread board has not passed
        return {"ok": False, "why": f"could not compare the board with the "
                f"one judged ({type(exc).__name__}: {exc})"}
    if not same:
        return {"ok": False, "why": f"the board or its constraints changed "
                f"since the {s['name']} was judged: {again}"}
    if judge.get("verdict") != "pass":
        bad = [f"{k} {v}" for k, v in (judge.get("scores") or {}).items()
               if v != "pass"]
        return {"ok": False, "why": f"the {s['name']} does not pass its scores "
                f"({', '.join(bad) or judge.get('verdict')}; see "
                f"{stop_dir(ws, cp) / 'judge.json'}): fix that, then {again}"}
    return {"ok": True, "why": "every placement score passed; the person "
            "looks at it afterwards", "made": packet.get("made"),
            "id": packet["id"]}


def _after_a_no(ws: Path, data: dict, cp: str, rec: dict) -> str | None:
    """What still holds the person's no in place, or None."""
    open_marks = [str(i.get("id")) for i in data.get("open_issues") or []
                  if MARK_KIND in (i.get("kinds") or [])
                  and i.get("checkpoint") == cp
                  and i.get("status") not in ("fixed", "waived")]
    if open_marks:
        return f"their marks are still open (issue {', '.join(open_marks)})"
    got = judged(ws, data, cp)
    if not got["ok"]:
        return got["why"]
    try:
        # state.py writes local time with no zone; astimezone reads it so
        late, said = (datetime.fromisoformat(t).astimezone()
                      for t in (got["made"], rec["ts"]))
        late = late >= said
    except (KeyError, TypeError, ValueError):
        late = False
    if not late:
        return "the board has not been judged since they said so"
    if rec.get("shown") == got["id"]:
        return "the board is still the one they turned down"
    return None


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
    """{"ok", "why"}: may the board as it is now go past stop `cp`? Anything
    unreadable is a no."""
    asked = _answered(ws, data, cp)
    how = asked.pop("how", None)
    if not asked["ok"] and not STOPS[cp].get("judged"):
        return {"ok": False, "why": asked["why"] + (f": {how}" if how else "")}
    if asked["ok"]:
        return asked
    rec = (data.get("human") or {}).get(cp)
    status = rec.get("status") if isinstance(rec, dict) else None
    if status == "rejected":
        held = _after_a_no(ws, data, cp, rec)
        if held:
            return {"ok": False, "why": f"the person turned the "
                    f"{STOPS[cp]['name']} down ({rec.get('note') or 'no note'})"
                    f": {held}"}
        return {"ok": True, "why": "what the person turned down was changed, "
                "and every score passed after it"}
    if status not in (None, "approved", "skipped"):
        return asked
    got = judged(ws, data, cp)
    if status == "approved" and not got["ok"]:
        return {"ok": False, "why": f"{asked['why']}, and {got['why']}"}
    return {"ok": got["ok"], "why": got["why"]}


def _answered(ws: Path, data: dict, cp: str) -> dict:
    """{"ok", "why"}: does the person's own answer hold for this board?"""
    s = STOPS[cp]
    how = (f"run scripts/picture_stop.py --workspace {ws} --checkpoint {cp}, "
           "show the person the pictures, and record what they say with "
           f"scripts/state.py human --checkpoint {cp} --shown <picture set>")
    rec = (data.get("human") or {}).get(cp)
    if not isinstance(rec, dict):
        return {"ok": False, "why": f"the person has not seen the {s['name']} "
                f"yet, and is asked {s['asks']}", "how": how}
    if rec.get("status") == "rejected":
        return {"ok": False, "why": f"the person turned the {s['name']} down "
                f"({rec.get('note') or 'no note'}): fix that, then {how}"}
    if rec.get("status") == "skipped":
        if (rec.get("note") or "").strip():
            return {"ok": True, "why": f"skipped: {rec['note']}"}
        return {"ok": False, "why": f"the {s['name']} stop was skipped with no "
                f"word on who let it go", "how": how}
    if rec.get("status") != "approved":
        return {"ok": False, "why": f"checkpoint {cp} reads "
                f"{rec.get('status')!r}", "how": how}
    old = last_answer(ws, data, cp)
    if old is None:
        return {"ok": False, "why": f"the {s['name']} approval does not say "
                f"which board it was for", "how": how}
    try:
        diff = changes(old, _current(ws, data, cp), cp)
    except Exception as exc:  # noqa: BLE001 - an unread board is not approved
        return {"ok": False, "why": f"could not compare the board with the "
                f"one approved ({type(exc).__name__}: {exc})"}
    if diff:
        return {"ok": False, "why": f"the {s['name']} changed since the person "
                f"approved it ({_few(diff)})", "how": how}
    return {"ok": True, "why": f"approved {rec.get('ts')}"}
