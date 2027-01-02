"""Shared helpers for golden-board mutation scripts (venv python).

Mutations are DETERMINISTIC text surgery on the committed golden
.kicad_pcb files: exact-match edits fail loudly if the golden changed,
and any added items carry hard-coded UUIDs. After surgery the board is
run through `kicad-cli pcb drc --refill-zones --save-board`, which both
validates that KiCad still parses the file and refreshes zone fills.

Every mutation script:
  mutate.py [--out DIR]   -> writes <out>/<board>.kicad_pcb (+ .kicad_pro)
Sidecar convention: a mutant dir may also hold `constraints.json`,
`decoupling.json` and a `parts/` dir that override the golden's for THAT mutant
only (a fault that lives in an input the check reads, not in copper). A script
returns them from `surgery` as detail["sidecars"] = {relpath: text}; they are
written next to the board, and the board is copied even when unchanged so every
mutant dir is self-contained.
  JSON summary to stdout; exit 0 on success, 2 on error.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOLDEN = HERE.parent
REPO = GOLDEN.parents[1]
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import env  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


class SurgeryError(RuntimeError):
    pass


def load_golden(board: str) -> str:
    path = GOLDEN / board / f"{board}.kicad_pcb"
    if not path.exists():
        raise SurgeryError(f"golden board missing: {path}")
    return path.read_text(encoding="utf-8")


def load_golden_sch(board: str) -> str:
    """The golden's root schematic text (a schematic fault ships it as the
    mutant's `<board>.kicad_sch` sidecar; the board itself is unchanged)."""
    path = GOLDEN / board / f"{board}.kicad_sch"
    if not path.exists():
        raise SurgeryError(f"golden schematic missing: {path}")
    return path.read_text(encoding="utf-8")


def rename_label(sch: str, name: str, at: tuple, new: str, what: str) -> str:
    """Rename the one local label NAME placed at AT=(x, y) to NEW."""
    return replace_once(sch, f'(label "{name}"\n\t\t(at {at[0]} {at[1]} ',
                        f'(label "{new}"\n\t\t(at {at[0]} {at[1]} ', what)


def replace_once(text: str, old: str, new: str, what: str) -> str:
    n = text.count(old)
    if n != 1:
        raise SurgeryError(f"{what}: expected exactly 1 match, found {n}: "
                           f"{old[:80]!r}")
    return text.replace(old, new, 1)


def power_to_label(sch: str, value: str, at: tuple, new: str, uuid: str,
                   what: str) -> str:
    """Replace the one power symbol VALUE whose pin sits at AT=(x, y) with a
    local label NEW on the same spot (sheets `schlib` writes carry a power
    symbol, not a local label, where a rail's own symbol names the net,
    #1549)."""
    anchor = f'(lib_id "power:{value}")\n\t\t(at {at[0]} {at[1]} 0)'
    start, end = block_span(sch, anchor, "(symbol", what)
    label = (f'(label "{new}"\n\t\t(at {at[0]} {at[1]} 0)\n'
             '\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n'
             '\t\t\t)\n\t\t\t(justify left bottom)\n\t\t)\n'
             f'\t\t(uuid "{uuid}")\n\t)')
    return sch[:start] + label + sch[end:]


def block_span(text: str, anchor: str, opener: str,
               what: str) -> tuple[int, int]:
    """(start, end) of the paren-balanced block that starts at the nearest
    `opener` before the unique `anchor`; end is just past its ")"."""
    ai = text.find(anchor)
    if ai < 0 or text.find(anchor, ai + 1) >= 0:
        raise SurgeryError(f"{what}: anchor not unique: {anchor!r}")
    start = text.rfind(opener, 0, ai)
    if start < 0:
        raise SurgeryError(f"{what}: opener {opener!r} not found before anchor")
    depth = 0
    i = start
    while i < len(text):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                break
        i += 1
    if depth != 0:
        raise SurgeryError(f"{what}: unbalanced block")
    return start, i + 1


def remove_block(text: str, anchor: str, opener: str, what: str) -> str:
    """Remove the paren-balanced block that starts at the nearest `opener`
    before `anchor` (e.g. anchor='(at 141.9 123.4)', opener='(via')."""
    start, end = block_span(text, anchor, opener, what)
    # swallow leading whitespace back to the previous newline
    ws = start
    while ws > 0 and text[ws - 1] in " \t":
        ws -= 1
    if ws > 0 and text[ws - 1] == "\n":
        ws -= 1
    return text[:ws] + text[end:]


def footprint_block(text: str, ref: str) -> tuple[int, int]:
    """(start, end) of the top-level footprint block for `ref`."""
    anchor = f'(property "Reference" "{ref}"'
    ai = text.find(anchor)
    if ai < 0:
        raise SurgeryError(f"footprint {ref}: reference property not found")
    start = text.rfind("\n\t(footprint", 0, ai)
    if start < 0:
        raise SurgeryError(f"footprint {ref}: block start not found")
    nxt = text.find("\n\t(", ai)
    if nxt < 0:
        raise SurgeryError(f"footprint {ref}: block end not found")
    return start, nxt


def edit_footprint(text: str, ref: str, old: str, new: str, what: str) -> str:
    s, e = footprint_block(text, ref)
    block = text[s:e]
    n = block.count(old)
    if n != 1:
        raise SurgeryError(f"{what}: expected 1 match in {ref} block, got {n}")
    return text[:s] + block.replace(old, new, 1) + text[e:]


def append_items(text: str, items: str, what: str) -> str:
    """Append top-level items before the file's final closing paren."""
    end = text.rstrip()
    if not end.endswith(")"):
        raise SurgeryError(f"{what}: unexpected file tail")
    cut = len(end) - 1
    return end[:cut] + items + ")\n"


def footprint_fields(uuid_stem: str, layer: str = "F.Fab") -> str:
    """The Datasheet and Description properties for a hand-written footprint,
    with fixed UUIDs (stem: the UUID's first 35 characters, 0 and 1 follow).
    KiCad gives a footprint without them new random UUIDs on every save, so
    the mutant's bytes would change from run to run (#586)."""
    return "".join(
        f'\t\t(property "{name}" "" (at 0 0 0) (layer "{layer}") (hide yes) '
        f'(uuid "{uuid_stem}{i}") (effects (font (size 1.27 1.27))))\n'
        for i, name in enumerate(("Datasheet", "Description")))


def edge_poly_sexpr(points, uuid: str) -> str:
    """A closed shape on Edge.Cuts: the board's outline, or a cutout in it."""
    pts = " ".join(f"(xy {x:g} {y:g})" for x, y in points)
    return (f"\t(gr_poly\n\t\t(pts\n\t\t\t{pts}\n\t\t)\n"
            "\t\t(stroke\n\t\t\t(width 0.1)\n\t\t\t(type default)\n\t\t)\n"
            "\t\t(fill no)\n\t\t(layer \"Edge.Cuts\")\n"
            f"\t\t(uuid \"{uuid}\")\n\t)\n")


def redraw_edge(text: str, points, uuid: str) -> str:
    """The board's one Edge.Cuts rectangle replaced by another outline."""
    start = text.index("\t(gr_rect\n")
    end = text.index("\n\t)\n", start) + 4
    if text.count('(layer "Edge.Cuts")') != 1 \
            or '(layer "Edge.Cuts")' not in text[start:end]:
        raise SurgeryError("the board's outline is not one gr_rect")
    return text[:start] + edge_poly_sexpr(points, uuid) + text[end:]


def m3_hole_sexpr(ref: str, at, uuid_stem: str) -> str:
    """A bare M3 mounting hole footprint, with fixed UUIDs (stem as in
    footprint_fields; 0 to 5 follow)."""
    return (
        '\t(footprint "MountingHole:MountingHole_3.2mm_M3"\n'
        '\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{uuid_stem}2")\n'
        f'\t\t(at {at[0]} {at[1]})\n'
        f'\t\t(property "Reference" "{ref}" (at 0 -4.2 0) (layer "F.Fab") '
        f'(uuid "{uuid_stem}3") '
        '(effects (font (size 1 1) (thickness 0.15))))\n'
        '\t\t(property "Value" "MountingHole_3.2mm_M3" (at 0 4.2 0) '
        f'(layer "F.Fab") (uuid "{uuid_stem}4") '
        '(effects (font (size 1 1) (thickness 0.15))))\n'
        + footprint_fields(uuid_stem) +
        '\t\t(attr exclude_from_pos_files exclude_from_bom)\n'
        '\t\t(pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) '
        f'(drill 3.2) (layers "*.Cu" "*.Mask") (uuid "{uuid_stem}5"))\n'
        '\t)\n')


def require_footprint_fields(text: str) -> None:
    """A board about to go through KiCad: every footprint names both fields."""
    n = len(re.findall(r'\(footprint "', text))
    for name in ("Datasheet", "Description"):
        have = len(re.findall(rf'\(property "{name}"', text))
        if have != n:
            raise SurgeryError(
                f"{n} footprints but {have} {name} properties: KiCad would "
                "give the missing ones random UUIDs (mutlib.footprint_fields)")


def segment_sexpr(start, end, width, layer, net, uuid) -> str:
    return (f"\t(segment\n"
            f"\t\t(start {start[0]} {start[1]})\n"
            f"\t\t(end {end[0]} {end[1]})\n"
            f"\t\t(width {width})\n"
            f"\t\t(layer \"{layer}\")\n"
            f"\t\t(net \"{net}\")\n"
            f"\t\t(uuid \"{uuid}\")\n"
            f"\t)\n")


def via_sexpr(at, net, uuid, size=0.6, drill=0.3) -> str:
    return (f"\t(via\n"
            f"\t\t(at {at[0]} {at[1]})\n"
            f"\t\t(size {size})\n"
            f"\t\t(drill {drill})\n"
            f"\t\t(layers \"F.Cu\" \"B.Cu\")\n"
            f"\t\t(net \"{net}\")\n"
            f"\t\t(uuid \"{uuid}\")\n"
            f"\t)\n")


def silk_text_sexpr(text_str, at, uuid, size=1.0) -> str:
    return (f"\t(gr_text \"{text_str}\"\n"
            f"\t\t(at {at[0]} {at[1]} 0)\n"
            f"\t\t(layer \"F.SilkS\")\n"
            f"\t\t(uuid \"{uuid}\")\n"
            f"\t\t(effects\n"
            f"\t\t\t(font\n"
            f"\t\t\t\t(size {size} {size})\n"
            f"\t\t\t\t(thickness 0.15)\n"
            f"\t\t\t)\n"
            f"\t\t)\n"
            f"\t)\n")


def note_sexpr(text_str, at, uuid) -> str:
    """A note on the drawing layer, as silk_text_sexpr writes one in the print."""
    return silk_text_sexpr(text_str, at, uuid).replace(
        '(layer "F.SilkS")', '(layer "Dwgs.User")')


def keepout_zone_sexpr(layer, rect, name, uuid) -> str:
    x1, y1, x2, y2 = rect
    return (f"\t(zone\n"
            f"\t\t(net 0)\n"
            f"\t\t(net_name \"\")\n"
            f"\t\t(layers \"{layer}\")\n"
            f"\t\t(uuid \"{uuid}\")\n"
            f"\t\t(name \"{name}\")\n"
            f"\t\t(hatch edge 0.5)\n"
            f"\t\t(keepout\n"
            f"\t\t\t(tracks allowed)\n"
            f"\t\t\t(vias allowed)\n"
            f"\t\t\t(pads allowed)\n"
            f"\t\t\t(copperpour not_allowed)\n"
            f"\t\t\t(footprints allowed)\n"
            f"\t\t)\n"
            f"\t\t(connect_pads\n"
            f"\t\t\t(clearance 0)\n"
            f"\t\t)\n"
            f"\t\t(min_thickness 0.25)\n"
            f"\t\t(filled_areas_thickness no)\n"
            f"\t\t(fill\n"
            f"\t\t\t(thermal_gap 0.5)\n"
            f"\t\t\t(thermal_bridge_width 0.5)\n"
            f"\t\t)\n"
            f"\t\t(polygon\n"
            f"\t\t\t(pts\n"
            f"\t\t\t\t(xy {x1} {y1}) (xy {x2} {y1}) (xy {x2} {y2}) (xy {x1} {y2})\n"
            f"\t\t\t)\n"
            f"\t\t)\n"
            f"\t)\n")


def golden_json(board: str, name: str) -> dict:
    """The golden's sidecar (constraints.json / decoupling.json) as a dict."""
    return json.loads((GOLDEN / board / name).read_text(encoding="utf-8"))


def dump_json(doc: dict) -> str:
    return json.dumps(doc, indent=2) + "\n"


def words_sidecars(board: str, text: str, verdicts: dict, missing=(),
                   brief: str | None = None) -> dict:
    """{file: content}: a reading of the board's texts for check_words, and the
    brief it was read with. `verdicts` is {text: (verdict, why)}; a text it
    doesn't name is "right". The reading is tied to this very board, so it is
    made from the board's own sheet."""
    import tempfile
    sys.path.insert(0, str(GOLDEN.parents[1] / "scripts"))
    import check_words
    with tempfile.TemporaryDirectory() as d:
        pcb = Path(d) / f"{board}.kicad_pcb"
        pcb.write_text(text, encoding="utf-8")
        sheet, texts = check_words.sheet_of(pcb, brief or "")
    unknown = set(verdicts) - {t["text"] for t in texts}
    if unknown:
        raise SurgeryError(f"no such text on the board: {sorted(unknown)}")
    said = [verdicts.get(t["text"], ("right", "a plain name")) for t in texts]
    reading = {"sheet": check_words.key_of(sheet),
               "model": check_words.READER_MODEL,
               "texts": {f"T{n}": {"verdict": v, "why": why}
                         for n, (v, why) in enumerate(said, 1)},
               "missing": [dict(m) for m in missing]}
    out = {"reports/words.json": dump_json(reading)}
    if brief is not None:
        out["requirements.md"] = brief
    return out


def finalize(mutant: str, board: str, text: str, out_dir: Path | None,
             detail: dict) -> dict:
    """Write mutant board + project, refill zones, return summary dict."""
    require_footprint_fields(text)
    out = out_dir or (GOLDEN / "mutants" / mutant)
    out.mkdir(parents=True, exist_ok=True)
    sidecars = detail.pop("sidecars", None) or {}
    for rel, body in sidecars.items():
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body, encoding="utf-8")
    pcb = out / f"{board}.kicad_pcb"
    pcb.write_text(text, encoding="utf-8")
    shutil.copyfile(GOLDEN / board / f"{board}.kicad_pro",
                    out / f"{board}.kicad_pro")

    cli = env.find_kicad_cli()
    if cli is None:
        raise SurgeryError("kicad-cli not found")
    rep = out / "_refill.json"
    cp = subprocess.run(
        [str(cli), "pcb", "drc", "--format", "json", "--refill-zones",
         "--save-board", "-o", str(rep), str(pcb)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=300,
    )
    ok = rep.exists()
    rep.unlink(missing_ok=True)
    if not ok:
        raise SurgeryError(
            f"refill/parse failed: {cp.stdout.strip()} {cp.stderr.strip()}")
    return {"script": mutant, "status": "pass", "board": board,
            "out": str(pcb), "sidecars": sorted(sidecars), **detail}


def run(mutant: str, board: str, surgery, argv=None) -> int:
    """Standard main: parse args, apply `surgery(text) -> (text, detail)`."""
    import argparse
    ap = argparse.ArgumentParser(description=f"mutation: {mutant}")
    ap.add_argument("--out", help="output dir (default tests/golden/mutants/"
                    f"{mutant}/)")
    args = ap.parse_args(argv)
    try:
        text, detail = surgery(load_golden(board))
        result = finalize(mutant, board, text,
                          Path(args.out) if args.out else None, detail)
    except Exception as exc:
        print(json.dumps({"script": mutant, "status": "error",
                          "error": str(exc)}))
        return 2
    print(json.dumps(result))
    return 0
