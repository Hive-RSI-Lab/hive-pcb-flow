#!/usr/bin/env python
"""parts_list_check.py - a parts list, judged before a person is shown it.

Run it on the parts list (and the schematic, once there is one) before either
goes to a person for a yes. It answers two things a person can't see from the
list:

- Can JLC sell every part, in the number the build needs? JLC's record has two
  numbers, the stock it lists and the stock it can still sell; a part can show
  1,243 listed with none left to sell. The count here is the one it can sell
  (lib/stocklib.py). A short row whose own stock column says more than that
  is told so, and "every part is in stock" is never printed while a row is
  short.
  A short part comes with what to offer, in this order: leave it off the
  factory order and solder it by hand, when its package allows; then another
  part; then buying it elsewhere and sending it to JLC.
- Does each part fit the footprint the schematic gives it? With --sch or
  --netlist, the pin pitch in the footprint's name is compared with the
  part's (JLC's record, else the list's own package text). A 1.27 mm switch
  on a 2.54 mm footprint is an error. A part with no pitch on one side is
  counted as not compared, never as fitting.

The list is a CSV: the fab BOM's columns (Comment, Designator, Footprint,
LCSC Part #) or a person's (Refs, MPN, Package, JLC code, JLC stock). A row
with no code that says DNP or "hand fit" is taken as left off on purpose.

CLI:
  parts_list_check.py LIST.csv --boards 5 [--sch ROOT.kicad_sch ...]
                      [--netlist FILE.net] [--jobs 6] [--out FILE] [--json]
Prints one line per finding, then the summary (--json: the report). Exit 0
nothing found / 1 findings (named) / 2 error. HWDE_STOCK_OFFLINE=1 refuses:
exit 2.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import pkgname  # noqa: E402
import stock_check  # noqa: E402
import stocklib  # noqa: E402

SCRIPT = "parts_list_check"
CODE_COLS = stock_check.LCSC_COLS + ("JLC code", "JLC Part #", "LCSC code",
                                     "JLC")
REF_COLS = ("Designator", "Refs", "Ref", "References", "Reference")
NAME_COLS = ("Comment", "MPN", "Part", "Value")
PKG_COLS = ("Footprint", "Package")
CLAIM_COLS = ("JLC stock", "Stock", "In stock")
LEFT_OFF = re.compile(r"\bDNP\b|\bDNF\b|hand[ -]?fit|by hand|not fitted",
                      re.I)
# A status that says the part can't be bought as listed. `unknown` with a
# JLC record is a label ("Modbus address") nothing can match to JLC's model:
# its stock was still read, so it is noted, not flagged.
NO_BUY = ("short", "not_for_sale", "not_found", "mismatch")
PITCH_TOL = 0.03
# Pitches a bare "1.27 mm" in a list's package text may be read as.
USUAL_PITCH = (0.4, 0.5, 0.635, 0.65, 0.8, 0.95, 1.0, 1.25, 1.27, 1.5, 2.0,
               2.5, 2.54, 3.5, 3.81, 3.96, 5.0, 5.08)
BY_HAND_NO = {"BGA": "a ball grid", "LGA": "a land grid",
              "WLCSP": "a chip-scale package"}


def _col(row: dict, names) -> str:
    low = {k.strip().lower(): k for k in row if k}
    for n in names:
        k = low.get(n.lower())
        if k is not None:
            return str(row.get(k) or "").strip()
    return ""


def _has(row: dict, names) -> bool:
    low = {k.strip().lower() for k in row if k}
    return any(n.lower() in low for n in names)


def read_list(path: Path) -> list[dict]:
    """The list's rows as stock_check's rows, plus `claimed` (the list's own
    stock figure, None when it has no such column or no number) and
    `left_off` (no code, and the row says it is fitted by hand)."""
    with Path(path).open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if rows and not _has(rows[0], CODE_COLS):
        raise ValueError(f"{path}: no column with JLC's part code (one of "
                         f"{', '.join(CODE_COLS)})")
    if rows and not _has(rows[0], REF_COLS):
        raise ValueError(f"{path}: no column with the parts' names on the "
                         f"board (one of {', '.join(REF_COLS)})")
    out = []
    for r in rows:
        refs = [x for x in re.split(r"[,;\s]+", _col(r, REF_COLS)) if x]
        if not refs:
            continue
        name = _col(r, NAME_COLS)
        code = _col(r, CODE_COLS).upper()
        digits = re.sub(r"[,\s]", "", _col(r, CLAIM_COLS))
        out.append({"Comment": name, "Designator": ",".join(refs),
                    "Footprint": _col(r, PKG_COLS), "LCSC": code,
                    "refs": refs,
                    "claimed": int(digits) if re.fullmatch(r"-?\d+", digits)
                    else None,
                    "left_off": not code and bool(LEFT_OFF.search(name))})
    return out


# ---- the schematic's footprints --------------------------------------------

def _sheets(sch: Path, seen: set) -> list[Path]:
    sch = sch.resolve()
    if sch in seen or not sch.is_file():
        return []
    seen.add(sch)
    out = [sch]
    text = sch.read_text(encoding="utf-8", errors="replace")
    for name in re.findall(
            r'\(property\s+"Sheet ?[Ff]ile(?:name)?"\s+"([^"]+)"', text):
        out += _sheets(sch.parent / name, seen)
    return out


def sch_footprints(schs: list[Path]) -> dict[str, str]:
    """ref -> footprint over each schematic and the sheets it names."""
    fps: dict[str, str] = {}
    seen: set = set()
    for root in schs:
        if not Path(root).is_file():
            raise ValueError(f"{root}: no such schematic")
        for f in _sheets(Path(root), seen):
            text = f.read_text(encoding="utf-8", errors="replace")
            for blk in re.split(r'\(symbol\s+\(lib_id\s+"', text)[1:]:
                fp = re.search(r'\(property\s+"Footprint"\s+"([^"]*)"', blk)
                refs = re.findall(r'\(reference\s+"([^"]+)"\)', blk) or \
                    re.findall(r'\(property\s+"Reference"\s+"([^"]+)"', blk)
                for ref in refs:
                    if fp and fp.group(1) and not ref.startswith("#"):
                        fps.setdefault(ref, fp.group(1))
    return fps


def net_footprints(net: Path) -> dict[str, str]:
    import simlib
    comps = simlib.parse_netlist(net)["components"]
    return {ref: c["footprint"] for ref, c in comps.items()
            if c.get("footprint")}


# ---- pitch ------------------------------------------------------------------

def _named_pitch(text: str) -> float | None:
    """A pitch the text states as one: "P=1.27mm", "1.27mm pitch"."""
    for pat in (r"\bP\s*=\s*(\d+(?:\.\d+)?)\s*mm",
                r"\bpitch\s*[:=]?\s*(\d+(?:\.\d+)?)\s*mm",
                r"(\d+(?:\.\d+)?)\s*mm\s*pitch"):
        m = re.search(pat, text or "", re.I)
        if m:
            return float(m.group(1))
    return pkgname.describe(text or "").get("pitch")


def part_pitch(jlc: dict | None, listed: str) -> tuple[float | None, str]:
    """(pitch in mm, where it was read) of a part; (None, "") when neither
    JLC's record nor the list's package text states one."""
    if jlc:
        p = _named_pitch(jlc.get("package") or "")
        if p:
            return p, f"JLC's record ({jlc.get('package')})"
    p = _named_pitch(listed)
    if p is None:
        nums = re.findall(r"(\d+(?:\.\d+)?)\s*mm\b", listed or "")
        if len(nums) == 1 and "x" not in (listed or "").lower() and \
                float(nums[0]) in USUAL_PITCH:
            p = float(nums[0])
    return (p, f'the list ("{listed}")') if p else (None, "")


def pitch_findings(rows: list[dict], verdicts: list[dict],
                   fps: dict[str, str]) -> tuple[list[dict], dict]:
    out, n = [], {"compared": 0, "no_pitch": [], "not_in_schematic": []}
    for r, v in zip(rows, verdicts):
        pitch, src = part_pitch(v.get("jlc"), r["Footprint"])
        bad: dict[tuple, list] = {}
        for ref in r["refs"]:
            fp = fps.get(ref)
            if fp is None:
                n["not_in_schematic"].append(ref)
                continue
            fpp = pkgname.describe(fp).get("pitch")
            if pitch is None or fpp is None:
                n["no_pitch"].append(ref)
                continue
            n["compared"] += 1
            if abs(fpp - pitch) > PITCH_TOL:
                bad.setdefault((fp, fpp), []).append(ref)
        for (fp, fpp), refs in bad.items():
            name = (v.get("jlc") or {}).get("model") or r["Comment"]
            out.append({
                "kind": "pitch_mismatch", "refs": refs, "lcsc": r["LCSC"],
                "part": name,
                "why": f"{name} has its pins {pitch:g} mm apart, read from "
                       f"{src}; the schematic gives {', '.join(refs)} the "
                       f"footprint {fp}, {fpp:g} mm apart. It won't sit on "
                       "those pads",
                "offers": [f"change the footprint to a {pitch:g} mm one",
                           f"pick a part with {fpp:g} mm pins"]})
    return out, n


# ---- stock ------------------------------------------------------------------

def hand_fit(package: str) -> dict:
    """Can a person solder this package themselves? {ok, how}; ok None when
    the package text doesn't say what it is."""
    d = pkgname.describe(package or "")
    fam = d.get("family")
    if fam in BY_HAND_NO:
        return {"ok": False, "how": f"it is {BY_HAND_NO[fam]}: its pads are "
                                    "under the body"}
    if fam == "NOLEAD":
        return {"ok": True, "how": "its pads are under the body, so it "
                                   "takes hot air or a hot plate, not an "
                                   "iron"}
    if fam == "CHIP" and (d.get("chip") or "9999") < "0402":
        return {"ok": False, "how": f"a {d['chip']} part is too small to "
                                    "place by hand"}
    if fam or d.get("mount") == "tht":
        return {"ok": True, "how": "a soldering iron is enough"}
    return {"ok": None, "how": "its package isn't named; look at the "
                               "datasheet's drawing first"}


VALUE_REFS = re.compile(r"^(R|C|L|FB|RN|RV|CN)\d")


def label_only(r: dict, v: dict) -> bool:
    """A mismatch that only says the row's name, read as a value, is not in
    JLC's description, on a part that is no resistor, capacitor or coil: the
    name is a label ('120R termination' on a switch), not a claim about the
    part."""
    return v["status"] == "mismatch" and v["why"].startswith("value ") \
        and not any(VALUE_REFS.match(x) for x in r["refs"])


def stock_findings(rows: list[dict], verdicts: list[dict]) -> list[dict]:
    out = []
    for r, v in zip(rows, verdicts):
        jlc = v.get("jlc") or {}
        name = jlc.get("model") or r["Comment"] or r["LCSC"]
        avail = v.get("available")
        if v["status"] in NO_BUY:
            f = {"kind": v["status"], "refs": r["refs"], "lcsc": r["LCSC"],
                 "part": name, "why": v["why"], "offers": []}
            if v["status"] in ("short", "not_for_sale", "not_found"):
                hf = hand_fit(jlc.get("package") or r["Footprint"])
                f["hand_fit"] = hf
                if hf["ok"] is not False:
                    f["offers"].append(
                        "leave it off the factory order and solder it by "
                        f"hand ({hf['how']})")
                sub = v.get("substitute")
                f["offers"].append(
                    f"use JLC's substitute {sub['code']} ({sub['model']})"
                    if sub and (sub.get("available") or 0) >= v["need"]
                    else "pick another part that JLC can sell")
                f["offers"].append("buy it elsewhere and send it to JLC "
                                   "(slower, and it costs more)")
            if r["claimed"] is not None and avail is not None and \
                    r["claimed"] > avail:
                f["why"] += (f". The list says {r['claimed']:,} in stock; "
                             f"JLC can sell {avail:,}")
                if jlc.get("stock") not in (None, avail):
                    f["why"] += (f" (it lists {jlc['stock']:,}, the rest "
                                 "is already promised)")
            out.append(f)
    return out


def build(rows: list[dict], boards: int, fps: dict[str, str] | None = None,
          fetch=None, jobs: int = 6) -> dict:
    buy = [r for r in rows if not r["left_off"]]
    left = [r for r in rows if r["left_off"]]
    # a fetch is always given, so check_rows never asks other shops itself
    res = stock_check.check_rows(buy, boards, fetch=fetch or
                                 stocklib.http_fetch, jobs=jobs)
    verdicts = res["rows"]
    for r, v in zip(buy, verdicts):
        if label_only(r, v):
            # check_row stops at the mismatch, before it compares stock
            avail, said = v.get("available"), v["why"]
            if avail is None:
                v.update(status="unknown", why="JLC's record carries no stock")
            elif avail < v["need"]:
                v.update(status="short", why=f"JLC can sell {avail:,} of "
                         f"{r['LCSC']}; the build needs {v['need']:,}")
            else:
                v.update(status="ok", why=f"{avail:,} available")
            v.setdefault("notes", []).append("name read as a label: " + said)
    findings = stock_findings(buy, verdicts)
    unread = [{"refs": r["refs"], "lcsc": r["LCSC"], "why": v["why"]}
              for r, v in zip(buy, verdicts) if v["status"] == "unknown"
              and v.get("available") is None]
    for u in unread:
        findings.append({"kind": "stock_not_read", **u, "part": u["lcsc"],
                         "offers": []})
    pitch = None
    if fps is not None:
        pf, pitch = pitch_findings(buy, verdicts, fps)
        findings += pf
    cant = {tuple(f["refs"]) for f in findings
            if f["kind"] in NO_BUY + ("stock_not_read",)}
    rep = {"script": SCRIPT, "status": "fail" if findings else "pass",
           "boards": boards, "checked_at": res["checked_at"],
           "rows": len(buy), "can_buy": len(buy) - len(cant),
           "left_off": [{"refs": r["refs"], "comment": r["Comment"]}
                        for r in left],
           "pitch": pitch, "findings": findings, "stock": verdicts}
    rep["text"] = render(rep)
    return rep


def render(rep: dict) -> str:
    lines = []
    for f in rep["findings"]:
        lines.append(f"{SCRIPT}: FLAGS {' '.join(f['refs'])} "
                     f"{f['lcsc'] or '(no code)'} [{f['kind']}]: {f['why']}")
        for i, o in enumerate(f["offers"], 1):
            lines.append(f"    offer {i}: {o}")
    n, ok = rep["rows"], rep["can_buy"]
    lines.append(
        f"{SCRIPT}: JLC can sell every part on the list for "
        f"{rep['boards']} boards ({n} rows)" if ok == n else
        f"{SCRIPT}: JLC can sell {ok} of the list's {n} rows for "
        f"{rep['boards']} boards; do not say every part is in stock")
    for r in rep["left_off"]:
        lines.append(f"{SCRIPT}: {' '.join(r['refs'])} left off the factory "
                     f"order on purpose ({r['comment']})")
    p = rep["pitch"]
    if p is None:
        lines.append(f"{SCRIPT}: no schematic given, so no part was "
                     "compared with its footprint")
    else:
        lines.append(f"{SCRIPT}: pin pitch compared with the footprint on "
                     f"{p['compared']} parts")
        if p["no_pitch"]:
            lines.append("    not compared, no pitch named on one side: "
                         + " ".join(p["no_pitch"]))
        if p["not_in_schematic"]:
            lines.append("    on the list but not in the schematic: "
                         + " ".join(p["not_in_schematic"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("list", type=Path)
    ap.add_argument("--boards", type=int, required=True)
    ap.add_argument("--sch", type=Path, action="append", default=[])
    ap.add_argument("--netlist", type=Path)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        if stocklib.offline():
            raise ValueError("HWDE_STOCK_OFFLINE is set: stock is read live "
                             "or not at all")
        if args.boards < 1:
            raise ValueError("--boards must be above 0")
        rows = read_list(args.list)
        if not rows:
            raise ValueError(f"{args.list}: no rows")
        fps = None
        if args.sch or args.netlist:
            fps = net_footprints(args.netlist) if args.netlist else {}
            fps = {**sch_footprints(args.sch), **fps}
            if not fps:
                raise ValueError("no part with a footprint in the schematic "
                                 "given")
        rep = build(rows, args.boards, fps, jobs=args.jobs)
    except (OSError, ValueError) as exc:
        print(json.dumps({"script": SCRIPT, "status": "error",
                          "error": str(exc)}))
        return 2
    except Exception as exc:  # checklib.CheckError from a bad netlist
        if type(exc).__name__ != "CheckError":
            raise
        print(json.dumps({"script": SCRIPT, "status": "error",
                          "error": str(exc)}))
        return 2
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rep, indent=1, ensure_ascii=False),
                            encoding="utf-8")
    print(json.dumps(rep, indent=1, ensure_ascii=False) if args.json
          else rep["text"])
    return 0 if rep["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
