"""singlevia.py - what a trained model says about each fast via that is not
one of a pair, for check_via_stubs (#1991).

It asks the command of pairvia.py (PCBFLOW_VIA_SURROGATE), in a call of its
own: {"vias": [{h, er, out, barrel_bot, drill, pad, antipad, w_in, w_out,
returns, return_r}, ...]} on stdin (mm, dielectrics from the entry side down,
the exit layer by its KiCad name counted from the entry side, the widths of
the net's own tracks at the via going in and coming out, how many ground vias
stand within RETURN_MM and their mean distance). It prints {"model": id,
"vias": [{"band", "text", "notch_ghz", "lo", "hi", "z_low", "z_low_lo",
"z_low_hi", "z_high", "z_high_lo", "z_high_hi"}, ...]} in the same order; all
but band and text may be missing. z_low and z_high are the lowest and highest
impedance a TDR would show on the via and its lines, in ohm.

A via of a differential pair whose partner stands within pairvia.MATE_MM is
pairvia's, also when it had to leave the two out: the partner changes the
answer, and this model knows no partner. Past that the leg is asked here.

The answer is a note, `via_singles` in the check's report, and never a
finding. A command that knows no single vias leaves `via_singles.error`.
"""
from __future__ import annotations

import math
import statistics

import pairvia
from shapely.geometry import Point
from viastub import plane_nets

RETURN_MM = 2.5           # the model's solved vias have no ground via further off than this
RETURN_MOST = 8
NUMBERS = ("notch_ghz", "lo", "hi", "z_low", "z_low_lo", "z_low_hi", "z_high", "z_high_lo", "z_high_hi")


def partners(cons: dict) -> dict[str, set]:
    """net -> the other nets of its differential pairs."""
    out: dict[str, set] = {}
    for e in cons.get("diff_pairs") or []:
        p, n = e.get("p"), e.get("n")
        if p and n:
            out.setdefault(p, set()).add(n)
            out.setdefault(n, set()).add(p)
    return out


def width(bg, v, layer: str) -> float | None:
    """The widest track of the via's net that touches it on a layer; under a pad, the net's usual track."""
    c = Point(v.at)
    w = [t.width for t in bg.tracks_of(v.net) if t.layer == layer and t.shape.distance(c) <= v.diameter / 2]
    if w:
        return max(w)
    usual = [t.width for t in bg.tracks_of(v.net)]
    if usual and any(p.drill is None and p.poly.intersects(v.poly) for p in bg.pads_of(v.net, layer=layer)):
        return statistics.median(usual)
    return None


def ask(bg, st, v, used: list[str], drill) -> tuple[dict | None, str | None]:
    """(the model's question about one via, None), or (None, why it can't be asked)."""
    if drill:
        return None, "back-drilled"
    if v.kind != "through":
        return None, "not a through via"
    board, why = pairvia.from_entry(st, used)
    if board is None:
        return None, why
    ends = (used[0], used[-1]) if used[0] == st.layers[0] else (used[-1], used[0])
    w = [width(bg, v, la) for la in ends]
    for la, x in zip(ends, w):
        if x is None:
            return None, f"no track or pad of its net feeds it on {la}"
    gaps = []
    for la in (x for x in st.layers if x not in used):
        d = [z.fill_on(la).distance(Point(v.at)) for z in bg.zones_of() if z.net != v.net and la in z.layers]
        d = [x for x in d if x > 1e-6]
        if d:
            gaps.append(min(d))
    if not gaps:
        return None, "no plane fill found around it, so its opening in the planes is not known"
    nets = plane_nets(bg, v)
    near = sorted(math.dist(g.at, v.at) for g in bg.vias_of() if g.net in nets and g.kind == "through")
    near = [d for d in near if d <= RETURN_MM][:RETURN_MOST]
    h, er, out = board
    return {"h": h, "er": er, "out": out, "barrel_bot": st.layers[-1], "drill": v.drill, "pad": v.diameter,
            "antipad": round(2 * statistics.median(gaps), 4), "w_in": w[0], "w_out": w[1], "returns": len(near),
            "return_r": round(statistics.fmean(near), 4) if near else 0.0}, None


def answers(cmd: list[str], vias: list[dict], timeout: float = pairvia.TIMEOUT_S) -> tuple[str, list[dict]]:
    """(the model's id, one answer per via). Raises ValueError with one plain line on anything else."""
    got = pairvia.run(cmd, {"pairs": [], "vias": vias}, timeout)
    if isinstance(got, dict) and "vias" not in got:
        raise ValueError("the model's command answers via pairs only")
    try:
        rows = [{"band": str(a["band"]), "text": str(a["text"]), **{k: float(a[k]) for k in NUMBERS if k in a}}
                for a in got["vias"]]
        model = str(got.get("model"))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"the model's answer is not what singlevia.py describes: {type(e).__name__}: {e}") from None
    if len(rows) != len(vias):
        raise ValueError(f"the model answered {len(rows)} vias of {len(vias)}")
    return model, rows


def note(bg, st, cons: dict, fast: dict, cmd: list[str], timeout: float = pairvia.TIMEOUT_S) -> dict:
    """`via_singles` for the report; `fast` as in pairvia.note."""
    todo, left = [], []
    mates = partners(cons)
    for net, f in fast.items():
        others = [m.at for o in mates.get(net, ()) for m in bg.vias_of(o)]
        for v, used, drill in f["vias"]:
            if any(math.dist(v.at, at) <= pairvia.MATE_MM for at in others):
                continue
            row = {"net": net, "at": [round(c, 4) for c in v.at], "uuid": v.uuid,
                   "knee_ghz": None if f["knee"] is None else round(f["knee"], 3)}
            q, why = ask(bg, st, v, used, drill)
            if q is None:
                left.append({**row, "why": why})
            else:
                todo.append((row, q))
    out = {"vias": [], "left_out": left}
    if not todo:
        return out
    try:
        out["model"], rows = answers(cmd, [q for _, q in todo], timeout)
    except ValueError as e:
        return {**out, "error": str(e)}
    for (row, q), a in zip(todo, rows):
        text = f"{row['net']} at ({row['at'][0]:g}, {row['at'][1]:g}): {a['text']}"
        if a["band"] in ("dip", "unsure"):
            text += (f"; the net runs to {row['knee_ghz']:g} GHz" if row["knee_ghz"] is not None
                     else "; constraints give the net no speed")
        out["vias"].append({**row, **a, "text": text, "asked": q})
    return out
