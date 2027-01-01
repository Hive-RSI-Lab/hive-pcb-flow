#!/usr/bin/env python
"""land_batch.py - read the pad numbering of a board set's ICs from their
datasheets' pin drawings, for fp_verify's board mode (#1288).

    land_batch.py                 the training set (errata_corpus boards:)
    land_batch.py --round N       holdout round N, unsealed
    land_batch.py --sealed N      holdout round N, sealed (scorers only)

Which parts: every IC (refdes U, IC or VR) on either revision of a board in
the set, in the BOM, with three or more pads on a net, and an LCSC code, a
manufacturer part number, or else a Value that reads as a part number
(check_ratings.value_mpn), whose hwde record does not already state its pad
places or numbering direction (land_pattern.pads or numbering in
reference/extractions). The listing and the datasheet are the ones
abs_max_batch.py fetches, in the same cache (abs-max/<set>/listings, pdfs),
the maker's datasheet too where reference/datasheet_urls.yaml names the
part, and the one abs_max_batch's resolver (scripts/lib/dsresolve.py) finds
by maker when the listing names none, cached under resolved/ with where it
came from in `datasheet_from`: a part is fetched once for both.

A part keyed only by its Value (#1406) is read only when one source names
it unambiguously (`value_listing`): exactly one entry of
reference/datasheet_urls.yaml, or else JLC listings whose MPN is exactly
the Value, all of one package (the lowest LCSC code's datasheet is read).
Listings in several packages are narrowed to the one package every board's
footprint fits, as lib/pkgname reads both names (#1444: AMS1117-3.3 on a
SOT-223 footprint takes the SOT-223 listing, not the SOT-89 one; SOT-23-6
and SOT-23-6L are one package), and report.json says so in
`package_from`. A footprint fitting none or more than one, or a name
pkgname can't read, leaves it out. No exact listing leaves it out too, and
the reason names the nearest MPN the search found (W25Q128JVS: nearest
W25Q128JVSIQ), which is not read: its numbering stays not_judged. Two
cases are not near misses (#1471). A listing whose MPN is the Value plus
its maker's packing code alone (`PACKING`: ST's TR, TI's R or T after its
package code, LPS25HB as LPS25HBTR, SN74LV1T34DBV as SN74LV1T34DBVR),
under that maker's brand, is the same part on a reel, and is taken under
the same package rule when no exact listing names a datasheet; so is an
Espressif module's fit code after its name (`ESPRESSIF_FITS`, #1481:
ESP32-S3-WROOM-1 as ESP32-S3-WROOM-1-N8, flash size only), never its
antenna variant U, a module of another size, and only when no listing is
the module itself. An exact
listing that names no datasheet goes to the resolver like any other: a
"JLCPCB Assembly" listing (JLC's own, for a consigned part) names no
maker, so the MPN's family decides it (ESP32-C3-WROOM-02: Espressif).
With no exact or packing-code listing at all, land (never abs-max: grade
can change ratings, not pads) takes the maker's own listing of the Value
plus a grade, temperature or RoHS code from its ordering information
(`NEAR_GRADES`, #1536: W25Q128JVS as Winbond's W25Q128JVSIQ, EPM1270T144
as EPM1270T144C5N) when its package fits every board's footprint, even
when it is the only package, and report.json marks it "pads from nearest
listing X". None of those: a maker's listing of the Value plus a package
code from its ordering table (`PACKAGE_CODES`, #1544: PCM5102A as
PCM5102APWR, 74LVC1G3157 as 74LVC1G3157GV,125), land only too, when the
code's package as the datasheet draws it (pin count, pitch, the span
between its two rows of pads, the body) fits every board copy's pads, not
just its footprint's name, and exactly one code does; report.json marks
it "pads from listing MPN, package code X -> PKG". A code wrong for the
footprint (74AHCT1G125DRL on a SOT-23-5, 74HCU04D on a DIP-14) or one the
table has no drawing for leaves it out. A Value that is a family prefix
in no table, whose listings come from two or more makers (multi_maker),
lands only when every maker's listings of the family are in the one
package that fits every board copy's footprint (`multi_maker_listing`:
LM358X as TI's and ST's SOIC-8): the lowest LCSC code's listing that names
a datasheet gives the pads, no maker is chosen, and report.json marks
`order_part` "unresolved". Makers in two packages stay multi_maker.
A multi_maker part refused there whose makers' listings all state one
pitch and pin count (SOIC-8 and SOP-8, 1.27 mm, 8 pins) gets that land
written as `shared_land` on its report.json line: not a
landing, no maker chosen; check_fp_geometry --land judges the footprint's
pitch and pad count against it. Makers that disagree (SOIC-8 and
TSSOP-8) get none.
A lower-case x in an otherwise upper-case Value stands for one unknown
character (STM32H743IGTx): it lands only when the maker named by what
comes before the x lists exactly one filling with a datasheet, and its
package fits every board copy (`placeholder_listing`); report.json marks
`order_part` "unresolved", the grade not chosen. Two fillings
(W9825G6KH-x) or none under the maker (XC6206P33xMR) leave it out.
Anything else leaves it out with the reason. fp_verify
then finds its record by the Value on one exact match only. A board
soldered on as a module is left out as abs_max_batch leaves it ("left
out: a board", #1521: every exact JLC row under Development Boards &
Kits).

For each part: the datasheet's pin-drawing pages (a page whose text says
"top view" or "bottom view", those that also name the pins first) and its
package-dimension pages (the last pages that name a package outline,
dimensions or a land pattern), each sent as its text and as a PNG
(pdftoppm at DPI), and one model reading of them (READER_MODEL, the fixed
prompt PROMPT): which view the pin drawing is, the pin numbers along each
side of the drawn body in one direction round it, the pinout, and the pitch
and row spans of the land pattern with the line they are printed on.

A deterministic check then keeps only what the PDF shows (`verify`):
 - the reader is sure, the drawing's page was sent and its text says the
   view it reports ("top view" / "bottom view");
 - the pin numbers round the body are each pin once, exactly 1..N, the
   numeric pins of the pinout, and run in order round it: up from pin 1 on
   a top view, down on a bottom view (a drawing seen from below is the
   mirror image). Anything else leaves the part out whole;
 - the pinout passes abs_max_batch's pinout check (each pin's name printed
   on the page it cites) and agrees with every board the part sits on
   (check_ratings' pinout_fact, else the nets: `amb.nets_agree`).
Then, only when the dimension page's text prints the pitch and each span
the drawing needs, and the pins of each side fit between the rows across
it, the pads' places are written (land_pattern.pads, top view, a bottom
view mirrored), and fp_verify fits them; otherwise only the direction is
(land_pattern.numbering ccw_top), and fp_verify judges that. A part that
fails is left out and counted, never guessed: its numbering stays
not_judged.

A ball-grid part (pads named A1, B2 ... on every board it sits on) gets a
ball map instead (#1455, scripts/lib/ballmaps.py): the datasheet's own ball
list when its text prints one (a ball and its name on a line, on pages that
say "ball"), else the maker's pinout file that reference/ball_map_urls.yaml
names for the part (fetched through the same allowlist, cached under
abs-max/<set>/ballmaps/). Either is kept only when each ball is listed once
with one name, the balls form a letter-row / number-column grid, and their
count is the package's stated ball count; anything else leaves the part out
with the reasons. The record's pinout is then the ball map with types read
from the names (GND / VSS ground, VCC / VDD supply), which fp_verify's
ball-map check (#377) judges the footprint by. The board's nets are noted
against it in the report, not used to keep it: the map comes from the
maker, so a footprint fault can't hide its own map.

Discrete semiconductors (#hwde-errata-fit: transistors, diodes, LEDs) are
landed by package, not read: a Q, TR, VT, D, CR, ZD, VD, LED or DS ref, or
any other non-IC ref whose MPN or Value reads as a discrete part number
(DISCRETE_PN_RE: 1N4148, 2N7002, AO3400, SS34 ...), with two or more pads
(MIN_DISCRETE_PADS) and a key part_key gives. Its LCSC code's listing, or
every JLC listing whose MPN is exactly its MPN or Value, must name one row
of reference/discrete_lands.yaml (scripts/lib/discrete_lands.py: SOT-23,
SOT-223, TO-252, SOD-123, SMA, a 3 or 5 mm lamp ...); listings naming two
rows, or a package no row names, leave it not landed. report.json's
`discrete` lists each such part (status `landed_discrete` with the row's
`discrete_land`: pad count, pitch, tab and lead where the row states
them, and its cite), and `discrete_summary` counts them. check_fp_geometry
judges the footprint against that land (landing.Landing.discrete). A key
that is also an IC's is left to the IC path.

Output, under <cache>/land/<set>/ (<set> is `training` or `round-N`, in the
cache that holds the set's checkouts):
  ext/<key>.json     the kept reading (<key>: the LCSC code, or the MPN as
                     abs_max_batch spells a file name), in the library's
                     format (reference/extractions/README.md): pinout,
                     land_pattern with pads_source citing the drawing's and
                     the dimensions' pages, source_pdf with the URL and
                     sha256. errata_corpus passes this folder to fp_verify
                     as --parts.
  report.json        per part: what was kept and why the rest was not; a
                     refused part's `gate` (GATES, #1695) and, keyed by its
                     Value, the two FLAGS; `summary` counts statuses and gates
  img/, reads/       the cache: a part is read again only when its PDF, the
                     prompt, the resolution or the model changes.
Standard output is counts only, never a part or a board: a scorer can run
this on a holdout round and hand the counts on.

The reader, its prompt and the checks are frozen with the training run
before any holdout round is read (#1288): a change after that comes from
training only, and a holdout part it fails on is reported not_judged.

Exit 0 when it ran (parts it could not read are counted, not errors), 2 on a
bad set or cache.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import itertools
import json
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))

import abs_max_batch as amb  # noqa: E402
import ballmaps  # noqa: E402
import check_ratings  # noqa: E402
import datasheet_extract  # noqa: E402
import errata_corpus as ec  # noqa: E402
import fp_verify  # noqa: E402

READER_MODEL = amb.READER_MODEL
DPI = 110
IC_REF_RE = amb.IC_REF_RE
MIN_PADS = amb.MIN_PADS
# discrete semiconductors: refs by class, and part numbers by family (a
# transistor or diode under another ref, M1 "AO3400"). TR/VT are the IEC
# transistor letters, CR/ZD/VD diodes, DS a lamp (IEEE 315); T alone is
# left out (transformers)
DISCRETE_REF_RE = re.compile(r"^(?:Q|TR|VT|D|CR|ZD|VD|LED|DS)\d")
DISCRETE_PN_RE = re.compile(
    r"^(?:1N\d{3,4}|2N\d{4}|BA[STV]\d|BZ[XT]\d|MMB[TZD]|SS\d{2}|SM[ABC]J\d"
    r"|AO\d{3,4}|IRF|IRLM|BSS\d|2S[ABCKJ]\d|PMV\d|DM[NPG]\d|BC\d{3}"
    r"|S?S8[05]50|SI2\d{3}|B5819|MBR\d|US1[A-M])", re.I)
MIN_DISCRETE_PADS = 2
VIEW_KEYS = ("top view", "bottom view")
PIN_KEYS = amb.PIN_KEYS
DIMS_KEYS = ("package outline", "package dimension", "mechanical",
             "land pattern", "recommended land", "recommended footprint",
             "footprint", "package information", "outline dimension",
             "pcb layout")
MAX_VIEW_PAGES = 4
MAX_DIMS_PAGES = 4
PAGE_CHARS = amb.PAGE_CHARS
WORKERS = amb.WORKERS
SIDES = ("left", "bottom", "right", "top")

PROMPT = """You read one IC datasheet's pin drawing and package drawing and return one JSON object, nothing else.

Part: {mpn} by {brand}. Package on the distributor's listing: {package}.

The pages are images in the current directory: {images}. Open each with the
Read tool and look at the drawings. Their text follows below, marked
"=== page N ===" (N counts from 1). p-NN.png is page NN of the PDF. Every
page number you return (view_page, dims_page, each pin's page) is that
number N, as in the file name and the "=== page N ===" mark, never the
image's place in the list above.

Return {{"package_found": true or false, "sure": true or false,
"view": "top" or "bottom", "view_page": <page number>, "view_quote": "...",
"sides": {{"left": [...], "bottom": [...], "right": [...], "top": [...]}},
"pinout": [...], "pitch_mm": number or null,
"span_mm": {{"x": number or null, "y": number or null}},
"dims_page": <page number> or null, "dims_quote": "..."}}.

"view", "view_page", "view_quote": the pin configuration drawing of this
exact part in the {package} package: the page it is on, whether its label
says TOP VIEW or BOTTOM VIEW, and that label copied as printed.

"sides": the pin numbers printed along each side of the drawn body, exactly
as the drawing shows them, going once round the body counter-clockwise as
drawn: "left" from top to bottom, "bottom" from left to right, "right" from
bottom to top, "top" from right to left. Each number as a string. A place
along a side where the drawing shows no pin is null. A side with no pins is
[]. Leave an exposed or thermal pad out of the sides.

"pinout": every pin of this exact part in the {package} package. Each item:
{{"pin": "<pin number as printed>", "name": "<pin name copied exactly as
printed>", "type": one of "power_in", "power_out", "ground", "input",
"output", "bidirectional", "passive", "analog", "clock", "nc",
"open_collector", "tristate", "unspecified", "page": <page number>}}. An
exposed or thermal pad is pin "EP", even where the datasheet numbers it.

"pitch_mm", "span_mm", "dims_page", "dims_quote": from the package's
dimension or recommended land pattern drawing of the {package} package: the
pin pitch, and the distance between the centres of the left and right rows
of pads (x) and of the top and bottom rows (y), as the page prints them
(nominal value). Null for any one the page does not print as a single
number; never compute one. "dims_quote": the line or labels they are printed
on.

If the datasheet covers several packages, use only the {package} one. If no
drawing matches it, or you cannot read which number is where, set
package_found false. Set "sure" false when the view label is missing or
unclear, or when any part of the answer is a guess."""
PROMPT_ID = hashlib.sha256(PROMPT.encode()).hexdigest()[:12]


# --- which parts ---------------------------------------------------------------

def _states_numbering(rec: Path) -> bool:
    try:
        doc = json.loads(rec.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    land = (doc.get("land_pattern") or {}) if isinstance(doc, dict) else {}
    return bool(land.get("pads") or land.get("numbering"))


def is_discrete(p: dict) -> bool:
    """A board part the discrete path lands: in the BOM, not an IC ref,
    two or more pads, and a discrete ref or a discrete part number in its
    MPN or Value."""
    if not p.get("in_bom") or IC_REF_RE.match(p["ref"]):
        return False
    if len(p.get("pads") or ()) < MIN_DISCRETE_PADS:
        return False
    if DISCRETE_REF_RE.match(p["ref"]):
        return True
    pn = (p.get("mpn") or "").strip() or str(p.get("value") or "").strip()
    return bool(DISCRETE_PN_RE.match(pn))


def wanted_parts(boards: list[dict], cache: Path, work: Path,
                 discretes: dict | None = None) -> tuple[dict, Counter]:
    """{key: [board part dicts]} for the ICs to read, and a count of the ICs
    left out by reason. `discretes`, when given, gets {key: [part dicts]}
    for the discrete semiconductors (is_discrete), and the count their
    left-out ones under "discrete: <reason>"."""
    lib = fp_verify._record_index([fp_verify.EXTRACTIONS])
    parts: dict[str, list[dict]] = {}
    skipped: Counter = Counter()
    for b in boards:
        for rev in ("rev_a", "rev_b"):
            if rev not in b:
                continue
            repo = ec.repo_dir(cache, b, rev)
            if not repo.is_dir():
                skipped["board not fetched"] += 1
                continue
            empty = work / b["id"] / "constraints.json"
            empty.parent.mkdir(parents=True, exist_ok=True)
            empty.write_text("{}", encoding="utf-8")
            try:
                pcb = ec._pcb(b, rev, repo, empty)
                board = check_ratings.load_parts_on_board(pcb)
            except Exception:  # noqa: BLE001 - a board it can't read is counted
                skipped["board unreadable"] += 1
                continue
            for p in board:
                if discretes is not None and is_discrete(p):
                    key = amb.part_key(p)
                    if key is None:
                        skipped["discrete: no part number"] += 1
                    else:
                        discretes.setdefault(key, []).append(p)
                    continue
                if not (p["in_bom"] and IC_REF_RE.match(p["ref"])
                        and len(p["pads"]) >= MIN_PADS):
                    continue
                key = amb.part_key(p)
                if key is None:
                    skipped["no part number"] += 1
                    continue
                names = {amb.ext_name(key).upper(),
                         (p.get("mpn") or "").strip().upper()} - {""}
                rec = next((lib[n] for n in names if n in lib), None)
                if rec is not None and _states_numbering(rec):
                    skipped["numbering in the library already"] += 1
                else:
                    parts.setdefault(key, []).append(p)
    return parts, skipped


def value_listing(value: str, store: Path, table: Path | None = None,
                  footprints: list[tuple[str, int]] = (),
                  lands: list[tuple[str, dict]] = (),
                  info: dict | None = None
                  ) -> tuple[dict | None, str]:
    """(listing, note) for a part keyed only by its Value (#1406) when one
    source names it unambiguously, else (None, why). The maker table first:
    exactly one entry naming the Value (read_part then reads that entry's
    datasheet), two or more is ambiguous. Else the JLC rows whose MPN is
    exactly the Value (case and spaces aside) and that name a datasheet:
    they must all give one package, and the lowest LCSC code's is kept.
    Rows in several packages are narrowed by the boards' footprints
    (`footprints`: each copy's footprint name and numbered pad count) to
    the one package all of them fit (`by_footprint`), and the note says so.
    No exact row with a datasheet: the rows whose MPN is the Value plus
    its maker's packing code (`packing_suffix`) and that name one, under
    the same rule (#1471), a module's fit code only with no exact row
    (#1481); else the exact rows, or those packing-code rows,
    with no datasheet, for fetch_pages's resolver to find the maker's (a
    brand in NOT_MAKERS dropped, so the MPN's family names the maker). None
    of those: the maker's rows of the Value plus a grade code
    (`near_suffix`) that name a datasheet, kept only in the one package
    every footprint fits (#1536). Nor those: the maker's rows of the Value
    plus a package code (`package_code`, #1544) whose package fits every
    copy's pads (`lands`: each copy's footprint name and pad_xy). Nothing:
    the why names the nearest MPN
    the search found (`abs_max_batch.nearest`), and the part stays
    unread. The search's
    rows are cached under listings/value-hits/ (`abs_max_batch.search_rows`).
    `info`, when given, gets the two flags (`value_flags`) once the search
    has run, and on a refusal its gate (`GATES`), set where it refuses."""
    import yaml
    from mpn_decode import norm
    info = {} if info is None else info
    doc = yaml.safe_load((table or amb.DATASHEET_URLS).read_text(encoding="utf-8"))
    ents = [e for e in (doc or {}).get("parts") or []
            if norm(value) in {norm(m) for m in e.get("mpns") or []}]
    if len(ents) > 1:
        info["gate"] = "other:maker_table_ambiguous"
        return None, f"reference/datasheet_urls.yaml names it in {len(ents)} entries"
    if ents:
        return {"mpn": value}, ""
    if placeholder(value):
        # land only: the x is one unknown character; the maker's one
        # listing that fills it gives the pads (`placeholder_listing`)
        return placeholder_listing(value, store, footprints, info)
    hits = amb.search_rows(value, store)
    info.update(value_flags(value, hits))
    exact = [h for h in hits if norm(h.get("mpn")) == norm(value)]
    # a module's fit-code rows only when no row is the module itself: an
    # exact row with no datasheet goes to the resolver for the maker's
    # (ESP32-C3-WROOM-02: Espressif's PDF, not a -N4 row's scanned one)
    reel = [h for h in hits if packing_suffix(value, h)
            and not (exact and packing_suffix(value, h) in ESPRESSIF_FITS)]

    def by_code(rs):
        return sorted(rs, key=lambda h: (len(h.get("lcsc") or ""), h.get("lcsc") or ""))
    rows = (by_code(h for h in exact if h.get("datasheet"))
            or by_code(h for h in reel if h.get("datasheet"))
            or [{**h, "brand": "" if h.get("brand") in NOT_MAKERS else h.get("brand")}
                for h in by_code(exact or reel)])
    if not rows:
        # land only (#1536): no exact or packing-code row at all, so the
        # maker's listing of the Value with a grade, temperature or RoHS
        # code (`near_suffix`), whose package the footprint fits, gives the
        # pads; grade can change ratings, so abs_max_batch never does this
        near = by_code(h for h in hits if near_suffix(value, h) and h.get("datasheet"))
        if not near:
            # land only (#1544): the Value plus a package code whose drawn
            # package fits every copy's pads (`package_code`)
            got, why = package_code(value, hits, lands, info)
            if got:
                return got, why
            if "gate" not in info:
                # land only: the Value plus a suffix its maker's part-number
                # grammar reads whole (`suffix_grammar`)
                got, gwhy = grammar_listing(value, hits, footprints, info, lands)
                if got:
                    return got, gwhy
                why = "; ".join(w for w in (why, gwhy) if w)
            if "gate" not in info:
                info["gate"] = no_listing_gate(value, hits)
            if info["gate"] == "multi_maker":
                # land only: every maker's rows in the one package every
                # copy fits give the land, the maker left unchosen
                got, mwhy = multi_maker_listing(value, hits, footprints)
                if got:
                    info.pop("gate")
                    return got, mwhy
                # refused, but every maker's listing may give one land:
                # written for the footprint checks, not landed
                shared = shared_land(value, hits)
                if shared:
                    info["shared_land"] = shared
                why = "; ".join(w for w in (why, mwhy) if w)
            return None, amb.no_exact_why(value, hits) + (f"; {why}" if why else "")
        kept, why = by_footprint(near, footprints)
        if not kept:
            info["gate"] = "other:grade_footprint_misfit"
            return None, (amb.no_exact_why(value, hits) + f"; {len(near)} near "
                          + ("listing" if len(near) == 1 else "listings")
                          + f" by grade, and {why}")
        return kept[0], f"{kept[0].get('package')}, {why}, the one its footprint fits"
    pkgs = sorted({norm(r.get("package") or "") for r in rows})
    if len(pkgs) == 1:
        return rows[0], ""
    kept, why = by_footprint(rows, footprints)
    if not kept:
        info["gate"] = "other:package_footprint_misfit"
        info["listings"] = [{"mpn": r.get("mpn"), "lcsc": r.get("lcsc"),
                             "package": r.get("package"), "by": "name"}
                            for r in rows]
        return None, (f"{len(rows)} JLC listings have "
                      + ("exactly that MPN" if norm(rows[0].get("mpn")) == norm(value)
                         else "that MPN with a packing code")
                      + f", under {len(pkgs)} package names; {why}")
    return kept[0], f"{kept[0].get('package')}, {why}, the one its footprint fits"


# A maker's packing codes (#1471): a suffix that says only how the part is
# shipped (tape and reel, reel size), from each maker's ordering
# information. (brand aliases, suffixes, the package codes the Value must
# end in first, or None for any). A listing's MPN that is the Value plus
# one of these, under that maker's brand, is the same part.
TI_PACKAGES = ("D", "DB", "DBQ", "DBV", "DBZ", "DCK", "DCN", "DCT", "DCU",
               "DDC", "DDF", "DGK", "DGN", "DGS", "DGV", "DPW", "DQE", "DRB",
               "DRC", "DRL", "DRV", "DRY", "DSF", "DSG", "DW", "DYY", "NS",
               "PW", "PWP", "RGE", "RGT", "RGW", "RGZ", "RHA", "RHB", "RTE",
               "RTJ", "RTW", "RUK", "YFF", "YZP")
# Espressif's module fit codes (#1481): flash and PSRAM size only (N8 is
# 8 MB flash, N8R8 that and 8 MB PSRAM, H4 4 MB rated to 105 C), from the
# modules' ordering information; one datasheet and one land pattern cover
# them all. Only after a module's name (-1, -02U ...): U is the antenna
# variant, a shorter module of its own, so ESP32-S3-WROOM-1 never takes an
# ESP32-S3-WROOM-1U listing.
ESPRESSIF_FITS = tuple(f"-{c}" for c in (
    "N4", "N8", "N16", "N32", "H4", "N4R2", "N8R2", "N16R2", "H4R2",
    "N4R8", "N8R8", "N16R8", "N16R16V", "N32R8V"))
ESPRESSIF_MODULES = ("-1", "-1U", "-2", "-2U", "-02", "-02U", "-32E", "-32UE")
# Nexperia: the three digits after the comma are the packing option, the
# 12NC's last three (74HC14D,652 bulk, ,653 13" reel: the 74HC14D product
# page; SOT108-1_118 packing sheet rev 6: 12NC ending 118 or 653).
NEXPERIA_PACKING = tuple(f",{n}" for n in (
    "115", "118", "125", "132", "135", "165", "215", "235", "315",
    "518", "551", "652", "653"))
# Nexperia package codes, from the Ordering information tables (type
# number, package, version) of its logic datasheets (https://assets.
# nexperia.com/documents/data-sheet/): 74HC_HCT14 rev 10 (D, PW, BQ; DB
# in rev 8), 74HC_HCT595 rev 12 (BZ), 74LVC1G04 rev 18.1 (GW, GV, GM, GN,
# GS, GX, GZ), 74LVC2G125 rev 19 (DP, DC, GT). -Q100 is another product
# (74HC_HCT14_Q100, AEC-Q100), so not here.
NEXPERIA_PACKAGES = ("D", "DB", "PW", "DP", "DC", "BQ", "BZ", "GW", "GV",
                     "GM", "GN", "GS", "GX", "GZ", "GT")
# Microchip package codes, each data sheet's Product Identification System
# (SUFFIX_GRAMMARS)
MICROCHIP_PACKAGES = ("LT", "OT", "MS", "MC", "P", "SN", "SL", "ST")
PACKING = (
    (("stmicroelectronics", "st"), ("TR",), None),
    (("texas instruments",), ("R", "T"), TI_PACKAGES),
    (("analog devices",), ("-REEL", "-REEL7", "-RL", "-RL7"), None),
    (("diodes",), ("-7", "-13"), None),
    (("renesas", "intersil"), ("-T", "-T7", "-T13"), None),
    (("nexperia", "nxp"), NEXPERIA_PACKING, None),
    (("espressif",), ESPRESSIF_FITS, ESPRESSIF_MODULES),
)
# brands that are a distributor's or assembler's own listing, not a maker
NOT_MAKERS = ("JLCPCB Assembly",)


def packing_suffix(value: str, hit: dict) -> str:
    """The packing code that is all the listing's MPN adds to the Value,
    when the listing's brand is the maker whose code it is, else ''."""
    import dsresolve
    from mpn_decode import norm
    v, m = norm(value), norm(hit.get("mpn"))
    if not (m.startswith(v) and len(m) > len(v)):
        return ""
    rest = m[len(v):]
    for brands, codes, after in PACKING:
        if (rest in codes and any(dsresolve._brand_has(hit.get("brand") or "", b)
                                  for b in brands)
                and (after is None or any(v.endswith(c) for c in after))):
            return rest
    return ""


# A maker's grade codes (#1536): what a listing's MPN may add to a Value
# that names the package but no grade, from each maker's ordering
# information: speed or temperature grade, lead-free or RoHS. Pads and
# pinout are one across them; ratings are not, so only land takes them.
# (brand aliases, the Value's pattern, the suffix's pattern, source). A
# package code is never a grade here: the Value already names the package.
NEAR_GRADES = (
    # MAX II handbook, Fig 6-1: EPM 1270 T 144, then C or I (temperature),
    # 3, 4 or 5 (speed), N (lead-free); ES (engineering sample) is not
    (("altera", "intel"), r"EPM(240|570|1270|2210)G?[TFM]\d+", r"[CI][345]N?",
     "MAX II Device Handbook, Ordering Information, Fig 6-1"),
    # W25Q128JV datasheet rev E, 11 Ordering Information (p.74): W25Q128JV
    # and its package letter, then I (industrial) and Q or M (green package)
    (("winbond",), r"W25Q128JV(S|F|ZP|ZE|B|C|Y)", r"I[QM]",
     "W25Q128JV datasheet rev E, Ordering Information p.74"),
)


def near_suffix(value: str, hit: dict) -> str:
    """The grade code that is all the listing's MPN adds to the Value
    (`NEAR_GRADES`), when the listing's brand is that maker, else ''."""
    import dsresolve
    from mpn_decode import norm
    v, m = norm(value), norm(hit.get("mpn"))
    if not (m.startswith(v) and len(m) > len(v)):
        return ""
    rest = m[len(v):]
    for brands, val, suffix, _ in NEAR_GRADES:
        if (re.fullmatch(val, v) and re.fullmatch(suffix, rest)
                and any(dsresolve._brand_has(hit.get("brand") or "", b) for b in brands)):
            return rest
    return ""


# A maker's part-number grammar: what a listing's MPN may add to a Value
# that names the device and nothing after it, read whole from that maker's
# ordering information. (brand aliases, then the suffix's parts in order:
# each a tuple of choices, '' where the part may be left out; then which two
# of them name the part (grade, package), the rest saying only RoHS or
# packing, so rows that differ only there are one part; then the source.) Land only, as for
# NEAR_GRADES: a grade can change ratings, so abs_max_batch never takes
# these. A maker whose grammar no page here gives is left out.
SUFFIX_GRAMMARS = (
    # TI, "Interpreting TI Logic part numbers" (SLYB236,
    # https://www.ti.com/lit/ml/slyb236/slyb236.pdf): the package type (D, DW,
    # PW, RHL ...), then R large tape and reel, T small, blank tube; E4 and G4
    # orderables are the same device ("no difference in performance"). The
    # temperature letter before the package as each datasheet's Package
    # Option Addendum gives it, e.g. TLV320AIC3104
    # (https://www.ti.com/lit/ds/symlink/tlv320aic3104.pdf): IRHBR and IRHBT,
    # VQFN (RHB), large and small T&R, -40 to 85 C. Only I is cited, so only I.
    (("texas instruments",),
     (("", "I"), TI_PACKAGES, ("", "R", "T"), ("", "E4", "G4")), (0, 1),
     "TI SLYB236; datasheet Package Option Addendum"),
    # Nexperia: the package code, then the packing option (NEXPERIA_PACKING)
    (("nexperia", "nxp"),
     (("",), NEXPERIA_PACKAGES, ("", *NEXPERIA_PACKING), ("",)), (0, 1),
     "Nexperia datasheets' Ordering information; 74HC14D product page"),
    # ADI, each data sheet's Ordering Guide (www.analog.com/media/en/
    # technical-documentation/data-sheets/, read at web.archive.org):
    # AD724: JR, JR-REEL, JR-REEL7 (R-16 SOIC); AD7243 rev B: ANZ, BNZ (N-16
    # PDIP), ARZ, ARZ-REEL (RW-16 SOIC_W), BQ (Q-16 CERDIP), "Z = RoHS
    # Compliant Part"; AD8615/AD8616/AD8618 rev G: AUJZ-R2, -REEL, -REEL7
    # (UJ-5 TSOT-23), ARMZ (RM-8 MSOP), ARZ (R-8 SOIC_N), ARUZ (RU-14 TSSOP).
    # Grade then package letters, Z, then packing; -RL and -RL7 as PACKING has
    # them. Grades K and S and packages CP and P are not in a guide read here.
    (("analog devices",),
     (("J", "A", "B"), ("R", "RU", "RM", "N", "Q", "UJ"), ("", "Z"),
      ("", "-REEL", "-REEL7", "-RL", "-RL7", "-R2")), (0, 1),
     "ADI data sheet Ordering Guides: AD724, AD7243 rev B, AD8615/16/18 rev G"),
    # Microchip, each data sheet's Product Identification System, e.g.
    # MCP6001/1R/1U/2/4 DS20001733L (https://ww1.microchip.com/downloads/en/
    # DeviceDoc/MCP6001-1R-1U-2-4-1-MHz-Low-Power-Op-Amp-DS20001733L.pdf):
    # the device, T for tape and reel, then the temperature range (-I -40 to
    # 85 C, -E -40 to 125 C) and /package (LT SC-70-5, OT SOT-23-5, MS MSOP-8,
    # MC 2x3 DFN-8, P PDIP, SN SOIC-8, SL SOIC-14, ST TSSOP-14):
    # MCP6002T-I/SN. R and U after the device are other pinouts (MCP6001R,
    # MCP6001U), so no part of this grammar.
    (("microchip",),
     (("", "T"), ("-I/", "-E/"), MICROCHIP_PACKAGES), (1, 2),
     "Microchip data sheet Product Identification System: MCP6001 DS20001733L"),
)


@functools.lru_cache(maxsize=None)
def _grammar_cores(parts: tuple, core: tuple[int, int] = (0, 1)
                   ) -> dict[str, frozenset]:
    """Each suffix the grammar spells -> the (grade, package) cores that
    spell it; more than one is a suffix read two ways (by the joined core:
    I+D and ID+'' would be one)."""
    out: dict[str, set] = {}
    for combo in itertools.product(*parts):
        out.setdefault("".join(combo), set()).add((combo[core[0]], combo[core[1]]))
    return {k: frozenset(v) for k, v in out.items()}


def grammar_parts(value: str, hit: dict) -> tuple[str, str] | None:
    """The (grade, package code) of what the listing's MPN adds to the
    Value, when the listing's brand is a maker in SUFFIX_GRAMMARS, the first
    thing added is no digit (AD724 is not AD7245AQ) and that maker's
    grammar reads all of it one way only; else None."""
    from mpn_decode import norm
    v, m = norm(value), norm(hit.get("mpn"))
    if not (m.startswith(v) and len(m) > len(v) and not m[len(v)].isdigit()):
        return None
    rest = m[len(v):]
    for brands, parts, core, _ in SUFFIX_GRAMMARS:
        if _brand_in(hit, brands):
            cores = _grammar_cores(parts, core).get(rest, frozenset())
            if len({"".join(c) for c in cores}) == 1:
                return min(cores)
    return None


def suffix_grammar(value: str, hit: dict) -> str:
    """The grade-and-package core (`grammar_parts`) joined, else ''."""
    return "".join(grammar_parts(value, hit) or ())


def maker_outline(value: str, hit: dict) -> tuple[dict | None, str]:
    """(the drawn package, '') of a listing its maker's grammar reads, from
    that maker's MAKER_OUTLINES by package code and the pin count its
    package name gives; (None, why) when the maker has outlines but none
    for that code at that pin count; (None, '') for a maker with none."""
    import pkgname
    for brands, table, _ in MAKER_OUTLINES:
        if _brand_in(hit, brands):
            code = (grammar_parts(value, hit) or ("", ""))[1]
            pins = pkgname.describe(hit.get("package") or "")["pins"]
            drawn = sorted(n for c, n in table if c == code)
            if not drawn:
                return None, f"package code {code} has no cited drawing"
            if pins is None:
                return None, (f"package code {code}: {hit.get('package')!r} gives no "
                              "pin count to choose its drawing by")
            if (code, pins) not in table:
                return None, (f"package code {code} has no cited drawing at {pins} pins "
                              f"(drawn at {', '.join(map(str, drawn))})")
            return table[(code, pins)], ""
    return None, ""


def _name_leaves_land_open(package: str) -> str:
    """Why a package name, read by lib/pkgname, doesn't fix its land well
    enough to stand in for a missing drawing, else ''. A gull-wing (SO) or
    no-lead, flat-pack, grid or LGA name must state a pitch or a body; a
    family whose name is its outline (SOT-23, SC-70, SOT-563, a chip size)
    fixes it by itself."""
    import pkgname
    d = pkgname.describe(package)
    if d["family"] in ("SO", "NOLEAD", "QFP", "BGA", "WLCSP", "LGA", "HLGA",
                       "CCLGA", "HCLGA", "PLCC", "LCC") \
            and not (d["pitch"] or d["body"] or d.get("width")):
        return f"{package} gives no pitch or body"
    return ""


def grammar_listing(value: str, hits: list[dict], footprints: list[tuple[str, int]],
                    info: dict | None = None,
                    lands: list[tuple[str, dict]] = ()) -> tuple[dict | None, str]:
    """(the lowest-LCSC listing, why) of the one part (`suffix_grammar`
    core) among the maker's listings of the Value that name a datasheet and
    whose package every footprint fits, its packing-only twins one with it;
    else (None, why, or '' when no listing's suffix reads whole). Two parts
    that fit, or a twin in a package that does not, is suffix_ambiguous.
    For a maker with outlines (`maker_outline`) a listing fits when its
    code's drawing fits every copy's pads (`lands`, `land_fit`), not by
    name; a listing whose code has no drawing there (or none at its pin
    count) is fit by its package name, as for a maker with no outlines,
    and a drawn code is fit by its drawing only, whatever its name says.
    With no pads, a drawn listing can't be fit, so nothing is taken
    (no_pads). Never for a family with a
    table of its own, nor for a Value whose rows come from more than one
    maker (multi_maker)."""
    import dsresolve
    from mpn_decode import norm
    info = {} if info is None else info
    # a family with a table of its own (PACKAGE_CODES, NEAR_GRADES) is read
    # by that table only: a code left out there has no drawing to land on
    if any(re.fullmatch(t[1], norm(value)) for t in (*PACKAGE_CODES, *NEAR_GRADES)):
        return None, ""
    rows = [(h, c) for h in hits if h.get("datasheet") and (c := suffix_grammar(value, h))]
    if not rows:
        return None, ""
    # brand equals maker: a Value another maker also lists (second-sourced,
    # LM358) has no one maker whose grammar it is. Every listing is keyed by
    # the maker `maker_of` names (Burr-Brown is Texas Instruments, Linear is
    # Analog Devices), and NXP, whose logic Nexperia took over, folds into
    # Nexperia
    makers = dsresolve.load_makers()
    who = set()
    for h, _ in _family_rows(value, hits):
        brand = (h.get("brand") or "").strip()
        if brand and brand not in NOT_MAKERS:
            m, _ = dsresolve.maker_of(h.get("mpn"), brand, makers)
            key = m["name"] if m else brand.lower()
            who.add({"NXP": "Nexperia"}.get(key, key))
    if len(who) > 1:
        return None, ""
    # a maker with outlines (MAKER_OUTLINES): each listing's drawn package
    # must fit every copy's pads (`land_fit`), its name aside. A code with
    # no cited drawing (or none at the listing's pin count) is read by its
    # package name, as before the outlines (#1758): no drawing is no
    # reason to refuse a listing the name reads and the footprint fits
    fits, drawn, undrawn, misfit = set(), {}, {}, []
    listed = []  # each listing as judged, for check_fp_package (--land)
    pads = bool(lands) and all(xy for _, xy in lands)
    for h, _ in rows:
        pkg, owhy = maker_outline(value, h)
        li = {"mpn": h.get("mpn"), "lcsc": h.get("lcsc"),
              "package": h.get("package")}
        listed.append(li)
        if pkg is None:
            li["by"] = "name"
            if owhy:
                undrawn[id(h)] = owhy
                # the name stands in for the drawing only when it fixes the
                # land: a gull-wing or no-lead name with no pitch or body
                # (MSOP-8, VSSOP-8, SSOP-20, DFN-8) also reads as fitting
                # SOIC pads or any no-lead body, so it is not a fit
                vague = _name_leaves_land_open(h.get("package") or "")
                if vague:
                    li["by"] = "vague"
                    misfit.append(f"{norm_rest(value, h)}: {owhy}, and its "
                                  f"package name {vague}")
                    continue
            if by_footprint([h], footprints)[0]:
                fits.add(id(h))
        elif pads:
            off: dict[str, str] = {}
            for fp, xy in lands:  # a copy off makes its footprint off
                off[fp] = off.get(fp) or land_fit(pkg, fp, xy)
            li.update(by="drawing", drawing=pkg["name"], off=off)
            w = next((w for w in li["off"].values() if w), "")
            if w:
                misfit.append(f"{norm_rest(value, h)}: {w}")
            else:
                fits.add(id(h))
                drawn[id(h)] = pkg
        else:
            li["by"] = "drawing"
    # a drawn listing with no pads to fit it to may be the part: nothing
    # is taken, even when another listing's name fits
    if not pads and any(maker_outline(value, h)[0] for h, _ in rows):
        info["gate"] = "other:no_pads"
        return None, "no pads to fit its package codes' drawings to"
    cores = sorted({c for h, c in rows if id(h) in fits})
    if not cores:
        info["gate"] = "other:suffix_footprint_misfit"
        info["listings"] = listed
        return None, (f"{len(rows)} maker "
                      + ("listing" if len(rows) == 1 else "listings")
                      + " read by its part-number grammar, none in a package its "
                      + ("pads fit (" + "; ".join(misfit) + ")" if misfit
                         else "footprint fits"))
    twins = [h for h, c in rows if c == cores[0]]
    if len(cores) > 1 or any(id(h) not in fits for h in twins):
        info["gate"] = "other:suffix_ambiguous"
        return None, ("its part-number grammar reads "
                      + (", ".join(cores) + " all in packages its footprint fits"
                         if len(cores) > 1 else
                         f"{cores[0]} in packages its footprint does not all fit"))
    best = sorted(twins, key=lambda h: (len(h.get("lcsc") or ""), h.get("lcsc") or ""))[0]
    if id(best) in drawn:
        return best, (f"{best.get('package')}, suffix {norm_rest(value, best)} read by "
                      f"its maker's part-number grammar as {cores[0]} -> "
                      f"{drawn[id(best)]['name']}, the one part its pads fit")
    undrawn_why = (f" ({undrawn[id(best)]}: read by its package name)"
                   if id(best) in undrawn else "")
    return best, (f"{best.get('package')}, suffix {norm_rest(value, best)} read by "
                  f"its maker's part-number grammar as {cores[0]}, the one part "
                  f"its footprint fits{undrawn_why}")


def multi_maker_listing(value: str, hits: list[dict],
                        footprints: list[tuple[str, int]]) -> tuple[dict | None, str]:
    """(a listing to read the land from, why) for a Value that is a family
    prefix whose rows come from two or more makers (multi_maker), when every
    one of those rows - the Value then a letter, under any brand - is in the
    one package every copy's footprint fits (`by_footprint` keeps them all),
    and one of them names a datasheet: the lowest LCSC code's of those. No
    maker is chosen and the part to order stays unresolved; `multi_maker`
    on the listing says so. Rows in several packages with one pin count,
    of which the footprint fits exactly one whose name fixes its land: that
    one, `chosen_among` naming them all. Fitting none or two, pin counts
    that differ, or a fitted name with no pitch or body: (None, why), and
    the part stays multi_maker. On either path the land comes only from a
    listing whose name fixes it (`_name_leaves_land_open`). Land only: the makers agree on the
    package, not on the ratings."""
    from mpn_decode import norm
    if not footprints:
        return None, ""
    near = amb.nearest(value, hits)
    if near is None or not norm(near.get("mpn")).startswith(norm(value)):
        return None, ""
    fam = [h for h, rest in _family_rows(value, hits) if rest[:1].isalpha()]
    if not fam:
        return None, ""
    import pkgname
    kept, why = by_footprint(fam, footprints)
    several = ""
    if len(kept) != len(fam):
        # a part sold in several packages under one Value (gull-wing at two
        # pitches and no-lead; through hole, gull-wing and a can) is normal,
        # and the footprint picks one: taken when the footprint fits exactly
        # one listed package, every listing gives the same pin count, and
        # the fitted package's name fixes the land it was fitted on (a pitch
        # or body, or an outline its family name fixes). Fitting two or
        # none, or a name that leaves the land open, stays refused
        pins = {pkgname.describe(h.get("package") or "")["pins"] for h in fam}
        open_ = [w for h in kept if (w := _name_leaves_land_open(h.get("package") or ""))]
        if not kept or len(pins) != 1 or None in pins or len(open_) == len(kept):
            return None, (f"its makers' {len(fam)} listings are not all in one package "
                          f"its footprint fits ({why or 'some in another'})"
                          + ("; the listings disagree on the pin count"
                             if kept and (len(pins) != 1 or None in pins) else "")
                          + (f"; not judged: the one it fits, {open_[0]}"
                             if kept and len(pins) == 1 and None not in pins
                             and len(open_) == len(kept) else ""))
        several = ", ".join(sorted({h.get("package") or "" for h in fam}))
    # on both paths the land is read from a listing whose own name fixes it,
    # not one by_footprint merged into the fitted package with less said
    # (VSSOP-8 kept as SOIC-8 named less fully, then taken for SOIC-8 pads)
    open_ = [w for h in kept if (w := _name_leaves_land_open(h.get("package") or ""))]
    kept = [h for h in kept if not _name_leaves_land_open(h.get("package") or "")]
    if not kept:
        return None, (f"its makers' {len(fam)} listings are in one package its "
                      f"footprint fits, but not judged: {open_[0]}")
    named = sorted((h for h in kept if h.get("datasheet")),
                   key=lambda h: (len(h.get("lcsc") or ""), h.get("lcsc") or ""))
    if not named:
        return None, f"its makers' {len(kept)} listings name no datasheet"
    makers = sorted({(h.get("brand") or "").strip() for h in fam
                     if (h.get("brand") or "").strip() not in ("", *NOT_MAKERS)})
    best = {**named[0], "multi_maker": makers}
    if several:
        best["chosen_among"] = several
        return best, (f"{best.get('package')}, the one of the packages its "
                      f"{len(fam)} listings of {len(makers)} makers ({', '.join(makers)}) "
                      f"are in ({several}, {pins.pop()} pins each) that its footprint "
                      "fits: chosen among several; maker not chosen, the part to order "
                      "unresolved")
    return best, (f"{best.get('package')}, the one package all {len(fam)} listings "
                  f"of {len(makers)} makers ({', '.join(makers)}) are in and its "
                  "footprint fits; maker not chosen, the part to order unresolved")


def shared_land(value: str, hits: list[dict]) -> dict | None:
    """The land every maker's listing of a multi_maker family gives, when
    they all agree: each row whose MPN is the Value then a letter (as
    `multi_maker_listing` reads the family), under two or more makers,
    has a package name stating a pitch and a pin count (lib/pkgname), and
    all state the same pitch and the same count (SOIC-8 and SOP-8 at
    1.27 mm). {"package", "pitch", "pad_count", "makers", "listings"};
    None when a name states no pitch or count, or two disagree (SOIC-8
    and TSSOP-8). Not a landing: no listing is chosen, no maker, no
    datasheet read; check_fp_geometry --land judges the footprint's
    pitch and pad count against it (lib/landing.py kind "shared")."""
    import pkgname
    fam = [h for h, rest in _family_rows(value, hits) if rest[:1].isalpha()]
    if len(fam) < 2:
        return None
    seen = set()
    for h in fam:
        d = pkgname.describe(h.get("package") or "")
        if not d.get("pitch") or not d.get("pins"):
            return None
        seen.add((float(d["pitch"]), int(d["pins"])))
    makers = sorted({(h.get("brand") or "").strip() for h in fam
                     if (h.get("brand") or "").strip() not in ("", *NOT_MAKERS)})
    if len(seen) != 1 or len(makers) < 2:
        return None
    pitch, pins = seen.pop()
    names = sorted({(h.get("package") or "").strip() for h in fam})
    return {"package": names[0], "packages": names, "pitch": pitch,
            "pad_count": pins, "makers": makers,
            "listings": [{"mpn": h.get("mpn"), "lcsc": h.get("lcsc"),
                          "brand": h.get("brand"), "package": h.get("package")}
                         for h in sorted(fam, key=lambda h: h.get("lcsc") or "")]}


# A lower-case x in an otherwise upper-case Value (STM32H743IGTx, CubeMX's
# placeholder for the temperature code) stands for one character the
# schematic left open. The Value itself is no orderable name, so JLC's
# search for it finds nothing.
def placeholder(value: str) -> tuple[str, str] | None:
    """(what comes before the x, what comes after) when the Value has one
    lower-case x, no other lower-case letter, and at least 4 characters with
    a digit among them before the x; else None."""
    s = (value or "").strip()
    if s.count("x") != 1 or re.search(r"[a-wyz]", s):
        return None
    before, after = s.split("x")
    if len(before) < 4 or not re.search(r"\d", before) or re.search(r"\s", s):
        return None
    return before, after


# What a maker's listing may add after a placeholder Value's last
# character that says only RoHS or the like, never another part: (maker
# name as reference/datasheet_makers.yaml gives it, the suffix's pattern,
# source). A maker not here adds nothing.
PLACEHOLDER_MARKS = (
    # Torex XC6206 Series datasheet, Ordering Information p.2: MR and MR-G
    # are both SOT-23 (3,000/Reel); "The '-G' suffix denotes Halogen and
    # Antimony free as well as being fully EU RoHS compliant."
    ("Torex", r"-G", "Torex XC6206 Series datasheet, Ordering Information p.2"),
)


def placeholder_listing(value: str, store: Path, footprints: list[tuple[str, int]],
                        info: dict) -> tuple[dict | None, str]:
    """(the lowest-LCSC listing, why) for a Value with an x placeholder
    (`placeholder`): JLC's rows for what comes before the x whose MPN is the
    Value with the x filled by one letter or digit, under the brand of the
    maker reference/datasheet_makers.yaml reads from the Value, naming a
    datasheet, and nothing after it but a mark of that maker's
    `PLACEHOLDER_MARKS` (Torex's -G, RoHS). The maker must list exactly one filling, and its rows must be
    in the one package every copy's footprint fits (`by_footprint`). Land
    only: the listing carries `placeholder` (the filling) and report.json
    marks `order_part` "unresolved". Refused, with info's gate:
    other:placeholder_no_maker (no maker reads from the Value),
    other:placeholder_no_listing (the maker lists no filling),
    other:placeholder_ambiguous (two or more fillings: W9825G6KH-x is -5 or
    -6), other:placeholder_footprint_misfit."""
    import dsresolve
    from mpn_decode import norm
    before, after = placeholder(value)
    hits = amb.search_rows(before, store)
    info.update(value_flags(before, hits))
    maker, _ = dsresolve.maker_of(before, None, dsresolve.load_makers())
    if not maker:
        info["gate"] = "other:placeholder_no_maker"
        return None, f"its x stands for one character, and no maker reads from {before}"
    marks = "|".join(m for name, m, _ in PLACEHOLDER_MARKS if name == maker["name"])
    pat = re.compile(re.escape(norm(before)) + "([A-Z0-9])" + re.escape(norm(after))
                     + (f"(?:{marks})?" if marks else ""))
    rows = [(h, m.group(1)) for h in hits
            for m in [pat.fullmatch(norm(h.get("mpn")))]
            if m and h.get("datasheet") and _brand_in(h, maker.get("brands") or [])]
    fills = sorted({f for _, f in rows})
    shown = f"{before}?{after}"
    if not fills:
        info["gate"] = "other:placeholder_no_listing"
        return None, (f"its x stands for one character, and {maker['name']} lists no "
                      f"{shown} that names a datasheet")
    if len(fills) > 1:
        info["gate"] = "other:placeholder_ambiguous"
        return None, (f"its x stands for one character, and {maker['name']} lists "
                      f"{len(fills)} fillings of {shown} ({', '.join(fills)})")
    kept, why = by_footprint([h for h, _ in rows], footprints)
    if not kept:
        info["gate"] = "other:placeholder_footprint_misfit"
        return None, f"its x stands for one character, {maker['name']}'s {shown}: {why}"
    best = sorted(kept, key=lambda h: (len(h.get("lcsc") or ""), h.get("lcsc") or ""))[0]
    return {**best, "placeholder": fills[0]}, (
        f"{best.get('package')}, {why}, the one its footprint fits")


def norm_rest(value: str, hit: dict) -> str:
    from mpn_decode import norm
    return norm(hit.get("mpn"))[len(norm(value)):]


def by_footprint(rows: list[dict], footprints: list[tuple[str, int]]
                 ) -> tuple[list[dict], str]:
    """The rows (in their order) of the one package every footprint fits,
    with how many packages and names there were, else ([], why). Packages are told apart by what lib/pkgname reads from
    their names (SOT-23-6 and SOT-23-6L are one package), and a footprint
    fits a package when pkgname.compare finds nothing they disagree on.
    Any package name or footprint name it can't read, no footprint, none
    fitting or more than one: no pick."""
    import pkgname
    if not footprints:
        return [], "no footprint to choose by"
    foots = []
    for name, pads in footprints:
        d = pkgname.describe(name.split(":")[-1])
        if not (d["mount"] or d["family"]):
            return [], f"its footprint {name or '(none)'} is not read"
        foots.append((d, pads))
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        d = pkgname.describe(r.get("package") or "")
        if not (d["family"] or d["chip"]):
            return [], f"the package {r.get('package') or '(none)'} is not read"
        groups.setdefault(tuple(sorted(d.items())), []).append(r)
    fit = {k: g for k, g in groups.items()
           if all(not pkgname.compare(dict(k), d, pads) for d, pads in foots)}
    # one package under a short name and a fuller one (TQFP-144 and
    # TQFP-144(20x20)): when every fitting name states only what one of them
    # states, and the same, and every footprint states the same too what the
    # fuller name adds, they are that one. 14x14 and 20x20 stay two, and so
    # do SOIC-8 and SOIC-8-208mil on a footprint that names no width (a bare
    # SOIC-8 is most often the 150 mil one)
    said = {k: {(a, v) for a, v in k if v is not None} for k in fit}
    top = [k for k in fit if all(said[o] <= said[k] for o in fit)]
    shown = len(top) == 1 and all(
        d.get(a) == v for d, _ in foots for o in fit for a, v in said[top[0]] - said[o])
    merged = len(fit) if len(fit) > 1 and shown else 0
    if merged:
        fit = {top[0]: [r for r in rows if any(r in g for g in fit.values())]}
    fit = list(fit.values())

    def names(gs) -> str:
        return ", ".join(sorted({r.get("package") or "" for g in gs for r in g}))
    if len(fit) == 1:
        spell = len({r.get("package") or "" for r in rows})
        if len(groups) == 1:
            return fit[0], (f"its one package, listed under {spell} "
                            + ("name" if spell == 1 else "names"))
        return fit[0], (f"of {len(groups)} packages listed"
                        + (f" ({spell} names)" if spell != len(groups) else "")
                        + (f", {merged} of them one package named more and less fully"
                           if merged else ""))
    if not fit:
        return [], f"its footprint fits none of them ({names(groups.values())})"
    return [], f"its footprint fits more than one ({names(fit)})"


# A maker's package codes (#1544): what a listing's MPN adds to a Value
# that names a family but no package, read through that maker's ordering
# table to a package as its outline drawing gives it. Land only, as for
# NEAR_GRADES: abs_max_batch never takes these. A package: pin count, a
# thermal pad or not, the pins in each of its two rows, pitch, the span
# between the two rows' pad centres a land pattern can have (leaded: from
# the body width to the lead-tip width; no-lead: from the body less both
# terminals to the body), and the body (mm, either way round), all from
# the cited drawing. A code with no drawing here is never taken.
def _pkg(name: str, pins: int, rows: tuple[int, int], pitch: float,
         span: tuple[float, float], body: tuple[float, float] | None,
         ep: bool = False) -> dict:
    return {"name": name, "pins": pins, "rows": rows, "pitch": pitch,
            "span": span, "body": body, "ep": ep}


PACKAGE_CODES = (
    # PCM5102A datasheet SLAS859C: orderable PCM5102APW(R), package PW
    # (p.36); PW0020A outline (p.41): e 0.65, E1 4.3-4.5, E 6.2-6.6, D 6.4-6.6
    (("texas instruments",), r"PCM5102A", r"(?P<code>PW)R?",
     {"PW": _pkg("TSSOP-20 (PW0020A)", 20, (10, 10), 0.65, (4.3, 6.6), (4.4, 6.5))},
     "PCM5102A datasheet SLAS859C, p.36 and PW0020A p.41"),
    # Si7021-A20 datasheet: Table 15 ordering (p.29), -GM / -IM in the
    # 3x3 DFN, R on reel; Table 16 (p.30): D = E 3.00, e 1.00, L 0.35-0.45,
    # thermal pad. -GM1 (with filter cover) and A10 are other parts.
    (("silicon labs", "skyworks"), r"SI7021", r"-A20-(?P<code>[GI]M)R?",
     {c: _pkg("DFN-6 3x3 + EP", 6, (3, 3), 1.00, (2.1, 3.0), (3.0, 3.0), ep=True)
      for c in ("GM", "IM")},
     "Si7021-A20 datasheet, Table 15 p.29 and Table 16 p.30"),
    # CY62167EV30 datasheet: ordering code table (p.13), -45ZXI / -45ZXA
    # 48-pin TSOP I (51-85183); Fig 12 (p.15): D 20.00, D1 18.40, E 12.00, e 0.50
    (("infineon", "cypress"), r"CY62167EV30LL", r"-45(?P<code>Z)X[IA]T?",
     {"Z": _pkg("TSOP I-48 (51-85183)", 48, (24, 24), 0.50, (18.4, 20.0), (18.4, 12.0))},
     "CY62167EV30 datasheet, ordering p.13 and Fig 12 p.15"),
    # ISL29035 FN8371: ordering (p.3), IROZ-T7(A) in the 6 Ld ODFN
    # L6.1.5x1.6; POD (p.17): 1.50 x 1.60, e 0.50, terminal 0.40 +-0.05
    (("renesas", "intersil"), r"ISL29035", r"(?P<code>IROZ)(-T7A?)?",
     {"IROZ": _pkg("ODFN-6 (L6.1.5x1.6)", 6, (3, 3), 0.50, (0.6, 1.55), (1.5, 1.6))},
     "ISL29035 FN8371, ordering p.3 and POD L6.1.5x1.6 p.17"),
    # 74HCU04 Nexperia rev 10: Table 1 (p.1) D = SO14 SOT108-1, PW =
    # TSSOP14 SOT402-1; Fig 17 (p.9) e 1.27, E 3.8-4.0, HE 5.8-6.2, D 8.55-8.75;
    # Fig 18 (p.10) e 0.65, E 4.3-4.5, HE 6.2-6.6, D 4.9-5.1. ",653" is packing
    (("nexperia", "nxp"), r"74HCU04", r"(?P<code>D|PW|DB|BQ),?(\d{3})?",
     {"D": _pkg("SO14 (SOT108-1)", 14, (7, 7), 1.27, (3.8, 6.2), (3.9, 8.65)),
      "PW": _pkg("TSSOP14 (SOT402-1)", 14, (7, 7), 0.65, (4.3, 6.6), (4.4, 5.0))},
     "74HCU04 Nexperia rev 10, Table 1 p.1, Fig 17 p.9, Fig 18 p.10"),
    # 74LVC1G3157 Nexperia rev 11: Table 1 (p.2) GV = SC-74 SOT457;
    # Fig 21 (p.15) e 0.95, E 1.3-1.7, HE 2.5-3.0, D 2.7-3.1
    (("nexperia", "nxp"), r"74LVC1G3157", r"(?P<code>GV|GW|GM|GN|GS|GX|GXZ),?(\d{3})?",
     {"GV": _pkg("SC-74 (SOT457)", 6, (3, 3), 0.95, (1.3, 3.0), (1.5, 2.9))},
     "74LVC1G3157 Nexperia rev 11, Table 1 p.2 and Fig 21 p.15"),
    # TSL2561 TAOS059N: ordering (p.2) T = TMB-6, FN = 2x2 DFN; Fig 24
    # (p.33) TMB-6 2.60 x 3.80, pitch 0.90, pads 0.60, tolerance +-0.20
    (("ams", "taos"), r"TSL2561", r"(?P<code>T|FN|CS|CL)",
     {"T": _pkg("TMB-6", 6, (3, 3), 0.90, (1.0, 4.0), (2.6, 3.8))},
     "TSL2561 TAOS059N, ordering p.2 and Fig 24 p.33"),
    # SST39SF040 DS20005022C: p.23 P = PDIP, N = PLCC, W = TSOP, H = 32
    # pins, E = non-Pb; p.24 valid combinations (PHE: 70-4C only); Fig 22
    # (p.27) 32-pin PDIP, rows .600 BSC, pitch .100
    (("microchip", "sst"), r"SST39SF040", r"-(55|70)-4[CI]-(?P<code>[PNW])HE(-T)?",
     {"P": _pkg("PDIP-32 600 mil", 32, (16, 16), 2.54, (15.19, 15.29), None)},
     "SST39SF040 DS20005022C, p.23-24 and Fig 22 p.27"),
    # SN74AHCT1G125 datasheet: packaging information (orderable 74AHCT1G125
    # DBVR/DBVT G4: SOT-23 DBV, DCKR/DCKT: SC70 DCK); DBV0005A outline
    # (4214839): e 0.95, E1 1.45-1.75, E 2.6-3.0, D 2.75-3.05; DRL0005A
    # (4220753): e 0.5, E1 1.1-1.3, E 1.5-1.7, D 1.5-1.7. No DCK drawing in
    # it, so DCK is not taken.
    (("texas instruments",), r"74AHCT1G125",
     r"(?P<code>" + "|".join(TI_PACKAGES) + r")[RT]?(G4|E4)?",
     {"DBV": _pkg("SOT-23-5 (DBV0005A)", 5, (3, 2), 0.95, (1.45, 3.0), (1.6, 2.9)),
      "DRL": _pkg("SOT-5X3 (DRL0005A)", 5, (3, 2), 0.50, (1.1, 1.7), (1.2, 1.6))},
     "SN74AHCT1G125 datasheet, packaging information, DBV0005A and DRL0005A"),
)
# A maker's package outlines by package code and pin count, for the
# listings its part-number grammar reads (SUFFIX_GRAMMARS): one table per
# maker rather than per part, since the code names one drawing whatever
# part is in it. Packages as for PACKAGE_CODES, from the cited outline
# drawing; the pin count is the listing's package name's (`pkgname`). A
# code, or a code at a pin count, with no drawing here is fit by its
# package name instead (`grammar_listing`). (brand aliases, {(code, pins):
# package}, source.)
MAKER_OUTLINES = (
    # TI datasheets' Package Outline pages (https://www.ti.com/lit/ds/
    # symlink/<part>.pdf), each drawing's number and revision:
    # LM358: D0008A (4214825/C) e 1.27, E1 3.81-3.98, E 5.80-6.19, D
    # 4.81-5.00, MS-012; PW0008A (4221848/A) e 0.65, E1 4.3-4.5, E 6.2-6.6,
    # D 2.9-3.1, MO-153; DGK0008A (4214862/A) e 0.65, E1 2.9-3.1, E
    # 4.75-5.05, D 2.9-3.1, MO-187.
    # SN74HC14: D0014A (4220718/A) e 1.27, E1 3.8-4.0, E 5.8-6.2, D 8.55-8.75;
    # PW0014A e 0.65, E1 4.3-4.5, E 6.2-6.6, D 4.9-5.1.
    # SN74HC595: PW0016A e 0.65, E1 4.3-4.5, E 6.2-6.6, D 4.9-5.1.
    # PCM5102A (SLAS859C p.41): PW0020A e 0.65, E1 4.3-4.5, E 6.2-6.6, D 6.4-6.6.
    # SN74LVC1G04: DBV0005A (4214839/K) e 0.95, E1 1.45-1.75, E 2.6-3.0, D
    # 2.75-3.05, MO-178; DCK0005A (4214834/G) e 0.65, E1 1.1-1.4, E 1.8-2.4,
    # D 1.85-2.15, MO-203.
    # SN74LVC2G04: DBV0006A (4214840/G) e 0.95, E1 1.45-1.75, E 2.6-3.0, D
    # 2.75-3.05; DCK0006A (4214835/D) e 0.65, E1 1.1-1.4, E 1.8-2.4, D 1.85-2.15.
    # DB (SSOP) and D at 16 pins are in none of these, so neither is taken.
    (("texas instruments",), {
        ("D", 8): _pkg("SOIC-8 (D0008A)", 8, (4, 4), 1.27, (3.81, 6.19), (3.9, 4.9)),
        ("D", 14): _pkg("SOIC-14 (D0014A)", 14, (7, 7), 1.27, (3.8, 6.2), (3.9, 8.65)),
        ("PW", 8): _pkg("TSSOP-8 (PW0008A)", 8, (4, 4), 0.65, (4.3, 6.6), (4.4, 3.0)),
        ("PW", 14): _pkg("TSSOP-14 (PW0014A)", 14, (7, 7), 0.65, (4.3, 6.6), (4.4, 5.0)),
        ("PW", 16): _pkg("TSSOP-16 (PW0016A)", 16, (8, 8), 0.65, (4.3, 6.6), (4.4, 5.0)),
        ("PW", 20): _pkg("TSSOP-20 (PW0020A)", 20, (10, 10), 0.65, (4.3, 6.6), (4.4, 6.5)),
        ("DGK", 8): _pkg("VSSOP-8 (DGK0008A)", 8, (4, 4), 0.65, (2.9, 5.05), (3.0, 3.0)),
        ("DBV", 5): _pkg("SOT-23-5 (DBV0005A)", 5, (3, 2), 0.95, (1.45, 3.0), (1.6, 2.9)),
        ("DBV", 6): _pkg("SOT-23-6 (DBV0006A)", 6, (3, 3), 0.95, (1.45, 3.0), (1.6, 2.9)),
        ("DCK", 5): _pkg("SC-70-5 (DCK0005A)", 5, (3, 2), 0.65, (1.1, 2.4), (1.25, 2.0)),
        ("DCK", 6): _pkg("SC-70-6 (DCK0006A)", 6, (3, 3), 0.65, (1.1, 2.4), (1.25, 2.0)),
     },
     "TI Package Outline pages: LM358, SN74HC14, SN74HC595, PCM5102A, "
     "SN74LVC1G04, SN74LVC2G04"),
    # Nexperia datasheets' Package outline figures (https://assets.nexperia.
    # com/documents/data-sheet/<part>.pdf), each version's e, E, HE, D:
    # 74HC_HCT14 rev 10: SOT108-1 (SO14, Fig 14) e 1.27, E 3.8-4.0, HE
    # 5.8-6.2, D 8.55-8.75; SOT402-1 (TSSOP14, Fig 15) e 0.65, E 4.3-4.5, HE
    # 6.2-6.6, D 4.9-5.1. 74HC_HCT595 rev 12: SOT109-1 (SO16, Fig 12) as
    # SOT108-1 but D 9.8-10.0; SOT403-1 (TSSOP16, Fig 13) as SOT402-1.
    # 74HC_HCT245 rev 9: SOT163-1 (SO20, Fig 6) e 1.27, E 7.4-7.6, HE
    # 9.97-10.63, D 12.6-13.0; SOT360-1 (TSSOP20, Fig 7) e 0.65, E 4.3-4.5,
    # HE 6.2-6.6, D 6.4-6.6. DB, dropped from current revisions: 74HC_HCT14
    # rev 8 SOT337-1 (SSOP14, Fig 17) and 74HC_HCT595 rev 10 SOT338-1
    # (SSOP16, Fig 16) e 0.65, E 5.2-5.4, HE 7.6-7.9, D 6.0-6.4; 74LVC541A
    # rev 4 SOT339-1 (SSOP20, Fig 9) D 7.0-7.4. 74LVC1G04 rev 18.1:
    # SOT353-1 (TSSOP5, Fig 6) e 0.65, E 1.15-1.35, HE 1.8-2.4, D 1.8-2.2;
    # SOT753 (SC-74A, Fig 7) e 0.95, E 1.3-1.7, HE 2.5-3.0, D 2.7-3.1.
    # 74LVC2G04 rev 13: SOT363-2 (TSSOP6, Fig 6) as SOT353-1; SOT457
    # (SC-74, Fig 7) as SOT753. 74LVC2G125 rev 19: SOT765-1 (VSSOP8, Fig 7)
    # e 0.5, E 2.2-2.4, HE 3.0-3.2, D 1.9-2.1. Not taken: DP, whose
    # SOT505-2 (Fig 6, HE 3.9-4.1) no common land fits (KiCad's TSSOP-8
    # 3x3, drawn from SOT505-1, has its rows 4.3 mm apart) and a listing
    # does not say which; BQ (DHVQFN), with terminals on its ends as well
    # as its sides, not two rows; and D or PW at 8 pins, with no drawing.
    (("nexperia", "nxp"), {
        ("D", 14): _pkg("SO14 (SOT108-1)", 14, (7, 7), 1.27, (3.8, 6.2), (3.9, 8.65)),
        ("D", 16): _pkg("SO16 (SOT109-1)", 16, (8, 8), 1.27, (3.8, 6.2), (3.9, 9.9)),
        ("D", 20): _pkg("SO20 (SOT163-1)", 20, (10, 10), 1.27, (7.4, 10.63), (7.5, 12.8)),
        ("PW", 14): _pkg("TSSOP14 (SOT402-1)", 14, (7, 7), 0.65, (4.3, 6.6), (4.4, 5.0)),
        ("PW", 16): _pkg("TSSOP16 (SOT403-1)", 16, (8, 8), 0.65, (4.3, 6.6), (4.4, 5.0)),
        ("PW", 20): _pkg("TSSOP20 (SOT360-1)", 20, (10, 10), 0.65, (4.3, 6.6), (4.4, 6.5)),
        ("DB", 14): _pkg("SSOP14 (SOT337-1)", 14, (7, 7), 0.65, (5.2, 7.9), (5.3, 6.2)),
        ("DB", 16): _pkg("SSOP16 (SOT338-1)", 16, (8, 8), 0.65, (5.2, 7.9), (5.3, 6.2)),
        ("DB", 20): _pkg("SSOP20 (SOT339-1)", 20, (10, 10), 0.65, (5.2, 7.9), (5.3, 7.2)),
        ("DC", 8): _pkg("VSSOP8 (SOT765-1)", 8, (4, 4), 0.50, (2.2, 3.2), (2.3, 2.0)),
        ("GW", 5): _pkg("TSSOP5 (SOT353-1)", 5, (3, 2), 0.65, (1.15, 2.4), (1.25, 2.0)),
        ("GW", 6): _pkg("TSSOP6 (SOT363-2)", 6, (3, 3), 0.65, (1.15, 2.4), (1.25, 2.0)),
        ("GV", 5): _pkg("SC-74A (SOT753)", 5, (3, 2), 0.95, (1.3, 3.0), (1.5, 2.9)),
        ("GV", 6): _pkg("SC-74 (SOT457)", 6, (3, 3), 0.95, (1.3, 3.0), (1.5, 2.9)),
     },
     "Nexperia Package outline figures: 74HC_HCT14 rev 10 and 8, 74HC_HCT595 "
     "rev 12 and 10, 74HC_HCT245 rev 9, 74LVC541A rev 4, 74LVC1G04 rev 18.1, "
     "74LVC2G04 rev 13, 74LVC2G125 rev 19"),
    # Microchip Technology Drawings in MCP6001/1R/1U/2/4 DS20001733L (see
    # SUFFIX_GRAMMARS), span from E1 to E: C04-061-LT rev E (SC-70-5) e
    # 0.65, E1 1.25, E 2.10, D 2.00 BSC; C04-091-OT rev F (SOT-23-5) e 0.95,
    # E1 1.60, E 2.80, D 2.90 BSC; C04-018-P rev E (PDIP-8, inches) e .100,
    # E1 .240-.280, E .290-.325, D .348-.400; C04-057-SN rev E (SOIC-8) e
    # 1.27, E1 3.90, E 6.00, D 4.90 BSC; C04-065-SL rev D (SOIC-14) as SN, D
    # 8.65; C04-087 rev D (TSSOP-14 ST) e 0.65, E1 4.30-4.50, E 6.40 BSC, D
    # 4.90-5.10. Not taken: MS (MSOP-8) and MC (DFN-8), and P at 14 pins,
    # which it lists but does not draw.
    (("microchip",), {
        ("LT", 5): _pkg("SC-70-5 (C04-061-LT)", 5, (3, 2), 0.65, (1.25, 2.1), (1.25, 2.0)),
        ("OT", 5): _pkg("SOT-23-5 (C04-091-OT)", 5, (3, 2), 0.95, (1.6, 2.8), (1.6, 2.9)),
        ("P", 8): _pkg("PDIP-8 300 mil (C04-018-P)", 8, (4, 4), 2.54, (6.1, 8.26),
                       (6.35, 9.27)),
        ("SN", 8): _pkg("SOIC-8 3.90 mm (C04-057-SN)", 8, (4, 4), 1.27, (3.9, 6.0),
                        (3.9, 4.9)),
        ("SL", 14): _pkg("SOIC-14 3.90 mm (C04-065-SL)", 14, (7, 7), 1.27, (3.9, 6.0),
                         (3.9, 8.65)),
        ("ST", 14): _pkg("TSSOP-14 4.4 mm (C04-087)", 14, (7, 7), 0.65, (4.3, 6.4),
                         (4.4, 5.0)),
     },
     "Microchip Technology Drawings in MCP6001/1R/1U/2/4 DS20001733L: C04-061-LT, "
     "C04-091-OT, C04-018-P, C04-057-SN, C04-065-SL, C04-087"),
)
ROW_TOL_MM = 0.2     # pads within this across a row are one row
PITCH_TOL_MM = 0.03  # a footprint's pitch against the drawing's
BODY_TOL_MM = 0.2    # a body size in the footprint's name against the drawing's


def code_suffix(value: str, hit: dict) -> tuple[str, dict] | None:
    """(package code, its package) when all the listing's MPN adds to the
    Value is that maker's package code (`PACKAGE_CODES`), under that
    maker's brand, and the code has a drawing; else None."""
    import dsresolve
    from mpn_decode import norm
    v, m = norm(value), norm(hit.get("mpn"))
    if not (m.startswith(v) and len(m) > len(v)):
        return None
    for brands, val, suffix, codes, _ in PACKAGE_CODES:
        got = re.fullmatch(suffix, m[len(v):]) if re.fullmatch(val, v) else None
        if (got and got.group("code") in codes
                and any(dsresolve._brand_has(hit.get("brand") or "", b) for b in brands)):
            return got.group("code"), codes[got.group("code")]
    return None


def _rows(pts: list[tuple[float, float]], axis: int) -> list[list]:
    """The points grouped into rows: sorted on `axis`, a new row wherever
    the next point is more than ROW_TOL_MM further on."""
    rows: list[list] = []
    for p in sorted(pts, key=lambda q: q[axis]):
        if rows and p[axis] - rows[-1][-1][axis] <= ROW_TOL_MM:
            rows[-1].append(p)
        else:
            rows.append([p])
    return rows


def land_fit(pkg: dict, footprint: str, xy: dict) -> str:
    """'' when the footprint's pads (pad_xy: number -> (x, y) in its own
    frame) are the package as drawn: its pin count (plus its thermal pad,
    the pad nearest the middle), two rows of its pins each way round, its
    pitch, a span between the rows within the drawing's, and any body size
    the footprint's name gives; else what differs."""
    name = footprint.split(":")[-1] or "(no footprint)"
    pts = [tuple(q) for q in xy.values()]
    if pkg["ep"] and len(pts) == pkg["pins"] + 1:
        cx, cy = (sum(c) / len(pts) for c in zip(*pts))
        pts.remove(min(pts, key=lambda q: (q[0] - cx) ** 2 + (q[1] - cy) ** 2))
    if len(pts) != pkg["pins"]:
        return (f"{name} has {len(xy)} pads, {pkg['name']} {pkg['pins']}"
                + (" and a thermal pad" if pkg["ep"] else ""))
    for axis in (0, 1):
        rows = _rows(pts, axis)
        if sorted(map(len, rows)) == sorted(pkg["rows"]):
            break
    else:
        return f"{name}'s pads are not two rows of {pkg['rows'][0]} and {pkg['rows'][1]}"
    gaps = []
    for r in rows:
        s = sorted(q[1 - axis] for q in r)
        gaps += [b - a for a, b in zip(s, s[1:])]
    pitch = min(gaps)
    if abs(pitch - pkg["pitch"]) > PITCH_TOL_MM or any(
            abs(g / pitch - round(g / pitch)) * pitch > PITCH_TOL_MM for g in gaps):
        return f"{name}'s pitch is {pitch:.2f} mm, {pkg['name']}'s {pkg['pitch']}"
    span = abs(sum(q[axis] for q in rows[0]) / len(rows[0])
               - sum(q[axis] for q in rows[1]) / len(rows[1]))
    lo, hi = pkg["span"]
    if not lo - 0.01 <= span <= hi + 0.01:
        return (f"{name}'s rows are {span:.2f} mm apart, {pkg['name']}'s "
                f"between {lo} and {hi}")
    body = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)", name)
    if body and pkg["body"]:
        b = (float(body.group(1)), float(body.group(2)))
        if not any(all(abs(x - y) <= BODY_TOL_MM for x, y in zip(b, o))
                   for o in (pkg["body"], pkg["body"][::-1])):
            return (f"{name} names a {b[0]:g}x{b[1]:g} body, {pkg['name']} is "
                    f"{pkg['body'][0]:g}x{pkg['body'][1]:g}")
    return ""


def package_code(value: str, hits: list[dict], lands: list[tuple[str, dict]],
                 info: dict | None = None) -> tuple[dict | None, str]:
    """(the lowest-LCSC listing, why) of the one package code whose drawn
    package fits every board copy's pads (`land_fit`), from the maker's
    listings of the Value plus a package code that name a datasheet and
    whose package name, where it gives a pin count, gives the drawing's;
    else (None, why, or '' when no listing has such a code)."""
    import pkgname
    rows: dict[str, list[dict]] = {}
    for h in hits:
        got = code_suffix(value, h) if h.get("datasheet") else None
        if got and pkgname.describe(h.get("package") or "")["pins"] in (None, got[1]["pins"]):
            rows.setdefault(got[0], []).append(h)
    info = {} if info is None else info
    if not rows:
        return None, ""
    if not lands or not all(xy for _, xy in lands):
        info["gate"] = "other:no_pads"
        return None, "no pads to fit its package codes to"
    whys = {c: next((w for fp, xy in lands
                     if (w := land_fit(code_suffix(value, rs[0])[1], fp, xy))), "")
            for c, rs in rows.items()}
    fit = [c for c, w in whys.items() if not w]
    if len(fit) != 1:
        info["gate"] = "other:package_codes_ambiguous" if fit else "code_drawing_misfit"
        return None, ("package codes " + ", ".join(sorted(fit)) + " all fit its pads"
                      if fit else "; ".join(f"package code {c}: {w}"
                                            for c, w in sorted(whys.items())))
    c = fit[0]
    best = sorted(rows[c], key=lambda h: (len(h.get("lcsc") or ""), h.get("lcsc") or ""))[0]
    pkg = code_suffix(value, best)[1]
    return best, (f"{best.get('package')}, package code {c} -> {pkg['name']}"
                  + (f", the one of {len(rows)} codes its pads fit" if len(rows) > 1
                     else ", which its pads fit"))


# Why a part keyed by its Value has no listing (#1695): one gate per
# refusal, set where value_listing or package_code refuses, so a report
# counts the paths apart. `other:<kind>` is a refusal outside these; a part
# refused after its listing was found gets `other:` and its status.
FLAGS = ("value_is_family_prefix", "maker_brand_listing")
GATES = (
    "no_rows",                    # no search row is near the Value
    "multi_maker",                # its family is in no table here, the rows
                                  # that add to it are under 2+ makers, and
                                  # they are not all in one fitting package
    "grade_not_in_table",         # its family is in NEAR_GRADES; no row adds
                                  # a grade listed there
    "package_code_not_in_table",  # its family is in PACKAGE_CODES; no row
                                  # adds a code drawn there
    "code_drawing_misfit",        # rows add drawn codes; no drawing fits the pads
)


def _family_rows(value: str, hits: list[dict]) -> list[tuple[dict, str]]:
    """(row, what its MPN adds) for each search row whose MPN is the Value
    and more (case and spaces aside)."""
    from mpn_decode import norm
    v = norm(value)
    return [(h, norm(h.get("mpn"))[len(v):]) for h in hits
            if norm(h.get("mpn")).startswith(v) and len(norm(h.get("mpn"))) > len(v)]


def _brand_in(hit: dict, brands) -> bool:
    import dsresolve
    return any(dsresolve._brand_has(hit.get("brand") or "", b) for b in brands)


def value_flags(value: str, hits: list[dict]) -> dict:
    """value_is_family_prefix: the Value starts the nearest MPN the search
    found (`abs_max_batch.nearest`). maker_brand_listing: a row whose MPN
    starts with the Value is under its maker's brand, the maker read from
    the tables whose family the Value is (PACKAGE_CODES, NEAR_GRADES), else
    from reference/datasheet_makers.yaml's prefixes; None when neither
    names one (a second-sourced family such as 74HC has no prefix there)."""
    import dsresolve
    from mpn_decode import norm
    v = norm(value)
    near = amb.nearest(value, hits)
    brands = {b for fam in PACKAGE_CODES if re.fullmatch(fam[1], v) for b in fam[0]}
    brands |= {b for fam in NEAR_GRADES if re.fullmatch(fam[1], v) for b in fam[0]}
    if not brands:
        maker, _ = dsresolve.maker_of(value, None, dsresolve.load_makers())
        brands = set((maker or {}).get("brands") or [])
    own = [h for h in hits if norm(h.get("mpn")).startswith(v)]
    return {"value_is_family_prefix": near is not None
            and norm(near.get("mpn")).startswith(v),
            "maker_brand_listing": any(_brand_in(h, brands) for h in own)
            if brands else None}


def no_listing_gate(value: str, hits: list[dict]) -> str:
    """The gate (`GATES`) of a Value with no exact, packing-code, grade or
    package-code row to take, from the rows the search found."""
    import dsresolve
    from mpn_decode import norm
    if amb.nearest(value, hits) is None:
        return "no_rows"
    fam = _family_rows(value, hits)
    if not fam:
        return "other:nearest_not_prefix"
    v = norm(value)
    codes = [c for c in PACKAGE_CODES if re.fullmatch(c[1], v)]
    if codes:
        for h, rest in fam:
            for brands, _, suffix, drawn, _ in codes:
                got = re.fullmatch(suffix, rest)
                if got and got.group("code") in drawn:
                    if not _brand_in(h, brands):
                        return "other:table_code_other_brand"
                    return ("other:code_listing_no_datasheet" if not h.get("datasheet")
                            else "other:code_listing_pins_disagree")
        return "package_code_not_in_table"
    grades = [g for g in NEAR_GRADES if re.fullmatch(g[1], v)]
    if grades:
        for h, rest in fam:
            for brands, _, suffix, _ in grades:
                if re.fullmatch(suffix, rest):
                    return ("other:table_code_other_brand" if not _brand_in(h, brands)
                            else "other:grade_listing_no_datasheet")
        return "grade_not_in_table"
    makers = dsresolve.load_makers()
    who = set()
    for h, _ in fam:
        brand = (h.get("brand") or "").strip()
        if brand and brand not in NOT_MAKERS:
            m, _ = dsresolve.maker_of(h.get("mpn"), brand, makers)
            who.add(m["name"] if m else brand.lower())
    return "multi_maker" if len(who) > 1 else "other:family_in_no_table"


# --- pages -----------------------------------------------------------------------

def pick_pages(pages: list[dict]) -> tuple[list[int], list[int], int]:
    """(0-based pin-drawing pages, 0-based dimension pages, how many pages
    say both "top view" and "bottom view"). Drawing pages: those that say a
    view and name the pins first, then those that say a view, up to
    MAX_VIEW_PAGES. Dimension pages: the last MAX_DIMS_PAGES pages naming a
    package outline, dimensions or a land pattern (they sit at the back)."""
    low = [p.get("text", "").lower() for p in pages]
    view = [i for i, t in enumerate(low) if any(k in t for k in VIEW_KEYS)]
    both = sum(1 for t in low if all(k in t for k in VIEW_KEYS))
    pin = [i for i in view if any(k in low[i] for k in PIN_KEYS)]
    views = (pin + [i for i in view if i not in pin])[:MAX_VIEW_PAGES]
    dims = [i for i, t in enumerate(low) if any(k in t for k in DIMS_KEYS)
            and i not in views][-MAX_DIMS_PAGES:]
    return sorted(views), dims, both


def render(pdf: Path, pages: list[int], dest: Path) -> list[str]:
    """Each 0-based page as dest/p-NN.png (NN 1-based), DPI dots per inch;
    the file names, made once."""
    dest.mkdir(parents=True, exist_ok=True)
    names = []
    for i in pages:
        f = dest / f"p-{i + 1:02d}.png"
        if not f.is_file():
            subprocess.run(["pdftoppm", "-r", str(DPI), "-png", "-singlefile",
                            "-f", str(i + 1), "-l", str(i + 1), str(pdf),
                            str(f.with_suffix(""))],
                           check=True, capture_output=True, timeout=120)
        names.append(f.name)
    return names


# --- the check -------------------------------------------------------------------

def _walk(sides: dict) -> list[str | None]:
    return [None if x is None else str(x).strip()
            for s in SIDES for x in (sides.get(s) or [])]


def check_order(reading: dict, pages: list[dict], sent: set[int]
                ) -> tuple[dict | None, str]:
    """({pin: name...} numeric pins in walk order, ...) or (None, why): the
    view and the walk round the body, as the module docstring says."""
    if not reading.get("package_found"):
        return None, "the reader found no drawing for the listed package"
    if reading.get("sure") is not True:
        return None, "the reader was not sure"
    view, pg = reading.get("view"), reading.get("view_page")
    if view not in ("top", "bottom"):
        return None, f"view {view!r} is neither top nor bottom"
    if pg not in sent:
        return None, f"view page {pg} was not sent"
    text = {p["page"] + 1: amb._norm(p.get("text", "")) for p in pages}
    if amb._norm(f"{view} view") not in text.get(pg, ""):
        return None, f"page {pg} does not say '{view} view'"
    sides = reading.get("sides")
    if not isinstance(sides, dict) or any(
            not isinstance(sides.get(s) or [], list) for s in SIDES):
        return None, "sides is not four lists"
    walk = [x for x in _walk(sides) if x is not None]
    if not walk or not all(x.isdigit() for x in walk):
        return None, "a pin round the body is not a number"
    n = len(walk)
    if len(set(walk)) != n or {int(x) for x in walk} != set(range(1, n + 1)):
        return None, f"the pins round the body are not 1..{n}, each once"
    nums = {str(p.get("pin")) for p in reading.get("pinout") or []
            if str(p.get("pin")).isdigit()}
    if nums != set(walk):
        return None, "the pins round the body are not the pinout's numbered pins"
    seq = [int(x) for x in walk]
    if view == "bottom":
        seq = seq[::-1]
    k = seq.index(1)
    if seq[k:] + seq[:k] != list(range(1, n + 1)):
        return None, (f"the pins do not run in order round a {view} view "
                      f"({'up' if view == 'top' else 'down'} the "
                      "counter-clockwise walk)")
    return {"view": view, "page": pg, "n": n}, ""


def place_pads(reading: dict, pages: list[dict], sent: set[int]
               ) -> tuple[list[dict] | None, str]:
    """The pads' top-view places from the sides, the pitch and the spans,
    or (None, why) when the dimension page does not print them."""
    sides = {s: [None if x is None else str(x).strip()
                 for x in (reading["sides"].get(s) or [])] for s in SIDES}
    p = reading.get("pitch_mm")
    span = reading.get("span_mm") or {}
    sx, sy = span.get("x"), span.get("y")
    dpg = reading.get("dims_page")
    if dpg is None:
        return None, "no dimension page given"
    if dpg not in sent:
        return None, f"dimension page {dpg} was not sent"
    nums = amb._numbers(next((q.get("text", "") for q in pages
                              if q["page"] + 1 == dpg), ""))
    need = [("pitch", p)]
    if sides["left"] or sides["right"]:
        need.append(("span x", sx))
    if sides["top"] or sides["bottom"]:
        need.append(("span y", sy))
    for what, v in need:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            return None, f"no {what} given"
        if float(v) not in nums:
            return None, f"{what} {v} is not printed on page {dpg}"
    long_lr = max(len(sides["left"]), len(sides["right"]))
    long_tb = max(len(sides["top"]), len(sides["bottom"]))
    if long_lr and long_tb and ((long_lr - 1) * p >= sy or (long_tb - 1) * p >= sx):
        return None, "a side's pins do not fit between the rows across it"
    at: dict[str, tuple[float, float]] = {}
    for s, pins in sides.items():
        m = len(pins)
        for i, pin in enumerate(pins):
            if pin is None:
                continue
            off = -(m - 1) / 2 * p + i * p
            at[pin] = {"left": (-sx / 2 if sx else 0.0, off),
                       "bottom": (off, sy / 2 if sy else 0.0),
                       "right": (sx / 2 if sx else 0.0, -off),
                       "top": (-off, -sy / 2 if sy else 0.0)}[s]
    flip = -1 if reading["view"] == "bottom" else 1
    return [{"number": k, "at_mm": [round(flip * x, 4) + 0.0, round(y, 4) + 0.0]}
            for k, (x, y) in sorted(at.items(), key=lambda kv: int(kv[0]))], ""


# --- one part ------------------------------------------------------------------

def ask_reader(prompt: str, cwd: Path, timeout: int = 900) -> dict:
    """One reading: claude -p with only Read, in the page images' folder, no
    session, no settings."""
    p = subprocess.run(
        ["claude", "-p", "--model", READER_MODEL, "--output-format", "json",
         "--tools", "Read", "--allowedTools", "Read",
         "--no-session-persistence", "--setting-sources", ""],
        input=prompt, capture_output=True, text=True, timeout=timeout,
        cwd=str(cwd), env=amb.reader_env())
    if p.returncode:
        raise RuntimeError(f"reader exit {p.returncode}: {p.stderr[-300:]}")
    res = json.loads(p.stdout).get("result") or ""
    m = re.search(r"\{.*\}", res, re.S)
    if not m:
        raise RuntimeError("reader gave no JSON object")
    return json.loads(m.group(0))


def fetch_pages(key: str, on_boards: list[dict], store: Path, rep: dict
                ) -> tuple[dict | None, dict | None]:
    """The part's listing, datasheet and its text: ({hit, mpn, pdf, got,
    sha, pages}, None), or (None, the report line saying why not). rep
    gets what was found on the way."""
    name = amb.ext_name(key)
    by_value = all(amb.keyed_by_value(p) for p in on_boards)
    if by_value:
        rep["keyed_by"] = "value"
    try:
        if by_value:
            info: dict = {}
            hit, vwhy = value_listing(
                key[4:], store, footprints=[
                    (p.get("footprint") or "", len(p.get("nums") or p["pads"]))
                    for p in on_boards],
                lands=[(p.get("footprint") or "", p.get("pad_xy") or {})
                       for p in on_boards], info=info)
            rep.update({k: info[k] for k in FLAGS if k in info})
            if hit is None:
                return None, {**rep, "status": "not one listing for its Value",
                              "gate": info.get("gate") or "other:not_one_listing",
                              "why": vwhy,
                              # the listings a misfit gate judged, for
                              # check_fp_package --land to cite
                              **({"listings": info["listings"]}
                                 if "listings" in info else {}),
                              # the land all makers' listings agree on, for
                              # check_fp_geometry --land; no maker chosen
                              **({"shared_land": info["shared_land"]}
                                 if "shared_land" in info else {})}
            if vwhy:
                rep["package_from"] = vwhy
            code = packing_suffix(key[4:], hit)
            grade = near_suffix(key[4:], hit)
            pcode = code_suffix(key[4:], hit)
            if hit.get("placeholder"):
                rep["order_part"] = "unresolved"
                rep["listing_from"] = (f"pads from listing {hit.get('mpn')} "
                                       f"({hit.get('lcsc')}): the Value's x read as "
                                       f"{hit['placeholder']}, the one filling "
                                       f"{hit.get('brand')} lists; grade not chosen")
            elif hit.get("multi_maker"):
                rep["order_part"] = "unresolved"
                rep["listing_from"] = (f"pads from listing {hit.get('mpn')} "
                                       f"({hit.get('lcsc')}): makers "
                                       f"{', '.join(hit['multi_maker'])} all list the "
                                       "Value in this one package; maker not chosen")
                if hit.get("chosen_among"):
                    rep["listing_from"] = (
                        f"pads from listing {hit.get('mpn')} ({hit.get('lcsc')}): "
                        f"makers {', '.join(hit['multi_maker'])} list the Value in "
                        f"several packages ({hit['chosen_among']}); landed as "
                        f"{hit.get('package')}, the one its footprint fits, chosen "
                        "among several; maker not chosen")
                    rep["chosen_among"] = hit["chosen_among"]
            elif pcode:
                rep["listing_from"] = (f"pads from listing {hit.get('mpn')} "
                                       f"({hit.get('lcsc')}), package code "
                                       f"{pcode[0]} -> {pcode[1]['name']}")
            elif grade:
                rep["listing_from"] = (f"pads from nearest listing {hit.get('mpn')} "
                                       f"({hit.get('lcsc')}): the Value with "
                                       f"{hit.get('brand')}'s grade code {grade}")
            elif code:
                what = ("module fit code" if code in ESPRESSIF_FITS
                        else "packing code")
                rep["listing_from"] = (f"{hit.get('mpn')}: the Value with "
                                       f"{hit.get('brand')}'s {what} {code}")
        else:
            hit = amb.find_listing(key, store)
        err = None
    except Exception as exc:  # noqa: BLE001 - counted, not fatal
        hit, err = None, exc
    hit = dict(hit or {})
    mpn = key[4:] if key.startswith("mpn:") else hit.get("mpn") or ""
    # the maker's datasheet when reference/datasheet_urls.yaml names the
    # part, as abs_max_batch does (#815), so both read the same PDF
    maker = amb.maker_datasheet(mpn) or amb.maker_datasheet(hit.get("mpn"))
    if maker:
        hit.update(datasheet=maker["url"], brand=maker["brand"],
                   package=maker["package"])
        rep["datasheet_from"] = "reference/datasheet_urls.yaml"
    elif err is not None:
        return None, {**rep, "status": "no listing", "why": str(err)[:200]}
    if not hit.get("datasheet"):
        # a board soldered on as a module, as abs_max_batch leaves it (#1521)
        try:
            board = key.startswith("mpn:") and amb.a_board(
                mpn, amb.search_rows(mpn, store))
        except Exception:  # noqa: BLE001 - no search: an IC, as before
            board = None
        if board:
            return None, {**rep, "status": "left out: a board", "why": board}
        # abs_max_batch's resolver and its cache (#815, #1406): one lookup
        # by maker serves both batches
        found = amb.resolved(mpn, hit.get("brand"), store, name)
        if not found.get("url"):
            # a maker site that stalled twice may have had it: not judged (#1480)
            return None, {**rep, "status": "datasheet site stalled, not judged"
                    if found.get("miss") == "stalled" else
                    "no listing with a datasheet URL",
                    "resolver": found.get("miss"),
                    "why": str(found.get("why") or amb._tried(found))[:300]}
        hit.update(datasheet=found["url"],
                   brand=hit.get("brand") or found["maker"])
        rep["datasheet_from"] = found["via"]
    lcsc = hit.get("lcsc") or ""
    pkg = hit.get("package") or ""
    rep.update(mpn=mpn, lcsc=lcsc, package=pkg)
    pdf = store / "pdfs" / f"{name}.pdf"
    meta = store / "pdfs" / f"{name}.json"
    fix = datasheet_extract._lib("partslib").fix_datasheet_url
    if not (pdf.is_file() and meta.is_file()) or json.loads(
            meta.read_text(encoding="utf-8")).get("url") != fix(hit["datasheet"]):
        # not fetched yet, or from another URL than the one wanted now
        pdf.unlink(missing_ok=True)
        got = datasheet_extract.fetch_datasheet(hit["datasheet"], pdf, mpn=mpn)
        meta.parent.mkdir(parents=True, exist_ok=True)
        meta.write_text(json.dumps(got, indent=1), encoding="utf-8")
    got = json.loads(meta.read_text(encoding="utf-8"))
    if got.get("status") != "fetched":
        return None, {**rep, "status": f"datasheet {got.get('status')}",
                "why": str(got.get("error") or
                           (got.get("assessment") or {}).get("reasons"))[:300]}
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    pages = datasheet_extract.extract_pdf_text(pdf)
    return {"hit": hit, "mpn": mpn, "lcsc": lcsc, "pkg": pkg, "pdf": pdf,
            "got": got, "sha": sha, "pages": pages, "name": name}, None


def read_part(key: str, on_boards: list[dict], out: Path, store: Path,
              reader=ask_reader) -> dict:
    """One part from listing to record; its report line. `store` is
    abs_max_batch's folder for the set (listings and PDFs shared)."""
    rep: dict = {"key": key, "boards": len(on_boards)}
    ctx, fail = fetch_pages(key, on_boards, store, rep)
    if ball_grid(on_boards):
        return read_balls(key, on_boards, out, store, rep, ctx, fail)
    if fail is not None:
        return fail
    hit, mpn, lcsc, pkg, pdf, got, sha, pages, name = (
        ctx[k] for k in ("hit", "mpn", "lcsc", "pkg", "pdf", "got", "sha",
                         "pages", "name"))
    views, dims, both = pick_pages(pages)
    rep["pages_with_both_views"] = both
    if not views:
        return {**rep, "status": "no top or bottom view in the text"}
    send = sorted(set(views) | set(dims))
    img = out / "img" / name
    try:
        images = render(pdf, send, img)
    except Exception as exc:  # noqa: BLE001 - counted, not fatal
        return {**rep, "status": "pages not rendered", "why": str(exc)[:200]}
    body = "\n".join(f"=== page {i + 1} ===\n{pages[i].get('text', '')[:PAGE_CHARS]}"
                     for i in send)
    prompt = PROMPT.format(mpn=mpn, brand=hit.get("brand") or "?",
                           package=pkg or "?",
                           images=", ".join(images)) + "\n\n" + body
    ck = hashlib.sha256(f"{sha}\0{READER_MODEL}\0{DPI}\0{prompt}".encode()).hexdigest()
    cached = out / "reads" / f"{name}.json"
    reading = None
    if cached.is_file():
        c = json.loads(cached.read_text(encoding="utf-8"))
        reading = c.get("reading") if c.get("key") == ck else None
    if reading is None:
        try:
            reading = reader(prompt, img)
        except Exception as exc:  # noqa: BLE001 - counted, not fatal
            return {**rep, "status": "reader failed", "why": str(exc)[:300]}
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"key": ck, "model": READER_MODEL,
                                      "prompt": PROMPT_ID, "dpi": DPI,
                                      "reading": reading},
                                     indent=1), encoding="utf-8")
    sent = {i + 1 for i in send}
    order, why = check_order(reading, pages, sent)
    if order is None:
        return {**rep, "status": "numbering not confirmed", "why": why}
    pinout, _, pwhy = amb.verify({"package_found": True, "ratings": [],
                                  "pinout": reading.get("pinout")},
                                 pages, set(), sent)
    if not pinout:
        return {**rep, "status": "pinout not confirmed",
                "why": "; ".join(pwhy)[:300]}
    ep = any(p["pin"].upper() == "EP" for p in pinout)
    pinout = [p for p in pinout if p["pin"].upper() != "EP"]
    ext = {"mpn": mpn, **({"lcsc": lcsc} if lcsc else {}), "package": pkg,
           "pinout": pinout, **({"exposed_pad": {"present": True}} if ep else {})}
    for b in on_boards:
        st, val = check_ratings.pinout_fact(b, ext)
        if st == "unknown":
            st, val = amb.nets_agree(b, pinout, val)
        if st != "verified":
            return {**rep, "status": "pinout disagrees with a board",
                    "why": val[:300]}
    doc = f"{hit.get('brand') or ''} {mpn} datasheet".strip()
    pads, dwhy = place_pads(reading, pages, sent)
    land = {"package": pkg, "pad_count": order["n"] + (1 if ep else 0),
            "pin1": "1"}
    if pads:
        land["pads"] = pads
        land["pads_source"] = (f"{doc} p.{order['page']} {order['view']} view; "
                               f"dimensions p.{reading['dims_page']}")
        land["pitch_mm"] = float(reading["pitch_mm"])
    else:
        land["numbering"] = "ccw_top"
        land["pads_source"] = f"{doc} p.{order['page']} {order['view']} view"
        rep["places_left_out"] = dwhy
    ext["land_pattern"] = land
    ext["description"] = (f"pad numbering read by land_batch.py "
                          f"({READER_MODEL}, prompt {PROMPT_ID}, {DPI} dpi) "
                          f"and checked against the PDF text")
    ext["source_pdf"] = (f"{doc}, {len(pages)} pages; {got.get('final_url') or got['url']} "
                         f"sha256 {sha}")
    f = amb._write(out / "ext" / f"{name}.json", ext)
    ok, code = datasheet_extract.do_validate(argparse.Namespace(validate=str(f)))
    if code:
        f.unlink()
        return {**rep, "status": "schema", "why": json.dumps(ok)[:300]}
    return {**rep, "status": "kept", "kept": "pads" if pads else "ccw_top"}


def _named_grid(names: list[str]) -> bool:
    """Pad names that are a ball grid by name alone: fp_verify's letter-row
    / number-column names, at least four rows, and the balls filling half
    the rows x columns. A USB-C socket's A1..A12, B1..B12 and S1 parse as
    three rows (fp_verify tells them apart by geometry, which a board part
    here doesn't carry)."""
    got = fp_verify._ball_names(names)
    if not got:
        return False
    rows = {r for r, _ in got.values()}
    cols = {c for _, c in got.values()}
    return len(rows) >= 4 and len(got) >= 0.5 * len(rows) * len(cols)


def ball_grid(on_boards: list[dict]) -> bool:
    """Whether the part's pads are named as a ball grid (A1, B2 ...) on
    every board it sits on: its record's pinout must then be a ball map."""
    return all(_named_grid(list(p.get("nums") or p["pads"])) for p in on_boards)


def read_balls(key: str, on_boards: list[dict], out: Path, store: Path,
               rep: dict, ctx: dict | None, fail: dict | None) -> dict:
    """A ball-grid part's ball map into its record (#1455): the datasheet's
    own ball list when its text prints one, else the maker's pinout file
    that reference/ball_map_urls.yaml names for it; checked by ballmaps
    (each ball once, a grid, the package's ball count). Anything else
    leaves it out with both reasons, never a partial map."""
    rep = {**rep, "ball_grid": True}
    name = amb.ext_name(key)
    hit = (ctx or {}).get("hit") or {}
    mpn = key[4:] if key.startswith("mpn:") else hit.get("mpn") or ""
    names = [mpn, hit.get("mpn") or ""] + [
        x for p in on_boards for x in (p.get("mpn"), p.get("value"))]
    entry, ewhy = ballmaps.curated(names)
    pkg = hit.get("package") or (entry or {}).get("package") or ""
    want = (entry or {}).get("balls") or ballmaps.ball_count(pkg, mpn)
    whys = []
    pinout = None
    if ctx is not None:
        pinout, pwhy, used = ballmaps.from_pages(ctx["pages"], want)
        if pinout:
            doc = f"{hit.get('brand') or ''} {mpn} datasheet".strip()
            src = {"ball_map_from": "datasheet",
                   "pads_source": f"{doc} p.{', '.join(map(str, used))} ball list",
                   "source_pdf": (f"{doc}, {len(ctx['pages'])} pages; "
                                  f"{ctx['got'].get('final_url') or ctx['got']['url']} "
                                  f"sha256 {ctx['sha']}")}
        else:
            whys.append(f"datasheet: {pwhy}")
    else:
        whys.append(f"datasheet: {fail.get('status')}"
                    + (f" ({fail['why'][:120]})" if fail.get("why") else ""))
    if pinout is None and entry is not None:
        dest = store / "ballmaps" / name
        meta = dest.parent / f"{dest.name}.json"
        if not (dest.is_file() and meta.is_file()) or json.loads(
                meta.read_text(encoding="utf-8")).get("url") != entry["url"]:
            dest.unlink(missing_ok=True)
            got = ballmaps.fetch_file(entry["url"], dest)
            meta.parent.mkdir(parents=True, exist_ok=True)
            meta.write_text(json.dumps(got, indent=1), encoding="utf-8")
        got = json.loads(meta.read_text(encoding="utf-8"))
        if got.get("status") != "fetched":
            whys.append(f"maker's file {got.get('status')}: "
                        f"{str(got.get('error'))[:160]}")
        else:
            data = dest.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            pinout, fwhy = ballmaps.from_file(data, entry, [mpn])
            if pinout:
                doc = f"{entry['brand']} {entry.get('note') or 'pinout file'}"
                src = {"ball_map_from": "reference/ball_map_urls.yaml",
                       "pads_source": f"{doc} ({entry['format']}"
                                      + (f", column {entry['column']}"
                                         if entry.get("column") else "") + ")",
                       "source_pdf": f"{doc}; {got.get('final_url') or got['url']} "
                                     f"sha256 {sha}"}
            else:
                whys.append(f"maker's file: {fwhy}")
    elif pinout is None:
        whys.append(ewhy)
    if pinout is None:
        return {**rep, "mpn": mpn, "status": "no ball map",
                "why": "; ".join(whys)[:400]}
    # a fact for the sweep, not a gate: a ground ball the board leaves off
    # ground is the footprint's to answer for, not the map's
    rep["nets"] = [f"{b['ref']}: " + " ".join(amb.nets_agree(b, pinout, ""))
                   for b in on_boards]
    lcsc = hit.get("lcsc") or ""
    ext = {"mpn": mpn, **({"lcsc": lcsc} if lcsc else {}),
           "package": pkg, "pinout": pinout,
           "land_pattern": {"package": pkg, "pad_count": len(pinout),
                            "pin1": "A1", "pads_source": src["pads_source"]},
           "description": (f"ball map by land_batch.py from the "
                           f"{'datasheet text' if src['ball_map_from'] == 'datasheet' else 'maker pinout file'}"
                           f", checked by ballmaps.py: each ball once, a "
                           f"letter-row / number-column grid, {len(pinout)} balls"),
           "source_pdf": src["source_pdf"]}
    f = amb._write(out / "ext" / f"{name}.json", ext)
    ok, code = datasheet_extract.do_validate(argparse.Namespace(validate=str(f)))
    if code:
        f.unlink()
        return {**rep, "status": "schema", "why": json.dumps(ok)[:300]}
    return {**rep, "mpn": mpn, "lcsc": lcsc, "package": pkg, "status": "kept",
            "kept": "ball_map", "ball_map_from": src["ball_map_from"]}


# --- main ----------------------------------------------------------------------

def summarize(reps: list[dict]) -> dict:
    """report.json's summary: parts by status and refused parts by gate. A
    refused part with no gate (refused after its listing was found, or
    keyed by its LCSC code) gets `other:` and its status."""
    for r in reps:
        if r["status"] != "kept" and not r.get("gate"):
            r["gate"] = "other:" + re.sub(r"[^a-z0-9]+", "_", r["status"].lower()).strip("_")
    return {"status": dict(sorted(Counter(r["status"] for r in reps).items())),
            "gate": dict(sorted(Counter(r["gate"] for r in reps
                                        if r["status"] != "kept").items()))}


def land_discrete(key: str, on_boards: list[dict], store: Path) -> dict:
    """report.json's line for a discrete part: its listing's package and
    the discrete_lands row it names (status landed_discrete), or why not.
    An LCSC key takes that code's listing; an MPN or Value key takes every
    JLC listing whose MPN is exactly it, and lands only when all of them
    name one row (SS54 is sold as SMA, SMB and SMC: not landed)."""
    import discrete_lands
    from mpn_decode import norm
    rep: dict = {"key": key, "refs": sorted({p["ref"] for p in on_boards}),
                 "keyed_by": ("value" if all(amb.keyed_by_value(p) for p in on_boards)
                              else "lcsc" if not key.startswith("mpn:") else "mpn")}
    try:
        if key.startswith("mpn:"):
            hits = [h for h in amb.search_rows(key[4:], store)
                    if norm(h.get("mpn")) == norm(key[4:])]
        else:
            hit = amb.find_listing(key, store)
            hits = [hit] if hit else []
    except Exception as e:  # noqa: BLE001 - a lookup that fails is counted
        return {**rep, "status": "discrete: listing lookup failed",
                "why": f"{type(e).__name__}: {e}"[:200]}
    if not hits:
        return {**rep, "status": "discrete: no exact listing"}
    pkgs = sorted({(h.get("package") or "").strip() for h in hits})
    found = [discrete_lands.row((h.get("package") or "").strip(), h.get("category"))
             for h in hits]
    rows = {(r or {}).get("name") for r in found}
    rep.update({"packages": pkgs, "mpn": hits[0].get("mpn"),
                "lcsc": hits[0].get("lcsc") if len(hits) == 1 else None})
    if None in rows:
        return {**rep, "status": "discrete: package not in discrete_lands"}
    if len(rows) > 1:
        return {**rep, "status": "discrete: listings name several packages"}
    r = found[0]
    return {**rep, "status": "landed_discrete", "package": r["name"],
            "discrete_land": discrete_lands.land(r)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--round", type=int, metavar="N",
                   help="holdout round N (unsealed)")
    g.add_argument("--sealed", type=int, metavar="N",
                   help="sealed holdout round N (scorers only)")
    ap.add_argument("--cache")
    ap.add_argument("--sealed-cache", help="the holdout cache, for --round "
                    "and --sealed")
    ap.add_argument("--manifest", default=str(ec.MANIFEST))
    ap.add_argument("--limit", type=int, help="read at most N parts (a pilot)")
    a = ap.parse_args(argv)
    cache = ec.cache_root(a.cache)
    man = Path(a.manifest)
    ec.guard_training_cache(cache, ec.holdout_rounds(man))
    rnd = a.sealed if a.sealed is not None else a.round
    if rnd is not None:
        # every holdout round, sealed or not, lives in the holdout cache
        cache = ec.sealed_cache_root(a.sealed_cache, cache)
    boards = amb.set_boards(man, rnd, a.sealed is not None)
    if not boards:
        print("no boards in that set", file=sys.stderr)
        return 2
    why = ec.unfetched(cache, boards, a.sealed)
    if why:
        print(why, file=sys.stderr)
        return 2
    label = f"round-{rnd}" if rnd else "training"
    out = cache / "land" / label
    store = cache / "abs-max" / label
    discretes: dict[str, list[dict]] = {}
    parts, skipped = wanted_parts(boards, cache, out / "work", discretes)
    for k in set(discretes) & set(parts):
        del discretes[k]        # an IC's key: the IC path reads it
        skipped["discrete: key is an IC's"] += 1
    todo = sorted(parts)[:a.limit] if a.limit else sorted(parts)
    with ThreadPoolExecutor(WORKERS) as pool:
        reps = list(pool.map(lambda c: read_part(c, parts[c], out, store), todo))
        dreps = list(pool.map(lambda c: land_discrete(c, discretes[c], store),
                              sorted(discretes)))
    dsum = dict(sorted(Counter(r["status"] for r in dreps).items()))
    summary = summarize(reps)
    gates = summary["gate"]
    keep = {amb.ext_name(r["key"]) for r in reps if r["status"] == "kept"}
    names = {amb.ext_name(k) for k in todo}
    for f in (out / "ext").glob("*.json") if (out / "ext").is_dir() else ():
        if f.stem not in keep and f.stem in names:
            f.unlink()      # a part whose reading no longer passes
    amb._write(out / "report.json", {"model": READER_MODEL, "prompt": PROMPT_ID,
                                     "dpi": DPI, "skipped": dict(skipped),
                                     "summary": summary,
                                     "parts": reps,
                                     "discrete_summary": dsum,
                                     "discrete": dreps})
    st = Counter(r["status"] for r in reps)
    kept = Counter(r["kept"] for r in reps if r.get("kept"))
    print(f"boards {len(boards)}; ICs to read {len(parts)} (read {len(todo)}); "
          "left out: " + (", ".join(f"{k} {v}" for k, v in sorted(skipped.items()))
                          or "none"))
    print("parts: " + ", ".join(f"{k} {v}" for k, v in st.most_common()))
    print("refused by gate: " + (", ".join(f"{k} {v}" for k, v in sorted(gates.items()))
                                 or "none"))
    print(f"kept with pad places {kept['pads']}, with direction only "
          f"{kept['ccw_top']}; pages saying both views "
          f"{sum(r.get('pages_with_both_views', 0) for r in reps)}")
    src = Counter(r["ball_map_from"] for r in reps if r.get("kept") == "ball_map")
    print(f"ball grids {sum(1 for r in reps if r.get('ball_grid'))}: ball map "
          f"kept {kept['ball_map']} (" + (", ".join(
              f"from {k} {v}" for k, v in sorted(src.items())) or "none") + ")")
    print(f"discrete parts {len(dreps)}: " + (", ".join(
        f"{k} {v}" for k, v in dsum.items()) or "none"))
    print(f"written: {out}/ext (per part: {out}/report.json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
