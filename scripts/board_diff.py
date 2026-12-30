#!/usr/bin/env python
"""board_diff.py - what changed between two versions of a board: a picture and a list.

    board_diff.py HEAD board.kicad_pcb            the last commit and the file now
    board_diff.py before.kicad_pcb board.kicad_pcb
    board_diff.py main:kicad/old.kicad_pcb board.kicad_pcb      (git's REV:PATH)

Writes `<stem>_diff.png`, the whole board with what was added, removed, moved
or changed marked on it, then the first `--crops` changed areas close up,
before and after (parts first, then routing and zones), and
`<stem>_diff.json`, every change with its place on the board. Kelvin draws
both (`kelvin pcb diff`, lib/kelvin_0_2_3/). Without it this script errors.

Post the picture when you change a board someone has already seen. Read the
list first, for changes you did not mean to make.

It compares the board files only. Net classes and design rules are in the
.kicad_pro, so a change there is NOT shown.

JSON to stdout (or --out FILE): {script, status, old, new, summary, total,
changes: {category: [{name, change, times}]}, more, picture, list}. Changes
that read the same are one row (`times`: 40 vias added to GND), at most ROWS
to a category; `more` counts the rows left out, and `list` has them all.
Exit 0 = both files written (also when nothing changed), 2 = error.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import env  # noqa: E402
from checklib import emit  # noqa: E402

ROWS = 15
TIMEOUT_S = 300         # a 4-layer board with 400 changes took 28 s on a busy machine

MISSING = ("no Kelvin: fetch it with scripts/lib/kelvin_0_2_3/fetch.sh or "
           "point HWDE_KELVIN at a kelvin")
# Kelvin draws through Vulkan, which a server install often has no driver for
NO_DRIVER = ("Kelvin found no Vulkan driver to draw with. No graphics card is needed: "
             "install Mesa's software driver (mesa-vulkan-drivers on Rocky, Fedora, "
             "Debian and Ubuntu; vulkan-swrast on Arch) and run this again")


class DiffError(RuntimeError):
    """The two versions could not be read or compared."""


def old_board(old: str, new: Path) -> tuple[str, bytes]:
    """The earlier version `old` names: a name for the picture, and the file."""
    f = Path(old)
    if f.is_file():
        name = f.stem if f.stem != new.stem else f"{new.stem} before"
        return name, f.read_bytes()
    if f.suffix == new.suffix and ":" not in old:
        raise DiffError(f"no such board: {old}")
    rev, _, path = old.partition(":")
    spec = f"{rev}:{path or './' + new.name}"
    p = subprocess.run(["git", "-C", str(new.resolve().parent), "show", spec],
                       capture_output=True)
    if p.returncode:
        raise DiffError(f"git show {spec}: {p.stderr.decode(errors='replace').strip()}")
    return f"{Path(path).stem or new.stem} at {rev.replace('/', '-')}", p.stdout


def compare(exe: Path, name: str, data: bytes, new: Path, png: Path, *,
            crops: int, theme: str) -> dict:
    """Kelvin's answer on copies of the two boards; draws `png`."""
    with tempfile.TemporaryDirectory(dir=png.parent, prefix="_tmp_diff_") as td:
        # the picture's title is made of the file names
        (Path(td) / f"{name}.kicad_pcb").write_bytes(data)
        shutil.copyfile(new, Path(td) / new.name)
        p = subprocess.run(
            [str(exe), "pcb", "diff", f"{name}.kicad_pcb", new.name, "-o", "out.png",
             "--format", "json", "--limit", "1000000", "--crops", str(crops),
             "--theme", theme],
            cwd=td, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=TIMEOUT_S)
        drawn = Path(td) / "out.png"
        if p.returncode and "no GPU adapter" in p.stderr:
            raise DiffError(f"{NO_DRIVER}. kelvin (exit {p.returncode}): "
                            f"{p.stderr.strip()[-1500:]}")
        if p.returncode or not drawn.is_file():
            raise DiffError(f"kelvin (exit {p.returncode}): {p.stderr.strip()[-1500:]}")
        found = json.loads(p.stdout)
        drawn.replace(png)
    return found


def fold(changes: list[dict]) -> tuple[dict, dict]:
    """({category: rows}, {category: rows left out}), the same change once."""
    times: dict[tuple, int] = {}
    for c in changes:
        # Kelvin numbers its rows ("GND #12") or says where ("GND near U3")
        name = re.sub(r" (#\d+|near .*)$", "", c["name"])
        key = (c["category"], name, c["change"])
        times[key] = times.get(key, 0) + 1
    rows: dict[str, list] = {}
    for (category, name, change), n in times.items():
        rows.setdefault(category, []).append({"name": name, "change": change, "times": n})
    return ({c: r[:ROWS] for c, r in rows.items()},
            {c: len(r) - ROWS for c, r in rows.items() if len(r) > ROWS})


def run(old: str, new: Path, out_dir: Path, *, crops: int, theme: str) -> dict:
    exe = env.find_kelvin()
    if exe is None:
        raise env.EnvError(MISSING)
    if not new.is_file():
        raise DiffError(f"no such board: {new}")
    name, data = old_board(old, new)
    out_dir.mkdir(parents=True, exist_ok=True)
    png, full = (out_dir / f"{new.stem}_diff.{ext}" for ext in ("png", "json"))
    found = compare(exe, name, data, new, png, crops=crops, theme=theme)
    full.write_text(json.dumps(found, indent=1, ensure_ascii=False), encoding="utf-8")
    rows, more = fold(found["changes"])
    return {"script": "board_diff", "status": "pass", "old": old, "new": str(new),
            "summary": found["summary"], "total": found["total"],
            "changes": rows, "more": more, "picture": str(png), "list": str(full)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("old", help="the earlier version: a .kicad_pcb, a git revision, or REV:PATH")
    ap.add_argument("new", help="the .kicad_pcb now")
    ap.add_argument("--out-dir", help="output directory (default: board's dir)")
    ap.add_argument("--crops", type=int, default=3,
                    help="how many changed areas to draw close up, before and after (default 3)")
    ap.add_argument("--theme", choices=["light", "dark"], default="light")
    ap.add_argument("--out", help="write JSON here instead of stdout")
    args = ap.parse_args(argv)
    new = Path(args.new)
    try:
        report = run(args.old, new, Path(args.out_dir or new.parent),
                     crops=args.crops, theme=args.theme)
    except (DiffError, env.EnvError, OSError, ValueError, subprocess.TimeoutExpired) as e:
        report = {"script": "board_diff", "status": "error",
                  "error": f"{type(e).__name__}: {e}"}
    return emit(report, args.out)


if __name__ == "__main__":
    sys.exit(main())
