#!/usr/bin/env python
"""check_dru_probe.py - every named rule in the board's .kicad_dru can fire
(P8 verify suite; board only; #2003).

The hit: a .kicad_dru clearance rule with an A.Reference clause passed DRC on
a routed board. Tracks have no Reference, so the rule never applied to them,
and zero violations proved nothing about the spacing it was written for.

This check runs kc.py drc-probe on the board: the board, its project and its
rules are copied to a scratch folder, every rule's min is raised past the
real geometry, and DRC runs there. Kinds:
  rule_cannot_fire    (warning) a rule gave no hit: its condition matches
                      nothing it tests on this board,
                      or a later rule overrides it, so a clean DRC says
                      nothing about it. Not said of a floor with no
                      condition whose later rules all ask as much or more:
                      its entry in `rules` names them in covered_by
  rules_file_ignored  (error) KiCad drops the whole file on a value its
                      parser rejects (#1273), so DRC checks none of it
Every rule, with its hit count and the kinds of item it hit, is in the
report's `rules` list: that is the review evidence that each rule is
live. The board is never touched.

Nothing to judge: no .kicad_dru beside the board, a file with no rule that
has a min to raise, or no kicad-cli on the host (the probe is a DRC run).

Parent: mutation testing of a rule set (seed a breach, see it caught)
Domains: layout, manufacturing

CLI: --pcb board.kicad_pcb [--gap-mm 1.0] [--keep DIR] [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import env  # noqa: E402
import kc  # noqa: E402

SCRIPT = "check_dru_probe"


def _row(r: dict) -> dict:
    """kc's probe row as this check's finding: kind is kc's check name,
    the rule named apart so a waiver or triage can bind to it."""
    rule = None
    msg = r["msg"]
    if '"' in msg:
        rule = msg.split('"')[1]
    extras = {"kind": r["check"]}
    if rule is not None and r["check"] == "rule_cannot_fire":
        extras["rule"] = rule
    if r.get("items") and r["check"] == "rules_file_ignored":
        extras["errors"] = [i["msg"] for i in r["items"]]
    return checklib.violation(SCRIPT, r["severity"], None, None, None, [],
                              msg, SCRIPT, **extras)


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--gap-mm", type=float, default=1.0,
                    help="how far past the real geometry each min is raised")
    ap.add_argument("--keep", help="leave the scratch copy and the raw DRC "
                                   "reports in this folder")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    dru = pcb.with_suffix(".kicad_dru")
    if not dru.is_file():
        return checklib.report(SCRIPT, pcb, [], nothing_to_judge=(
            f"no {dru.name} beside the board")), args.out
    # a file KiCad drops whole needs no DRC run to say so
    ignored = kc.dru_ignored_row(pcb)
    if ignored:
        return checklib.report(SCRIPT, pcb, [_row(ignored)]), args.out
    cli = env.find_kicad_cli()
    if cli is None:
        return checklib.report(SCRIPT, pcb, [], nothing_to_judge=(
            f"no kicad-cli on this host to run DRC on {dru.name}'s "
            "raised rules")), args.out
    probe = kc.run_drc_probe(cli, pcb, gap_mm=args.gap_mm,
                             keep=Path(args.keep) if args.keep else None)
    if probe.get("status") == "error":
        raise checklib.CheckError(f"drc-probe failed: {probe.get('error')}")
    viols = [_row(r) for r in probe.get("violations", [])]
    rules = [{"rule": r["rule"], "hits": r["hits"],
              "kinds": r.get("kinds") or {}, "run": r.get("run"),
              **({"covered_by": r["covered_by"]} if r.get("covered_by")
                 else {})}
             for r in probe.get("rules", [])]
    return checklib.report(
        SCRIPT, pcb, viols, rules=rules, runs=probe.get("runs", []),
        fired=probe.get("fired", 0), skipped=probe.get("skipped", []),
        kicad_version=probe.get("kicad_version"), gap_mm=args.gap_mm,
        nothing_to_judge=probe.get("nothing_to_judge")), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())
