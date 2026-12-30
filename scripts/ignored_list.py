#!/usr/bin/env python3
"""ignored_list.py - what the checks were told not to look at, for the person.

One concern: before a schematic or a board is shown for a yes, the person
reads which ERC and DRC rules are switched off and which parts carry no name
on the silkscreen. A clean ERC/DRC count says nothing about a rule set to
ignore, and a part with a hidden name can't be found on the finished board.

It lists, from the project next to the board:
 - every DRC and ERC rule whose severity in the .kicad_pro is "ignore". A
   rule switched off on every board by pcb-flow (STANDARD, the library-sync
   rules board_init and schgen write) is marked so, and so is one KiCad
   itself leaves off in a new project (KICAD_DEFAULT); the rest are this
   board's own and want a reason beside them.
 - every single violation the .kicad_pro excludes (drc_exclusions,
   erc_exclusions).
 - every rule in the .kicad_dru with (severity ignore).
 - every footprint whose reference is not printed on silk: hidden, on a
   layer that is not silk, or empty (check_silk.refdes_off_silk).

Usage:
  ignored_list.py --pro <x.kicad_pro> [--dru <x.kicad_dru>]
                  [--pcb <x.kicad_pcb>] [--out list.json] [--json]

--dru and --pcb default to the files beside the .kicad_pro with its name.
It is a list, not a gate: exit 0 with the list printed, 2 when a file named
on the command line can't be read.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

SCRIPT = "ignored_list"

# The rules set to ignore on every board by pcb-flow (board_init.build_pro and
# schlib's project writer): each compares the design with the installed
# KiCad libraries, which a board built from pulled parts does not use.
# tests/test_ignored_list.py holds this equal to what board_init writes.
STANDARD = {
    "drc": {"lib_footprint_issues", "lib_footprint_mismatch"},
    "erc": {"lib_symbol_issues", "lib_symbol_mismatch",
            "footprint_link_issues"},
}

# The rules KiCad itself leaves at ignore in a new project: read from the
# blank project KiCad 10.0.6 writes (pcbnew.NewBoard + SaveBoard). It names
# no ERC rule. A rule a later KiCad adds here shows as the board's own
# until it is added, which is the safe side.
KICAD_DEFAULT = {
    "drc": {"footprint_filters_mismatch", "footprint_type_mismatch",
            "missing_courtyard", "track_not_centered_on_via",
            "tuning_profile_track_geometries"},
    "erc": set(),
}


def pro_ignored(pro: dict) -> list[dict]:
    """[{kind, rule, by}] for every rule the project sets to ignore. by is
    "pcb-flow", "kicad" or "board" (nobody's default: someone chose it)."""
    board = (pro.get("board") or {}).get("design_settings") or {}
    erc = pro.get("erc") or {}
    out = []
    for kind, sev in (("drc", board.get("rule_severities") or {}),
                      ("erc", erc.get("rule_severities") or {})):
        for rule, level in sorted(sev.items()):
            if str(level).lower() == "ignore":
                by = ("pcb-flow" if rule in STANDARD[kind] else
                      "kicad" if rule in KICAD_DEFAULT[kind] else "board")
                out.append({"kind": kind, "rule": rule, "by": by})
    return out


def pro_excluded(pro: dict) -> list[dict]:
    """[{kind, what}] for every single violation the project excludes."""
    board = (pro.get("board") or {}).get("design_settings") or {}
    erc = pro.get("erc") or {}
    out = []
    for kind, rows in (("drc", board.get("drc_exclusions") or []),
                       ("erc", erc.get("erc_exclusions") or [])):
        for row in rows:
            what = row if isinstance(row, str) else json.dumps(row)
            out.append({"kind": kind, "what": what})
    return out


_RULE = re.compile(r'\(rule\s+(?:"([^"]+)"|([^\s()]+))')


def dru_ignored(text: str) -> list[str]:
    """Names of the custom rules a .kicad_dru sets to (severity ignore)."""
    out = []
    marks = list(_RULE.finditer(text))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end]
        if re.search(r"\(severity\s+ignore\s*\)", body):
            out.append(m.group(1) or m.group(2))
    return out


def silk_unnamed(pcb_text: str) -> list[dict]:
    """[{ref, why}] for every footprint with no name printed on silk."""
    import sexpdata

    import check_silk
    root = sexpdata.loads(pcb_text)
    out = list(check_silk.refdes_off_silk(root))
    n = 0
    for fp in check_silk._kids(root, "footprint"):
        refs = [check_silk._strs(p) for p in check_silk._kids(fp, "property")]
        refs = [r for r in refs if r and r[0] == "Reference"]
        if not refs or len(refs[0]) < 2 or not refs[0][1].strip():
            n += 1
            name = check_silk._strs(fp)
            out.append({"ref": f"(unnamed {n}: {name[0] if name else '?'})",
                        "why": "no reference at all"})
    return out


def collect(pro_path: Path, dru_path: Path | None,
            pcb_path: Path | None) -> dict:
    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    res = {"pro": str(pro_path), "rules_ignored": pro_ignored(pro),
           "excluded": pro_excluded(pro), "dru": None, "dru_ignored": [],
           "pcb": None, "silk_unnamed": []}
    if dru_path is not None:
        res["dru"] = str(dru_path)
        res["dru_ignored"] = dru_ignored(
            dru_path.read_text(encoding="utf-8"))
    if pcb_path is not None:
        res["pcb"] = str(pcb_path)
        res["silk_unnamed"] = silk_unnamed(
            pcb_path.read_text(encoding="utf-8"))
    return res


def render(res: dict) -> str:
    lines = []
    own = [r for r in res["rules_ignored"] if r["by"] == "board"]
    std = [r for r in res["rules_ignored"] if r["by"] == "pcb-flow"]
    kic = [r for r in res["rules_ignored"] if r["by"] == "kicad"]
    lines.append(f"{SCRIPT}: {len(own)} rule(s) this board switches off, "
                 "each wants a reason before a yes")
    for r in own:
        lines.append(f"    {r['kind'].upper()} {r['rule']}")
    lines.append(f"{SCRIPT}: {len(std)} rule(s) switched off on every board by "
                 "pcb-flow (they compare with KiCad's installed "
                 "libraries)")
    for r in std:
        lines.append(f"    {r['kind'].upper()} {r['rule']}")
    lines.append(f"{SCRIPT}: {len(kic)} rule(s) KiCad leaves off in every "
                 "new project")
    for r in kic:
        lines.append(f"    {r['kind'].upper()} {r['rule']}")
    lines.append(f"{SCRIPT}: {len(res['excluded'])} single violation(s) "
                 "excluded in the project")
    for r in res["excluded"]:
        lines.append(f"    {r['kind'].upper()} {r['what']}")
    if res["dru"] is None:
        lines.append(f"{SCRIPT}: no .kicad_dru read")
    else:
        lines.append(f"{SCRIPT}: {len(res['dru_ignored'])} custom rule(s) "
                     "set to ignore in the .kicad_dru")
        for name in res["dru_ignored"]:
            lines.append(f"    {name}")
    if res["pcb"] is None:
        lines.append(f"{SCRIPT}: no board read, silkscreen names not listed")
    else:
        lines.append(f"{SCRIPT}: {len(res['silk_unnamed'])} part(s) with no "
                     "name on the silkscreen")
        for r in res["silk_unnamed"]:
            lines.append(f"    {r['ref']} ({r['why']})")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pro", required=True)
    ap.add_argument("--dru")
    ap.add_argument("--pcb")
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    pro_path = Path(args.pro)
    dru_path = Path(args.dru) if args.dru else None
    pcb_path = Path(args.pcb) if args.pcb else None
    if dru_path is None and pro_path.with_suffix(".kicad_dru").is_file():
        dru_path = pro_path.with_suffix(".kicad_dru")
    if pcb_path is None and pro_path.with_suffix(".kicad_pcb").is_file():
        pcb_path = pro_path.with_suffix(".kicad_pcb")
    try:
        res = collect(pro_path, dru_path, pcb_path)
    except (OSError, ValueError) as e:
        print(f"{SCRIPT}: can't read the project: {e}", file=sys.stderr)
        return 2
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=2) + "\n",
                                  encoding="utf-8")
    print(json.dumps(res, indent=2) if args.json else render(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
