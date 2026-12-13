"""zrules - the per-layer impedance geometry rules_gen writes into a
.kicad_dru, read back for the routers (#489).

rules_gen sizes a controlled-impedance net per stripline layer (#323) and
writes it as layer-scoped DRU rules:

  aiee_diff_w_<pair>_<tag>     track_width (min/opt/max)  (layer "In2.Cu")
  aiee_diff_gap_<pair>_<tag>   diff_pair_gap (min/opt)    (layer "In2.Cu")
  aiee_z<ohm>_w_<tag>          track_width (min/opt/max)  (layer "In2.Cu")

KiCad's DRC grades against exactly these rules, so the routers read the
same text instead of re-solving: route_critical (KRT) and route_auto's DSN
then draw each layer at the width DRC wants, and can never disagree with
rules_gen or with DRC.

layer_geometry(dru_text) -> {net: {layer: {"width_mm", "width_min_mm",
"width_max_mm", "gap_mm"?, "gap_min_mm"?}}}; the opt value is the width
(or gap) solved for the target impedance.
"""
from __future__ import annotations

import re
from pathlib import Path

from routelib import DruList, dru_forms, dru_tree

_QUOTED_LAYER_RE = re.compile(r'\s*layer\s+"')
_VAL_RE = re.compile(r"\((min|opt|max)\s+([\d.]+)\s*mm\)")
_NET_RE = re.compile(r"\.NetName\s*==\s*'([^']+)'")
_NAME_RE = re.compile(r"^aiee_(diff_w|diff_gap|z[0-9p]+_w)_")


def layer_geometry(dru_text: str) -> dict[str, dict[str, dict]]:
    """Per-net, per-layer impedance geometry from rules_gen's layer-scoped
    rules. Only rules named aiee_diff_w_/aiee_diff_gap_/aiee_z*_w_ that carry
    a quoted (layer "X") and an (opt ...) value count; a later rule for the
    same net/layer wins, as in KiCad."""
    out: dict[str, dict[str, dict]] = {}
    # each rule read as its own balanced form (#1564): KiCad lets a rule
    # close anywhere, so one closed inline must not run on into the next
    for form in dru_forms(dru_text or ""):
        tree = dru_tree(form)
        if not (len(tree) > 2 and tree[0] == "rule" and isinstance(tree[1], str)):
            continue
        kind = _NAME_RE.match(tree[1])
        nodes = [n for n in tree[2:] if isinstance(n, DruList) and len(n) > 1]
        lay = next((n for n in nodes if n[0] == "layer" and isinstance(n[1], str)
                    and _QUOTED_LAYER_RE.match(n.raw)), None)
        con = next((n for n in nodes if n[0] == "constraint"
                    and n[1] in ("track_width", "diff_pair_gap")), None)
        if not (kind and lay and con):
            continue
        vals = {k: float(v) for k, v in _VAL_RE.findall(con.raw)}
        if "opt" not in vals:
            continue
        cond = next((n[1] for n in nodes if n[0] == "condition"
                     and isinstance(n[1], str)), "")
        # the BGA neck-down clause names courtyards, not nets: only the
        # NetName terms before it are members
        nets = _NET_RE.findall(cond.split("&& !(")[0])
        layer = lay[1]
        for net in nets:
            g = out.setdefault(net, {}).setdefault(layer, {})
            if con[1] == "track_width":
                g["width_mm"] = vals["opt"]
                g["width_min_mm"] = vals.get("min", vals["opt"])
                g["width_max_mm"] = vals.get("max", vals["opt"])
            else:
                g["gap_mm"] = vals["opt"]
                g["gap_min_mm"] = vals.get("min", vals["opt"])
    return out


def board_layer_geometry(pcb: Path) -> dict[str, dict[str, dict]]:
    """layer_geometry of the board's sibling .kicad_dru ({} when absent)."""
    dru = Path(pcb).with_suffix(".kicad_dru")
    if not dru.is_file():
        return {}
    return layer_geometry(dru.read_text(encoding="utf-8"))


def layer_widths(geo: dict[str, dict[str, dict]], nets) -> dict[str, float]:
    """{layer: width} the nets share (a pair's two halves carry the same
    rules). A layer whose widths differ between the nets takes the widest
    (a wider leg stays inside a +-10 % window better than a narrower one
    below the floor); a layer only one net has still counts."""
    out: dict[str, float] = {}
    for net in nets:
        for layer, g in (geo.get(net) or {}).items():
            if "width_mm" in g:
                out[layer] = max(out.get(layer, 0.0), g["width_mm"])
    return out
