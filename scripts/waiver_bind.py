#!/usr/bin/env python
"""waiver_bind.py - fill in the three fields the release gate wants on a waiver.

The strict gates (verify_release, dfm_release) refuse a waiver that lacks any
of `artifact` (which version of the board it was approved for),
`checker_version` (which checks found it) and `expires` (#2114). This reads a
report and the waiver file and writes them on the entries a person has already
signed and that match a finding in that report:

  verify_all.py --pcb kicad/b.kicad_pcb --strict --out reports/verify_release.json
  waiver_bind.py --report reports/verify_release.json --expires 2027-06-30

It approves nothing. `reason`, `approved`, `check`, `kind`, `net`, `refs` and
`pos` are never touched, and a field an entry already carries is kept. Run it
only while every `approved` was given for the board as it is now: the binding
says so. Left alone, and listed in `skipped` with the reason:

 - an entry with no real `approved`, or of a shape no gate accepts;
 - an entry that matches no finding in the report (fix or remove it);
 - an entry whose fields no longer hold: another board version, another
   checker version, or expired. That needs a new approval. Once the person has
   given it and `approved` says so, name the entry with --rebind INDEX (its
   place in the file, from 0; repeatable) and all three are written again.

The report must be one the gate itself would take: written by verify_all or
dfm_check on the board as it is, within the last 24 h. The waiver file is an
input of the gates that read it, so run the gates after this, not before.
--dry-run lists what would change and writes nothing.

Report: `bound` (entries written, each with its index, scope and `approved`),
`already` (indexes that needed nothing), `skipped`, `written`.
Exit 0 every entry is ready for release, 1 some were skipped, 2 could not run.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import checklib  # noqa: E402
import gate as gate_mod  # noqa: E402
import releaselib  # noqa: E402
import safelib  # noqa: E402

SCRIPT = "waiver_bind"
# the strict gate that grades each tool's report
RELEASE_GATE = {"verify_all": "verify_release", "dfm_check": "dfm_release"}


def rewrite(path: Path, waivers: list) -> None:
    """Put the entries back in their file; its other keys, key order, indent
    and way of writing non-ASCII text stay."""
    raw = path.read_text(encoding="utf-8")
    doc = json.loads(raw)
    doc["waivers"] = waivers
    second = (raw.splitlines() + [""])[1]
    text = json.dumps(doc, ensure_ascii=raw.isascii(),
                      indent=len(second) - len(second.lstrip()) or 1)
    safelib.atomic_write_text(path, text + "\n" * raw.endswith("\n"))


def run(args) -> dict:
    report = checklib.load_json(Path(args.report), "report")
    name = RELEASE_GATE.get(report.get("script")
                            if isinstance(report, dict) else None)
    if name is None:
        raise checklib.CheckError(
            f"{args.report}: not a report of {' or '.join(RELEASE_GATE)}")
    gate = gate_mod.load_gates(gate_mod.DEFAULT_GATES)[name]
    pcb = gate_mod.validate_report(name, gate, report, None)
    sidecar = gate_mod.WAIVER_SIDECARS[gate["tool"]]
    path = Path(args.waivers) if args.waivers \
        else releaselib.waivers_for_input(pcb, sidecar)
    if path is None:
        raise checklib.CheckError(f"no reports/{sidecar} for {pcb}")
    res = releaselib.bind_waivers(gate_mod.load_waivers(path), report,
                                  args.expires, set(args.rebind))
    waivers = res.pop("waivers")
    write = bool(res["bound"]) and not args.dry_run
    if write:
        rewrite(path, waivers)
    for s in res["skipped"]:
        print(f"{SCRIPT}: left alone: {s['problem']}", file=sys.stderr)
    print(f"{SCRIPT}: {len(res['bound'])} "
          f"{'to write' if args.dry_run else 'written'}, "
          f"{len(res['already'])} already ready, {len(res['skipped'])} left "
          f"alone, of {len(waivers)}", file=sys.stderr)
    return checklib.stamp(
        {"script": SCRIPT, "gate": name, "waivers": str(path),
         "status": "violations" if res["skipped"] else "pass",
         "written": write, **res}, pcb)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="waiver_bind.py", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True,
                    help="verify_all or dfm_check report the waivers answer")
    ap.add_argument("--waivers", help="waiver file (default: the workspace's "
                                      "reports/verify-waivers.json, or "
                                      "dfm-waivers.json for a dfm report)")
    ap.add_argument("--expires", required=True, metavar="YYYY-MM-DD",
                    help="date the waivers stop holding")
    ap.add_argument("--rebind", type=int, action="append", default=[],
                    metavar="INDEX", help="entry approved again since its "
                    "fields were written; repeatable")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    return checklib.cli_wrap(SCRIPT, lambda: (run(args), args.out))


if __name__ == "__main__":
    raise SystemExit(main())
