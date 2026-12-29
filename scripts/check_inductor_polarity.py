"""check_inductor_polarity.py - does the board show which way round a one-way
coil goes? (P8)

Most power coils work either way. A few chips are laid out for the field of a
coil wound one way, so the coil carries a mark at one end and only works with
that end in the right place. reference/polarized_inductors.yaml lists those
chips, each row copied from a datasheet.

For each such chip the check finds the coil on its switching pin and reads the
silkscreen round the coil's two pads:

 - inductor_reversed (error): the mark is drawn at the wrong end, so whoever
   builds or checks the board by it puts the coil in back to front.
 - inductor_unmarked (error): nothing drawn there tells the two ends apart. An
   outline that is the same at both ends says nothing.

`coils` gives every coil judged, with the pad its mark belongs at and the pad
the board shows. `not_judged` names a chip whose coil could not be found, a coil
that hasn't two ends, and one whose only drawing sits by another part too.

This reads the board. Whether JLC's placement file turns the part itself the
right way is cpl_verify's question, from the same table.

CLI: --pcb board.kicad_pcb [--out report.json]; exit 0/1/2 per SPEC section 6.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import sexpdata

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import cpl_verify  # noqa: E402

SCRIPT = "check_inductor_polarity"
NONE_HERE = "no chip on this board needs its coil one way round"


def _names_a_chip(text: str) -> bool:
    """Whether the file can hold a chip from the table at all: most boards
    can't, and parsing a big one takes seconds."""
    return any(re.search(r["match"].lstrip("^"), text, re.I)
               for r in cpl_verify.one_way_rows())


def _pad_at(fp, number: str) -> tuple[float, float]:
    x, y = cpl_verify._centres(fp.pads, lambda p: p.number)[number]
    dx, dy = cpl_verify.rot(x, y, fp.rot)
    return fp.x + dx, fp.y + dy


def judge(fps: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """(violations, coils, not judged) for board_footprints' parts."""
    coils, skipped = cpl_verify.one_way_coils(fps)
    vios, facts = [], []
    left = [{"chip": s["chip"], "ref": s["ref"], "why": s["why"]} for s in skipped]
    for c in coils:
        fp, row, want = fps[c["ref"]], c["row"], c["mark_pad"]
        shown = cpl_verify.end_mark(fp)
        facts.append({"ref": c["ref"], "chip": c["chip"], "pin": row["pin"],
                      "switch_pad": c["switch_pad"], "mark_pad": want,
                      "shown_pad": shown or None})
        if shown == want:
            continue
        if not shown and fp.board_shared:
            facts.pop()
            left.append({"chip": c["chip"], "ref": c["ref"], "why": (
                f"the silk by {c['ref']} also sits by another part, so it can't "
                f"be read as {c['ref']}'s mark: draw the mark in {c['ref']}'s "
                f"footprint, at pad {want}")})
            continue
        end = ("the end away from" if want != c["switch_pad"] else "the end on")
        need = (f"{c['chip']} needs {c['ref']} one way round, with the coil's "
                f"mark at pad {want}, {end} {row['pin']}")
        kind, said = (("inductor_reversed", f"the silkscreen marks pad {shown}")
                      if shown else
                      ("inductor_unmarked", "the silkscreen doesn't say which end is which"))
        vios.append(checklib.violation(
            "inductor_polarity", "error", _pad_at(fp, want),
            "F.SilkS" if fp.side == "top" else "B.SilkS", None,
            [c["ref"], c["chip"]],
            f"{need}, but {said} ({row['source']})", SCRIPT, kind=kind,
            pin=row["pin"], mark_pad=want, shown_pad=shown or None,
            part=row["part"]))
    return vios, facts, left


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    text = pcb.read_text(encoding="utf-8")
    vios, coils, left = [], [], []
    if _names_a_chip(text):
        vios, coils, left = judge(cpl_verify.tree_footprints(sexpdata.loads(text)))
    return checklib.report(
        SCRIPT, str(pcb), vios, coils=coils, not_judged=left,
        nothing_to_judge=None if coils else
        "the coil could not be judged" if left else NONE_HERE), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
