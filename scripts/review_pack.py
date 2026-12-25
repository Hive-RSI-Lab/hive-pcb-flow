#!/usr/bin/env python
"""review_pack.py - the schematic-reviewer's machine inputs, built before it
is spawned (D6o).

Parent: P4 wall time (docs/playbook.md "Wall time (D6)")
Domains: schematic review

A replay of six usbc_ldo runs put the fresh `schematic-reviewer` on the P4
critical path for 3 to 10 minutes. The long reviews spent much of that time
on work no judgement needs, done one tool call at a time with a model turn
between each: `--help` on each check to learn its flags, a re-render of the
schematic, check_calcs and netlist_audit re-run by hand, the netlist parsed
three times with ad hoc regexes, pdftotext on each datasheet, greps through
docs/failure-modes.yaml for an id, and a search of other boards for the
review JSON's shape. The short reviews read reports that were already there.

This script does that half before the spawn, with the steps in parallel,
so the reviewer starts at the judgement:

  reports/schematic.pdf            kc.py sch-pdf (the reviewer READS it)
  <out>/sch-<n>.png                its pages at 150 dpi (pdftoppm)
  kicad/<top>.net                  kc.py netlist (where every tool reads it)
  reports/netlist_audit.json       netlist_audit --constraints --decoupling
  reports/check_calcs.json         check_calcs --require-ledger
  <out>/netlist.txt                per part: value, footprint, LCSC and each
                                   pin's number, name, type and net; then
                                   per net: its pins
  <out>/ds/<lcsc>.txt              pdftotext -layout of each datasheet in
                                   parts/datasheets/
  <out>/failure-modes.txt          one line per docs/failure-modes.yaml id
                                   (id | category | mode), for fault_class
  <out>/INDEX.md                   the files that say what was asked for
                                   (each one in brief/, and requirements.md),
                                   what is where, each step's exit code and
                                   counts, the other reports already in
                                   reports/, and the findings JSON shape

<out> is reports/review-pack/. A step that fails is listed in INDEX.md
with its exit code and stderr tail; the pack still finishes, and the
reviewer runs that one input itself. The checks keep their own meaning:
a netlist_audit or check_calcs violation is a finding for the reviewer
to judge, not a pack failure.

Usage:
  review_pack.py <board dir | board.kicad_sch> [--out DIR] [--jobs N]
Exit: 0 when every step ran (whatever the checks found), 1 when a step
failed (INDEX.md says which), 2 on a usage error. JSON on stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402

FINDING_SHAPE = (
    '{"violations": [{"check": "schematic-review", "severity": '
    '"error|warning", "pos": null, "layer": null, "net": "<net or null>", '
    '"refs": ["U1"], "msg": "<one-sentence defect + why it kills bring-up>", '
    '"source": "review.schematic", "kind": "<short-slug>", "fault_class": '
    '"<failure-modes id, or new>", "class_mode": "<when new>"}]}')

# reports a P4 run may already hold; INDEX.md lists the ones present so the
# reviewer opens them instead of searching for them
DPI = 150
# files of brief/ INDEX.md lists by name; past it, it says how many more
MAX_BRIEF = 40

KNOWN_REPORTS = ("gate-erc.json", "erc.json", "gate-sim_due.json",
                 "sim_blocks.json", "sim_board.json", "sim.json",
                 "observability.json", "erc-waivers.md")


def find_schematic(target: Path) -> tuple[Path, Path]:
    """-> (board dir, top schematic). A board dir's top sheet is
    kicad/<board name>.kicad_sch, else the sheet named after the one
    .kicad_pro in kicad/ (a numbered or renamed board, a hierarchical one),
    else its only sheet."""
    if target.suffix == ".kicad_sch":
        sch = target.resolve()
        ws = sch.parent.parent if sch.parent.name == "kicad" else sch.parent
        return ws, sch
    ws = target.resolve()
    kdir = ws / "kicad"
    named = kdir / f"{ws.name}.kicad_sch"
    if named.is_file():
        return ws, named
    pros = sorted(kdir.glob("*.kicad_pro"))
    if len(pros) == 1 and pros[0].with_suffix(".kicad_sch").is_file():
        return ws, pros[0].with_suffix(".kicad_sch")
    sheets = sorted(kdir.glob("*.kicad_sch"))
    if len(sheets) == 1:
        return ws, sheets[0]
    raise checklib.CheckError(
        f"no top schematic: want {named} (found {len(sheets)} sheets in {kdir})")


def run(cmd: list[str], cwd: Path, timeout: float = 600) -> dict:
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout)
        rc, err = p.returncode, p.stderr
    except FileNotFoundError as exc:
        rc, err = 127, str(exc)
    except subprocess.TimeoutExpired:
        rc, err = 124, f"timed out after {timeout:.0f} s"
    return {"cmd": " ".join(cmd), "rc": rc, "s": round(time.monotonic() - t0, 1),
            "stderr_tail": err.strip().splitlines()[-3:] if rc else []}


def report_counts(path: Path) -> str:
    """'status, N error / M warning' from a checklib report, or ''."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    vs = d.get("violations") or []
    err = sum(1 for v in vs if v.get("severity") == "error")
    return f"{d.get('status', '?')}, {err} error / {len(vs) - err} warning"


def lcsc_of(fields: dict) -> str:
    for k, v in fields.items():
        if k.replace(" ", "").upper() in ("LCSC", "LCSCPART", "LCSCPARTNUMBER", "JLCPCB"):
            return v
    return ""


def netlist_text(net: Path) -> str:
    import simlib
    nl = simlib.parse_netlist(net, fields=True)
    pins: dict[str, list[tuple[str, str, str, str]]] = {}
    for name, nodes in nl["nets"].items():
        for nd in nodes:
            pins.setdefault(nd["ref"], []).append(
                (nd["pin"] or "", nd["pinfunction"], nd["pintype"], name))

    def pin_key(p):
        return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p[0])]

    def ref_key(r):
        m = re.match(r"([A-Za-z_#]+)(\d*)", r)
        return (m.group(1), int(m.group(2) or 0)) if m else (r, 0)

    out = ["# Parts: ref value | footprint | LCSC; then pin(name,type) -> net", ""]
    for ref in sorted(nl["components"], key=ref_key):
        c = nl["components"][ref]
        out.append(f"{ref} {c['value']} | {c['footprint']} | {lcsc_of(c.get('fields') or {}) or '-'}")
        for pin, fn, typ, name in sorted(pins.get(ref, []), key=pin_key):
            label = ",".join(x for x in (fn, typ) if x)
            out.append(f"  {pin}({label}) -> {name}")
    out += ["", "# Nets: name: ref.pin(name) ...", ""]
    for name in sorted(nl["nets"]):
        nodes = " ".join(f"{n['ref']}.{n['pin']}" + (f"({n['pinfunction']})" if n["pinfunction"] else "")
                         for n in nl["nets"][name])
        out.append(f"{name}: {nodes}")
    return "\n".join(out) + "\n"


def failure_modes_text() -> str:
    import yaml
    d = yaml.safe_load((ROOT / "docs" / "failure-modes.yaml").read_text(encoding="utf-8"))
    lines = ["# id | category | mode (docs/failure-modes.yaml; fault_class takes the id)"]
    lines += [f"{m['id']} | {m.get('category', '')} | {m.get('mode', '')}"
              for m in d.get("modes", [])]
    return "\n".join(lines) + "\n"


def safe_out(out: Path) -> None:
    """Refuse an --out the pack would wipe that is not a pack: only a missing
    or empty dir, one named review-pack, or one holding an earlier pack's
    INDEX.md is replaced (`--out reports` must not delete the gate reports)."""
    if not out.exists():
        return
    if not out.is_dir():
        raise checklib.CheckError(f"--out {out} is a file")
    if out.name == "review-pack" or (out / "INDEX.md").is_file() \
            or not any(out.iterdir()):
        return
    raise checklib.CheckError(
        f"--out {out} holds files that are not a review pack; pick an empty or new dir")


def build(target: Path, out_dir: Path | None, jobs: int) -> dict:
    ws, sch = find_schematic(target)
    top = sch.stem
    reports = ws / "reports"
    final = out_dir.resolve() if out_dir else reports / "review-pack"
    safe_out(final)
    # build beside it and swap in at the end, so a reader never sees a half
    # pack: INDEX.md is either the old pack's or the finished new one's
    out = final.with_name(f".{final.name}.tmp{os.getpid()}")
    if out.exists():
        shutil.rmtree(out)
    (out / "ds").mkdir(parents=True)
    reports.mkdir(exist_ok=True)
    try:
        return _build(ws, sch, top, reports, final, out, jobs)
    finally:
        if out.exists():
            shutil.rmtree(out, ignore_errors=True)


def _build(ws: Path, sch: Path, top: str, reports: Path, final: Path, out: Path,
           jobs: int) -> dict:
    py = sys.executable
    kc = str(HERE / "kc.py")
    net = ws / "kicad" / f"{top}.net"
    pdf = reports / "schematic.pdf"
    steps: dict[str, dict] = {}
    t0 = time.monotonic()

    def pdf_and_pages() -> tuple[dict, dict | None]:
        r = run([py, kc, "sch-pdf", str(sch), "--out", str(pdf)], ws)
        if r["rc"]:
            return r, None
        r2 = run(["pdftoppm", "-r", str(DPI), "-png", str(pdf), str(out / "sch")], ws)
        r2["cmd"] = r2["cmd"].replace(str(out), str(final))
        r2["pages"] = len(list(out.glob("sch-*.png")))
        return r, r2

    def write_step(fn, dest: Path) -> dict:
        t = time.monotonic()
        try:
            dest.write_text(fn(), encoding="utf-8")
            return {"cmd": f"(in process) -> {dest.name}", "rc": 0,
                    "s": round(time.monotonic() - t, 1), "stderr_tail": []}
        except Exception as exc:  # noqa: BLE001  (a failed step is listed, not fatal)
            return {"cmd": f"(in process) -> {dest.name}", "rc": 1,
                    "s": round(time.monotonic() - t, 1),
                    "stderr_tail": [f"{type(exc).__name__}: {exc}"]}

    def datasheets() -> dict:
        res = {"cmd": f"pdftotext -layout parts/datasheets/<f>.pdf {final}/ds/<f>.txt"
                      " (one call per file)", "rc": 0,
               "s": 0.0, "stderr_tail": [], "files": 0}
        t = time.monotonic()
        for p in sorted((ws / "parts" / "datasheets").glob("*.pdf")):
            r = run(["pdftotext", "-layout", str(p), str(out / "ds" / f"{p.stem}.txt")], ws, 120)
            if r["rc"]:
                res["rc"] = r["rc"]
                res["stderr_tail"] += [f"{p.name}: {x}" for x in r["stderr_tail"]]
            else:
                res["files"] += 1
        res["s"] = round(time.monotonic() - t, 1)
        return res

    constraints = ws / "kicad" / "constraints.json"
    decoupling = ws / "kicad" / "decoupling.json"
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        # the netlist is the one input the others wait on; the PDF, the
        # datasheets and the failure-mode index do not, so they start with it
        f_pdf = ex.submit(pdf_and_pages)
        f_ds = ex.submit(datasheets)
        f_fm = ex.submit(write_step, failure_modes_text, out / "failure-modes.txt")
        steps["netlist"] = run([py, kc, "netlist", str(sch), "--out", str(net)], ws)
        waiting = {}
        if steps["netlist"]["rc"] == 0:
            # a check that dies before writing must not leave last run's report
            # to be read as this run's; when the netlist fails they stay, and
            # INDEX.md lists both checks FAILED
            for k in ("netlist_audit", "check_calcs"):
                (reports / f"{k}.json").unlink(missing_ok=True)
            audit = [py, str(HERE / "netlist_audit.py"), "--netlist", str(net),
                     "--out", str(reports / "netlist_audit.json")]
            calcs = [py, str(HERE / "check_calcs.py"), "--netlist", str(net),
                     "--require-ledger", "--out", str(reports / "check_calcs.json")]
            if constraints.is_file():
                audit += ["--constraints", str(constraints)]
            if decoupling.is_file():
                audit += ["--decoupling", str(decoupling)]
                calcs += ["--decoupling", str(decoupling)]
            waiting = {"netlist_audit": ex.submit(run, audit, ws),
                       "check_calcs": ex.submit(run, calcs, ws),
                       "netlist_table": ex.submit(write_step, lambda: netlist_text(net),
                                                  out / "netlist.txt")}
        steps["schematic_pdf"], pages = f_pdf.result()
        if pages is not None:
            steps["schematic_pages"] = pages
        steps["datasheet_text"] = f_ds.result()
        steps["failure_modes"] = f_fm.result()
        for k, f in waiting.items():
            steps[k] = f.result()
    for k in ("netlist_audit", "check_calcs"):
        # a check that ran and found violations exits 1: that is a result
        # (the report was deleted before the run, so one here is this run's)
        if k in steps and steps[k]["rc"] == 1 and (reports / f"{k}.json").is_file():
            steps[k]["rc"] = 0
            steps[k]["stderr_tail"] = []
        if k in steps:
            steps[k]["counts"] = report_counts(reports / f"{k}.json")
    failed = sorted(k for k, s in steps.items() if s["rc"])
    if steps["netlist"]["rc"]:
        failed += ["netlist_audit", "check_calcs", "netlist_table"]
    present = [n for n in KNOWN_REPORTS if (reports / n).is_file()]
    present += sorted(p.name for p in reports.glob("fp_verify_*.json"))
    (out / "INDEX.md").write_text(
        index_md(ws, final, top, steps, failed, present), encoding="utf-8")
    # move the old pack aside first so the new one lands even if another
    # build swapped in meanwhile; the old one is deleted after
    old = final.with_name(f".{final.name}.old{os.getpid()}")
    if final.exists():
        os.replace(final, old)
    os.replace(out, final)
    shutil.rmtree(old, ignore_errors=True)
    payload = {"script": "review_pack", "status": "error" if failed else "pass",
               "workspace": str(ws), "out": str(final), "failed": failed,
               "seconds": round(time.monotonic() - t0, 1), "steps": steps}
    return payload


def asked_md(ws: Path) -> list[str]:
    """INDEX.md's lines on what was asked for. Boards name the files in
    brief/ in many ways and often have several, so each one is listed."""
    root = ws / "brief"
    found = sorted(p.relative_to(ws).as_posix() for p in root.rglob("*")
                   if p.is_file()
                   and not any(x.startswith(".") for x in p.relative_to(root).parts)) \
        if root.is_dir() else []
    L = ["## What was asked for", ""]
    if found:
        L += ["Read each file in full, then look for each thing it asks for in the "
              "netlist:", ""]
        L += [f"- `{p}`" for p in found[:MAX_BRIEF]]
        if len(found) > MAX_BRIEF:
            L.append(f"- and {len(found) - MAX_BRIEF} more under `brief/`")
    else:
        L.append("No file in `brief/`. Say so in OPEN: nothing here shows what "
                 "was asked for in the person's words.")
    if (ws / "requirements.md").is_file():
        L += ["", "`requirements.md` is what P0 made of it, and may have left "
              "something out."]
    else:
        L += ["", "No `requirements.md`. Say so in OPEN."]
    return L + [""]


def index_md(ws: Path, out: Path, top: str, steps: dict, failed: list,
             present: list) -> str:
    rel = lambda p: str(Path(p).relative_to(ws)) if str(p).startswith(str(ws)) else str(p)  # noqa: E731
    L = [f"# Review pack for {ws.name} ({top}.kicad_sch)", "",
         "Built before the schematic-reviewer was spawned. Read these; do not "
         "re-run a step listed ok. Run only a step listed FAILED, or one whose "
         "input changed after this pack was built.", ""]
    L += asked_md(ws)
    L += ["## What was drawn, and the checks on it", "",
          "| input | file | step |", "|---|---|---|"]
    rows = [
        ("schematic PDF (read every page)", "reports/schematic.pdf",
         "schematic_pdf"),
        (f"its pages as PNG, {DPI} dpi (an overview; zoom in the PDF)",
         f"{rel(out)}/sch-<n>.png", "schematic_pages"),
        ("netlist", f"kicad/{top}.net", "netlist"),
        ("parts and nets, one line each", f"{rel(out)}/netlist.txt", "netlist_table"),
        ("netlist_audit (judge each pin finding)", "reports/netlist_audit.json",
         "netlist_audit"),
        ("check_calcs --require-ledger", "reports/check_calcs.json", "check_calcs"),
        ("datasheet text", f"{rel(out)}/ds/<lcsc>.txt", "datasheet_text"),
        ("failure-mode ids for fault_class", f"{rel(out)}/failure-modes.txt",
         "failure_modes"),
    ]
    for what, path, key in rows:
        s = steps.get(key)
        if s is None:
            state = "not run (no schematic PDF)" if key == "schematic_pages" \
                else "not run (no netlist)"
        elif s["rc"]:
            state = f"FAILED rc {s['rc']}: {' / '.join(s['stderr_tail'])[:200]}"
        else:
            extra = s.get("counts") or (f"{s['pages']} pages" if "pages" in s else "") \
                or (f"{s['files']} files" if "files" in s else "")
            state = "ok" + (f", {extra}" if extra else "") + f" ({s['s']} s)"
        L.append(f"| {what} | `{path}` | {state} |")
    L += ["", "Already in reports/ (from P4's gates and sims): "
          + (", ".join(f"`{p}`" for p in present) or "none"), ""]
    L += ["Datasheet ground truth is `parts/<lcsc>.json` (and `parts/<lcsc>.pages/` "
          "for rendered pages); grep the text in ds/ for a field the JSON lacks.", ""]
    L += ["Findings JSON shape (`reports/review-schematic.json`):", "", "```json",
          FINDING_SHAPE, "```", ""]
    L += ["Commands, should a step need a re-run:", ""]
    L += [f"- {k}: `{s['cmd']}`" for k, s in steps.items()]
    if failed:
        L += ["", "FAILED steps: " + ", ".join(failed)]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="board dir or its top .kicad_sch")
    ap.add_argument("--out", type=Path, default=None,
                    help="pack dir (default <board>/reports/review-pack)")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args(argv)
    checklib.utf8_stdout()
    try:
        payload = build(Path(a.target), a.out, a.jobs)
    except Exception as exc:  # noqa: BLE001  (contract: any error -> exit 2)
        print(json.dumps({"script": "review_pack", "status": "error",
                          "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    print(json.dumps(payload, indent=1))
    return 0 if payload["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
