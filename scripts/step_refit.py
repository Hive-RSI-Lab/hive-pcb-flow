#!/usr/bin/env python
"""step_refit.py - a library part's STEP stands where its WRL stands.

The hit (#1657): a footprint names the .wrl, and its (offset)/(rotate) are
fitted to that file, but `kicad-cli pcb export step --subst-models` swaps in
the .step of the same name. EasyEDA's two files often have different origins:
of 59 different parts in three boards' libraries 31 STEPs stood more than
0.05 mm from their WRL, a TO-252 by 5.1 mm, an 8-way XH header by 9.1 mm, a
1210 capacitor sunk 1.25 mm into the board. The render looks right and the
STEP, with the enclosure fitted to it, is wrong.

For every shown model a library footprint names as .wrl with a .step/.stp of
the same name beside it:
  match   the STEP's box (its B-rep vertices and the true extremes of its
          arcs) is laid on the WRL's: same size (SIZE_MM), so the same body,
          then the same xy centre and the same lowest point. On 59 parts that
          is where KiCad's own STEP export puts them within 0.01 mm. A
          quarter turn is taken only when it lays TURN_GAIN more of the
          vertices on the WRL's points than the body as drawn does.
  refit   a STEP off by more than TOL_MM is turned and moved onto the WRL:
          every 3-component CARTESIAN_POINT, and every DIRECTION when
          turned, EXCEPT the AXIS2_PLACEMENT_3D listed in a
          *SHAPE_REPRESENTATION. A STEP reader applies that placement on top,
          so moving it too doubles the shift.
  proof   the new text is read back and must stand on its WRL before it is
          written; anything else leaves the file alone.
Left as it is and listed in `left`: a STEP whose body is another one than the
WRL's (EasyEDA swapped the model) and stands elsewhere, an assembly (its parts
have placements of their own), a file whose top placement isn't at the
origin or that can't be read, and a STEP that
another footprint names directly, whose (offset) is fitted to the STEP.
Idempotent; lib_pull.py runs it on every part it pulls or restores.

CLI: --lib lib/<name>.pretty [--footprint NAME ...] [--dry-run] [--out F]
     exit 0 nothing off (or all refitted) / 1 some left, or off under
     --dry-run / 2 error
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import modelgeom  # noqa: E402

TOL_MM = 0.05            # mm: a STEP this near its WRL is on it
SIZE_MM = 0.15           # mm: boxes this alike are the same body (the worst
#                          true pair of the 59 differs by 0.10)
NEAR_MM = 0.03           # mm: a vertex this near a WRL point is on it
TURN_GAIN = 0.05         # a turn must lay this much more of the vertices
IN_PLACE_MM = 0.3        # mm: another body whose box is this near is in place
PROOF_MM = 0.01          # mm: the moved text's box against the WRL's
STEP_SUFFIXES = (".step", ".stp", ".STEP", ".STP")

_N = modelgeom._NUM
_CP = re.compile(r"(#(\d+)\s*=\s*CARTESIAN_POINT\s*\(\s*'(?:[^']|'')*'\s*,\s*\(\s*)"
                 rf"({_N})\s*,\s*({_N})\s*,\s*({_N})(\s*\)\s*\)\s*;)")
_DIR = re.compile(_CP.pattern.replace("CARTESIAN_POINT", "DIRECTION"))
_VERTEX = re.compile(r"#(\d+)\s*=\s*VERTEX_POINT\s*\(\s*'(?:[^']|'')*'\s*,"
                     r"\s*#(\d+)\s*\)")
_CIRCLE = re.compile(r"#(\d+)\s*=\s*CIRCLE\s*\(\s*'(?:[^']|'')*'\s*,\s*#(\d+)"
                     rf"\s*,\s*({_N})\s*\)")
_EDGE = re.compile(r"=\s*EDGE_CURVE\s*\(\s*'(?:[^']|'')*'\s*,\s*#(\d+)\s*,"
                   r"\s*#(\d+)\s*,\s*#(\d+)\s*,\s*\.([TF])\.\s*\)")
# an edge's curve written with its surfaces: the 3D curve comes first
_ON_SURFACE = re.compile(r"#(\d+)\s*=\s*(?:SURFACE|SEAM|INTERSECTION)_CURVE"
                         r"\s*\(\s*'(?:[^']|'')*'\s*,\s*#(\d+)")
_REP = re.compile(r"=\s*[A-Z_0-9]*SHAPE_REPRESENTATION\s*\(([^;]*)\)\s*;")
_AXIS = re.compile(r"#(\d+)\s*=\s*AXIS2_PLACEMENT_3D\s*\(([^;]*)\)\s*;")
_REF = re.compile(r"#(\d+)")
_ASSEMBLY = re.compile(r"=\s*(?:NEXT_ASSEMBLY_USAGE_OCCURRENCE|MAPPED_ITEM|"
                       r"ITEM_DEFINED_TRANSFORMATION)\s*\(")
_MODEL = re.compile(r'\(\s*model\s+(?:"((?:[^"\\]|\\.)*)"|([^\s()]+))')


class RefitError(ValueError):
    pass


def _read(path: Path) -> str:
    # latin-1 and newline="": every byte, and each CRLF, comes back as it was
    with open(path, encoding="latin-1", newline="") as f:
        return f.read()


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    if n == 0:
        raise RefitError("a zero direction in the STEP")
    return v / n


def step_points(text: str) -> tuple[np.ndarray, int]:
    """(points in mm, n): the B-rep's n vertices, then the extremes of its
    circular edges. Their box is the body's: a full-circle edge has one
    vertex, and a cylinder's vertices alone can miss half its width."""
    def xyz(rx):
        return {m[2]: np.array([float(m[3]), float(m[4]), float(m[5])])
                for m in rx.finditer(text)}
    at, dirs = xyz(_CP), xyz(_DIR)
    axes = {m[1]: _REF.findall(m[2]) for m in _AXIS.finditer(text)}
    circles = {m[1]: (m[2], float(m[3])) for m in _CIRCLE.finditer(text)}
    curve3d = dict(_ON_SURFACE.findall(text))
    vert = {m[1]: at[m[2]] for m in _VERTEX.finditer(text) if m[2] in at}
    pts = list(vert.values())
    n = len(pts)
    for a, b, curve, sense in _EDGE.findall(text):
        curve = curve3d.get(curve, curve)
        refs = axes.get(circles.get(curve, ("",))[0], ())
        if len(refs) != 3 or a not in vert or b not in vert:
            continue
        r, o = circles[curve][1], at[refs[0]]
        z, x = _unit(dirs[refs[1]]), dirs[refs[2]]
        x = _unit(x - z * (x @ z))
        y = np.cross(z, x)
        p, q = (vert[a] - o, vert[b] - o) if sense == "T" else (vert[b] - o, vert[a] - o)
        start = math.atan2(p @ y, p @ x)
        span = math.tau if a == b else (math.atan2(q @ y, q @ x) - start) % math.tau
        for k in range(3):
            top = math.atan2(y[k], x[k])
            for t in (top, top + math.pi):
                if (t - start) % math.tau <= span:
                    pts.append(o + r * (x * math.cos(t) + y * math.sin(t)))
    return np.array(pts, float).reshape(-1, 3) * modelgeom._step_unit(text), n


def wrl_points(path: Path) -> np.ndarray:
    mesh = modelgeom.load(path)
    if mesh is None or mesh.kind != "vrml":
        raise RefitError(f"no VRML geometry in {path.name}")
    return np.array(sorted({p for f in mesh.faces for p in f}), float)


def _turned(p: np.ndarray, deg: int) -> np.ndarray:
    x, y, z = p.T
    return np.stack({0: (x, y, z), 90: (-y, x, z), 180: (-x, -y, z),
                     270: (y, -x, z)}[deg], axis=1)


def _onto(p: np.ndarray, w: np.ndarray) -> tuple[np.ndarray, float]:
    """(shift, size): what puts p's box on w's (xy centre, lowest point), and
    the most their sizes differ on an axis."""
    a0, a1, b0, b1 = p.min(0), p.max(0), w.min(0), w.max(0)
    shift = (b0 + b1 - a0 - a1) / 2
    shift[2] = b0[2] - a0[2]
    return shift, float(np.abs((b1 - b0) - (a1 - a0)).max())


def match(pts: np.ndarray, n: int, wrl: np.ndarray) -> dict | None:
    """{turn, shift, share} that puts the STEP on the WRL; None when no
    quarter turn gives it the WRL's size."""
    from scipy.spatial import cKDTree
    tree, best = cKDTree(wrl), None
    for deg in (0, 90, 180, 270):
        p = _turned(pts, deg)
        shift, size = _onto(p, wrl)
        if size > SIZE_MM:
            continue
        share = float(np.mean(tree.query(p[:n] + shift)[0] <= NEAR_MM))
        if best is None or share > best["share"] + TURN_GAIN:
            best = {"turn": deg, "shift": shift, "share": share}
    return best


def _placement_ids(text: str) -> set[str]:
    """The point and directions of the placements a *SHAPE_REPRESENTATION
    lists: the reader applies those on top of the body."""
    listed = {i for m in _REP.finditer(text) for i in _REF.findall(m[1])}
    own, body = set(), {m[2] for m in _VERTEX.finditer(text)}
    for m in _AXIS.finditer(text):
        (own if m[1] in listed else body).update(_REF.findall(m[2]))
    if own & body:
        raise RefitError("the representation's own placement shares a point "
                         "or direction with the body")
    return own


def _at_origin(text: str) -> bool:
    """Whether every placement a *SHAPE_REPRESENTATION lists is the identity,
    so the body stands where its points say."""
    at = {m[2]: [float(m[k]) for k in (3, 4, 5)] for m in _CP.finditer(text)}
    dirs = {m[2]: [float(m[k]) for k in (3, 4, 5)] for m in _DIR.finditer(text)}
    listed = {i for m in _REP.finditer(text) for i in _REF.findall(m[1])}
    for m in _AXIS.finditer(text):
        if m[1] in listed:
            got = [(at.get(i) or dirs.get(i)) for i in _REF.findall(m[2])]
            for v, want in zip(got, ([0, 0, 0], [0, 0, 1], [1, 0, 0])):
                if v is None or np.abs(np.subtract(v, want)).max() > 1e-6:
                    return False
    return True


def _num(v: float) -> str:
    s = f"{v:.12f}".rstrip("0")
    return "0." if s in ("-0.", "0.") else s


def moved(text: str, turn: int, shift) -> str:
    """The STEP text turned about Z, then shifted (mm)."""
    keep = _placement_ids(text)
    t = np.asarray(shift, float) / modelgeom._step_unit(text)

    def rewrite(by):
        def one(m):
            if m[2] in keep:
                return m[0]
            p = _turned(np.array([[float(m[k]) for k in (3, 4, 5)]]), turn)[0] + by
            return m[1] + ", ".join(map(_num, p)) + m[6]
        return one

    text = _CP.sub(rewrite(t), text)
    return _DIR.sub(rewrite(0.0), text) if turn else text


def _load(wrl: Path, step: Path):
    text = _read(step)
    if not text.lstrip().startswith("ISO-10303"):
        raise RefitError(f"{step.name} is not a plain STEP file")
    (pts, n), w = step_points(text), wrl_points(wrl)
    if n < 4 or len(w) < 4:
        raise RefitError(f"{step.name}: too few vertices to match")
    if not _ASSEMBLY.search(text) and not _at_origin(text):
        raise RefitError(f"{step.name}: its top placement isn't at the origin, "
                         "so its points don't say where the body stands")
    return text, pts, n, w, match(pts, n, w)


def _judge(text, pts, w, fit) -> dict:
    if fit is None:
        shift, size = _onto(pts, w)
        far = max(size, float(np.abs(shift).max()))
        if far <= IN_PLACE_MM:
            return {"state": "ok"}
        return {"state": "other", "msg": f"another body than the WRL's: its box "
                f"differs by {size:.2f} mm in size and stands "
                f"{float(np.linalg.norm(shift)):.2f} mm away"}
    off = float(np.linalg.norm(fit["shift"]))
    if fit["turn"] == 0 and off <= TOL_MM:
        return {"state": "ok"}
    row = {"turn": fit["turn"], "off_mm": round(off, 3),
           "shift_mm": [round(float(x), 3) + 0.0 for x in fit["shift"]]}
    if _ASSEMBLY.search(text):
        return {"state": "other", **row, "msg": "off its WRL, and an assembly "
                "(its parts have placements of their own): move it by hand"}
    turn = f"turned {fit['turn']} deg and " if fit["turn"] else ""
    return {"state": "off", **row,
            "msg": f"the STEP stands {turn}{off:.2f} mm from its WRL"}


def compare(wrl: Path, step: Path) -> dict:
    """{state: ok | off | other, msg, turn, off_mm, shift_mm} of a STEP
    against its WRL. RefitError when either can't be judged."""
    text, pts, _, w, fit = _load(wrl, step)
    return _judge(text, pts, w, fit)


def refit(wrl: Path, step: Path, dry_run: bool = False) -> dict:
    """compare(), and a STEP that is off is moved onto its WRL."""
    text, pts, n, w, fit = _load(wrl, step)
    row = _judge(text, pts, w, fit)
    if row["state"] != "off":
        return row
    new = moved(text, fit["turn"], fit["shift"])
    got, k = step_points(new)
    want = _turned(pts, fit["turn"]) + fit["shift"]
    # vertices one by one; the arcs' extremes only as a box, since one that
    # falls on an arc's own end may be counted or not
    if k != n or np.abs(got[:n] - want[:n]).max() > PROOF_MM or max(
            np.abs(got.min(0) - want.min(0)).max(),
            np.abs(got.max(0) - want.max(0)).max()) > PROOF_MM:
        raise RefitError(f"{step.name}: the moved text doesn't read back, left alone")
    if not dry_run:
        with open(step, "w", encoding="latin-1", newline="") as f:
            f.write(new)
    return row


def _named(fp_file: Path) -> list[str]:
    return [(a or b).replace("\\", "/") for a, b in
            _MODEL.findall(fp_file.read_text(encoding="utf-8", errors="replace"))]


def twin(wrl: Path) -> Path | None:
    return next((p for s in STEP_SUFFIXES if (p := wrl.with_suffix(s)).is_file()), None)


def refit_lib(pretty: Path, names: list[str] | None = None,
              dry_run: bool = False) -> dict:
    """refit() over the models of a .pretty (only `names` when given)."""
    import check_model_fit
    import fpfix
    files = sorted(Path(pretty).glob("*.kicad_mod"))
    # a footprint of a sibling library may name this library's STEP too
    direct = {p.rsplit("/", 1)[-1]
              for f in Path(pretty).resolve().parent.glob("*.pretty/*.kicad_mod")
              for p in _named(f) if p.lower().endswith((".step", ".stp"))}
    if names is not None:
        want = {fpfix._fp_stem(n) for n in names}
        files = [f for f in files if fpfix._fp_stem(f.name) in want]
    lib3d = {d.resolve() for d in Path(pretty).resolve().parent.glob("*.3dshapes")}
    seen: set[Path] = set()
    out = {"checked": 0, "refitted": [], "left": []}
    for f in files:
        for path in _named(f):
            if not path.lower().endswith(".wrl"):
                continue
            wrl = check_model_fit.lib_model_file(path, f)
            if wrl is None or wrl.resolve() in seen \
                    or wrl.resolve().parent not in lib3d:
                continue
            seen.add(wrl.resolve())
            step = twin(wrl)
            if step is None:
                continue
            out["checked"] += 1
            row = {"footprint": f.stem, "model": step.name}
            try:
                named = step.name in direct
                got = refit(wrl, step, dry_run=dry_run or named)
                if named and got["state"] == "off":
                    got = {**got, "state": "other", "msg": got["msg"] + ", but a "
                           "footprint names the STEP itself: make them agree by hand"}
            except (OSError, ValueError, KeyError) as exc:
                got = {"state": "other", "msg": f"{type(exc).__name__}: {exc}"}
            if got["state"] == "off":
                out["refitted"].append({**row, **got})
            elif got["state"] == "other":
                out["left"].append({**row, **got})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lib", required=True, help="the footprint library, lib/<name>.pretty")
    ap.add_argument("--footprint", nargs="+", help="only these footprints")
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    ap.add_argument("--out", help="write the JSON here instead of stdout")
    args = ap.parse_args(argv)
    try:
        lib = Path(args.lib)
        if not lib.is_dir():
            raise RefitError(f"no such library: {lib}")
        rep = refit_lib(lib, args.footprint, dry_run=args.dry_run)
        bad = bool(rep["left"] or (args.dry_run and rep["refitted"]))
        rep = {"script": "step_refit", "status": "violations" if bad else "pass",
               "dry_run": args.dry_run, **rep}
    except Exception as exc:  # noqa: BLE001 - contract: any error -> exit 2
        print(json.dumps({"script": "step_refit", "status": "error",
                          "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    text = json.dumps(rep, indent=1, ensure_ascii=True)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        print(text)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
