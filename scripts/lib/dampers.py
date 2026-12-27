"""Dampers to try across an entry that rings at plug-in: which parts of
reference/dampers.yaml suit a source, and each one's SPICE lines.

sim_inrush.py adds one candidate at a time to the board's own deck, from the
entry to ground, and names the smallest that keeps every pin and capacitor on
the net MARGIN under its limit. A candidate is a dict with `name`, `kind`
(rc | electrolytic | tvs), `area_mm2` and what `lines` needs of it.
"""
from __future__ import annotations

from pathlib import Path

import mlcc
import yaml

REF_YAML = Path(__file__).resolve().parents[2] / "reference" / "dampers.yaml"
# eng/sim/MEASURED.md: against published plots the ring can read low, so a
# limit is asked to be this far over the simulated peak
MARGIN = 1.35
NET = "DAMPER"          # the damper's own node: its capacitor's voltage
NODE = "n_damper"
DIODE_V = 0.7           # the forward half of a two-way TVS


def load(path: Path = REF_YAML) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _area(body) -> float:
    return body[0] * body[1]


def candidates(source_v: float, reversible: bool,
               table: dict | None = None) -> list[dict]:
    """The parts that may sit across a `source_v` entry, smallest first. A
    capacitor's rating is MARGIN over the source and no higher than it need
    be; a TVS's stand-off is the lowest that is not under the source. An entry
    that can be plugged in reversed gets no polarised part and a two-way
    TVS."""
    table = table or load()
    need = source_v * MARGIN
    out = []
    caps = [e for e in table.get("electrolytics") or []
            if e["rated_v"] >= need and not reversible]
    for kind in sorted({e["kind"] for e in caps}):
        rows = [e for e in caps if e["kind"] == kind]
        low = min(e["rated_v"] for e in rows)
        for e in rows:
            if e["rated_v"] == low:
                word = "hybrid" if kind == "hybrid" else "electrolytic"
                out.append({
                    "kind": "electrolytic", "c_f": e["c_uf"] * 1e-6,
                    "esr_ohm": e["esr_ohm"], "rated_v": e["rated_v"],
                    "mpn": e["mpn"], "area_mm2": _area(e["body"]),
                    "name": f"a {e['c_uf']:g} uF {e['rated_v']:g} V {word} "
                            f"with {e['esr_ohm']:g} ohm ESR ({e['mpn']})"})
    for c in table.get("ceramics") or []:
        if c["rated_v"] < need:
            continue
        for n in c["counts"]:
            for r in table["resistors_ohm"]:
                many = f"{n} x " if n > 1 else ""
                out.append({
                    "kind": "rc", "c_f": n * c["c_uf"] * 1e-6, "count": n,
                    "r_ohm": r, "rated_v": c["rated_v"], "mpn": c["mpn"],
                    "text": c["text"], "footprint": c["footprint"],
                    "area_mm2": n * _area(c["body"]) +
                    _area(table["resistor_body"]),
                    "name": f"{many}{c['text']} 1206 ({c['mpn']}) in series "
                            f"with {r:g} ohm"})
    tvs = table.get("tvs") or {}
    for fam in tvs.get("families") or []:
        rows = [s for s in tvs["standoffs"]
                if s["v"] >= source_v and s["v"] in fam["ipp_a"]]
        if not rows:
            continue
        s = min(rows, key=lambda x: x["v"])
        # the highest breakdown a good part may have: the worst clamp
        mpn = f"{fam['name']}{s['v']:g}{'CA' if reversible else 'A'}"
        out.append({
            "kind": "tvs", "bv": s["vbr"][1], "both_ways": reversible,
            "rs_ohm": (s["vc"] - s["vbr"][1]) / fam["ipp_a"][s["v"]],
            "mpn": mpn, "area_mm2": _area(fam["body"]),
            "name": f"an {mpn} TVS"})
    for c in out:
        c["area_mm2"] = round(c["area_mm2"], 1)
    return sorted(out, key=lambda c: (c["area_mm2"], c.get("c_f", 0.0),
                                      c.get("r_ohm", 0.0), c["name"]))


def lines(cand: dict, node: str) -> tuple[list[str], list[str]]:
    """(element lines, models) of a candidate from `node` to ground."""
    if cand["kind"] == "tvs":
        if not cand["both_ways"]:
            return [f"DDAMP 0 {node} D_DAMP"], [
                f".model D_DAMP D(IS=1e-12 N=1 BV={cand['bv']:g} IBV=1m "
                f"RS={cand['rs_ohm']:.3g})"]
        return [f"DDAMPA {NODE} {node} D_DAMP", f"DDAMPB {NODE} 0 D_DAMP"], [
            f".model D_DAMP D(IS=1e-12 N=1 BV={cand['bv'] - DIODE_V:g} "
            f"IBV=1m RS={cand['rs_ohm'] / 2:.3g})"]
    if cand["kind"] == "electrolytic":
        return [f"RDAMP {node} {NODE} {cand['esr_ohm']:g}",
                f"CDAMP {NODE} 0 {cand['c_f']:.6g}"], []
    one = mlcc.charge_expr(cand["c_f"] / cand["count"], NODE, "0",
                           footprint=cand["footprint"], value=cand["text"],
                           mpn=cand["mpn"], rated_v=cand["rated_v"])
    q = f"Q='{cand['count']}*({one})'" if one else f"{cand['c_f']:.6g}"
    return [f"RDAMP {node} {NODE} {cand['r_ohm']:g}",
            f"CDAMP {NODE} 0 {q}"], []


def attach(cand: dict, model: dict, b: dict, entry: str, nets: set[str]
           ) -> tuple[dict, dict, set[str]]:
    """The board's model, build and plug-in nets with `cand` across the
    entry; none of the three given is changed."""
    more, cards = lines(cand, model["node"][entry])
    b = b | {"lines": b["lines"] + more, "models": b["models"] + cards}
    if cand["kind"] == "tvs":
        return model, b, set(nets)
    return model | {"node": model["node"] | {NET: NODE}}, b, set(nets) | {NET}
