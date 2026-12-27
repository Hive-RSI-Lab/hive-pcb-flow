#!/usr/bin/env python
"""waiver_prune.py - take the waivers that match nothing out of a board.

A waiver stays in its file after the fault it excused is fixed or its copper
moves. The gate names such entries (`waivers_unmatched`), and nothing removed
them: 333 of 462 had piled up on nine boards. One left behind can excuse a new
fault at the same place. Run the gate, then this on its result:

  gate.py --gate verify kicad/b.kicad_pcb --out reports/gate-verify.json
  waiver_prune.py --report reports/gate-verify.json --dry-run
  waiver_prune.py --report reports/gate-verify.json

It removes only entries that result names, and approves nothing. The text of
every entry it keeps, and of the rest of the file, stays byte for byte. Left
in, and listed in `skipped` with the reason:

 - an entry whose check did not run, had nothing to judge, or says it could
   not judge that net: nobody looked, so the fault may still be there;
 - an entry whose check, kind and net still fail the gate: the fault may have
   moved, and its reason is what the next approval starts from.

The result must be the last one recorded in the workspace's state.json, under
24 h old, with every file the gate reads (the waiver file is one) unchanged
since. The waiver file changes here, so run the gate again afterwards. A note
elsewhere in the file that counts its entries is yours to correct.

Report: `removed` (index in the old file, scope, `approved`), `skipped`,
`kept` (how many entries are left), `written`.
Exit 0 no stale entry is left, 1 some were skipped, 2 could not run.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import checklib  # noqa: E402
import gate as gate_mod  # noqa: E402
import safelib  # noqa: E402
import state as state_mod  # noqa: E402
import statelib  # noqa: E402

SCRIPT = "waiver_prune"


def current_result(path: Path, workspace: str | None) -> tuple[dict, Path]:
    """The gate result in `path` and its workspace, or CheckError when the
    result does not describe the files as they are now."""
    def bad(msg: str):
        raise checklib.CheckError(f"{path}: {msg}")

    res = checklib.load_json(path, "gate result")
    name = res.get("gate") if isinstance(res, dict) else None
    if not name or res.get("script") != "gate":
        bad("not a gate.py result")
    if res.get("tool") not in gate_mod.WAIVER_SIDECARS:
        bad(f"the {name} gate reads no waiver file")
    ws = gate_mod.find_workspace(path, workspace)
    if ws is None:
        bad("no state.json above it; pass --workspace")
    hashes = res.get("input_hashes")
    if not hashes:
        bad("it does not say which files it read (a --report run doesn't); "
            "run the gate on the board itself")
    data = state_mod.State.load(ws / "state.json").data
    last = ((data.get("gates") or {}).get(name) or {}).get("last") or {}
    if last.get("inputs") != hashes or last.get("status") != res.get("status"):
        bad(f"not the last {name} result recorded in {ws / 'state.json'}; "
            "run the gate again")
    now = statelib.gate_input_hashes(ws, data.get("board") or "", name,
                                     statelib.load_map(),
                                     data.get("artifacts") or {})
    fresh = statelib.gate_freshness({"last": last}, now)
    if fresh["hash_valid"] is not True:
        bad("stale, run the gate again: changed or never recorded: "
            + ", ".join(fresh["changed_inputs"] + fresh["unrecorded_inputs"]))
    try:
        age_h = (datetime.now() - datetime.fromisoformat(last["ts"])
                 ).total_seconds() / 3600
    except (KeyError, TypeError, ValueError):
        bad(f"no readable time on the recorded {name} result")
    if not -0.1 <= age_h <= gate_mod.MAX_REPORT_AGE_H:
        bad(f"recorded {age_h:.1f} h ago, the limit is "
            f"{gate_mod.MAX_REPORT_AGE_H} h; run the gate again")
    return res, ws


def _names(text, net: str) -> bool:
    return re.search(rf"(?<![\w/+.-]){re.escape(net)}(?![\w/+.-])",
                     str(text)) is not None


def why_kept(w: dict, res: dict) -> str | None:
    """Why an unmatched entry stays all the same; None when it can go."""
    cov = res.get("coverage")
    if not isinstance(cov, dict):
        return "the result does not say which checks ran"
    check, net = w.get("check"), w.get("net")
    ran = set(cov.get("ran") or [])
    if check:
        if check not in ran:
            return f"{check} did not run"
        idle = (cov.get("nothing_to_judge") or {}).get(check)
        if idle:
            return f"{check} had nothing to judge: {idle}"
    elif set(cov.get("required") or []) - ran:
        return "it names no check, and not every check ran"
    judged = cov.get("not_judged") or {}
    for text in (judged.get(check) or [] if check
                 else [t for ts in judged.values() for t in ts]):
        if net and _names(text, net):
            return f"not judged: {text}"
    scope = {k: w[k] for k in ("check", "kind", "net") if w.get(k)}
    if any(gate_mod._in_scope(scope, v) for v in res.get("failing") or []):
        return ("the gate still fails on that check, kind and net; the fault "
                "may have moved, so read it again")
    return None


def spans(raw: str) -> tuple[int, int, list[tuple[int, int]]]:
    """Where the top-level `waivers` list and each of its entries sit."""
    dec, ws = json.JSONDecoder(), re.compile(r"[ \t\r\n]*")

    def skip(i: int) -> int:
        return ws.match(raw, i).end()

    i = skip(skip(0) + 1)                                   # past the {
    while True:
        key, i = dec.raw_decode(raw, i)
        i = skip(skip(i) + 1)                               # past the :
        if key == "waivers":
            break
        i = skip(skip(dec.raw_decode(raw, i)[1]) + 1)       # past the ,
    start, out = i, []
    i = skip(i + 1)
    while raw[i] != "]":
        end = dec.raw_decode(raw, i)[1]
        out.append((i, end))
        i = skip(end)
        if raw[i] == ",":
            i = skip(i + 1)
    return start, i + 1, out


def without(raw: str, gone: set[int]) -> str:
    """`raw` less those entries; every other entry keeps its own text."""
    start, end, at = spans(raw)
    keep = [raw[a:b] for i, (a, b) in enumerate(at) if i not in gone]
    if keep:
        sep = raw[at[0][1]:at[1][0]] if len(at) > 1 else ""
        body = raw[start:at[0][0]] + sep.join(keep) + raw[at[-1][1]:end]
    else:
        body = "[]"
    text = raw[:start] + body + raw[end:]
    want = json.loads(raw)
    want["waivers"] = [w for i, w in enumerate(want["waivers"])
                       if i not in gone]
    if json.loads(text) != want:
        raise checklib.CheckError("the waiver file could not be cut cleanly; "
                                  "nothing was written")
    return text


def run(args) -> dict:
    res, ws = current_result(Path(args.report), args.workspace)
    path = ws / "reports" / gate_mod.WAIVER_SIDECARS[res["tool"]]
    dead = res.get("waivers_unmatched") or []
    waivers = gate_mod.load_waivers(path) if dead else []
    removed, skipped = [], []
    for u in dead:
        i, scope = u["index"], u["waiver"]
        w = waivers[i] if 0 <= i < len(waivers) else None
        if not isinstance(w, dict) or any(w.get(k) != scope[k] for k in scope):
            raise checklib.CheckError(
                f"{args.report}: its waiver {i} is not entry {i} of {path}: "
                "the gate read another waiver file (--waivers)")
        why = why_kept(w, res)
        if why:
            skipped.append({"index": i, "scope": scope, "problem": why})
        else:
            removed.append({"index": i, "scope": scope,
                            "approved": w.get("approved")})
    write = bool(removed) and not args.dry_run
    if write:
        safelib.atomic_write_bytes(path, without(
            path.read_bytes().decode("utf-8"),
            {r["index"] for r in removed}).encode("utf-8"))
    for s in skipped:
        print(f"{SCRIPT}: left in: waiver {s['index']}: {s['problem']}",
              file=sys.stderr)
    print(f"{SCRIPT}: {len(removed)} "
          f"{'removed' if write or not removed else 'to remove'}, "
          f"{len(skipped)} left in"
          + (f"; run the {res['gate']} gate again" if write else ""),
          file=sys.stderr)
    out = {"script": SCRIPT, "gate": res["gate"], "waivers": str(path),
           "status": "violations" if skipped else "pass", "written": write,
           "removed": removed, "skipped": skipped}
    if dead:
        out["kept"] = len(waivers) - len(removed)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="waiver_prune.py", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True,
                    help="gate.py result whose waivers_unmatched to remove")
    ap.add_argument("--workspace", help="board folder holding state.json "
                                        "(default: the one above --report)")
    ap.add_argument("--dry-run", action="store_true",
                    help="list what would go, write nothing")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    return checklib.cli_wrap(SCRIPT, lambda: (run(args), args.out))


if __name__ == "__main__":
    raise SystemExit(main())
