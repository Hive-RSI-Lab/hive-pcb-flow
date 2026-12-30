"""pairvia.py - what a trained model says about the stub of each differential
via pair, for check_via_stubs (#1991).

check_via_stubs judges a stub by its quarter wave, one via at a time. That is
an upper bound on the blocked frequency: pads and the partner via pull the real
one lower. A model trained on 3D solves of via pairs gets closer. It is not
part of pcb-flow, so it sits behind a command:

  PCBFLOW_VIA_SURROGATE="/path/python /path/pair_predict.py"

The command reads {"pairs": [{h, er, out, barrel_bot, drill, pad, antipad,
pitch, oval, z_odd, returns, knee_ghz}, ...]} on stdin (mm, dielectrics from
the entry side down, the exit layer by its KiCad name counted from the entry
side, z_odd half the pair's impedance_ohm) and prints {"model": id, "pairs":
[{"band", "text", "notch_ghz", "lo", "hi", "loss_db", "loss_lo", "loss_hi",
"reflect", "reflect_lo", "reflect_hi", "no_loss"}, ...]} in the same order; all
but band and text may be missing. `returns` are the through vias on other nets
with a pour, [[x, y], ...] from the middle of the pair with y along the line
through its two vias. `knee_ghz` is left out when constraints give no speed.
loss_db is what the two vias lose at knee_ghz, reflect the share of the voltage
they send back (0 to 1), no_loss why there is neither. The line widths are the
command's to work out from z_odd: the board's own are not sent.

The answer is a note, `via_pairs` in the check's report. It never adds a
finding, and a command that fails, hangs or prints something else leaves
`via_pairs.error` and nothing more. With the variable unset the report has no
`via_pairs` at all.
"""
from __future__ import annotations

import json
import math
import os
import shlex
import statistics
import subprocess
from pathlib import Path

from shapely.geometry import Point
from viastub import plane_nets

ENV = "PCBFLOW_VIA_SURROGATE"
MATE_MM = 2.5             # a partner via further off than this is not coupled to the first
RETURN_MM = 4.0           # a ground via further off than this from both is not sent
NUMBERS = ("notch_ghz", "lo", "hi", "loss_db", "loss_lo", "loss_hi", "reflect", "reflect_lo", "reflect_hi")
TIMEOUT_S = 240


def command() -> list[str]:
    """The model's command from the environment; empty when it is switched off."""
    return [str(Path(w).expanduser()) for w in shlex.split(os.environ.get(ENV, ""))]


def mates(ps: list, ns: list) -> tuple[list[tuple], list]:
    """([(p row, n row), ...], the rows left alone): nearest first, each via once, both leaving on the same layers.
    A row is (via, used layers, back-drills)."""
    near = sorted(((math.dist(p[0].at, n[0].at), i, j) for i, p in enumerate(ps) for j, n in enumerate(ns)
                   if p[1] == n[1]), key=lambda x: x[0])
    two, pi, nj = [], set(), set()
    for d, i, j in near:
        if d <= MATE_MM and i not in pi and j not in nj:
            two.append((ps[i], ns[j]))
            pi.add(i)
            nj.add(j)
    return two, [r for i, r in enumerate(ps) if i not in pi] + [r for j, r in enumerate(ns) if j not in nj]


def _holes(bg, layer: str, nets: set) -> list:
    """The filled copper of other nets on one layer."""
    return [z.fill_on(layer) for z in bg.zones_of() if z.net not in nets and layer in z.layers]


def returns(bg, v, w) -> list[list[float]]:
    """The ground vias round a pair, nearest first, from its middle: y along the line from w to v, x across it."""
    pitch = math.dist(v.at, w.at)
    if not pitch:
        return []
    ux, uy = (v.at[0] - w.at[0]) / pitch, (v.at[1] - w.at[1]) / pitch
    nets = (plane_nets(bg, v) | plane_nets(bg, w)) - {v.net, w.net}
    got = []
    for g in bg.vias_of():
        d = min(math.dist(g.at, v.at), math.dist(g.at, w.at))
        if g.net in nets and g.kind == "through" and d <= RETURN_MM:
            x, y = g.at[0] - (v.at[0] + w.at[0]) / 2, g.at[1] - (v.at[1] + w.at[1]) / 2
            got.append((d, [round(x * uy - y * ux, 4), round(x * ux + y * uy, 4)]))
    return [xy for _, xy in sorted(got)]


def from_entry(st, used: list[str]) -> tuple[tuple[list, list, str] | None, str | None]:
    """((dielectric heights, their er, exit layer), None) counted from the outer layer the signal comes in on, or
    (None, why the model can't be asked). A via used from the bottom turns the board over."""
    names = st.layers
    h = [float(d["height"]) for d in st.stk.dielectrics]
    er = [float(d["epsilon_r"]) for d in st.stk.dielectrics]
    if len(h) != len(names) - 1:
        return None, "the stackup does not give one dielectric between each two copper layers"
    if used[0] == names[0]:
        return (h, er, used[-1]), None
    if used[-1] == names[-1]:
        return (h[::-1], er[::-1], names[len(names) - 1 - names.index(used[0])]), None
    return None, "neither end is on an outer layer"


def ask(bg, st, p, n, z_odd: float) -> tuple[dict | None, str | None]:
    """(the model's question about one pair, None), or (None, why it can't be asked)."""
    (v, used, drill), (w, _, drill2) = p, n
    names = st.layers
    if drill or drill2:
        return None, "back-drilled"
    if v.kind != "through" or w.kind != "through":
        return None, "not a through via"
    if (v.drill, v.diameter) != (w.drill, w.diameter):
        return None, "the two vias differ in size"
    board, why = from_entry(st, used)
    if board is None:
        return None, why
    h, er, out = board
    pitch = math.dist(v.at, w.at)
    nets, gaps, joined = {v.net, w.net}, [], []
    mid = ((v.at[0] + w.at[0]) / 2, (v.at[1] + w.at[1]) / 2)
    side = (-(w.at[1] - v.at[1]) / pitch, (w.at[0] - v.at[0]) / pitch) if pitch else (0.0, 0.0)
    for la in (x for x in names if x not in used):
        fills = _holes(bg, la, nets)
        d = [f.distance(Point(c)) for f in fills for c in (v.at, w.at)]
        d = [x for x in d if x > 1e-6]
        if not d:
            continue
        gaps.append(min(d))
        # one opening for both vias: no copper beside the middle, nearly as far out as the opening reaches
        beside = [Point(mid[0] + s * 0.9 * gaps[-1] * side[0], mid[1] + s * 0.9 * gaps[-1] * side[1])
                  for s in (1, -1)]
        joined.append(not any(f.intersects(q) for f in fills for q in beside))
    antipad = 2 * statistics.median(gaps) if gaps else v.diameter + 0.2
    return {"h": h, "er": er, "out": out, "barrel_bot": names[-1], "drill": v.drill, "pad": v.diameter,
            "antipad": round(antipad, 4), "pitch": round(pitch, 4), "oval": sum(joined) * 2 > len(joined),
            "z_odd": z_odd, "returns": returns(bg, v, w), "antipad_guessed": not gaps}, None


def run(cmd: list[str], question: dict, timeout: float = TIMEOUT_S) -> dict:
    """What the command prints for one question. Raises ValueError with one plain line when it prints no JSON."""
    try:
        r = subprocess.run(cmd, input=json.dumps(question), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError(f"the model gave no answer in {timeout:g} s") from None
    except OSError as e:
        raise ValueError(f"the model did not start: {e}") from None
    if r.returncode:
        raise ValueError(f"the model stopped with exit {r.returncode}: {(r.stderr.strip().splitlines() or [''])[-1]}")
    try:
        return json.loads(r.stdout)
    except ValueError as e:
        raise ValueError(f"the model's answer is not what pairvia.py describes: {type(e).__name__}: {e}") from None


def answers(cmd: list[str], pairs: list[dict], timeout: float = TIMEOUT_S) -> tuple[str, list[dict]]:
    """(the model's id, one answer per pair). Raises ValueError with one plain line on anything else."""
    got = run(cmd, {"pairs": pairs}, timeout)
    try:
        rows = [{"band": str(a["band"]), "text": str(a["text"]),
                 **{k: float(a[k]) for k in NUMBERS if k in a},
                 **({"no_loss": str(a["no_loss"])} if "no_loss" in a else {})} for a in got["pairs"]]
        model = str(got.get("model"))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"the model's answer is not what pairvia.py describes: {type(e).__name__}: {e}") from None
    if len(rows) != len(pairs):
        raise ValueError(f"the model answered {len(rows)} pairs of {len(pairs)}")
    return model, rows


def note(bg, st, cons: dict, fast: dict, cmd: list[str], timeout: float = TIMEOUT_S) -> dict:
    """`via_pairs` for the report. `fast` is {net: {"knee": GHz or None, "vias": [(via, used layers, back-drills)]}}."""
    todo, left = [], []
    seen = set()
    for e in cons.get("diff_pairs") or []:
        p, n = e.get("p"), e.get("n")
        if not (p in fast and n in fast) or (p, n) in seen:
            continue
        seen |= {(p, n), (n, p)}
        two, alone = mates(fast[p]["vias"], fast[n]["vias"])
        left += [{"net": r[0].net, "at": [round(c, 4) for c in r[0].at],
                  "why": f"no via of its partner on the same layers within {MATE_MM:g} mm"} for r in alone]
        z = e.get("impedance_ohm")
        knees = [k for k in (fast[p]["knee"], fast[n]["knee"]) if k is not None]
        for a, b in two:
            row = {"nets": [p, n], "at": [round((x + y) / 2, 4) for x, y in zip(a[0].at, b[0].at)],
                   "uuids": [a[0].uuid, b[0].uuid], "knee_ghz": round(max(knees), 3) if knees else None}
            q, why = ask(bg, st, a, b, z / 2) if isinstance(z, (int, float)) and z > 0 else \
                (None, "its diff_pairs entry has no impedance_ohm")
            if why:
                left.append({**row, "why": why})
            else:
                todo.append((row, q if row["knee_ghz"] is None else {**q, "knee_ghz": row["knee_ghz"]}))
    vias = [(r, f["knee"]) for f in fast.values() for r in f["vias"]]
    out = {"pairs": [], "left_out": left, "fast_vias": len(vias), "no_speed": sum(k is None for _, k in vias)}
    if not todo:
        return out
    guessed = [q.pop("antipad_guessed") for _, q in todo]
    try:
        out["model"], rows = answers(cmd, [q for _, q in todo], timeout)
    except ValueError as e:
        return {**out, "error": str(e)}
    for (row, q), g, a in zip(todo, guessed, rows):
        text = f"{' / '.join(row['nets'])} at ({row['at'][0]:g}, {row['at'][1]:g}): {a['text']}"
        if a["band"] in ("dip", "unsure"):
            text += (f"; the pair runs to {row['knee_ghz']:g} GHz" if row["knee_ghz"] is not None
                     else "; constraints give the pair no speed")
        if g:
            text += "; no plane fill found around it, so the opening is a guess (pad + 0.2 mm)"
        out["pairs"].append({**row, **a, "text": text, "asked": q})
    return out
