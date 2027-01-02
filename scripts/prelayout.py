#!/usr/bin/env python
"""prelayout.py - run every check that applies before layout, in one command.

    bin/pcb-flow prelayout boards/<board>          a board folder
    bin/pcb-flow prelayout path/to/board.kicad_sch
    bin/pcb-flow prelayout path/to/board.net       a netlist alone (no ERC)
    bin/pcb-flow prelayout --list                  the checks, one line each

It answers "is this schematic ready to be laid out?" with what the scripts can
judge, and says which checks ran, which did not and why, and which ones wait
for a placed or routed board (#2237). A clean run is not a review: `pcb-flow
doubt`, `pcb-flow sim_due` and the schematic reviewer (agents/
schematic-reviewer.md, fed by `pcb-flow review_pack`) come after it.

Three groups run, in this order:
  1. KiCad's ERC on the schematic (kc.run_erc).
  2. The checks that read a netlist or the board's documents by themselves:
     DIRECT below.
  3. The checks of the verify suite that take a .kicad_pcb but judge parts and
     nets, not where they sit: a board nobody has placed yet is made from the
     netlist with board_init, in a temporary folder, and they run on it. They
     are the ones registered with `prelayout: true` (scripts/checks.d/README.md;
     check_ratings in verify_all.BUILTIN_CHECKS). Every part needs a footprint
     that can be found, else this group is reported as not run, with the parts.

Nothing is written in the board's own folder: the netlist is exported to a
temporary folder that mirrors it, and every check writes there.

Inputs are found where the pipeline keeps them and can be named instead:
constraints.json and decoupling.json beside the schematic, parts/ beside it or
one level up, footprint libraries from the project's fp-lib-table (--fp-lib
DIR adds a folder of .pretty libraries). A check that needs one that is
missing is listed as not run.

Report (--json to stdout, --out FILE): {"script": "prelayout", "status": pass|
violations|error, "board", "netlist": {source...}, "counts": {total,
by_severity, by_check}, "checks": {name: {status, counts, reason?, error?,
nothing_to_judge?, not_judged?}}, "wait_for_layout": [names], "violations":
[...each with its "source"; no positions, since nothing is placed]}. A
simulated pass that holds by less than the simulation's own error ("thin" in
sim_blocks and sim_inrush) is an info entry there.
Exit: 0 no error-severity finding (warnings may be listed), 1 at least one,
2 a check failed to run or the target can't be read.
"""
from __future__ import annotations

import argparse
import ast
import collections
import concurrent.futures
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import kc  # noqa: E402
import review_pack  # noqa: E402
import verify_all  # noqa: E402
from lib import env, legacy_net  # noqa: E402

SCRIPT = "prelayout"
SEVERITIES = ("error", "warning", "info")


def _opt(flag: str, value) -> list[str]:
    return [flag, str(value)] if value else []


def _sim(i: dict) -> list[str]:
    return ["--net", i["netlist"], *_opt("--constraints", i["constraints"]),
            *_opt("--parts", i["parts"]),
            *_opt("--power-tree", i["power_tree"])]


# The checks that need no board file at all. `needs` as in verify_all: without
# that input the check is listed as not run. `sim`: --no-sim leaves it out.
DIRECT = [
    {"name": "netlist_audit", "needs": ["netlist"],
     "args": lambda i: ["--netlist", i["netlist"],
                        *_opt("--constraints", i["constraints"]),
                        *_opt("--decoupling", i["decoupling"])]},
    {"name": "check_pinouts", "needs": ["netlist"],
     "args": lambda i: ["--netlist", i["netlist"],
                        *_opt("--constraints", i["constraints"])]},
    {"name": "check_calcs", "needs": ["netlist"],
     "args": lambda i: ["--netlist", i["netlist"],
                        *_opt("--decoupling", i["decoupling"])]},
    {"name": "constraints_lint", "needs": ["constraints"],
     "args": lambda i: ["--file", i["constraints"]]},
    {"name": "check_requirements", "needs": ["requirements"],
     "args": lambda i: ["--workspace", i["workspace"]]},
    {"name": "check_observability", "needs": ["netlist"], "args": _sim},
    {"name": "sim_board", "needs": ["netlist"], "sim": True, "args": _sim},
    {"name": "sim_inrush", "needs": ["netlist"], "sim": True, "args": _sim},
    {"name": "sim_blocks", "needs": ["netlist"], "sim": True,
     "args": lambda i: ["--no-fetch", *_sim(i)]},
]
# a mounting hole or fiducial, as board_init and the libraries number them
BOARD_ONLY = re.compile(r"^(H|MH|FID)\d+$")
MISSING = {"netlist": "no netlist", "constraints": "no constraints.json",
           "requirements": "no requirements.md in the board folder",
           "parts": "no parts/ folder", "decoupling": "no decoupling.json"}
# files of the schematic's folder that a check may read beside the board. A
# .kicad_pcb/.kicad_pro/.kicad_dru stays out: board_init writes those here.
SIDE_FILES = {".kicad_sch", ".json", ".yaml", ".yml", ".kicad_sym"}


def board_checks() -> list[dict]:
    """The verify checks that judge an unplaced board as well as a placed one."""
    return [c for c in verify_all.CHECKS if c.get("prelayout")]


def waiting() -> list[str]:
    """The verify checks left for a placed or routed board."""
    ran = {c["name"] for c in [*DIRECT, *board_checks()]}
    return [c["name"] for c in verify_all.CHECKS if c["name"] not in ran]


def summary_line(name: str) -> str:
    """What a check judges: the first sentence of its script's docstring."""
    text = (HERE / f"{name}.py").read_text(encoding="utf-8")
    doc = " ".join((ast.get_docstring(ast.parse(text)) or "").split("\n\n")[0]
                   .split())
    doc = re.sub(rf"^{name}(\.py)?( \(#\d+\))?( - |: )", "", doc)
    doc = re.split(r"\.\s+(?=[A-Z])", doc)[0]
    return re.sub(r" \((P8 verify suite|SPEC)[^)]*\)", "", doc).rstrip(".")


# ------------------------------------------------------------------- inputs

def locate(target: Path) -> dict:
    """The schematic or netlist a target names, the folder it sits in, and the
    board folder above it (None for a file outside a kicad/ folder)."""
    if target.suffix == ".net":
        if not target.is_file():
            raise checklib.CheckError(f"no such netlist: {target}")
        src, sch = target.resolve(), None
    elif target.is_dir() or target.suffix == ".kicad_sch":
        _, src = review_pack.find_schematic(target)
        if not src.is_file():
            raise checklib.CheckError(f"no such schematic: {target}")
        sch = src
    else:
        raise checklib.CheckError(
            f"{target}: want a board folder, a .kicad_sch or a .net")
    kdir = src.parent
    return {"sch": sch, "net": None if sch else src, "kdir": kdir,
            "stem": src.stem,
            "ws": kdir.parent if kdir.name == "kicad" else None}


@contextlib.contextmanager
def leaves_no_prl(kdir: Path):
    """kicad-cli drops a <project>.kicad_prl (its own window settings) beside a
    schematic that has none. The ones a run made go again, whatever way it
    ends; one that was there stays (mcp_server does the same)."""
    before = set(kdir.glob("*.kicad_prl"))
    try:
        yield
    finally:
        for prl in set(kdir.glob("*.kicad_prl")) - before:
            prl.unlink(missing_ok=True)


def mirror(loc: dict, tmp: Path) -> Path:
    """A temporary copy of the board folder for the checks to read and write
    in: files copied, sub-folders linked (a check only reads those). Of
    reports/ only the .json files come along (check_requirements looks for the
    brief's numbers there); the kicad/ files a board or its rules live in and
    old netlists stay out. Returns the copy's kicad/."""
    ws = tmp / (loc["ws"].name if loc["ws"] else loc["stem"])
    kdir = ws / "kicad"
    kdir.mkdir(parents=True)

    def bring(src: Path, dst: Path) -> None:
        if src.is_dir():
            dst.symlink_to(src.resolve(), target_is_directory=True)
        elif src.is_file():
            shutil.copyfile(src, dst)
    if loc["ws"]:
        for p in loc["ws"].iterdir():
            if not p.name.startswith(".") and \
                    p.name not in ("kicad", "reports", "ledger.json"):
                bring(p, ws / p.name)
        (ws / "reports").mkdir()
        for p in (loc["ws"] / "reports").glob("*.json"):
            bring(p, ws / "reports" / p.name)
    for p in loc["kdir"].iterdir():
        if not p.name.startswith(".") and p.name != "reports" and (
                p.is_dir() or p.suffix in SIDE_FILES
                or p.name in ("fp-lib-table", "sym-lib-table")):
            bring(p, kdir / p.name)
    return kdir


def make_netlist(loc: dict, kdir: Path) -> tuple[Path | None, dict]:
    """The netlist the checks read, in the temporary kicad/, and where it came
    from. A given .net is taken as it is (a KiCad 4/5 one gets its pin names
    filled in); a schematic is exported, or, with no kicad-cli, stands on the
    .net beside it, which may be older."""
    out = kdir / f"{loc['stem']}.net"
    beside = loc["net"] or loc["kdir"] / out.name
    note = {}
    if loc["sch"]:
        try:
            cli = env.find_kicad_cli()
        except env.EnvError as exc:
            cli, note = None, {"reason": str(exc)}
        if cli is not None:
            r = kc.export_netlist(cli, loc["sch"], out)
            if r.get("status") == "pass" and out.is_file():
                return out, {"source": "exported", "from": loc["sch"].name}
            return None, {"source": None, "reason": "the netlist export from "
                          f"{loc['sch'].name} failed: "
                          f"{str(r.get('error') or r)[:300]}"}
        why = note.get("reason") or "no kicad-cli found (pcb-flow check)"
        if not beside.is_file():
            return None, {"source": None, "reason":
                          f"{why}, and no {out.name} beside the schematic"}
        note = {"reason": f"{why}: read {out.name} beside the schematic, "
                          "which may be older than it"}
    try:
        if legacy_net.is_legacy_net(beside):
            legacy_net.from_shipped(beside, out)
        else:
            shutil.copyfile(beside, out)
    except (OSError, legacy_net.LegacyError, ValueError) as exc:
        return None, {"source": None, "reason": f"{beside.name}: {exc}"}
    return out, {"source": "given" if loc["net"] else "beside",
                 "from": beside.name, **note}


def find_inputs(a, loc: dict, kdir: Path, net: Path | None) -> dict:
    """What the checks read, each a path in the temporary folder or the one
    the caller named."""
    ws = kdir.parent

    def first(given, *cands):
        if given:
            p = Path(given).resolve()
            if not p.exists():
                raise checklib.CheckError(f"no such file or folder: {given}")
            return str(p)
        return next((str(c) for c in cands if c.exists()), None)
    req = ws / "requirements.md"
    return {
        "netlist": str(net) if net else None, "workspace": str(ws),
        "constraints": first(a.constraints, kdir / "constraints.json"),
        "decoupling": first(a.decoupling, kdir / "decoupling.json"),
        "parts": first(a.parts, ws / "parts", kdir / "parts"),
        "power_tree": first(None, ws / "architecture" / "power_tree.md"),
        "requirements": str(req) if loc["ws"] and req.is_file() else None}


# --------------------------------------------------------------- the checks

def entry(payload: dict) -> dict:
    """One check's result out of its report. sim_blocks calls its margins
    `findings`, with no severity: they come through as warnings."""
    found = [dict(v) for v in payload.get("violations") or []]
    for f in payload.get("findings") or []:
        num = [f.get(k) for k in ("min", "max", "lo_bound", "hi_bound")]
        span = ("" if None in num[:2] else
                f": {num[0]:.4g} to {num[1]:.4g}, allowed "
                + " to ".join("any" if n is None else f"{n:.4g}"
                              for n in num[2:]))
        found.append({"check": f.get("kind"), "kind": f.get("measure"),
                      "severity": "warning", "net": None,
                      "refs": [r for r in str(f.get("block")).split(":")[1:2]],
                      "msg": f"{f.get('block')} {f.get('measure')}{span} "
                             f"({f.get('why')})"})
    status = payload.get("status", "error")
    if status != "error":
        status = "violations" if found else \
            "nothing_to_judge" if payload.get("nothing_to_judge") else "pass"
    # a pass the simulation's own error could undo: a note, not a finding
    for t in payload.get("thin") or []:
        block = str(t.get("block", ""))
        found.append({"check": t.get("kind"), "kind": "thin",
                      "net": t.get("net"), "severity": "info",
                      "refs": t.get("refs") or block.split(":")[1:2],
                      "msg": t.get("msg") or (
                          f"{block} {t.get('measure')} passes with too little "
                          f"room: {t['min']:.4g} to {t['max']:.4g}, wants "
                          f"{t['want']:.4g} ({t.get('why')})")})
    out = {"status": status, "violations": found}
    for key in ("error", "nothing_to_judge", "not_judged"):
        if payload.get(key):
            out[key] = payload[key]
    return out


def board_only(result: dict) -> dict:
    """A result without netlist_audit's missing_ref for the mounting holes and
    fiducials that placement constraints name: they are on the board and never
    in a netlist, and there is no board yet to say so (with --pcb the audit
    reads the footprints' board_only flag)."""
    kept, holes = [], []
    for v in result["violations"]:
        mine = v.get("kind") == "missing_ref" and all(
            BOARD_ONLY.match(r) for r in v["refs"]) and all(
            s.startswith("placement.") for s in v["constraint_sources"])
        (holes if mine else kept).append(v)
    if not holes:
        return result
    refs = ", ".join(sorted({r for v in holes for r in v["refs"]}))
    return {**result, "violations": kept,
            "status": "violations" if kept else "pass",
            "not_judged": [*_lines(result.get("not_judged")),
                           f"{refs}: placement constraints name them and the "
                           "netlist has no such part; taken for mounting holes "
                           "or fiducials, which only the board holds"]}


def run_direct(check: dict, inputs: dict, reports: Path, timeout: float
               ) -> dict:
    missing = [MISSING[k] for k in check["needs"] if not inputs.get(k)]
    if missing:
        return {"status": "skipped", "reason": ", ".join(missing),
                "violations": []}
    out = reports / f"{check['name']}.json"
    cmd = [sys.executable, str(HERE / f"{check['name']}.py"),
           *check["args"](inputs), "--out", str(out)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return entry({"error": f"no answer after {timeout:g} s"})
    for text in (out.read_text(encoding="utf-8") if out.is_file() else "",
                 p.stdout):
        try:
            return entry(json.loads(text))
        except ValueError:
            continue
    return entry({"error": (p.stderr or p.stdout or
                            f"exit {p.returncode}").strip()[-400:]})


def run_erc(loc: dict) -> dict:
    if loc["sch"] is None:
        return {"status": "skipped", "violations": [],
                "reason": "a netlist was given: ERC needs the .kicad_sch"}
    try:
        cli = env.find_kicad_cli()
        if cli is None:
            raise env.EnvError("no kicad-cli found (pcb-flow check)")
    except env.EnvError as exc:
        return {"status": "skipped", "reason": str(exc), "violations": []}
    try:
        got = entry(kc.run_erc(cli, loc["sch"]))
        for v in got["violations"]:     # KiCad names the pins in the items
            what = "; ".join(i["msg"] for i in v.get("items") or []
                             if i.get("msg") and i["msg"] not in v["msg"])
            v["msg"] += f": {what}" if what else ""
        return got
    except Exception as exc:  # noqa: BLE001  (one check's failure, not ours)
        return entry({"error": f"{type(exc).__name__}: {exc}"})


def bare_board(loc: dict, kdir: Path, net: Path, fp_libs: list[str]
               ) -> tuple[Path | None, str]:
    """The netlist's parts on a board nobody has placed, or why there is none.
    The project's own fp-lib-table names its libraries; board_init wants a
    folder of <nickname>.pretty, so one is made of links."""
    links = kdir.parent.parent / "fp-libs"
    links.mkdir()
    for nick, path in kc._fp_libs(loc["kdir"], kc._stock_fp_root()).items():
        if "/" not in nick and Path(path).is_dir():
            (links / f"{nick}.pretty").symlink_to(Path(path).resolve())
    out = kdir.parent.parent / "board_init.json"
    cmd = [sys.executable, str(HERE / "board_init.py"), "--netlist", str(net),
           "--name", loc["stem"], "--out", str(kdir), "--layers", "2",
           "--mounting-holes", "0", "--out-report", str(out)]
    for d in [links, *(Path(x).resolve() for x in fp_libs)]:
        cmd += ["--fp-lib", str(d)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    pcb = kdir / f"{loc['stem']}.kicad_pcb"
    if pcb.is_file() and p.returncode in (0, 1):
        return pcb, ""
    for text in (out.read_text(encoding="utf-8") if out.is_file() else "",
                 p.stdout):
        try:
            return None, str(json.loads(text)["error"])
        except (ValueError, KeyError, TypeError):
            continue
    return None, (p.stderr or p.stdout or f"exit {p.returncode}").strip()[-400:]


def judge(a, loc: dict, tmp: Path) -> dict:
    kdir = mirror(loc, tmp)
    net, source = make_netlist(loc, kdir)
    inputs = find_inputs(a, loc, kdir, net)
    reports = tmp / "checks"
    reports.mkdir()
    results = {"erc": run_erc(loc)}
    with concurrent.futures.ThreadPoolExecutor(max(1, a.jobs)) as pool:
        jobs = {}
        for c in DIRECT:
            if a.no_sim and c.get("sim"):
                results[c["name"]] = {"status": "skipped", "violations": [],
                                      "reason": "--no-sim"}
            else:
                jobs[c["name"]] = pool.submit(run_direct, c, inputs, reports,
                                              a.timeout)
        results |= {n: board_only(j.result()) for n, j in jobs.items()}
        # the board comes after them: check_requirements would read its sides
        pcb, why = bare_board(loc, kdir, net, a.fp_lib) if net else \
            (None, MISSING["netlist"])
        checks = board_checks()
        if pcb is None:
            results |= {c["name"]: {"status": "skipped", "violations": [],
                                    "reason": why, "no_board": True}
                        for c in checks}
        else:
            ins = {**inputs, "pcb": str(pcb)}
            for c, r in zip(checks, pool.map(
                    lambda c: verify_all.run_one(c, ins, reports), checks)):
                results[c["name"]] = {**entry(r), "status": r["status"],
                                      "reason": r["reason"]} \
                    if r.get("reason") else entry(r)
    # a message that names the temporary copy means the board's own folder
    own = {str(kdir): str(loc["kdir"]),
           str(kdir.parent): str(loc["ws"] or loc["kdir"])}
    said = json.dumps(results)
    for temp, real in own.items():
        said = said.replace(json.dumps(temp)[1:-1], json.dumps(real)[1:-1])
    return {"netlist": source, "results": json.loads(said),
            "inputs": {k: inputs[k] is not None
                       for k in ("constraints", "decoupling", "parts")}}


# --------------------------------------------------------------- the report

def build(loc: dict, got: dict) -> dict:
    found = []
    for name, r in got["results"].items():
        for v in r.pop("violations"):
            v["source"] = name
            for key in ("pos", "layer", "items"):
                v.pop(key, None)        # nothing is placed yet
            found.append(v)
        mine = [v for v in found if v["source"] == name]
        r["counts"] = {s: n for s in SEVERITIES
                       if (n := sum(v.get("severity") == s for v in mine))}
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    found.sort(key=lambda v: rank.get(v.get("severity"), 9))
    results = got["results"]
    failed = [n for n, r in results.items() if r["status"] == "error"]
    errors = sum(v.get("severity") == "error" for v in found)
    status = "error" if failed or not got["netlist"].get("source") else \
        "violations" if errors else "pass"
    return checklib.stamp({
        "script": SCRIPT, "status": status,
        "board": loc["stem"], "netlist": got["netlist"],
        "inputs": got["inputs"],
        "counts": {"total": len(found),
                   "by_severity": {s: sum(v.get("severity") == s
                                          for v in found) for s in SEVERITIES},
                   "by_check": {n: sum(r["counts"].values())
                                for n, r in results.items() if r["counts"]}},
        "checks": results, "wait_for_layout": waiting(),
        "violations": found}, loc["sch"] or loc["net"])


def _lines(left) -> list[str]:
    """A not_judged fact as text: checks write a list, or {why: what}."""
    if isinstance(left, dict):
        left = [f"{k}: {', '.join(map(str, v)) if isinstance(v, list) else v}"
                for k, v in left.items()]
    elif not isinstance(left, list):
        left = [left] if left else []
    return [" ".join(str(x).split()) for x in left]


def text(rep: dict) -> str:
    checks = rep["checks"]
    failed, skipped, empty = ([n for n, r in checks.items()
                               if r["status"] == s] for s in
                              ("error", "skipped", "nothing_to_judge"))
    ran = [n for n in checks if n not in failed + skipped + empty]
    n = rep["counts"]["by_severity"]
    src = rep["netlist"]
    out = [f"{rep['board']}: {n['error']} error(s), {n['warning']} warning(s) "
           f"before layout ({len(ran)} checks judged it, {len(empty)} had "
           f"nothing to judge, {len(skipped)} did not run, "
           f"{len(failed)} failed)",
           f"netlist: {src.get('source') or 'none'}"
           + (f" ({src['from']})" if src.get("from") else "")
           + (f": {src['reason']}" if src.get("reason") else "")]
    for sev in SEVERITIES:
        rows = collections.Counter(
            f"  [{v['source']}] {' '.join(str(v['msg']).split())}"
            for v in rep["violations"] if v.get("severity") == sev)
        if rows:
            out += ["", f"{sev.upper()}S" if sev != "info" else "NOTES"]
            out += [line + (f" ({k} times)" if k > 1 else "")
                    for line, k in rows.items()]
    if failed:
        out += ["", "FAILED TO RUN"]
        out += [f"  {n}: {checks[n].get('error')}" for n in failed]
    if skipped:
        out += ["", "DID NOT RUN"]
        off = [n for n in skipped if checks[n].get("no_board")]
        out += [f"  {n}: {checks[n]['reason']}" for n in skipped
                if n not in off]
        if off:
            out += [f"  {', '.join(off)}: they need the parts on a board, and "
                    f"none could be made: {checks[off[0]]['reason']}"]
    if empty:
        out += ["", "NOTHING TO JUDGE"]
        out += [f"  {n}: {' '.join(str(checks[n]['nothing_to_judge']).split())}"
                for n in empty]
    part = [f"  {n}: {x}" for n in ran
            for x in _lines(checks[n].get("not_judged"))]
    if part:
        out += ["", "LEFT OUT BY A CHECK THAT RAN", *part]
    out += ["", f"RAN: {', '.join(ran) or 'none'}",
            f"WAIT FOR A PLACED OR ROUTED BOARD: {', '.join(rep['wait_for_layout'])}",
            "NEXT: pcb-flow doubt (questions no rule can answer), pcb-flow "
            "sim_due (what still needs a bench), pcb-flow review_pack (for the "
            "schematic reviewer)"]
    return "\n".join(out)


def listing() -> str:
    rows = [("erc", "KiCad's electrical rules check on the schematic")]
    rows += [(c["name"], summary_line(c["name"]))
             for c in [*DIRECT, *board_checks()]]
    return "\n".join([f"{n}: {s}" for n, s in rows]
                     + ["", "wait for a placed or routed board: "
                        + ", ".join(waiting())])


def main(argv=None) -> int:
    checklib.utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target", nargs="?", type=Path,
                    help="a board folder, a .kicad_sch or a .net")
    ap.add_argument("--list", action="store_true",
                    help="print the checks this runs, and stop")
    ap.add_argument("--constraints", help="constraints.json, when it isn't "
                    "beside the schematic")
    ap.add_argument("--decoupling", help="decoupling.json, likewise")
    ap.add_argument("--parts", help="the folder that holds parts.json")
    ap.add_argument("--fp-lib", action="append", default=[], metavar="DIR",
                    help="a folder of .pretty footprint libraries the "
                         "project's fp-lib-table doesn't name (repeatable)")
    ap.add_argument("--no-sim", action="store_true",
                    help="leave the circuit simulations out (the slow part)")
    ap.add_argument("--jobs", type=int, default=4, help="max parallel checks")
    ap.add_argument("--timeout", type=float, default=600.0,
                    help="seconds for one check or simulation")
    ap.add_argument("--json", action="store_true",
                    help="print the JSON report instead of text")
    ap.add_argument("--out", help="also write the JSON report here")
    a = ap.parse_args(argv)
    if a.list:
        print(listing())
        return 0
    if a.target is None:
        ap.error("give a board folder, a .kicad_sch or a .net (or --list)")
    # no check may note its findings in the board's ledger from here
    os.environ["HWDE_LEDGER_WRITE"] = "0"
    try:
        loc = locate(a.target)
        with tempfile.TemporaryDirectory(prefix="prelayout-") as tmp, \
                leaves_no_prl(loc["kdir"]):
            rep = build(loc, judge(a, loc, Path(tmp)))
    except (checklib.CheckError, OSError) as exc:
        print(f"prelayout: {exc}", file=sys.stderr)
        return 2
    if a.out:
        checklib.emit(rep, a.out)
    print(json.dumps(rep, indent=1) if a.json else text(rep))
    return {"pass": 0, "violations": 1}.get(rep["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
