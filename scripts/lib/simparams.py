"""Compare explicitly bound SPICE parameters with routed copper and BOM data."""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path

import checklib
import simtol


def _part(ws, binding):
    if not isinstance(binding, list) or len(binding) != 2 or not all(isinstance(x, str) and x for x in binding):
        raise ValueError("expected [designator, field]")
    ref, field = binding
    with (ws / "fab" / "BOM.csv").open(encoding="utf-8-sig", newline="") as fh:
        rows = [row for row in csv.DictReader(fh)
                if ref in re.split(r"[,;\s]+", row.get("Designator") or "")]
    if len(rows) != 1:
        raise ValueError(f"{ref} missing or ambiguous in BOM.csv")
    row = rows[0]
    code = (row.get("LCSC Part #") or row.get("LCSC") or row.get("MPN") or "").strip()
    if not code or "/" in code or "\\" in code:
        raise ValueError(f"{ref} has no usable part number")
    data = checklib.load_json(ws / "parts" / f"{code}.json", "part extraction")
    for key in field.split("."):
        data = data[int(key)] if isinstance(data, list) else data[key]
    if isinstance(data, dict):
        data = str(data["value"]) + str(data.get("unit", ""))
    token = str(data).strip().replace("μ", "u")
    # A farad unit on a datasheet is not SPICE's femto multiplier.
    if token.endswith("F"):
        token = token[:-1]
    value = simtol.spice_number(token.replace(" ", ""))
    if value is None:
        raise ValueError(f"{ref} {field} is not numeric")
    return value


def _copper(kicad, net):
    import geom
    import impedance

    boards = list(kicad.glob("*.kicad_pcb"))
    if len(boards) != 1 or not isinstance(net, str) or not net:
        raise ValueError("expected one .kicad_pcb and a net name")
    bg = geom.load_board(boards[0])
    path = checklib.find_constraints(boards[0]) or kicad.parent / "architecture" / "constraints.json"
    cfg = checklib.load_json(path, "constraints").get("stackup", {}) if path.exists() else {}
    lengths = {}
    for track in bg.tracks_of(net):
        key = (track.layer, track.width)
        lengths[key] = lengths.get(key, 0) + track.length
    if not lengths:
        raise ValueError(f"no routed tracks for {net}")
    total = 0.0
    st = bg.stackup
    for (layer, width), length in lengths.items():
        above, below = st.adjacent(layer)
        if above and below:
            raise ValueError(f"{layer} is not a microstrip layer")
        ref = above or below
        spec = cfg.get(layer, cfg)
        h = spec.get("h_mm", spec.get("h"))
        er = spec.get("er", spec.get("epsilon_r"))
        if h is None or er is None:
            if st.assumed or not ref:
                raise ValueError("need stackup h_mm and er or an explicit board stackup")
            h, er = st.height_between(layer, ref), st.epsilon_between(layer, ref)
        line = impedance.field_microstrip(width, float(h), st.copper_thickness.get(layer, 0.035), float(er))
        # C' = 1 / (Z0 * propagation velocity), length in metres.
        total += length * 1e-3 * math.sqrt(line["eps_eff"]) / (299792458 * line["z0"])
    return total


def compare(cir: Path, sidecar) -> list[dict]:
    if not isinstance(sidecar, dict) or not {"part_params", "board_params"}.intersection(sidecar):
        return []
    text = re.sub(r"\r?\n[ \t]*\+", " ", cir.read_text(encoding="utf-8"))
    params = simtol.scan(text)["params"]
    kicad = cir.parent.parent
    findings = []
    for key, severity, limit, lookup, root in (
            ("part_params", "error", 0.01, _part, kicad.parent),
            ("board_params", "warning", 0.25, _copper, kicad)):
        bindings = sidecar.get(key, {})
        if not isinstance(bindings, dict):
            raise checklib.CheckError(f"{key} must be an object")
        for name, binding in bindings.items():
            try:
                if name.lower() not in params:
                    raise ValueError("missing or nonliteral .param")
                actual = params[name.lower()]["nom"]
                expected = lookup(root, binding)
                if not math.isfinite(expected) or not math.isfinite(actual):
                    raise ValueError("nonfinite parameter")
                if math.isclose(actual, expected, rel_tol=0, abs_tol=abs(expected) * (limit + 1e-12)):
                    continue
                detail = f"{actual:g} vs expected {expected:g} (limit {limit:.0%})"
            except (OSError, RuntimeError, ValueError, TypeError, KeyError, IndexError, AttributeError,
                    ArithmeticError, csv.Error) as exc:
                detail = f"cannot verify: {exc}"
            findings.append(checklib.violation(
                "sim", severity, None, None, binding if key == "board_params" and isinstance(binding, str) else None,
                [], f"{cir.name}: .param {name} from {binding}: {detail}", "sim.ngspice",
                kind="sim_" + key[:-1], testbench=cir.name, param=name))
    return findings
