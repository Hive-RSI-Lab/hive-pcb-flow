#!/usr/bin/env python
"""sch_crops.py - small pictures of what an edit changed on the schematic, to look at.

ERC and the netlist don't see a drawing: text printed over text, a label lying
on a wire, a symbol on top of another. schem_lint counts the ones it knows;
this gives the drawing itself, cut down to the part that changed so a look is
cheap. Run it after every schematic edit and open each picture it lists.

Each sheet is drawn with kicad-cli at PX_PER_MM and compared with the picture
kept from the last run in --out-dir, so whatever prints differently counts: a
moved field, a deleted wire, a changed library symbol. The first run (or
--all) compares with the same page with nothing on it, so the crops cover all
that is drawn. A crop is at most TILE_W x TILE_H of paper, so the text in it
stays readable; a bigger change is cut at its emptiest line into several, each
with MARGIN around the change. A sheet that prints the same keeps the crops of
its last change, listed under `unchanged`. The page count in a title block
prints too, so a top sheet can give one tiny crop of it.

--refs draws the area around the named parts instead, changed or not, and
leaves the kept pictures alone.

Outputs in --out-dir: <sheet>-<n>.png (or refs-<sheet>-<n>.png) and last/,
the pictures and list for the next run. JSON to stdout (or --out FILE):
{script, status, input, crops:[{sheet, path, mm:[x0,y0,x1,y1], refs}],
unchanged:[{sheet, crops}], missing:[refs not found]}. `refs` are the parts
whose body is in the crop. Exit 0 = drawn, 1 = a --refs part was not found,
2 = error.

CLI:
  sch_crops.py --sch kicad/b.kicad_sch --out-dir log/sch-crops
  sch_crops.py --sch kicad/b.kicad_sch --out-dir log/sch-crops --refs U3,C12
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

import schem_layout as sl  # noqa: E402

PX_PER_MM = 10          # KiCad's 1.27 mm text is then 13 px tall
TILE_W, TILE_H = 150.0, 110.0   # mm of paper in one crop: 1500 x 1100 px
MARGIN = 8.0            # mm kept around a change: its neighbours are what it hits
CELL = 1.0              # mm: a change is located to this
LEVEL = 48              # of 255: less is not a change of ink
JOBS = 4


def _export(sch: Path, png: Path) -> None:
    """Page 1 of SCH (the sheet itself, not its children) as PNG."""
    pdf = png.with_suffix(".pdf")
    sl.kicad([sl._cli(), "sch", "export", "pdf", "-o", str(pdf), str(sch)], check=True)
    subprocess.run(["pdftoppm", "-r", str(PX_PER_MM * 25.4), "-gray", "-png", "-f", "1", "-l", "1",
                    "-singlefile", str(pdf), str(png.with_suffix(""))],
                   check=True, capture_output=True, text=True, timeout=120)
    pdf.unlink()


def _blank(sch: Path, tmp: Path) -> Path:
    """The same page with only its frame and title block, under the same name
    (the title block prints it)."""
    text = sch.read_text(encoding="utf-8")
    start = text.index("(")
    m = re.match(r"\(\s*kicad_sch", text[start:])
    if m is None:
        raise ValueError(f"{sch} is not a schematic")
    keep = [text[a:b] for h, a, b in sl.forms(text, start + m.end(), text.rindex(")"))
            if h in ("version", "generator", "generator_version", "uuid", "paper",
                     "title_block", "sheet_instances")]
    tmp.mkdir(parents=True, exist_ok=True)
    out = tmp / sch.name
    out.write_text("(kicad_sch\n" + "\n".join(keep) + "\n(lib_symbols)\n)\n", encoding="utf-8")
    return out


def _gray(png: Path) -> np.ndarray:
    with Image.open(png) as im:
        return np.asarray(im.convert("L"), dtype=np.int16)


def changed_cells(new: np.ndarray, old: np.ndarray) -> np.ndarray:
    """Which CELL squares of the page print differently. A page of another
    size is compared over both, the missing part as white paper."""
    h, w = max(new.shape[0], old.shape[0]), max(new.shape[1], old.shape[1])
    n = int(CELL * PX_PER_MM)
    page = np.full((2, -(-h // n) * n, -(-w // n) * n), 255, dtype=np.int16)
    page[0, :new.shape[0], :new.shape[1]] = new
    page[1, :old.shape[0], :old.shape[1]] = old
    diff = np.abs(page[0] - page[1]) > LEVEL
    return diff.reshape(diff.shape[0] // n, n, diff.shape[1] // n, n).any(axis=(1, 3))


def _cut(counts: np.ndarray) -> int:
    """Where to cut a row of counts in two: its emptiest place, the middle
    one of those. Never the ends, so both halves hold something."""
    mid = (len(counts) - 1) / 2
    return min(range(1, len(counts)), key=lambda i: (counts[i], abs(i - mid)))


def windows(cells: np.ndarray, x: int = 0, y: int = 0) -> list[tuple]:
    """Boxes (x0, y0, x1, y1) in mm that cover every set cell, each no more
    than a tile with its margin on."""
    ys, xs = np.nonzero(cells)
    if not len(ys):
        return []
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    part = cells[y0:y1, x0:x1]
    x, y = x + int(x0), y + int(y0)
    over_w = part.shape[1] * CELL / (TILE_W - 2 * MARGIN)
    over_h = part.shape[0] * CELL / (TILE_H - 2 * MARGIN)
    if max(over_w, over_h) <= 1:
        return [(x * CELL - MARGIN, y * CELL - MARGIN,
                 (x + part.shape[1]) * CELL + MARGIN, (y + part.shape[0]) * CELL + MARGIN)]
    if over_w >= over_h:
        c = _cut(part.sum(axis=0))
        return windows(part[:, :c], x, y) + windows(part[:, c:], x + c, y)
    c = _cut(part.sum(axis=1))
    return windows(part[:c], x, y) + windows(part[c:], x, y + c)


def merged(boxes: list[tuple]) -> list[tuple]:
    """The boxes with those joined that fit in one tile together, nearest
    fit first: cutting at empty lines leaves slivers."""
    boxes = list(boxes)
    while True:
        best = None
        for i, a in enumerate(boxes):
            for j, b in enumerate(boxes[i + 1:], i + 1):
                u = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                w, h = u[2] - u[0], u[3] - u[1]
                if w <= TILE_W and h <= TILE_H and (best is None or w * h < best[0]):
                    best = (w * h, i, j, u)
        if best is None:
            return sorted(boxes, key=lambda b: (b[1], b[0]))
        _, i, j, u = best
        boxes[i] = u
        del boxes[j]


def _bodies(sch: Path) -> list[tuple]:
    return [(s.ref, s.body_box()) for s in sl.Sheet(sch).syms if not s.is_power]


def _save(img: np.ndarray, boxes: list[tuple], stem: str, sheet: str, out: Path,
          bodies: list[tuple]) -> list[dict]:
    crops = []
    page = Image.fromarray(img.astype(np.uint8))
    for i, (x0, y0, x1, y1) in enumerate(boxes, 1):
        x0, y0 = max(x0, 0.0), max(y0, 0.0)
        x1, y1 = min(x1, page.width / PX_PER_MM), min(y1, page.height / PX_PER_MM)
        if x1 <= x0 or y1 <= y0:
            continue        # what went lay off today's smaller page
        path = out / f"{stem}-{i}.png"
        page.crop(tuple(round(v * PX_PER_MM) for v in (x0, y0, x1, y1))).save(path)
        inside = {r for r, b in bodies if b[0] < x1 and b[2] > x0 and b[1] < y1 and b[3] > y0}
        crops.append({"sheet": sheet, "path": str(path),
                      "mm": [round(v, 1) for v in (x0, y0, x1, y1)],
                      "refs": sorted(inside)})
    return crops


def _names(files: list[Path], top: Path) -> list[str]:
    """One file stem per sheet: its path from the top sheet, flattened."""
    out = []
    for f in files:
        try:
            rel = f.resolve().relative_to(top.resolve().parent)
        except ValueError:
            rel = Path(f.name)
        name = re.sub(r"[^\w.-]+", "_", str(rel.with_suffix("")))
        while name in out:
            name += "_"
        out.append(name)
    return out


def run(top: Path, out: Path, refs: list[str] | None = None, everything: bool = False) -> dict:
    if not top.is_file():
        raise FileNotFoundError(top)
    files = sl.sheet_files(top)
    stems = _names(files, top)
    last = out / "last"
    last.mkdir(parents=True, exist_ok=True)
    state_file = last / "crops.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    res = {"script": "sch_crops", "status": "pass", "input": str(top),
           "crops": [], "unchanged": [], "missing": []}
    with tempfile.TemporaryDirectory() as td, ThreadPoolExecutor(JOBS) as pool:
        tmp = Path(td)
        bodies = [_bodies(f) for f in files]
        first = [refs is None and (everything or not (last / f"{s}.png").exists()) for s in stems]
        jobs = []
        for f, s, fresh, own in zip(files, stems, first, bodies):
            if refs is not None and not any(r in refs for r, _ in own):
                continue
            jobs.append(pool.submit(_export, f, tmp / f"{s}.png"))
            if fresh:
                jobs.append(pool.submit(_export, _blank(f, tmp / "blank" / s),
                                        tmp / "blank" / f"{s}.png"))
        for j in jobs:
            j.result()
        for f, s, fresh, own in zip(files, stems, first, bodies):
            png = tmp / f"{s}.png"
            if not png.exists():
                continue
            img = _gray(png)
            if refs is not None:
                cells = np.zeros((int(img.shape[0] / PX_PER_MM / CELL) + 1,
                                  int(img.shape[1] / PX_PER_MM / CELL) + 1), dtype=bool)
                for r, b in own:
                    if r in refs:
                        x0, y0, x1, y1 = (int(max(v, 0) / CELL) for v in b)
                        cells[y0:y1 + 1, x0:x1 + 1] = True
                for p in out.glob(f"refs-{s}-*.png"):
                    if re.fullmatch(r"\d+", p.stem[len(f"refs-{s}-"):]):
                        p.unlink()
                res["crops"] += _save(img, merged(windows(cells)), f"refs-{s}", f.name, out, own)
                continue
            old = _gray(tmp / "blank" / f"{s}.png" if fresh else last / f"{s}.png")
            boxes = merged(windows(changed_cells(img, old)))
            if not boxes:
                res["unchanged"].append({"sheet": f.name,
                                         "crops": [str(out / c) for c in state.get(s, [])]})
            else:
                for c in state.get(s, []):
                    (out / c).unlink(missing_ok=True)
                crops = _save(img, boxes, s, f.name, out, own)
                state[s] = [Path(c["path"]).name for c in crops]
                res["crops"] += crops
                state_file.write_text(json.dumps(state, indent=1), encoding="utf-8")
            (last / f"{s}.png").write_bytes(png.read_bytes())
    if refs is None:
        for s in [s for s in state if s not in stems]:      # a sheet that went
            for c in state.pop(s):
                (out / c).unlink(missing_ok=True)
            (last / f"{s}.png").unlink(missing_ok=True)
        state_file.write_text(json.dumps(state, indent=1), encoding="utf-8")
    else:
        found = {r for own in bodies for r, _ in own}
        res["missing"] = [r for r in refs if r not in found]
        if res["missing"]:
            res["status"] = "violations"
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sch", required=True, type=Path, help="top .kicad_sch (its sheets follow)")
    ap.add_argument("--out-dir", required=True, type=Path,
                    help="where the pictures go; keep it from run to run")
    ap.add_argument("--refs", help="comma-separated parts to draw instead of the change")
    ap.add_argument("--all", action="store_true", help="draw everything, not just the change")
    ap.add_argument("--out", type=Path, help="write JSON here instead of stdout")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    refs = [r.strip() for r in a.refs.split(",") if r.strip()] if a.refs is not None else None
    try:
        if refs is not None and (a.all or not refs):
            raise ValueError("--refs needs part names, and does not go with --all")
        res = run(a.sch, a.out_dir, refs, a.all)
    except subprocess.CalledProcessError as e:
        res = {"script": "sch_crops", "status": "error",
               "error": f"{Path(str(e.cmd[0])).name}: {(e.stderr or '').strip()[-500:]}"}
    except Exception:  # noqa: BLE001
        res = {"script": "sch_crops", "status": "error", "error": traceback.format_exc()[-2000:]}
    text = json.dumps(res, indent=1)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return {"pass": 0, "violations": 1}.get(res["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
