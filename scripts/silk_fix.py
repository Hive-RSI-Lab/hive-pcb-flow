"""silk_fix - clear the silk findings DRC reports: hide the field or delete the footprint silk each one names.

  hwde silk_fix --pcb B.kicad_pcb [--drc report.json] [--dry-run]
                [--out-report r.json]

For every silk_overlap / silk_over_copper / silk_edge_clearance finding it
takes the silk side of the finding:
  - "Reference field of R7" / "Value field of R7"   -> place_edit set_text
    hide (the assembly drawing keeps the refdes);
  - "Segment of R7 on F.Silkscreen" (any graphic)    -> place_edit silk_clear
    on that part and layer, matched by the item's uuid from the report, or
    by the finding's position (`at`) when the report has no uuid.
Silk that belongs to no footprint (board text, board graphics) and footprint
text other than the two fields are left and listed: move those by hand
(place_edit move_text, or the board's own gen step).

A stroke that a part's polarity or pin-1 mark reads from is kept and listed
under `left` (#2248). The mark is read with check_silk's polarity rule, with
the stroke and without it: if the reading changes, the stroke stays, and its
DRC finding with it. Nothing here can trim it, so move the part or its
neighbour. An LED whose cathode pad is unknown is held to the end its mark
points at now. The marks are read again at the end; one that changed is in
`marks_changed` and the status is violations.

Without --drc it runs DRC itself (kicad-cli). After applying it runs DRC
again; KiCad reports at most 199 findings per check, so while silk is left
and the new report names silk not yet handled it plans and applies again
(up to MAX_PASSES). It reports the silk count before and after and every
other count before and after: status pass when the silk findings are gone and
nothing else moved, violations otherwise. --dry-run prints the ops and stops.

Replaces the board-local scripts silk_clean.py (pinned core). The two
fixed-rule silk scripts are place_edit silk_clear ops: silk_clear.py is
`{"over_pads": true}`, silk_edge.py `{"edge_mm": 0.25}`.

Run silk_place first - moving a refdes to a legal spot keeps it on the
board; silk_fix is for what silk_place could not place.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import replace
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import checklib  # noqa: E402
import cpl_verify as cv  # noqa: E402
import env  # noqa: E402
import place_edit  # noqa: E402
import sexpdata  # noqa: E402
from check_silk import polarity_mark_of  # noqa: E402
from checklib import CheckError  # noqa: E402

SILK_CHECKS = ("silk_overlap", "silk_over_copper", "silk_edge_clearance")
_FIELD = re.compile(r"^(Reference|Value) field of (\S+)")
_GRAPHIC = re.compile(r"^(\w[\w ]*?) of (\S+) on ([FB])\.Silkscreen")
_TEXTISH = ("Text", "Text Box", "Field")
AT_MARGIN_MM = 0.2  # a stroke's half width and place_edit's 0.05 mm, and spare
MAX_PASSES = 8      # one pass per 199 findings KiCad reports per check


def _violations(doc: dict) -> list[dict]:
    """A kc.run_drc / hwde drc report ({violations}) or a gate report
    ({failing}) -> its violation list."""
    for key in ("violations", "failing"):
        if isinstance(doc.get(key), list):
            return doc[key]
    raise CheckError("DRC report has no 'violations' or 'failing' list")


def silk_findings(violations: list[dict]) -> list[dict]:
    return [v for v in violations if v.get("check") in SILK_CHECKS]


def plan(violations: list[dict]) -> tuple[list[dict], list[str]]:
    """Silk findings -> (place_edit ops, items left for a hand fix)."""
    hide: dict[tuple, dict] = {}
    clear: dict[tuple, set] = {}       # (ref, layer) -> uuids
    at_ops: list[dict] = []
    left: list[str] = []
    seen_at: set = set()
    for v in silk_findings(violations):
        for it in v.get("items", []):
            msg = it.get("msg", "")
            m = _FIELD.match(msg)
            if m:
                field = m.group(1).lower()
                hide[(m.group(2), field)] = {
                    "op": "set_text", "ref": m.group(2), "field": field,
                    "hide": True}
                continue
            m = _GRAPHIC.match(msg)
            if m and m.group(1) not in _TEXTISH:
                ref, layer = m.group(2), f"{m.group(3)}.SilkS"
                if it.get("uuid"):
                    clear.setdefault((ref, layer), set()).add(it["uuid"])
                elif it.get("pos"):
                    key = (ref, layer, tuple(it["pos"]))
                    if key not in seen_at:
                        seen_at.add(key)
                        at_ops.append({"op": "silk_clear", "ref": ref,
                                       "layer": layer,
                                       "at": list(it["pos"])})
                else:
                    left.append(f"{v['check']}: {msg} (no uuid or position)")
                continue
            if "Silkscreen" in msg:     # board silk, or a footprint's text
                left.append(f"{v['check']}: {msg}")
    ops = list(hide.values())
    ops += [{"op": "silk_clear", "ref": ref, "layer": layer,
             "uuid": sorted(u)} for (ref, layer), u in sorted(clear.items())]
    ops += at_ops
    return ops, sorted(set(left))


def mark_reading(fp) -> tuple:
    """What a part's silk mark says now: (state, form). A two-pad polarised
    part whose cathode the board doesn't name is read as if its first pad were
    the cathode: that can't judge the mark, but it shows if the mark moves."""
    state = polarity_mark_of(cv, fp)["state"]
    nums = sorted({p.number for p in fp.pads if p.number})
    if len(nums) != 2 or not cv.is_polar(fp):
        return state, None
    m = cv.silk_mark(fp)
    if state not in ("ok", "wrong"):
        as_k = {nums[0]: "K", nums[1]: "A"}
        m = cv.silk_mark(replace(fp, pads=[
            replace(p, function=as_k.get(p.number, "")) for p in fp.pads]))
    return m["state"], m.get("form")


class Marks:
    """The polarity marks of a board as it is on disk now."""

    def __init__(self, pcb: Path):
        tree = sexpdata.loads(Path(pcb).read_text(encoding="utf-8"))
        self.fps = cv.tree_footprints(tree)
        self.nodes = {cv.footprint_of(n).ref: n
                      for n in cv._kids(tree, "footprint")}

    def reading(self, ref: str, without=()) -> tuple | None:
        """mark_reading of `ref` with the strokes `without` (their id())
        gone, or None if the part isn't on the board."""
        if ref not in self.fps:
            return None
        whole = self.fps[ref]
        if not without:
            return mark_reading(whole)
        fp = cv.footprint_of([k for k in self.nodes[ref]
                              if id(k) not in without])
        return mark_reading(replace(
            fp, board_marks=whole.board_marks, board_silk=whole.board_silk,
            board_plus=whole.board_plus, board_shared=whole.board_shared))

    def strokes(self, op: dict) -> dict:
        """{key: [stroke nodes]} a silk_clear op may delete: per uuid, or for
        an `at` op every stroke whose box is at that point."""
        fp, out = self.fps[op["ref"]], {}
        for node in self.nodes[op["ref"]][1:]:
            pts = cv._silk_shape(node) if isinstance(node, list) and node \
                else None
            if not pts or str(cv._t(cv._kid(node, "layer")[1])) != op["layer"]:
                continue
            if "uuid" in op:
                u = cv._kid(node, "uuid") or cv._kid(node, "tstamp")
                if u and str(cv._t(u[1])) in op["uuid"]:
                    out.setdefault(str(cv._t(u[1])), []).append(node)
                continue
            xy = [cv.rot(x, y, fp.rot) for x, y in pts]
            if all(min(v) - AT_MARGIN_MM <= at - o <= max(v) + AT_MARGIN_MM
                   for v, at, o in zip(zip(*xy), op["at"], (fp.x, fp.y))):
                out.setdefault("at", []).append(node)
        return out


def keep_marks(ops: list[dict], marks: Marks,
               first: dict[str, tuple]) -> tuple[list[dict], list[str]]:
    """Take out of the silk_clear ops the strokes a mark reads from, so that
    each part still reads as it did in `first` ({ref: reading}, filled in
    here) -> (ops, what was kept)."""
    out, kept, gone = [], [], {}
    for op in ops:
        ref = op["ref"]
        if op["op"] != "silk_clear" or ref not in marks.fps:
            out.append(op)
            continue
        want = first.setdefault(ref, marks.reading(ref))
        drop = gone.setdefault(ref, set())
        found = marks.strokes(op)
        every = {id(n) for ns in found.values() for n in ns}
        # all at once first: both ends of an outline may go, but not one
        if "uuid" in op and marks.reading(ref, drop | every) == want:
            drop |= every
            out.append(op)
            continue
        stay = set()
        for key, nodes in found.items():
            # an `at` op deletes one of them, and which one isn't known here
            tries = [{id(n)} for n in nodes] if key == "at" else \
                [{id(n) for n in nodes}]
            if all(marks.reading(ref, drop | t) == want for t in tries):
                drop |= set().union(*tries) if len(tries) == 1 else set()
                continue
            stay.add(key)
            where = f"at {op['at']}" if key == "at" else f"uuid {key}"
            kept.append(f"polarity mark: {ref} silk on {op['layer']} "
                        f"({where}) kept, the part's mark would read "
                        f"differently without it; move {ref} or its neighbour")
        if "uuid" in op:
            rest = [u for u in op["uuid"] if u not in stay]
            if rest:
                out.append({**op, "uuid": rest})
        elif not stay:
            out.append(op)
    return out, kept


def _by_check(violations: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in violations:
        out[v["check"]] = out.get(v["check"], 0) + 1
    return dict(sorted(out.items()))


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--drc", default=None,
                    help="DRC report JSON (else DRC runs here)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the ops, change nothing")
    ap.add_argument("--out-report", default=None)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    import kc
    cli = None
    if args.drc:
        before = _violations(checklib.load_json(args.drc, "DRC report"))
    else:
        cli = kc.resolve_cli()
        before = kc.run_drc(cli, pcb)["violations"]
    first: dict[str, tuple] = {}       # each touched part's mark as it was

    def planned(violations):
        ops, left = plan(violations)
        if any(op["op"] == "silk_clear" for op in ops):
            ops, kept = keep_marks(ops, Marks(pcb), first)
            left = sorted(set(left) | set(kept))
        return ops, left
    ops, left = planned(before)
    payload = {"script": "silk_fix", "board": str(pcb),
               "silk_before": len(silk_findings(before)), "ops": ops,
               "left": left}
    if args.dry_run or not ops:
        payload["status"] = "pass" if not payload["silk_before"] else \
            "violations"
        payload["applied"] = 0
        return payload, args.out_report
    cli = cli or kc.resolve_cli()
    # KiCad stops reporting a check at its error limit (199 per check), so
    # one DRC pass may name only part of a dense board's silk. Plan, apply
    # and re-check until the silk is gone or a pass brings no new op.
    results, applied, done, passes = [], 0, set(), 0
    after = before
    for _ in range(MAX_PASSES):
        fresh = [op for op in ops
                 if json.dumps(op, sort_keys=True) not in done]
        if not fresh:
            break
        done.update(json.dumps(op, sort_keys=True) for op in fresh)
        valid = place_edit.validate_ops({"version": 1, "ops": fresh})
        results += place_edit.apply_ops(pcb, valid)
        applied += len(valid)
        passes += 1
        after = kc.run_drc(cli, pcb)["violations"]
        if not silk_findings(after):
            break
        more, more_left = planned(after)
        ops = more
        left = sorted(set(left) | set(more_left))
    changed = []
    if first:
        now = Marks(pcb)
        changed = [{"ref": ref, "before": was, "after": now.reading(ref)}
                   for ref, was in sorted(first.items())
                   if now.reading(ref) != was]
    payload["marks_changed"] = changed
    payload["passes"] = passes
    payload["results"] = results
    payload["applied"] = applied
    payload["left"] = left
    others = {k: n for k, n in _by_check(before).items()
              if k not in SILK_CHECKS}
    others_after = {k: n for k, n in _by_check(after).items()
                    if k not in SILK_CHECKS}
    payload.update({
        "silk_after": len(silk_findings(after)),
        "other_before": others, "other_after": others_after,
        "status": "pass" if not silk_findings(after)
        and others == others_after and not changed else "violations"})
    return payload, args.out_report


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap("silk_fix", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
