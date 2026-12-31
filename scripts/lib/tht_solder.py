"""tht_solder.py - who solders the through-hole parts, and can their pads take heat.

Four things a fab package leaves unsaid, each found by a review and not by a
check (#1602). All are warnings.

  dfm_tht_unowned       the papers call the assembly SMT-only, a part classed
                        smt_placed or tht has plated through-hole pads, and
                        neither its class nor a note says who solders them.
                        "Economic" alone doesn't count: JLC solders
                        through-hole parts on both its PCBA tiers
                        (jlcpcb.com/capabilities/pcb-assembly-capabilities,
                        read 2026-12-23). Nor does a smt_placed part with SMD
                        pads of its own (a USB socket with shell legs): JLC
                        lists those as SMT-process parts. Whether it fills the
                        legs isn't checked here.
  dfm_hand_part_unsourced  a hand_install or select_on_test part with no LCSC
                        number and no distributor + part number, in parts.json
                        or a DigiKey/Mouser footprint field: nobody can order
                        it. An MPN alone is named in the message, not enough.
  dfm_tht_solid_pour    a through-hole pad a pour joins solid because the ZONE
                        says so (connect_pads yes), on a board whose
                        requirements or fab notes allow hand or wave
                        soldering. A pad set solid itself was somebody's
                        choice and is left alone.
  dfm_tht_heavy_pour    the same joint on a hand or THT soldered part (class
                        tht, hand_install, select_on_test), the pad's own
                        setting counting too: the plane draws off the iron's
                        heat. Said instead of dfm_tht_solid_pour, not twice.

Both pour kinds need the pour piece the pad joins to be over HEAVY_POUR_MM2.

Papers read: requirements.md (beside the board or up to two folders above, as
check_fw finds it), and the .md and .txt files in the fab folder. A line that
denies a thing ("no hand-soldered parts") doesn't state it.

A note for a part is parts.json's `assembly_notes` / `refdes_notes`, or a fab
note line with its ref and a soldering word. One that speaks of preheat or a
solid joint also settles the two pour warnings: check_current asks for solid
or wide spokes on pads carrying amps, so a solid pad can be right.

The rule is IPC-2221A 9.1.3 (May 2003): relief is "only required for holes that
are subject to soldering in large conductor areas (ground planes, voltage
planes, thermal planes, etc.)", "to reduce soldering dwell time". It gives no
size. The one IPC prints is in IPC-2222 10.3 (February 1998): large conductive
areas "more than a 25.0 mm diameter", LARGE_AREA_MM2, and that clause is about
blistering, warping and heat shielding, not about a lead's joint. So a piece
over LARGE_AREA_MM2 is said to be IPC's large area, and HEAVY_POUR_MM2, five
times stricter, is ours. (Both read as scans on archive.org, 2026-12-31.)

HEAVY_POUR_MM2 was the review's starting figure. On 23 saved boards every
joined piece was 22 mm2 or 150 mm2 and up, so any limit between gives the same
findings. A rough heat model (350 C iron, 3 s, 1 oz) has 100 mm2 draw off half
or more of what an endless plane does, and 22 mm2 under a fifth. Neither is a
measurement on a real joint.

dfm_check.py runs it as the `tht_solder` family.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import checklib  # noqa: E402
import geom  # noqa: E402

CHECK = "dfm"
SOURCE = "check.dfm"
KIND_OWNER = "dfm_tht_unowned"
KIND_SOURCE = "dfm_hand_part_unsourced"
KIND_SOLID = "dfm_tht_solid_pour"
KIND_HEAVY = "dfm_tht_heavy_pour"
KINDS = (KIND_OWNER, KIND_SOURCE, KIND_SOLID, KIND_HEAVY)

HEAVY_POUR_MM2 = 100.0
LARGE_AREA_MM2 = 490.9  # a 25.0 mm circle, IPC-2222 10.3
TOUCH_MM = 0.05  # a fill this close to a pad is on it (as wire_feed reads it)

MACHINE = ("smt_placed", "tht")
SOLDERED = ("tht", "hand_install", "select_on_test")
BENCH = ("hand_install", "select_on_test")
FITTED = MACHINE + BENCH

# "assembly: SMT-only", "SMD-only PCBA": the word has to sit by an assembly word
_ASSY = r"(?:pcba|assembl\w*|smt\s+service)"
_SMT_ONLY = re.compile(
    rf"\b{_ASSY}\b[^.;|]{{0,30}}\b(?:smt|smd)[- ]only\b|"
    rf"\b(?:smt|smd)[- ]only\b[^.;|]{{0,30}}\b{_ASSY}", re.I)
_HAND = re.compile(r"\b(?:hand|wave|bench|manual(?:ly)?)[- ]?"
                   r"(?:solder|assembl)\w*|\bsolder(?:ed|ing)?\s+by\s+hand\b",
                   re.I)
_NOT = re.compile(r"\b(?:no|not|never|without|avoid\w*|nothing|none|isn't|"
                  r"don't|doesn't|rather than|instead of)\b", re.I)
_BY = re.compile(r"\b(?:hand|solder\w*|install\w*|fit(?:ted)?|bench|manual\w*|"
                 r"wave|not\s+assembled|loose)\b", re.I)
_HEAT = re.compile(r"\bpre-?heat\w*|\bsolid\b", re.I)
_CLAUSE = re.compile(r"[.;](?=\s|$)|\s-\s|—|\(|\)|\|")
# a footprint field that holds a distributor's part number
_DIST_FIELD = re.compile(r"digi-?key|mouser", re.I)
_BLANK = {"", "-", "~", "n/a", "na", "none", "tbd", "?"}


def _said(text: str, pat: re.Pattern) -> str | None:
    """The first line of `text` that states `pat` and doesn't deny it in the
    clause it stands in."""
    for line in text.splitlines():
        for part in _CLAUSE.split(line):
            m = pat.search(part)
            if m and not _NOT.search(part[:m.end()]):
                return line.strip()
    return None


def papers(pcb: Path, fab_dir: Path | None = None) -> dict[str, str]:
    """{file: text} of requirements.md and the fab folder's notes."""
    import check_fw
    out: dict[str, str] = {}
    req = check_fw.find_requirements(None, Path(pcb).resolve())
    dirs = []
    if fab_dir:
        fd = Path(fab_dir)
        dirs = [fd.parent, fd] if fd.name == "gerbers" else [fd]
    elif req:
        dirs = [req.parent / "fab"]
    files = [req] if req else []
    for d in dirs:
        if d.is_dir():
            files += sorted(p for p in d.iterdir()
                            if p.suffix.lower() in (".md", ".txt"))
    for f in files:
        try:
            out[str(f)] = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return out


def _find(docs: dict[str, str], pat: re.Pattern) -> tuple[str, str] | None:
    """-> (file name, line) of the first paper that states `pat`."""
    for name, text in docs.items():
        line = _said(text, pat)
        if line:
            return Path(name).name, line[:120]
    return None


def notes_by_ref(refs, records: list[dict], docs: dict[str, str]
                 ) -> dict[str, str]:
    """ref -> what parts.json and the fab notes say of fitting it.
    requirements.md isn't a note to the assembler, so it isn't read here."""
    out: dict[str, list[str]] = {}
    for rec in records:
        for r in rec["refs"]:
            if rec["notes"]:
                out.setdefault(r, []).append(str(rec["notes"]))
        for r, t in rec["refdes_notes"].items():
            if t:
                out.setdefault(r, []).append(t)
    want = set(refs)
    for name, text in docs.items():
        if Path(name).name == "requirements.md":
            continue
        for line in text.splitlines():
            if _BY.search(line) or _HEAT.search(line):
                for r in set(re.findall(r"\b[A-Z]{1,4}\d+\b", line)) & want:
                    out.setdefault(r, []).append(line.strip())
    return {r: " / ".join(t) for r, t in out.items()}


# Smallest hole that takes a lead. The finest leads on our boards and pinned
# ones are a USB4085's, in 0.40 mm holes; a thermal via's hole is 0.2-0.3 mm.
MIN_LEAD_HOLE_MM = 0.35


def tht_pads(bg) -> dict[str, list]:
    """ref -> its plated through-hole pads that take a lead. Two kinds are
    thermal vias, not leads: a hole inside an SMD pad of the same number and
    part, and a hole too small for a lead on the net of one of the part's SMD
    pads (an ESP32-C3-WROOM-02 numbers its vias apart from the pads)."""
    smd: dict[tuple, list] = {}
    smd_nets: set[tuple] = set()
    for p in bg.pads_of():
        if p.kind == "smd":
            smd.setdefault((p.ref, p.number), []).append(p)
            if p.net:
                smd_nets.add((p.ref, p.net))
    out: dict[str, list] = {}
    for p in bg.pads_of():
        if p.kind != "thru_hole" or p.castellated or not p.drill:
            continue
        if any(s.poly.intersects(p.poly) for s in smd.get((p.ref, p.number), ())):
            continue
        if max(p.drill) < MIN_LEAD_HOLE_MM and (p.ref, p.net) in smd_nets:
            continue
        out.setdefault(p.ref, []).append(p)
    return out


def _solid_joints(bg, pads: list) -> list[dict]:
    """Each pour piece that joins one of `pads` solid: {pad, layer, area,
    own} (own: the pad's setting made it solid, not the zone's)."""
    out = []
    for p in pads:
        if not p.net:
            continue
        hit = p.poly.buffer(TOUCH_MM)
        for z in bg.zones_of(net=p.net):
            own = p.zone_connect == geom.ZONE_CONNECT_SOLID
            if z.teardrop or not (own or (
                    p.zone_connect == geom.ZONE_CONNECT_INHERIT
                    and z.connect == geom.ZONE_CONNECT_SOLID)):
                continue
            for layer, polys in z.fills.items():
                if not p.on(layer):
                    continue
                area = sum(q.area for q in polys if q.intersects(hit))
                if area:
                    out.append({"pad": p, "layer": layer, "area": area,
                                "own": own})
    return out


def _sourced(ref: str, rec: dict | None, fp: dict) -> bool:
    props = fp.get("props") or {}
    vals = {k: str(v).strip() for k, v in props.items()}
    if any(_DIST_FIELD.search(k) and v.lower() not in _BLANK
           for k, v in vals.items()):
        return True
    if any("lcsc" in k.lower() and re.fullmatch(r"C\d+", v)
           for k, v in vals.items()):
        return True
    return bool(rec and (rec["lcsc"].strip() or (
        str(rec["distributor"]).strip() and str(rec["distributor_pn"]).strip())))


def parts_of(pcb: Path, bg, parts: Path | None
             ) -> tuple[dict[str, str], list[dict] | None]:
    """-> (ref -> assembly class, parts.json's lines or None), read as bom_cpl
    reads them."""
    import bom_cpl
    fields = bom_cpl.board_part_fields(pcb)
    records = None
    if parts is not None:
        records = bom_cpl.bind_refs_by_lcsc(
            bom_cpl.load_parts_records(parts), fields)
    classes = bom_cpl.resolve_assembly(set(bg.footprints), records or [],
                                       fields)[0]
    return classes, records


def check(bg, classes: dict[str, str], records: list[dict] | None,
          docs: dict[str, str]) -> tuple[list[dict], dict]:
    """-> (violations, facts). `classes`: ref -> assembly class (bom_cpl's).
    `records`: parts.json's lines (bom_cpl.load_parts_records, refs bound), or
    None without a parts.json."""
    import bom_cpl
    import ledgerlib

    vios: list[dict] = []
    left: list[str] = []
    pads = tht_pads(bg)
    notes = notes_by_ref(classes, records or [], docs)
    key = bom_cpl._natural_key

    def add(kind, ref, msg, pad=None, **extra):
        at = pad.center if pad is not None else bg.footprints[ref]["at"]
        vios.append(checklib.violation(
            CHECK, "warning", at, None, pad.net if pad is not None else None,
            [ref], msg, SOURCE, kind=kind, **extra))

    # 1. through-hole parts nobody is named to solder
    smt_only = _find(docs, _SMT_ONLY)
    if smt_only:
        mixed = {p.ref for p in bg.pads_of() if p.kind == "smd"
                 and classes.get(p.ref) == "smt_placed"}
        for ref in sorted(set(pads) - mixed, key=key):
            if classes.get(ref) not in MACHINE or _BY.search(notes.get(ref, "")):
                continue
            n = len(pads[ref])
            add(KIND_OWNER, ref,
                f"{ref} is classed {classes[ref]} and has {n} plated "
                f"through-hole pad{'s' if n > 1 else ''}, but {smt_only[0]} "
                f"makes the assembly SMT-only (\"{smt_only[1]}\") and no "
                "note says who solders it. Class it hand_install, give it an "
                "assembly note, or order an assembly that solders "
                "through-hole parts", pads[ref][0])

    # 2. parts fitted at the bench that nobody can order
    bench = [r for r in sorted(classes, key=key) if classes[r] in BENCH
             and r in bg.footprints and not ledgerlib.NO_CODE_REF.match(r)]
    if records is None:
        if bench:
            left.append("tht_solder: no parts.json, so the source of "
                        + ", ".join(bench[:12]) + " wasn't judged")
    else:
        by_ref = {r: rec for rec in records for r in rec["refs"]}
        for ref in bench:
            rec = by_ref.get(ref)
            if _sourced(ref, rec, bg.footprints[ref]):
                continue
            mpn = (rec or {}).get("mpn")
            add(KIND_SOURCE, ref,
                f"{ref} is {classes[ref]} with no LCSC number and no "
                "distributor part number"
                + (f" (only the MPN {mpn})" if mpn else "")
                + ": nobody can order it from the BOM. Give parts.json its "
                "lcsc, or distributor and distributor_pn")

    # 3 and 5. pads the iron has to heat through a plane
    hand = _find(docs, _HAND)
    for ref in sorted(pads, key=key):
        cls = classes.get(ref)
        if cls not in FITTED or _HEAT.search(notes.get(ref, "")):
            continue
        joints = [j for j in _solid_joints(bg, pads[ref])
                  if j["area"] > HEAVY_POUR_MM2]
        heavy = joints if cls in SOLDERED else []
        light = [j for j in joints if not j["own"]] if hand else []
        use = heavy or light
        if not use:
            continue
        big = max(use, key=lambda j: j["area"])
        nets: dict[str, set] = {}
        for j in use:
            nets.setdefault(j["pad"].net, set()).add(str(j["pad"].number))
        names = sorted(set().union(*nets.values()), key=key)
        where = (f"{ref} pad{'s' if len(names) > 1 else ''} " + " and ".join(
            f"{', '.join(sorted(ps, key=key))} ({net})"
            for net, ps in sorted(nets.items())))
        fix = ("Use thermal spokes wide enough for the pad's current, or say "
               "in its assembly_notes or the fab notes that it is solid on "
               "purpose or needs preheat")
        ipc = (" (IPC-2221A 9.1.3 requires relief at a soldered hole in a "
               "large conductor area)" if big["area"] > LARGE_AREA_MM2 else "")
        kind, msg = (
            (KIND_HEAVY, f"{where} joined solid, one to {big['area']:.0f} "
             f"mm2 of copper on {big['layer']} (over {HEAVY_POUR_MM2:g}) and "
             f"soldered by hand or wave ({cls}): the plane draws off the heat, "
             f"so the joint is slow to wet and may not fill{ipc}. {fix}")
            if heavy else
            (KIND_SOLID, f"{where} joined solid by its zone (connect_pads "
             f"yes) to {big['area']:.0f} mm2 on {big['layer']}, "
             f"and {hand[0]} allows hand or wave "
             f"soldering (\"{hand[1]}\"){ipc}. {fix}"))
        add(kind, ref, msg, big["pad"], pads=names, layers=sorted(
            {j["layer"] for j in use}), copper_mm2=checklib.rnd(big["area"]))
    facts = {"through_hole_refs": len(pads),
             "smt_only": smt_only[1] if smt_only else None,
             "hand_solder": hand[1] if hand else None}
    if left:
        facts["not_judged"] = left
    return vios, facts
