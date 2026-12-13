"""land_batch - a set's ICs' pad numbering read from their datasheets' pin
drawings, kept only where the PDF bears it out, for fp_verify's board mode
(#1288).

No network, no renderer and no model: the listing, the fetch, the PDF text,
the page images and the reader are stand-ins, so what is tested is the
deterministic part - which readings are kept, the record fp_verify reads
(the planted fault it then catches and its quiet twin), and that
errata_corpus hands the set's folder to fp_verify.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import datasheet_extract  # noqa: E402
import errata_corpus as ec  # noqa: E402
import fp_verify  # noqa: E402
import land_batch as lb  # noqa: E402

FP_BOARD = ROOT / "tests" / "fixtures" / "fp_board"
GOLDEN = ROOT / "tests" / "golden"

SO8_NAMES = ["OUT1", "IN1-", "IN1+", "GND", "IN2+", "IN2-", "OUT2", "VCC"]
SO8_TYPES = ["output", "input", "input", "ground", "input", "input",
             "output", "power_in"]
SO8_PAGES = [
    {"page": 0, "text": "SO8X dual comparator\nPin Configuration\n"
                        "SOIC-8 (TOP VIEW)\n" + "  ".join(
                            f"{i + 1} {n}" for i, n in enumerate(SO8_NAMES))},
    {"page": 1, "text": "Electrical Characteristics\nVCC 2.7 to 5.5 V"},
    {"page": 2, "text": "Package Outline Dimensions SOIC-8\n"
                        "e 1.27 BSC\nRecommended land pattern: rows 3.85 "
                        "apart, pad 1.55 x 0.6"},
]
SO8_PINOUT = [{"pin": str(i + 1), "name": n, "type": t, "page": 1}
              for i, (n, t) in enumerate(zip(SO8_NAMES, SO8_TYPES))]


def so8_reading(**kw):
    r = {"package_found": True, "sure": True, "view": "top", "view_page": 1,
         "view_quote": "SOIC-8 (TOP VIEW)",
         "sides": {"left": ["1", "2", "3", "4"], "bottom": [],
                   "right": ["5", "6", "7", "8"], "top": []},
         "pinout": SO8_PINOUT, "pitch_mm": 1.27,
         "span_mm": {"x": 3.85, "y": None}, "dims_page": 3,
         "dims_quote": "e 1.27 BSC; rows 3.85 apart"}
    r.update(kw)
    return r


def _sent(pages):
    views, dims, _ = lb.pick_pages(pages)
    return {i + 1 for i in set(views) | set(dims)}


# ------------------------------------------------------------- the checks

def test_pages_sent_are_the_pin_drawing_and_the_package_drawing():
    assert lb.pick_pages(SO8_PAGES) == ([0], [2], 0)


def test_a_top_view_read_up_the_walk_is_kept_with_the_pads_places():
    r = so8_reading()
    order, why = lb.check_order(r, SO8_PAGES, _sent(SO8_PAGES))
    assert why == "" and order == {"view": "top", "page": 1, "n": 8}
    pads, why = lb.place_pads(r, SO8_PAGES, _sent(SO8_PAGES))
    want = json.loads((FP_BOARD / "parts" / "C999008.json").read_text())
    assert why == "" and pads == want["land_pattern"]["pads"]


def test_a_bottom_view_is_mirrored_to_the_same_top_view_places():
    pages = [dict(p) for p in SO8_PAGES]
    pages[0]["text"] = pages[0]["text"].replace("TOP VIEW", "BOTTOM VIEW")
    r = so8_reading(view="bottom", sides={
        "left": ["8", "7", "6", "5"], "bottom": [],
        "right": ["4", "3", "2", "1"], "top": []})
    order, why = lb.check_order(r, pages, _sent(pages))
    assert why == "" and order["view"] == "bottom"
    pads, _ = lb.place_pads(r, pages, _sent(pages))
    assert pads == lb.place_pads(so8_reading(), SO8_PAGES,
                                 _sent(SO8_PAGES))[0]


@pytest.mark.parametrize("kw, reason", [
    ({"sides": {"left": ["8", "7", "6", "5"], "bottom": [],
                "right": ["4", "3", "2", "1"], "top": []}},
     "do not run in order round a top view"),
    ({"view": "bottom"}, "does not say 'bottom view'"),
    ({"view_page": 2}, "page 2 was not sent"),
    ({"sure": False}, "not sure"),
    ({"package_found": False}, "found no drawing"),
    ({"sides": {"left": ["1", "2", "3", "4"], "bottom": [],
                "right": ["5", "6", "7", "9"], "top": []}}, "not 1..8"),
    ({"sides": {"left": ["1", "2", "3", "4"], "bottom": [],
                "right": ["5", "6", "7", "7"], "top": []}}, "each once"),
    ({"sides": {"left": ["1", "2", "3", "4"], "bottom": [],
                "right": ["5", "6", "7", "EP"], "top": []}}, "not a number"),
    ({"pinout": SO8_PINOUT[:7]}, "not the pinout's numbered pins"),
])
def test_a_numbering_the_pdf_does_not_bear_out_is_left_out(kw, reason):
    order, why = lb.check_order(so8_reading(**kw), SO8_PAGES,
                                _sent(SO8_PAGES))
    assert order is None and reason in why


@pytest.mark.parametrize("kw, reason", [
    ({"pitch_mm": 1.25}, "pitch 1.25 is not printed on page 3"),
    ({"span_mm": {"x": 3.9, "y": None}}, "span x 3.9 is not printed"),
    ({"span_mm": {"x": None, "y": None}}, "no span x given"),
    ({"pitch_mm": None}, "no pitch given"),
    ({"dims_page": 2}, "dimension page 2 was not sent"),
])
def test_unprinted_dimensions_leave_only_the_direction(kw, reason):
    pads, why = lb.place_pads(so8_reading(**kw), SO8_PAGES, _sent(SO8_PAGES))
    assert pads is None and reason in why


def test_pins_that_overrun_the_rows_across_them_leave_the_places_out():
    pages = [dict(p) for p in SO8_PAGES]
    pages[2]["text"] += "\nD 0.9"
    r = so8_reading(sides={"left": ["1", "2"], "bottom": ["3", "4"],
                           "right": ["5", "6"], "top": ["7", "8"]},
                    span_mm={"x": 3.85, "y": 0.9})
    pads, why = lb.place_pads(r, pages, _sent(pages))
    assert pads is None and "do not fit" in why


# ------------------------------------------------------------- one part

@pytest.fixture
def stand_ins(tmp_path, monkeypatch):
    lst = tmp_path / "listings"
    lst.mkdir()
    for code, mpn, pkg in (("C999008", "SO8X", "SOIC-8"),
                           ("C9900003", "LQFP48-CCW", "LQFP-48")):
        (lst / f"{code}.json").write_text(json.dumps({
            "lcsc": code, "mpn": mpn, "brand": "Acme", "package": pkg,
            "datasheet": f"https://example.com/{mpn}.pdf"}))
    monkeypatch.setattr(lb.amb.parts_enrich, "cache_dir", lambda: lst)
    pages = {"SO8X": SO8_PAGES}

    def fetch(url, dest, mpn=None, transport=None, domains=None):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(f"%PDF-1.4 {mpn}".encode())
        return {"url": url, "status": "fetched", "file": str(dest)}
    monkeypatch.setattr(datasheet_extract, "fetch_datasheet", fetch)
    monkeypatch.setattr(datasheet_extract, "extract_pdf_text",
                        lambda p: pages[p.read_bytes().decode().split()[-1]])
    monkeypatch.setattr(lb, "render", lambda pdf, pg, dest: [
        f"p-{i + 1:02d}.png" for i in pg])
    readings = {"SO8X": so8_reading()}
    calls = []

    def reader(prompt, cwd):
        calls.append(prompt)
        return readings[prompt.split("Part: ")[1].split()[0]]
    return tmp_path / "land", tmp_path / "abs-max", reader, calls, pages, readings


def _board_part(ref, n, lcsc):
    return {"ref": ref, "in_bom": True, "lcsc": lcsc, "mpn": "", "value": "",
            "pads": {str(i): f"N{i}" for i in range(1, n + 1)}, "fns": {},
            "nums": [str(i) for i in range(1, n + 1)]}


def _run_fp(tmp_path, pcb, parts):
    out = tmp_path / "fp.json"
    code = fp_verify.main(["--pcb", str(pcb), "--parts", str(parts),
                           "--out", str(out)])
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_planted_so8_record_catches_the_mirrored_copies_and_fits_the_rest(
        stand_ins, tmp_path):
    """The planted fault: fp_board's U9 and U10 carry SO8X's land numbered
    from its bottom view; the reading's record catches both. Its quiet
    twin: U7 and U8, the same part numbered from the top view, fit, judged
    by the record land_batch wrote."""
    out, store, reader, calls, _, _ = stand_ins
    rep = lb.read_part("C999008", [_board_part("U7", 8, "C999008")], out,
                       store, reader)
    assert rep["status"] == "kept" and rep["kept"] == "pads"
    assert "p-01.png, p-03.png" in calls[0] and "=== page 3 ===" in calls[0]
    ext = json.loads((out / "ext" / "C999008.json").read_text())
    land = ext["land_pattern"]
    assert land["pad_count"] == 8 and land["pitch_mm"] == 1.27
    assert land["pads_source"] == ("Acme SO8X datasheet p.1 top view; "
                                   "dimensions p.3")
    assert "https://example.com/SO8X.pdf" in ext["source_pdf"]
    _, code = datasheet_extract.do_validate(
        type("A", (), {"validate": str(out / "ext" / "C999008.json")}))
    assert code == 0
    # a second run reads the cached reading, not the reader
    assert lb.read_part("C999008", [_board_part("U7", 8, "C999008")], out,
                        store, reader)["status"] == "kept"
    assert len(calls) == 1

    code, fp = _run_fp(tmp_path, FP_BOARD / "placed.kicad_pcb", out / "ext")
    bad = {v["refs"][0]: v for v in fp["violations"]}
    assert {"U9", "U10"} <= set(bad)
    assert {bad[r]["hint"] for r in ("U9", "U10")} == {"bottom_view_numbering"}
    by = {p["ref"]: p for p in fp["parts"]}
    for ref in ("U7", "U8"):
        assert by[ref]["pad_numbering"]["fit"] is True and ref not in bad
    assert by["U7"]["record"].endswith("C999008.json")
    assert str(out / "ext") in by["U7"]["record"]


LQFP_PINOUT = [{"pin": str(n), "name": f"P{n}", "type": "passive", "page": 1}
               for n in range(1, 49)]
LQFP_PAGES = [
    {"page": 0, "text": "LQFP48-CCW\nPin Configuration (TOP VIEW)\n"
                        + " ".join(f"{n} P{n}" for n in range(1, 49))},
    {"page": 1, "text": "Package Outline LQFP-48 7x7 mm\nsee drawing"},
]


def test_direction_only_record_catches_the_golden_mutant_and_passes_its_twin(
        stand_ins, tmp_path):
    """The dimension page prints no pitch, so only the direction (ccw_top) is
    written: the golden mutant lqfp-numbered-clockwise is caught at U1, and
    its quiet twin, blinky2's own U1 under the same record, passes."""
    out, store, reader, _, pages, readings = stand_ins
    pages["LQFP48-CCW"] = LQFP_PAGES
    readings["LQFP48-CCW"] = {
        "package_found": True, "sure": True, "view": "top", "view_page": 1,
        "sides": {"left": [str(n) for n in range(1, 13)],
                  "bottom": [str(n) for n in range(13, 25)],
                  "right": [str(n) for n in range(25, 37)],
                  "top": [str(n) for n in range(37, 49)]},
        "pinout": LQFP_PINOUT, "pitch_mm": 0.5,
        "span_mm": {"x": 8.5, "y": 8.5}, "dims_page": 2}
    rep = lb.read_part("C9900003", [_board_part("U1", 48, "C9900003")], out,
                       store, reader)
    assert rep["status"] == "kept" and rep["kept"] == "ccw_top"
    assert "not printed on page 2" in rep["places_left_out"]
    land = json.loads((out / "ext" / "C9900003.json").read_text())["land_pattern"]
    assert land["numbering"] == "ccw_top" and "pads" not in land

    mut = GOLDEN / "mutants" / "lqfp-numbered-clockwise"
    code, fp = _run_fp(tmp_path, mut / "blinky2.kicad_pcb", out / "ext")
    [v] = fp["violations"]
    assert (v["kind"], v["refs"], v["hint"], v["pos"]) == (
        "pad_numbering", ["U1"], "bottom_view_numbering", [128.0, 118.0])

    text = (GOLDEN / "blinky2" / "blinky2.kicad_pcb").read_text(encoding="utf-8")
    sys.path.insert(0, str(GOLDEN / "mutations"))
    import lqfp_numbered_clockwise as m
    s, e = m.mutlib.footprint_block(text, "U1")
    twin = text[:s] + text[s:e].replace(
        "(at 128 118)", '(at 128 118)\n\t\t(property "LCSC" "C9900003" '
        '(at 0 0 0) (layer "F.Fab") (hide yes))', 1) + text[e:]
    (tmp_path / "twin.kicad_pcb").write_text(twin, encoding="utf-8")
    code, fp = _run_fp(tmp_path, tmp_path / "twin.kicad_pcb", out / "ext")
    assert code == 0 and fp["violations"] == []
    assert fp["judged"] == {"numbering": 1}


def test_a_reading_that_fails_writes_no_record(stand_ins):
    out, store, reader, _, _, readings = stand_ins
    readings["SO8X"] = so8_reading(view="bottom")
    rep = lb.read_part("C999008", [_board_part("U7", 8, "C999008")], out,
                       store, reader)
    assert rep["status"] == "numbering not confirmed"
    assert "does not say 'bottom view'" in rep["why"]
    assert not (out / "ext" / "C999008.json").exists()


def test_a_pinout_that_misses_the_board_writes_no_record(stand_ins):
    out, store, reader, _, _, _ = stand_ins
    rep = lb.read_part("C999008", [_board_part("U7", 9, "C999008")], out,
                       store, reader)
    assert rep["status"] == "pinout disagrees with a board"
    assert not (out / "ext").exists()


def test_a_datasheet_with_no_view_is_not_read(stand_ins):
    out, store, reader, calls, pages, _ = stand_ins
    pages["SO8X"] = [{"page": 0, "text": "SO8X Pin Description 1 OUT1"}]
    rep = lb.read_part("C999008", [_board_part("U7", 8, "C999008")], out,
                       store, reader)
    assert rep["status"] == "no top or bottom view in the text" and calls == []


def test_the_maker_table_supplies_the_datasheet_the_listing_lacks(
        stand_ins, tmp_path, monkeypatch):
    """As abs_max_batch (#815): reference/datasheet_urls.yaml's entry for
    the part gives the PDF when its listing names none, so both read one."""
    out, store, reader, calls, _, _ = stand_ins
    lst = lb.amb.parts_enrich.cache_dir()
    (lst / "C999008.json").write_text(json.dumps({
        "lcsc": "C999008", "mpn": "SO8X", "brand": "Acme",
        "package": "SOIC-8", "datasheet": ""}))
    board = [_board_part("U7", 8, "C999008")]
    assert lb.read_part("C999008", board, out, store, reader)["status"] == \
        "no listing with a datasheet URL"
    t = tmp_path / "datasheet_urls.yaml"
    t.write_text("version: 1\nparts:\n  - mpns: [so8x]\n"
                 "    brand: Maker Inc\n    package: SOIC-8 (D)\n"
                 "    url: https://maker.example.com/so8x.pdf\n")
    monkeypatch.setattr(lb.amb, "DATASHEET_URLS", t)
    rep = lb.read_part("C999008", board, out, store, reader)
    assert rep["status"] == "kept"
    assert rep["datasheet_from"] == "reference/datasheet_urls.yaml"
    assert "Maker Inc" in calls[0]
    ext = json.loads((out / "ext" / "C999008.json").read_text())
    assert "https://maker.example.com/so8x.pdf" in ext["source_pdf"]


def test_the_resolver_finds_the_datasheet_and_a_miss_is_named(
        stand_ins, monkeypatch):
    """abs_max_batch's resolver (dsresolve, PR 1401) serves this batch too:
    a by-maker URL is read and cited, and cached so a second run asks
    nobody; its twin, a part the resolver misses, is left out with the
    resolver's reason and nothing read."""
    import dsresolve
    out, store, reader, calls, _, _ = stand_ins
    lst = lb.amb.parts_enrich.cache_dir()
    for code, mpn in (("C999008", "SO8X"), ("C999010", "SO8Y")):
        (lst / f"{code}.json").write_text(json.dumps({
            "lcsc": code, "mpn": mpn, "brand": "", "package": "SOIC-8",
            "datasheet": ""}))
    url = "https://www.ti.com/lit/ds/symlink/so8x.pdf"
    asked = []

    def resolve(mpn, brand, dest):
        asked.append(mpn)
        if mpn != "SO8X":
            return {"maker": "Texas Instruments", "miss": "not found",
                    "tried": [{"url": "https://www.ti.com/so8y.pdf",
                               "kind": "absent", "why": "HTTP 404"}]}
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.4 SO8X")
        return {"maker": "Texas Instruments", "url": url,
                "via": "Texas Instruments URL pattern for SO8X",
                "got": {"url": url, "status": "fetched", "file": str(dest)},
                "tried": []}
    monkeypatch.setattr(dsresolve, "resolve", resolve)
    monkeypatch.setattr(datasheet_extract, "fetch_datasheet",
                        lambda *a, **k: pytest.fail("fetched again"))
    board = [_board_part("U7", 8, "C999008")]
    rep = lb.read_part("C999008", board, out, store, reader)
    assert rep["status"] == "kept", rep
    assert rep["datasheet_from"] == "Texas Instruments URL pattern for SO8X"
    assert "Texas Instruments" in calls[0]
    ext = json.loads((out / "ext" / "C999008.json").read_text())
    assert url in ext["source_pdf"]
    assert lb.read_part("C999008", board, out, store, reader)["status"] == "kept"

    rep = lb.read_part("C999010", [_board_part("U8", 8, "C999010")], out,
                       store, reader)
    assert rep["status"] == "no listing with a datasheet URL"
    assert rep["resolver"] == "not found" and "so8y.pdf" in rep["why"]
    assert asked == ["SO8X", "SO8Y"] and len(calls) == 1

    # #1480: a miss because the maker's site stalled is not judged, not
    # "no listing with a datasheet URL"
    (lst / "C999011.json").write_text(json.dumps({
        "lcsc": "C999011", "mpn": "SO8Z", "brand": "", "package": "SOIC-8",
        "datasheet": ""}))
    monkeypatch.setattr(dsresolve, "resolve", lambda mpn, brand, dest: {
        "maker": "Texas Instruments", "miss": "stalled",
        "tried": [{"url": "https://www.ti.com/so8z.pdf", "kind": "stalled",
                   "why": "twice, 15 s apart: transport failure"}]})
    rep = lb.read_part("C999011", [_board_part("U9", 8, "C999011")], out,
                       store, reader)
    assert rep["status"] == "datasheet site stalled, not judged", rep
    assert rep["resolver"] == "stalled" and len(calls) == 1


# ------------------------------------------------- parts keyed by Value

def _by_value(ref, value):
    return {**_board_part(ref, 8, ""), "value": value}


def _value_rows(store, value, rows):
    """The JLC search's rows for the Value, as value_listing caches them."""
    f = store / "listings" / "value-hits" / f"{value}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rows))


SO8X_ROW = {"lcsc": "C999008", "mpn": "SO8X", "brand": "Acme",
            "package": "SOIC-8", "datasheet": "https://example.com/SO8X.pdf"}


def test_a_part_keyed_by_its_value_is_read_and_found_by_it(stand_ins, tmp_path):
    """#1406 planted fault and quiet twin: a part with only its Value, named
    by one JLC listing, is read; fp_verify finds that record by the Value
    and catches U9 and U10 numbered from the bottom view, while U7, placed
    right, fits."""
    out, store, reader, calls, _, _ = stand_ins
    _value_rows(store, "SO8X", [SO8X_ROW, {**SO8X_ROW, "lcsc": "C999009"}])
    rep = lb.read_part("mpn:SO8X", [_by_value("U7", "SO8X")], out, store, reader)
    assert rep["status"] == "kept" and rep["keyed_by"] == "value"
    assert rep["lcsc"] == "C999008"
    assert (out / "ext" / "SO8X.json").is_file()

    text = (FP_BOARD / "placed.kicad_pcb").read_text(encoding="utf-8")
    text = text.replace('(property "LCSC" "C999008"', '(property "Note" "x"')
    head, *fps = text.split("\n\t(footprint ")
    fps = [fp.replace('(property "Value" ""', '(property "Value" "SO8X"')
           if '(property "Note" "x"' in fp else fp for fp in fps]
    pcb = tmp_path / "v.kicad_pcb"
    pcb.write_text("\n\t(footprint ".join([head, *fps]), encoding="utf-8")
    code, fp = _run_fp(tmp_path, pcb, out / "ext")
    by = {p["ref"]: p for p in fp["parts"]}
    bad = {v["refs"][0]: v["hint"] for v in fp["violations"]}
    assert code == 1
    assert bad["U9"] == bad["U10"] == "bottom_view_numbering"
    assert by["U7"]["pad_numbering"]["fit"] is True and "U7" not in bad
    assert by["U9"]["found_by"] == "value"
    assert by["U9"]["record"].endswith("SO8X.json")


def test_a_value_no_one_source_names_is_left_out(stand_ins, tmp_path,
                                                 monkeypatch):
    """#1406: no exact listing, listings in two packages, or two maker-table
    entries: left out with the reason, nothing read. One maker-table entry
    is enough on its own."""
    out, store, reader, calls, _, _ = stand_ins
    t = tmp_path / "datasheet_urls.yaml"
    t.write_text("version: 1\nparts: []\n")
    monkeypatch.setattr(lb.amb, "DATASHEET_URLS", t)
    board = [_by_value("U7", "SO8X")]

    _value_rows(store, "SO8X", [])
    rep = lb.read_part("mpn:SO8X", board, out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert "no JLC listing" in rep["why"]

    _value_rows(store, "SO8X", [SO8X_ROW, {**SO8X_ROW, "lcsc": "C999009",
                                           "package": "SOP-8"}])
    rep = lb.read_part("mpn:SO8X", board, out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert "under 2 package names" in rep["why"]

    entry = ("  - mpns: [SO8X]\n    brand: Maker Inc\n    package: SOIC-8\n"
             "    url: https://maker.example.com/{}.pdf\n")
    t.write_text("version: 1\nparts:\n" + entry.format("a") + entry.format("b"))
    rep = lb.read_part("mpn:SO8X", board, out, store, reader)
    assert "names it in 2 entries" in rep["why"]
    assert calls == [] and not (out / "ext" / "SO8X.json").exists()

    t.write_text("version: 1\nparts:\n" + entry.format("a"))
    rep = lb.read_part("mpn:SO8X", board, out, store, reader)
    assert rep["status"] == "kept"
    assert rep["datasheet_from"] == "reference/datasheet_urls.yaml"


SO8_FP = "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
QFN16_ROW = {**SO8X_ROW, "lcsc": "C11", "package": "QFN-16(3x3)"}


def _on(fp, ref="U7"):
    return {**_by_value(ref, "SO8X"), "footprint": fp}


@pytest.fixture
def no_table(tmp_path, monkeypatch):
    t = tmp_path / "datasheet_urls.yaml"
    t.write_text("version: 1\nparts: []\n")
    monkeypatch.setattr(lb.amb, "DATASHEET_URLS", t)


def test_a_value_in_several_packages_takes_the_one_its_footprint_fits(
        stand_ins, no_table):
    """#1444 planted case: SO8X listed as a QFN-16 (the lower LCSC code) and
    an SOIC-8, on an SOIC-8 footprint: the SOIC-8 listing is read, and the
    report says the footprint chose it."""
    out, store, reader, calls, _, _ = stand_ins
    _value_rows(store, "SO8X", [QFN16_ROW, SO8X_ROW])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP), _on(SO8_FP, "U8")], out,
                       store, reader)
    assert rep["status"] == "kept" and rep["lcsc"] == "C999008"
    assert rep["package"] == "SOIC-8"
    assert rep["package_from"].startswith("SOIC-8, of 2 packages")
    assert "SOIC-8" in calls[0] and "QFN-16" not in calls[0]


def test_one_package_under_two_spellings_is_one_package(stand_ins, no_table):
    """#1444: SOIC-8 and SOP-8 are one package to lib/pkgname, so a Value
    listed under both is read on a footprint that fits it."""
    out, store, reader, _, _, _ = stand_ins
    _value_rows(store, "SO8X", [SO8X_ROW, {**SO8X_ROW, "lcsc": "C999009",
                                           "package": "SOP-8"}])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "kept" and rep["lcsc"] == "C999008"
    assert rep["package_from"] == ("SOIC-8, its one package, listed under 2 "
                                   "names, the one its footprint fits")


@pytest.mark.parametrize("rows, foots, why", [
    # the footprint fits neither package
    ([QFN16_ROW, SO8X_ROW], ["Package_DFN_QFN:QFN-20-1EP_4x4mm_P0.5mm"],
     "fits none of them (QFN-16(3x3), SOIC-8)"),
    # two boards on footprints of the two packages: none fits both
    ([QFN16_ROW, SO8X_ROW], [SO8_FP, "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm"],
     "fits none of them"),
    # a 150 mil and a 208 mil SOIC-8 on an SOIC-8 footprint that says no width
    ([SO8X_ROW, {**SO8X_ROW, "lcsc": "C12", "package": "SOIC-8-208mil"}],
     ["SOIC-8"], "fits more than one (SOIC-8, SOIC-8-208mil)"),
    # a footprint name pkgname can't read
    ([QFN16_ROW, SO8X_ROW], ["MyLib:U_THING"], "footprint MyLib:U_THING is not read"),
    # a package name pkgname can't read
    ([SO8X_ROW, {**SO8X_ROW, "lcsc": "C12", "package": "WEIRD-PKG"}], [SO8_FP],
     "the package WEIRD-PKG is not read"),
])
def test_a_footprint_that_does_not_settle_the_package_leaves_it_out(
        stand_ins, no_table, rows, foots, why):
    """#1444 quiet twins: no single package fits every footprint, or a name
    is not read: left out, nothing read, the packages named."""
    out, store, reader, calls, _, _ = stand_ins
    _value_rows(store, "SO8X", rows)
    rep = lb.read_part("mpn:SO8X", [_on(f, f"U{i}") for i, f in enumerate(foots)],
                       out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert "under 2 package names" in rep["why"] and why in rep["why"]
    assert calls == [] and not (out / "ext" / "SO8X.json").exists()


def test_a_chip_led_lands_by_its_category(monkeypatch, tmp_path):
    """An 0603 listed as an LED lands on the LED row, its maker's span and
    cathode mark with it; an 0603 TVS diode (same package name, another
    category) is not landed on it."""
    _rows(monkeypatch, [{"lcsc": "C2", "mpn": "LTST-C191KRKT", "package": "0603",
                         "category": "LED Indication - Discrete"}])
    rep = lb.land_discrete("C2", [_disc("LED1", n=2, lcsc="C2")], tmp_path)
    assert rep["status"] == "landed_discrete" and rep["package"] == "LED 0603 (1608)"
    land = rep["discrete_land"]
    assert land["span_mm"] == 1.65 and land["polarity"] == "cathode"
    _rows(monkeypatch, [{"lcsc": "C3", "mpn": "ESD9B5V", "package": "0603",
                         "category": "ESD and Surge Protection (TVS/ESD)"}])
    rep = lb.land_discrete("C3", [_disc("D1", n=2, lcsc="C3")], tmp_path)
    assert rep["status"] == "discrete: package not in discrete_lands"


@pytest.mark.parametrize("rows, why", [
    ([{**SO8X_ROW, "mpn": "SO8X-TR", "lcsc": "C77"},
      {**SO8X_ROW, "mpn": "SO8X-TR-LONG", "lcsc": "C78"},
      {**SO8X_ROW, "mpn": "SO1Y", "lcsc": "C5"}],
     "no JLC listing has exactly that MPN; nearest: SO8X-TR (C77, SOIC-8)"),
    ([{**SO8X_ROW, "mpn": "ZZTOP", "lcsc": "C5"}],
     "no JLC listing has exactly that MPN, nor one near it"),
    ([], "no JLC listing has exactly that MPN, nor one near it"),
])
def test_no_exact_listing_names_the_nearest_and_reads_nothing(
        stand_ins, no_table, rows, why):
    """#1444: no exact listing: the reason names the nearest MPN the search
    found (sharing at least half the Value's start), and nothing is read,
    so the part's numbering stays not_judged."""
    out, store, reader, calls, _, _ = stand_ins
    _value_rows(store, "SO8X", rows)
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert rep["why"] == why
    assert calls == [] and not (out / "ext" / "SO8X.json").exists()


@pytest.mark.parametrize("value, mpn, brand, code", [
    # #1471 quiet twins: the Value plus its maker's packing code alone
    ("LPS25HB", "LPS25HBTR", "STMicroelectronics", "TR"),
    ("SN74LV1T34DBV", "SN74LV1T34DBVR", "Texas Instruments", "R"),
    ("TLV320AIC3104IRHB", "TLV320AIC3104IRHBT", "Texas Instruments", "T"),
    ("74LVC1G3157GW", "74LVC1G3157GW,125", "Nexperia", ",125"),
    ("74LVC1G3157DW", "74LVC1G3157DW-7", "Diodes Incorporated", "-7"),
    ("ISL29035IROZ", "ISL29035IROZ-T7", "RENESAS", "-T7"),
    ("AD8605ART", "AD8605ART-REEL7", "Analog Devices", "-REEL7"),
    # planted faults: a package, grade or other code, a code under another
    # brand, a TI R not after a TI package code: a near miss, not taken
    ("PCM5102A", "PCM5102APW", "Texas Instruments", ""),
    ("PCM5102A", "PCM5102APWR", "Texas Instruments", ""),
    ("W25Q128JVS", "W25Q128JVSIQ", "Winbond Elec", ""),
    ("LPS25HB", "LPS25HBTR", "TECH PUBLIC", ""),
    ("SN74LV1T34DBV", "SN74LV1T34DBVR-TP", "TECH PUBLIC", ""),
    ("SN74LV1T34DBV", "SN74LV1T34DBVRG4", "Texas Instruments", ""),
    ("TPS7A20", "TPS7A20R", "Texas Instruments", ""),
    ("ISL29035", "ISL29035IROZ-T7", "RENESAS", ""),
    ("LPS25HB", "LPS25HB", "STMicroelectronics", ""),
    # #1481 quiet twins: an Espressif module and its flash/PSRAM fit code
    ("ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1-N8", "Espressif Systems", "-N8"),
    ("ESP32-S3-WROOM-1U", "ESP32-S3-WROOM-1U-N16R8", "Espressif Systems", "-N16R8"),
    ("ESP32-C3-WROOM-02", "ESP32-C3-WROOM-02-H4", "Espressif Systems", "-H4"),
    # planted faults: the antenna variant U (another module size), a fit
    # code under JLC's own brand, a code off the list, a chip not a module
    ("ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1U-N8", "Espressif Systems", ""),
    ("ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1-N8", "JLCPCB Assembly", ""),
    ("ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1-MCN4", "Espressif Systems", ""),
    ("ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1R16N8", "Espressif Systems", ""),
    ("ESP32-S3", "ESP32-S3-N8", "Espressif Systems", ""),
])
def test_only_a_makers_packing_code_is_the_same_part(value, mpn, brand, code):
    assert lb.packing_suffix(value, {"mpn": mpn, "brand": brand}) == code


def test_a_value_listed_only_on_a_reel_is_read(stand_ins, no_table):
    """#1471 quiet twin: SO8X listed only as SO8XTR by ST, the maker whose
    tape-and-reel code TR is: read as SO8X, the report naming the listing.
    Planted fault: the same row under another brand stays a near miss."""
    out, store, reader, calls, _, _ = stand_ins
    reel = {**SO8X_ROW, "mpn": "SO8XTR", "brand": "STMicroelectronics"}
    _value_rows(store, "SO8X", [{**reel, "brand": "Acme"}])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert rep["why"].startswith("no JLC listing has exactly that MPN; nearest: SO8XTR")
    assert calls == []

    _value_rows(store, "SO8X", [reel])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "kept" and rep["lcsc"] == "C999008"
    assert rep["mpn"] == "SO8X"
    assert rep["listing_from"] == ("SO8XTR: the Value with STMicroelectronics's "
                                   "packing code TR")
    assert (out / "ext" / "SO8X.json").is_file()


def test_a_module_listed_only_with_its_fit_code_is_read(stand_ins, no_table):
    """#1481 quiet twin: an Espressif module listed only with a flash-size
    fit code (-N8) is read as its Value, the report naming the listing.
    Planted fault: the antenna variant -1U-N8, a module of another size,
    stays a near miss for a -1 Value."""
    out, store, reader, calls, pages, readings = stand_ins
    value = "ESP32-S3-WROOM-1"
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    row = {**SO8X_ROW, "brand": "Espressif Systems"}
    _value_rows(store, value, [{**row, "mpn": value + "U-N8"}])
    rep = lb.read_part("mpn:" + value, [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert calls == []

    _value_rows(store, value, [{**row, "mpn": value + "-N8"}])
    rep = lb.read_part("mpn:" + value, [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "kept" and rep["mpn"] == value
    assert rep["listing_from"] == (f"{value}-N8: the Value with Espressif "
                                   "Systems's module fit code -N8")


@pytest.mark.parametrize("value, mpn, brand, code", [
    # #1536 quiet twins: the Value plus its maker's grade code alone
    ("EPM1270T144", "EPM1270T144C5N", "Intel/Altera", "C5N"),
    ("EPM1270T144", "EPM1270T144I5", "Intel/Altera", "I5"),
    ("EPM240T100", "EPM240T100C3", "Altera", "C3"),
    ("W25Q128JVS", "W25Q128JVSIQ", "Winbond Elec", "IQ"),
    ("W25Q128JVS", "W25Q128JVSIM", "Winbond Elec", "IM"),
    # planted faults: under JLC's own brand or another maker's, a code off
    # the maker's ordering table (ES, A, N, TR after it, -3), a package code
    # (the Value names no package), an evaluation board, another family
    ("W25Q128JVS", "W25Q128JVSIQ", "JLCPCB Assembly", ""),
    ("W25Q128JVS", "W25Q128JVSQ", "JLCPCB Assembly", ""),
    ("W25Q128JVS", "W25Q128JVSIQ", "TECH PUBLIC", ""),
    ("W25Q128JVS", "W25Q128JVSIN", "Winbond Elec", ""),
    ("W25Q128JVS", "W25Q128JVSIQTR", "Winbond Elec", ""),
    ("W25Q128JV", "W25Q128JVSIQ", "Winbond Elec", ""),
    ("EPM1270T144", "EPM1270T144C5ES", "Intel/Altera", ""),
    ("EPM1270T144", "EPM1270T144A5N", "Intel/Altera", ""),
    ("EPM1270T144", "EPM1270T144C5N-3", "Intel/Altera", ""),
    ("EPM1270", "EPM1270T144C5N", "Intel/Altera", ""),
    ("TLV320AIC3104", "TLV320AIC3104EVM", "Texas Instruments", ""),
    ("PCM5102A", "PCM5102APW", "Texas Instruments", ""),
    ("Si7021", "SI7021-A20-GM", "Silicon Labs", ""),
    ("W25Q64JVS", "W25Q64JVSIQ", "Winbond Elec", ""),
])
def test_only_a_makers_grade_code_is_a_near_listing(value, mpn, brand, code):
    assert lb.near_suffix(value, {"mpn": mpn, "brand": brand}) == code


W25_FP = "Package_SO:SOIC-8_5.23x5.23mm_P1.27mm"
W25_ROW = {"lcsc": "C97521", "mpn": "W25Q128JVSIQ", "brand": "Winbond Elec",
           "package": "SOIC-8-208mil", "datasheet": "https://example.com/W25.pdf"}


def test_pads_come_from_a_grade_listing_in_the_footprints_package(
        stand_ins, no_table):
    """#1536. Planted fault: W25Q128JVS listed only by its maker with a
    grade code, but in WSON-8 (and as JLC's own W25Q128JVSQ) on an SOIC-8
    208 mil footprint: a near listing in another package is not read, the
    part stays a near miss. Quiet twin: the same grade listing in SOIC-8
    208 mil is read as the Value, marked 'pads from nearest listing'."""
    out, store, reader, calls, pages, readings = stand_ins
    value = "W25Q128JVS"
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    jlc = {**W25_ROW, "mpn": "W25Q128JVSQ", "brand": "JLCPCB Assembly",
           "lcsc": "C9900018990", "package": "WSON8", "datasheet": ""}
    _value_rows(store, value, [jlc, {**W25_ROW, "package": "WSON-8(6x5)"}])
    rep = lb.read_part("mpn:" + value, [_on(W25_FP)], out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert rep["why"].startswith("no JLC listing has exactly that MPN; nearest:")
    assert "1 near listing by grade, and its footprint fits none" in rep["why"]
    assert calls == [] and not (out / "ext" / f"{value}.json").exists()

    _value_rows(store, value, [jlc, {**W25_ROW, "lcsc": "C113767"}, W25_ROW])
    rep = lb.read_part("mpn:" + value, [_on(W25_FP), _on(W25_FP, "U8")],
                       out, store, reader)
    assert rep["status"] == "kept" and rep["mpn"] == value
    assert rep["lcsc"] == "C97521"
    assert rep["listing_from"] == ("pads from nearest listing W25Q128JVSIQ "
                                   "(C97521): the Value with Winbond Elec's "
                                   "grade code IQ")
    assert rep["package_from"].startswith("SOIC-8-208mil, its one package")
    assert (out / "ext" / f"{value}.json").is_file()


def test_a_grade_listing_waits_behind_any_exact_or_reel_listing(
        stand_ins, no_table):
    """#1536 quiet twin: an exact listing, even with no datasheet, goes to
    the resolver as before; a grade listing beside it is not taken."""
    out, store, reader, calls, _, _ = stand_ins
    value = "W25Q128JVS"
    _value_rows(store, value, [{**W25_ROW, "mpn": value, "lcsc": "C5",
                                "datasheet": ""}, W25_ROW])
    hit, why = lb.value_listing(value, store, footprints=[(W25_FP, 8)])
    assert hit["mpn"] == value and hit["lcsc"] == "C5" and why == ""


def test_a_part_listed_only_as_a_dev_board_is_left_out(
        stand_ins, no_table, monkeypatch):
    """#1521 planted fault: a Value whose one exact JLC row is under
    Development Boards & Kits (ABX00027) is left out as abs_max_batch
    leaves it, the resolver not asked, nothing read. Quiet twin: the same
    MPN with a chip's row beside the board's goes on to the resolver."""
    import dsresolve
    out, store, reader, calls, _, _ = stand_ins
    asked = []

    def resolve(mpn, brand, dest):
        asked.append(mpn)
        return {"maker": "Acme", "miss": "not found", "tried": []}
    monkeypatch.setattr(dsresolve, "resolve", resolve)
    board = {**SO8X_ROW, "datasheet": "", "brand": "Arduino",
             "category": "Development Boards & Kits"}
    _value_rows(store, "SO8X", [board])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "left out: a board"
    assert rep["why"] == ("its JLC listing (C999008, Arduino) is under "
                          "Development Boards & Kits")
    assert asked == [] and calls == []

    chip = {**board, "lcsc": "C999009", "category": "Microcontrollers"}
    _value_rows(store, "SO8X", [board, chip])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] != "left out: a board" and asked == ["SO8X"]


def test_a_modules_own_listing_wins_over_its_fit_code(
        stand_ins, no_table, monkeypatch):
    """#1481: a module listed as itself with no datasheet and with a fit
    code (-N4) that names one: the module's own row goes to the resolver
    for the maker's datasheet, the fit-code row is not taken (its PDF may
    be a scan, ESP32-C3-WROOM-02's C2934560). Twin: with no row of its own
    the fit-code row is read."""
    import dsresolve
    out, store, reader, calls, pages, readings = stand_ins
    value = "ESP32-C3-WROOM-02"
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    url = "https://maker.example.com/esp.pdf"

    def resolve(mpn, brand, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(f"%PDF-1.4 {value}".encode())
        return {"maker": "Espressif", "url": url, "via": "Espressif URL pattern",
                "got": {"url": url, "status": "fetched", "file": str(dest)},
                "tried": []}
    monkeypatch.setattr(dsresolve, "resolve", resolve)
    own = {**SO8X_ROW, "mpn": value, "lcsc": "C9900152434", "datasheet": "",
           "brand": "JLCPCB Assembly"}
    fit = {**SO8X_ROW, "mpn": value + "-N4", "brand": "Espressif Systems"}
    _value_rows(store, value, [fit, own])
    rep = lb.read_part("mpn:" + value, [_on(SO8_FP)], out, store, reader)
    assert rep["lcsc"] == "C9900152434" and "listing_from" not in rep, rep
    assert rep["datasheet_from"] == "Espressif URL pattern"

    _value_rows(store, value, [fit])
    rep = lb.read_part("mpn:" + value, [_on(SO8_FP)], out, store, reader)
    assert rep["lcsc"] == SO8X_ROW["lcsc"]
    assert rep["listing_from"].endswith("module fit code -N4")


def test_an_exact_listing_with_no_datasheet_goes_to_the_resolver(
        stand_ins, no_table, monkeypatch):
    """#1471: an exact listing that names no datasheet is no longer left out
    as no listing: the resolver looks the Value up, a JLCPCB Assembly
    listing's brand dropped so the MPN's family names the maker. Its twin,
    a miss, is left out with the resolver's reason."""
    import dsresolve
    out, store, reader, calls, _, _ = stand_ins
    asked = []
    url = "https://maker.example.com/so8x.pdf"

    def resolve(mpn, brand, dest):
        asked.append((mpn, brand))
        if brand:
            return {"maker": None, "miss": "maker not known", "tried": []}
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.4 SO8X")
        return {"maker": "Maker", "url": url, "via": "Maker URL pattern for SO8X",
                "got": {"url": url, "status": "fetched", "file": str(dest)},
                "tried": []}
    monkeypatch.setattr(dsresolve, "resolve", resolve)
    _value_rows(store, "SO8X", [{**SO8X_ROW, "datasheet": "", "brand": "Acme"}])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "no listing with a datasheet URL"
    assert rep["resolver"] == "maker not known" and calls == []

    _value_rows(store, "SO8X", [{**SO8X_ROW, "datasheet": "",
                                 "brand": "JLCPCB Assembly"}])
    rep = lb.read_part("mpn:SO8X", [_on(SO8_FP)], out, store, reader)
    assert rep["status"] == "kept", rep
    assert rep["datasheet_from"] == "Maker URL pattern for SO8X"
    assert asked == [("SO8X", "Acme"), ("SO8X", "")]


def test_lqfn_is_a_no_lead_package():
    """#1471: RP2040 is listed as LQFN-56(7x7) and QFN-56-EP(7x7), one
    package, which its QFN-56 footprint fits."""
    rows = [{"lcsc": "C2040", "package": "LQFN-56(7x7)"},
            {"lcsc": "C2961140", "package": "QFN-56-EP(7x7)"}]
    kept, why = lb.by_footprint(
        rows, [("Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm", 56)])
    assert [r["lcsc"] for r in kept] == ["C2040", "C2961140"]
    assert why == "its one package, listed under 2 names"


def test_a_part_with_an_mpn_somewhere_keeps_the_mpn_listing(stand_ins):
    """#1406: when any board gives the part an MPN, its listing is the MPN
    search's, as before; the Value's rule is not applied."""
    out, store, reader, _, _, _ = stand_ins
    f = store / "listings" / "mpn" / "SO8X.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(SO8X_ROW))
    _value_rows(store, "SO8X", [])     # would leave it out if consulted
    rep = lb.read_part("mpn:SO8X", [_by_value("U7", "SO8X"),
                                    {**_by_value("U8", ""), "mpn": "SO8X"}],
                       out, store, reader)
    assert rep["status"] == "kept" and "keyed_by" not in rep


# ------------------------------------------------- what fp_verify is given

def test_errata_corpus_passes_the_sets_folder_to_fp_verify(tmp_path):
    b = {"id": "lqplant", "commit": "0" * 40,
         "rev_a": {"name": "a", "pcb": "blinky2.kicad_pcb"},
         "rev_b": {"name": "b", "pcb": "blinky2.kicad_pcb"}, "defects": []}
    cache = tmp_path / "cache"
    repo = ec.repo_dir(cache, b)
    repo.mkdir(parents=True)
    mut = GOLDEN / "mutants" / "lqfp-numbered-clockwise"
    shutil.copy(mut / "blinky2.kicad_pcb", repo / "blinky2.kicad_pcb")
    assert ec.land_dir(cache, b) == cache / "land" / "training" / "ext"
    assert ec.land_dir(cache, {"swept": {"round": 3}}).parent.name == "round-3"
    empty = tmp_path / "constraints.json"
    empty.write_text("{}")
    assert "--parts" not in ec._fp_verify(b, "rev_a", repo, empty)
    ext = ec.land_dir(cache, b)
    ext.mkdir(parents=True)
    shutil.copy(mut / "parts" / "C9900003.json", ext / "C9900003.json")
    cmd = ec._fp_verify(b, "rev_a", repo, empty)
    assert cmd[cmd.index("--parts") + 1] == str(ext)
    hits = [v for v in ec.audit(cache, b, "rev_a", "fp_verify")
            if v.get("severity") == "error"]
    assert [v.get("refs") for v in hits] == [["U1"]]


# --- #1455: a ball-grid part's ball map into its record ----------------------

BGA_BALLS = [f"{r}{c}" for r in "ABCD" for c in range(1, 5)]
BGA_NAMES = {b: "GND" if b in ("A1", "D4") else f"IO_{b}" for b in BGA_BALLS}
BGA_ENTRY = {"match": ["BGAX-16*"], "brand": "Acme", "package": "caBGA-16",
             "url": "https://www.latticesemi.com/view_document?document_id=1",
             "format": "lattice_csv", "column": "CABGA16", "balls": 16,
             "note": "BGAX pinout file"}


def _bga_part(ref, value="BGAX-16C"):
    return {"ref": ref, "in_bom": True, "lcsc": "", "mpn": "", "value": value,
            "footprint": "Package_BGA:BGA-16_Layout4x4",
            "pads": {b: f"N_{b}" for b in BGA_BALLS}, "fns": {},
            "nums": list(BGA_BALLS)}


def _bga_csv(rows) -> bytes:
    return ("PAD,Pin/Ball Function,Bank,CABGA16\n" + "".join(
        f"{i},{n},0,{b}\n" for i, (b, n) in enumerate(rows))).encode()


@pytest.fixture
def bga_table(tmp_path, monkeypatch):
    """No JLC listing and no maker's datasheet for BGAX-16C; the ball-map
    table names it once; the maker's file comes from a stand-in fetch."""
    import yaml
    t = tmp_path / "ball_map_urls.yaml"
    t.write_text(yaml.safe_dump({"version": 1, "parts": [BGA_ENTRY]}))
    monkeypatch.setattr(lb.ballmaps, "TABLE", t)
    d = tmp_path / "datasheet_urls.yaml"
    d.write_text("version: 1\nparts: []\n")
    monkeypatch.setattr(lb.amb, "DATASHEET_URLS", d)
    files = {"body": _bga_csv([(b, BGA_NAMES[b]) for b in BGA_BALLS])}
    fetched = []

    def fetch(url, dest, transport=None, domains=None):
        fetched.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(files["body"])
        return {"url": url, "status": "fetched", "final_url": url,
                "file": str(dest)}
    monkeypatch.setattr(lb.ballmaps, "fetch_file", fetch)
    return t, files, fetched


def _bga_mod(tmp_path, swap=None) -> Path:
    pads = {b: ((int(b[1:]) - 1) * 1.0, "ABCD".index(b[0]) * 1.0)
            for b in BGA_BALLS}
    if swap:
        a, b = swap
        pads[a], pads[b] = pads[b], pads[a]
    fp = tmp_path / ("bga-swap.kicad_mod" if swap else "bga.kicad_mod")
    fp.write_text('(footprint "bga" (layer "F.Cu")\n' + "\n".join(
        f'  (pad "{n}" smd circle (at {x:g} {y:g}) (size 0.4 0.4) '
        '(layers "F.Cu" "F.Paste" "F.Mask"))' for n, (x, y) in pads.items())
        + "\n)\n", encoding="utf-8")
    return fp


def _fp_one(tmp_path, fp, rec):
    out = tmp_path / "fp1.json"
    code = fp_verify.main(["--footprint", str(fp), "--datasheet-json", str(rec),
                           "--svg", str(tmp_path / "o.svg"), "--out", str(out)])
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_a_ball_grid_part_gets_the_makers_map_and_fp_verify_judges_it(
        stand_ins, bga_table, tmp_path):
    """#1455 planted fault and quiet twin: the datasheet gives no ball list,
    so the map comes from the maker's file the table names, checked and
    written as the record's pinout with ball names. fp_verify then catches
    a footprint with two balls swapped and passes the right one."""
    out, store, reader, calls, _, _ = stand_ins
    _, _, fetched = bga_table
    _value_rows(store, "BGAX-16C", [])
    rep = lb.read_part("mpn:BGAX-16C", [_bga_part("U1")], out, store, reader)
    assert rep["status"] == "kept" and rep["kept"] == "ball_map", rep
    assert rep["ball_map_from"] == "reference/ball_map_urls.yaml"
    assert not calls                       # no model reading for a ball map
    rec = out / "ext" / "BGAX-16C.json"
    ext = json.loads(rec.read_text())
    assert [p["pin"] for p in ext["pinout"]] == BGA_BALLS
    assert {p["pin"]: p["type"] for p in ext["pinout"]}["A1"] == "ground"
    assert ext["land_pattern"]["pad_count"] == 16
    assert ext["land_pattern"]["pin1"] == "A1"
    assert "sha256" in ext["source_pdf"]
    # a second run reads the cached file, not the maker's site
    assert lb.read_part("mpn:BGAX-16C", [_bga_part("U1")], out, store,
                        reader)["status"] == "kept"
    assert len(fetched) == 1

    code, fp = _fp_one(tmp_path, _bga_mod(tmp_path), rec)
    assert code == 0, fp["violations"]
    assert fp["coverage"]["ball_map"] == "judged"
    code, fp = _fp_one(tmp_path, _bga_mod(tmp_path, swap=("B2", "C3")), rec)
    assert code == 1
    off = [v for v in fp["violations"] if v.get("problem") == "ball_off_site"]
    assert off and set(off[0]["balls"]) == {"B2", "C3"}


def test_a_ball_list_in_the_datasheet_comes_first(stand_ins, bga_table):
    """The listing's datasheet prints the ball list: it is read from the
    text, and the maker's file is never fetched."""
    out, store, reader, calls, pages, _ = stand_ins
    _, _, fetched = bga_table
    _value_rows(store, "BGAX-16C", [{
        "lcsc": "C999016", "mpn": "BGAX-16C", "brand": "Acme",
        "package": "BGA-16", "datasheet": "https://example.com/BGAX-16C.pdf"}])
    pages["BGAX-16C"] = [
        {"page": 0, "text": "BGAX-16C\nElectrical characteristics"},
        {"page": 1, "text": "Ball Assignments\n" + "\n".join(
            f"{b} {BGA_NAMES[b]} I/O" for b in BGA_BALLS)}]
    rep = lb.read_part("mpn:BGAX-16C", [_bga_part("U1")], out, store, reader)
    assert rep["status"] == "kept" and rep["ball_map_from"] == "datasheet", rep
    assert not fetched and not calls
    ext = json.loads((out / "ext" / "BGAX-16C.json").read_text())
    assert len(ext["pinout"]) == 16 and ext["lcsc"] == "C999016"
    assert "p.2 ball list" in ext["land_pattern"]["pads_source"]


def test_no_readable_ball_map_leaves_the_part_out_with_the_reasons(
        stand_ins, bga_table, monkeypatch):
    """No entry names the part, or the maker's file is a ball short: no
    record, and the report says why at both sources."""
    out, store, reader, calls, _, _ = stand_ins
    _, files, fetched = bga_table
    _value_rows(store, "OTHER-16", [])
    rep = lb.read_part("mpn:OTHER-16", [_bga_part("U2", "OTHER-16")], out,
                       store, reader)
    assert rep["status"] == "no ball map" and rep["ball_grid"] is True
    assert "datasheet:" in rep["why"] and "no entry in" in rep["why"]
    assert not fetched and not (out / "ext" / "OTHER-16.json").exists()

    files["body"] = _bga_csv([(b, BGA_NAMES[b]) for b in BGA_BALLS[:-1]])
    _value_rows(store, "BGAX-16C", [])
    rep = lb.read_part("mpn:BGAX-16C", [_bga_part("U1")], out, store, reader)
    assert rep["status"] == "no ball map"
    assert "15 balls listed, the package has 16" in rep["why"]
    assert not (out / "ext" / "BGAX-16C.json").exists()


def test_a_usb_c_socket_is_not_routed_to_the_ball_map():
    """A1..A12, B1..B12 and S1 parse as three rows of balls; land_batch
    keeps them on the pad-numbering path. A 4 x 4 grid is a ball grid."""
    usb = [f"{r}{c}" for r in "AB" for c in (1, 4, 5, 6, 7, 8, 9, 12)] + ["S1"]
    part = {"pads": {n: "x" for n in usb}, "nums": usb}
    assert fp_verify._ball_names(usb) is not None
    assert lb.ball_grid([part]) is False
    assert lb.ball_grid([_bga_part("U1")]) is True
    assert lb.ball_grid([_board_part("U7", 8, "C999008")]) is False


# ------------------------------------------------- package codes (#1544)

def _two_rows(n1, n2, pitch, span, ep=False):
    """pad_xy for a two-row package: n1 pads down the left at x = -span/2,
    n2 up the right, centred, plus a centre pad when ep."""
    xy = {}
    for i in range(n1):
        xy[str(i + 1)] = (-span / 2, (i - (n1 - 1) / 2) * pitch)
    for i in range(n2):
        xy[str(n1 + i + 1)] = (span / 2, ((n2 - 1) / 2 - i) * pitch * (n1 - 1) / max(n2 - 1, 1)
                               if n2 != n1 else ((n2 - 1) / 2 - i) * pitch)
    if ep:
        xy[str(n1 + n2 + 1)] = (0.0, 0.0)
    return xy


SOT23_5 = ("Package_TO_SOT_SMD:SOT-23-5", _two_rows(3, 2, 0.95, 2.6))
SOIC14 = ("Package_SO:SOIC-14_3.9x8.7mm_P1.27mm", _two_rows(7, 7, 1.27, 5.4))
DIP14 = ("Package_DIP:DIP-14_W7.62mm", _two_rows(7, 7, 2.54, 7.62))
TI_ROW = {"lcsc": "C7", "mpn": "74AHCT1G125DBVTG4", "brand": "Texas Instruments",
          "package": "SOT-23-5", "datasheet": "https://example.com/ahct.pdf"}
HCU_ROW = {"lcsc": "C5", "mpn": "74HCU04D,653", "brand": "Nexperia",
           "package": "SOIC-14", "datasheet": "https://example.com/hcu.pdf"}


@pytest.mark.parametrize("value,mpn,brand,code", [
    ("74AHCT1G125", "74AHCT1G125DBVTG4", "Texas Instruments", "DBV"),
    ("74AHCT1G125", "74AHCT1G125DRLR", "Texas Instruments", "DRL"),
    ("74AHCT1G125", "74AHCT1G125DCKR", "Texas Instruments", None),  # no drawing
    ("74AHCT1G125", "74AHCT1G125DBVR", "TECH PUBLIC", None),         # not the maker
    ("74HCU04", "74HCU04D,653", "Nexperia", "D"),
    ("74HCU04", "74HCU04PW,118", "Nexperia", "PW"),
    ("74HCU04", "74HCU04DB,118", "Nexperia", None),
    ("Si7021", "SI7021-A20-GM1R", "Silicon Labs", None),             # filter cover
    ("Si7021", "SI7021-A20-GMR", "Silicon Labs", "GM"),
    ("Si7021", "SI7021-A10-GMR", "Silicon Labs", None),
    ("PCM5102A", "PCM5102APWR", "Texas Instruments", "PW"),
    ("SST39SF040", "SST39SF040-70-4C-PHE", "Microchip Tech", "P"),
    ("SST39SF040", "SST39SF040-70-4C-NHE", "Microchip Tech", None),
    ("TSL2561", "TSL2561T", "ams", "T"),
    ("TSL2561", "TSL2561FN", "ams", None),
    ("74HCU04", "74HCU04", "Nexperia", None),                        # nothing added
])
def test_only_a_makers_drawn_package_code_is_taken(value, mpn, brand, code):
    got = lb.code_suffix(value, {"mpn": mpn, "brand": brand})
    assert (got and got[0]) == code


def test_a_package_code_is_kept_only_where_its_drawing_fits_the_pads(no_table, tmp_path):
    """#1544. Planted fault: 74AHCT1G125 listed only by TI as DRL (the
    0.5 mm SOT-5X3) on a SOT-23-5 footprint is refused, and so is a DB
    listing against it (DB has no drawing here); DBVTG4 beside DRL is the
    one kept. Quiet twin: 74HCU04 listed as D,653 is kept on an SOIC-14
    footprint and refused on a DIP-14 one (2.54 mm, not SOT108-1's 1.27)."""
    store = tmp_path / "store"
    value = "74AHCT1G125"
    drl = {**TI_ROW, "lcsc": "C6", "mpn": "74AHCT1G125DRLR", "package": "SOT-553"}
    db = {**TI_ROW, "lcsc": "C4", "mpn": "74AHCT1G125DBR", "package": "SSOP-5"}
    _value_rows(store, value, [drl, db])
    hit, why = lb.value_listing(value, store, footprints=[("SOT-23-5", 5)],
                                lands=[SOT23_5])
    assert hit is None
    assert "package code DRL: SOT-23-5's pitch is 0.95 mm, SOT-5X3 (DRL0005A)'s 0.5" in why

    _value_rows(store, value, [drl, db, TI_ROW, {**TI_ROW, "lcsc": "C8"}])
    hit, why = lb.value_listing(value, store, footprints=[("SOT-23-5", 5)],
                                lands=[SOT23_5, SOT23_5])
    assert hit["mpn"] == "74AHCT1G125DBVTG4" and hit["lcsc"] == "C7"
    assert why == ("SOT-23-5, package code DBV -> SOT-23-5 (DBV0005A), "
                   "the one of 2 codes its pads fit")

    value = "74HCU04"
    _value_rows(store, value, [HCU_ROW])
    hit, why = lb.value_listing(value, store, footprints=[("SOIC-14", 14)],
                                lands=[SOIC14])
    assert hit["lcsc"] == "C5" and why.startswith("SOIC-14, package code D -> SO14")
    hit, why = lb.value_listing(value, store, footprints=[("DIP-14", 14)],
                                lands=[SOIC14, DIP14])
    assert hit is None and "DIP-14_W7.62mm's pitch is 2.54 mm" in why


def test_a_package_code_needs_the_pads_pins_and_body_of_its_drawing():
    """land_fit refuses a pin count, row shape, span or body the drawing
    doesn't give, and takes a thermal pad only where it draws one."""
    so14 = lb.code_suffix("74HCU04", HCU_ROW)[1]
    assert lb.land_fit(so14, *SOIC14) == ""
    assert "has 8 pads" in lb.land_fit(so14, "SOIC-8", _two_rows(4, 4, 1.27, 5.4))
    assert "rows are 7.00 mm apart" in lb.land_fit(so14, "SO-14", _two_rows(7, 7, 1.27, 7.0))
    assert "names a 5.3x10.2 body" in lb.land_fit(
        so14, "SOIC-14_5.3x10.2mm_P1.27mm", _two_rows(7, 7, 1.27, 5.4))
    dfn = lb.code_suffix("Si7021", {"mpn": "SI7021-A20-GM", "brand": "Silicon Labs"})[1]
    assert lb.land_fit(dfn, "DFN-6-1EP_3x3mm_P1mm", _two_rows(3, 3, 1.0, 2.8, ep=True)) == ""
    assert lb.land_fit(dfn, "DFN-6_3x3mm_P1mm", _two_rows(3, 3, 1.0, 2.8)) == ""
    assert "has 6 pads" in lb.land_fit(so14, "x", _two_rows(3, 3, 1.27, 5.4))


def test_a_package_code_row_whose_package_names_other_pins_is_dropped(no_table, tmp_path):
    """#1544: a D,653 row JLC lists as SOIC-8 is not the 14-pin SO14 the
    code draws, so it is never taken, however the pads fit."""
    store = tmp_path / "store"
    _value_rows(store, "74HCU04", [{**HCU_ROW, "package": "SOIC-8"}])
    hit, why = lb.value_listing("74HCU04", store, footprints=[("SOIC-14", 14)],
                                lands=[SOIC14])
    assert hit is None and "package code" not in why


def test_a_package_code_listing_is_marked_in_the_report(stand_ins, no_table):
    """#1544: the part read through a package code says so."""
    out, store, reader, calls, pages, readings = stand_ins
    value = "74HCU04"
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    _value_rows(store, value, [HCU_ROW])
    part = {**_by_value("U7", value), "footprint": SOIC14[0], "pad_xy": SOIC14[1]}
    rep = lb.read_part("mpn:" + value, [part], out, store, reader)
    assert rep["listing_from"] == ("pads from listing 74HCU04D,653 (C5), "
                                   "package code D -> SO14 (SOT108-1)")


# ------------------------------------------------- refusal gates (#1695)

def _gate(value, store, rows, footprints=(), lands=()):
    """value_listing on these search rows: (listing, info)."""
    _value_rows(store, value, rows)
    info = {}
    hit, _ = lb.value_listing(value, store, footprints=footprints, lands=lands,
                              info=info)
    return hit, info


LM_TI = {"lcsc": "C21", "mpn": "LM358XDR", "brand": "Texas Instruments",
         "package": "SOIC-8", "datasheet": "https://example.com/lm-ti.pdf"}
LM_ST = {**LM_TI, "lcsc": "C22", "mpn": "LM358XDT", "brand": "STMicroelectronics",
         "datasheet": "https://example.com/lm-st.pdf"}


@pytest.mark.parametrize("value, planted, twin, fps, lands, gate", [
    # nothing near the Value; twin: its exact listing
    ("SO8X", [{**SO8X_ROW, "mpn": "ZZ9000"}], [SO8X_ROW], [(SO8_FP, 8)], [],
     "no_rows"),
    # family in no table, rows that add to it under two makers
    ("LM358X", [LM_TI, {**LM_ST, "package": "TSSOP-14"}],
     [LM_TI, LM_ST, {**LM_TI, "mpn": "LM358X", "lcsc": "C20"}],
     [(SO8_FP, 8)], [], "multi_maker"),
    # NEAR_GRADES family, a grade the table doesn't list
    ("W25Q128JVS", [{**W25_ROW, "mpn": "W25Q128JVSIX"}], [W25_ROW], [(W25_FP, 8)], [],
     "grade_not_in_table"),
    # PACKAGE_CODES family, a code with no drawing there (DCK)
    ("74AHCT1G125", [{**TI_ROW, "mpn": "74AHCT1G125DCKR"}], [TI_ROW],
     [("SOT-23-5", 5)], [SOT23_5], "package_code_not_in_table"),
    # a drawn code whose drawing the pads don't fit (D on DIP-14)
    ("74HCU04", [HCU_ROW], [HCU_ROW], [("DIP-14", 14)], [DIP14],
     "code_drawing_misfit"),
])
def test_each_refusal_path_sets_its_own_gate(no_table, tmp_path, value, planted,
                                              twin, fps, lands, gate):
    """#1695 planted part per gate, and its kept quiet twin with no gate."""
    store = tmp_path / "store"
    hit, info = _gate(value, store, planted, fps, lands)
    assert hit is None and info["gate"] == gate
    assert gate in lb.GATES
    twin_lands = [SOIC14] if gate == "code_drawing_misfit" else lands
    hit, info = _gate(value, store, twin, fps, twin_lands)
    assert hit is not None and "gate" not in info
    assert set(lb.FLAGS) <= set(info)


@pytest.mark.parametrize("value, rows, fps, lands, gate", [
    ("74AHCT1G125", [{**TI_ROW, "mpn": "74AHCT1G125DBVR", "brand": "TECH PUBLIC"}],
     [("SOT-23-5", 5)], [SOT23_5], "other:table_code_other_brand"),
    ("74AHCT1G125", [{**TI_ROW, "datasheet": ""}], [("SOT-23-5", 5)], [SOT23_5],
     "other:code_listing_no_datasheet"),
    ("74AHCT1G125", [TI_ROW], [("SOT-23-5", 5)], [], "other:no_pads"),
    ("W25Q128JVS", [{**W25_ROW, "datasheet": ""}], [(W25_FP, 8)], [],
     "other:grade_listing_no_datasheet"),
    ("W25Q128JVS", [{**W25_ROW, "package": "WSON-8(6x5)"}], [(W25_FP, 8)], [],
     "other:grade_footprint_misfit"),
    ("LM358X", [{**LM_TI, "mpn": "LM358XQ9"}], [(SO8_FP, 8)], [],
     "other:family_in_no_table"),
    ("SO8X1", [{**SO8X_ROW, "mpn": "SO8X2"}], [(SO8_FP, 8)], [],
     "other:nearest_not_prefix"),
])
def test_a_refusal_outside_the_named_gates_says_its_kind(no_table, tmp_path, value,
                                                          rows, fps, lands, gate):
    hit, info = _gate(value, tmp_path / "store", rows, fps, lands)
    assert hit is None and info["gate"] == gate


# ------------------------------------------- maker suffix grammar (K)

ADI = "Analog Devices"
SOIC16W = "Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm"
AD_ROWS = [
    {"lcsc": "C31", "mpn": "AD7245AQ", "brand": ADI, "package": "CDIP-24",
     "datasheet": "https://example.com/ad7245.pdf"},
    {"lcsc": "C32", "mpn": "AD724JNZ", "brand": ADI, "package": "PDIP-16",
     "datasheet": "https://example.com/ad724.pdf"},
    {"lcsc": "C33", "mpn": "AD724JRZ", "brand": ADI, "package": "SOIC-16-300mil",
     "datasheet": "https://example.com/ad724.pdf"},
]


def test_the_maker_grammar_lands_the_one_part_its_footprint_fits(no_table, tmp_path):
    """Quiet twin: AD724 listed as AD7245AQ (another part: a digit follows
    the Value), AD724JNZ (PDIP) and AD724JRZ (SOIC-16 wide), on a wide
    SOIC-16 footprint: JR, the one part that fits, is taken, and its
    packing twin -REEL7 is one part with it."""
    store = tmp_path / "store"
    hit, info = _gate("AD724", store, AD_ROWS, [(SOIC16W, 16)])
    assert hit["mpn"] == "AD724JRZ" and "gate" not in info
    reel = {**AD_ROWS[2], "lcsc": "C3399", "mpn": "AD724JRZ-REEL7"}
    hit, info = _gate("AD724", store, AD_ROWS + [reel], [(SOIC16W, 16)])
    assert hit["mpn"] == "AD724JRZ" and "gate" not in info


def test_two_maker_parts_that_both_fit_are_suffix_ambiguous(no_table, tmp_path):
    """Planted fault 1: JR and AR (two grades) both in a package the
    footprint fits: no pick."""
    ar = {**AD_ROWS[2], "lcsc": "C34", "mpn": "AD724ARZ", "package": "SOIC-16W"}
    hit, info = _gate("AD724", tmp_path / "store", AD_ROWS + [ar], [(SOIC16W, 16)])
    assert hit is None and info["gate"] == "other:suffix_ambiguous"


def test_a_twin_in_a_package_the_footprint_does_not_fit_is_ambiguous(no_table,
                                                                      tmp_path):
    """One part (JR) listed once as SOIC and once as a DIP: which package
    the part is can't be told, so no pick."""
    dip = {**AD_ROWS[2], "lcsc": "C35", "mpn": "AD724JRZ-REEL", "package": "PDIP-16"}
    hit, info = _gate("AD724", tmp_path / "store", [AD_ROWS[2], dip], [(SOIC16W, 16)])
    assert hit is None and info["gate"] == "other:suffix_ambiguous"


def test_a_digit_after_the_value_is_another_part(no_table, tmp_path):
    """Planted fault 2: only AD7245AQ, in a package the footprint fits: 5
    continues the part number, so the grammar never reads it."""
    row = {**AD_ROWS[0], "package": "SOIC-16-300mil"}
    hit, info = _gate("AD724", tmp_path / "store", [row], [(SOIC16W, 16)])
    assert hit is None and not info["gate"].startswith("other:suffix")


@pytest.mark.parametrize("row", [
    {**AD_ROWS[2], "brand": "TECH PUBLIC"},      # brand is not the maker
    {**AD_ROWS[2], "datasheet": ""},             # no datasheet named
    {**AD_ROWS[2], "mpn": "AD724JRZQ"},          # suffix does not parse whole
])
def test_the_grammar_needs_maker_brand_datasheet_and_a_whole_suffix(no_table,
                                                                     tmp_path, row):
    hit, info = _gate("AD724", tmp_path / "store", [row], [(SOIC16W, 16)])
    assert hit is None and not info["gate"].startswith("other:suffix")


def test_no_fitting_part_is_a_grammar_misfit(no_table, tmp_path):
    hit, info = _gate("AD724", tmp_path / "store", [AD_ROWS[1]], [(SOIC16W, 16)])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"


SO8 = (SO8_FP, _two_rows(4, 4, 1.27, 5.4))


def test_the_ti_grammar_reads_package_and_packing(no_table, tmp_path):
    """LM358XDR: D (SOIC) and R (reel) under TI's own brand lands where
    D0008A fits the pads, and with no pads to fit it nothing is taken;
    listed under a second maker too, the grammar is no one maker's and it
    stays multi_maker (the refusal-gate cases above)."""
    store = tmp_path / "store"
    _value_rows(store, "LM358X", [LM_TI])
    hit, why = lb.value_listing("LM358X", store, footprints=[(SO8_FP, 8)], lands=[SO8])
    assert hit["mpn"] == "LM358XDR"
    assert why == ("SOIC-8, suffix DR read by its maker's part-number grammar as "
                   "D -> SOIC-8 (D0008A), the one part its pads fit")
    hit, info = _gate("LM358X", store, [LM_TI], [(SO8_FP, 8)])
    assert hit is None and info["gate"] == "other:no_pads"


# ------------------------------------------- TI package outlines by code

ZZ = {"lcsc": "C41", "mpn": "74ZZ1G00DBVR", "brand": "Texas Instruments",
      "package": "SOT-23-5", "datasheet": "https://example.com/zz.pdf"}
SC70_5 = ("Package_TO_SOT_SMD:SOT-353_SC-70-5", _two_rows(3, 2, 0.65, 2.0))
SOT23_5_FP = [("SOT-23-5", 5)]


def test_db_is_never_read_as_dbv(no_table, tmp_path):
    """The prefix trap. Planted: a Value ending in DB (74ZZ1G00DB) listed
    only as 74ZZ1G00DBVR: what it adds (VR) is no TI suffix, so nothing is
    taken. Planted: 74ZZ1G00 listed as DBR (no drawing here) under a
    SOT-23-5 package name beside a DBV listing: two parts its footprint
    fits, no pick. Quiet twin: the DBVR listing alone lands on DBV0005A."""
    store = tmp_path / "store"
    hit, info = _gate("74ZZ1G00DB", store, [ZZ], SOT23_5_FP, [SOT23_5])
    assert hit is None and not info["gate"].startswith(("other:suffix", "other:code"))
    db = {**ZZ, "lcsc": "C42", "mpn": "74ZZ1G00DBR"}
    hit, info = _gate("74ZZ1G00", store, [ZZ, db], SOT23_5_FP, [SOT23_5])
    assert hit is None and info["gate"] == "other:suffix_ambiguous"
    _value_rows(store, "74ZZ1G00", [ZZ])
    hit, why = lb.value_listing("74ZZ1G00", store, footprints=SOT23_5_FP, lands=[SOT23_5])
    assert hit["mpn"] == "74ZZ1G00DBVR" and "-> SOT-23-5 (DBV0005A)" in why


def test_a_burr_brown_twin_is_texas_instruments(no_table, tmp_path):
    """Quiet: 74ZZ1G00 listed by Texas Instruments and again as Burr-Brown,
    which TI bought, is one maker; it lands on DBV0005A, not multi_maker."""
    bb = {**ZZ, "lcsc": "C44", "brand": "Burr-Brown"}
    hit, info = _gate("74ZZ1G00", tmp_path / "store", [ZZ, bb], SOT23_5_FP, [SOT23_5])
    assert hit["mpn"] == "74ZZ1G00DBVR" and "gate" not in info
    assert not hit.get("multi_maker")


def test_a_code_is_fit_by_its_pads_not_its_name(no_table, tmp_path):
    """DBV and DCK both listed: SOT-23-5 pads take DBV (0.95 mm), SC-70-5
    pads take DCK (0.65 mm); planted: DCK alone on SOT-23-5 pads is
    refused by its pitch."""
    store = tmp_path / "store"
    dck = {**ZZ, "lcsc": "C43", "mpn": "74ZZ1G00DCKR", "package": "SC-70-5"}
    hit, info = _gate("74ZZ1G00", store, [ZZ, dck], SOT23_5_FP, [SOT23_5])
    assert hit["mpn"] == "74ZZ1G00DBVR" and "gate" not in info
    hit, info = _gate("74ZZ1G00", store, [ZZ, dck], [("SC-70-5", 5)], [SC70_5])
    assert hit["mpn"] == "74ZZ1G00DCKR" and "gate" not in info
    _value_rows(store, "74ZZ1G00", [dck])
    info = {}
    hit, why = lb.value_listing("74ZZ1G00", store, footprints=SOT23_5_FP,
                                lands=[SOT23_5], info=info)
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    assert "pitch is 0.95 mm, SC-70-5 (DCK0005A)'s 0.65" in why


def test_the_same_code_at_another_pin_count_is_another_drawing(no_table, tmp_path):
    """Planted: LM358X listed as D in an SOIC-14 (D0014A) on an SOIC-8
    board is refused, pad count against pad count; D at 16 pins has no
    drawing here and is read by its name instead, and a listing whose
    package name gives no pin count is not read. Quiet twin: the SOIC-8 D
    listing lands (above), D in an SOIC-14 on SOIC-14 pads lands, and so
    does D in an SOIC-16 on SOIC-16 pads, by its name."""
    store = tmp_path / "store"
    d14 = {**LM_TI, "package": "SOIC-14"}
    hit, info = _gate("LM358X", store, [d14], [(SO8_FP, 8)], [SO8])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    hit, info = _gate("LM358X", store, [d14], [(SOIC14[0], 14)], [SOIC14])
    assert hit["mpn"] == "LM358XDR" and "gate" not in info
    d16 = {**LM_TI, "package": "SOIC-16"}
    soic16 = ("Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", _two_rows(8, 8, 1.27, 5.4))
    _value_rows(store, "LM358X", [d16])
    info = {}
    hit, why = lb.value_listing("LM358X", store, footprints=[(soic16[0], 16)],
                                lands=[soic16], info=info)
    assert hit["mpn"] == "LM358XDR" and "gate" not in info
    assert why.endswith("(package code D has no cited drawing at 16 pins "
                        "(drawn at 8, 14): read by its package name)")
    hit, info = _gate("LM358X", store, [d16], [(SOIC14[0], 14)], [SOIC14])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    hit, info = _gate("LM358X", store, [{**LM_TI, "package": "SO"}], [(SO8_FP, 8)], [SO8])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"


def test_a_code_that_reads_but_has_no_drawing_is_fit_by_its_name(no_table, tmp_path):
    """DRL reads in TI's grammar but has no drawing in its outlines, so
    its package name is fit instead. Planted: SOT-553 on SOT-23-5 pads is
    refused. Quiet twin: on a SOT-553 footprint it lands, by its name."""
    store = tmp_path / "store"
    drl = {**ZZ, "lcsc": "C44", "mpn": "74ZZ1G00DRLR", "package": "SOT-553"}
    hit, info = _gate("74ZZ1G00", store, [drl], SOT23_5_FP, [SOT23_5])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    sot553 = ("Package_TO_SOT_SMD:SOT-553", _two_rows(3, 2, 0.5, 1.6))
    hit, info = _gate("74ZZ1G00", store, [drl], [(sot553[0], 5)], [sot553])
    assert hit["mpn"] == "74ZZ1G00DRLR" and "gate" not in info


def test_each_ti_outline_is_its_cited_drawings_numbers():
    """Every row names its drawing and is two rows of its pins."""
    (brands, table, source), = [m for m in lb.MAKER_OUTLINES
                                if m[0] == ("texas instruments",)]
    assert "LM358" in source
    for (code, pins), pkg in table.items():
        assert f"({code}00{pins:02d}A)" in pkg["name"] and pkg["pins"] == pins
        assert sum(pkg["rows"]) == pins and pkg["span"][0] < pkg["span"][1]


# ------------------------------------------- Nexperia package outlines by code

NX = {"lcsc": "C51", "mpn": "74ZZ14D,653", "brand": "Nexperia",
      "package": "SOIC-14", "datasheet": "https://example.com/zz14.pdf"}
SSOP14 = ("Package_SO:SSOP-14_5.3x6.2mm_P0.65mm", _two_rows(7, 7, 0.65, 7.0))
SOIC16 = ("Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", _two_rows(8, 8, 1.27, 5.4))


def test_nexperia_db_is_never_read_as_d(no_table, tmp_path):
    """The prefix trap. Planted: a Value ending in D (74ZZ14D) listed only
    as 74ZZ14DB,118: what it adds (B,118) is no Nexperia suffix, so nothing
    is taken. Planted: DB (SSOP14, 0.65 mm) alone on SO14 pads is refused
    by its pitch. Quiet twins: D,653 lands on SO14 pads with DB beside it,
    and DB lands on SSOP14 pads."""
    store = tmp_path / "store"
    db = {**NX, "lcsc": "C52", "mpn": "74ZZ14DB,118", "package": "SSOP-14"}
    hit, info = _gate("74ZZ14D", store, [db], [(SSOP14[0], 14)], [SSOP14])
    assert hit is None and not info["gate"].startswith(("other:suffix", "other:code"))
    hit, info = _gate("74ZZ14", store, [db], [(SOIC14[0], 14)], [SOIC14])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    hit, info = _gate("74ZZ14", store, [NX, db], [(SOIC14[0], 14)], [SOIC14])
    assert hit["mpn"] == "74ZZ14D,653" and "gate" not in info
    hit, info = _gate("74ZZ14", store, [NX, db], [(SSOP14[0], 14)], [SSOP14])
    assert hit["mpn"] == "74ZZ14DB,118" and "gate" not in info
    _value_rows(store, "74ZZ14", [NX])
    hit, why = lb.value_listing("74ZZ14", store, footprints=[(SOIC14[0], 14)],
                                lands=[SOIC14])
    assert hit["mpn"] == "74ZZ14D,653" and "-> SO14 (SOT108-1)" in why


def test_nexperia_same_code_at_another_pin_count_is_another_drawing(no_table,
                                                                     tmp_path):
    """Planted: D listed in an SO16 on SO14 pads, and in an SO14 on SO16
    pads, is refused pad count against pad count. Quiet twins: D in an
    SO16 on SO16 pads lands, and D at 8 pins, with no drawing here, lands
    on SO8 pads by its name."""
    store = tmp_path / "store"
    d16 = {**NX, "package": "SOIC-16"}
    hit, info = _gate("74ZZ14", store, [d16], [(SOIC14[0], 14)], [SOIC14])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    hit, info = _gate("74ZZ14", store, [NX], [(SOIC16[0], 16)], [SOIC16])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    hit, info = _gate("74ZZ14", store, [d16], [(SOIC16[0], 16)], [SOIC16])
    assert hit["mpn"] == "74ZZ14D,653" and "gate" not in info
    hit, info = _gate("74ZZ14", store, [{**NX, "package": "SOIC-8"}],
                      [(SO8_FP, 8)], [SO8])
    assert hit["mpn"] == "74ZZ14D,653" and "gate" not in info


@pytest.mark.parametrize("mpn, package", [
    ("74ZZ14GM,132", "XSON-6"),       # GM reads, no drawing
    ("74ZZ14BQ,115", "DHVQFN-14"),    # BQ: terminals on its ends too
    ("74ZZ14DP,125", "TSSOP-8"),      # DP: SOT505-1 or -2, a listing can't say
])
def test_a_nexperia_code_with_no_drawing_is_fit_by_its_name(no_table, tmp_path,
                                                             mpn, package):
    """Planted: a code in Nexperia's grammar with no drawing in its
    outlines is fit by its package name, and these names fit neither SO14
    nor SO8 pads; quiet twin D lands (above)."""
    row = {**NX, "lcsc": "C53", "mpn": mpn, "package": package}
    for fps, lands in (([(SOIC14[0], 14)], [SOIC14]), ([(SO8_FP, 8)], [SO8])):
        hit, info = _gate("74ZZ14", tmp_path / "store", [row], fps, lands)
        assert hit is None and info["gate"] == "other:suffix_footprint_misfit"


def test_nexperia_packing_twins_and_nxp_brand_are_one_part(no_table, tmp_path):
    """,653 and ,118 differ only in packing: one part, the lowest LCSC
    listing; listed once under Nexperia and once under NXP it is still one
    maker, not multi_maker."""
    reel = {**NX, "lcsc": "C54", "mpn": "74ZZ14D,118"}
    hit, info = _gate("74ZZ14", tmp_path / "store", [reel, NX],
                      [(SOIC14[0], 14)], [SOIC14])
    assert hit["mpn"] == "74ZZ14D,653" and "gate" not in info
    nxp = {**reel, "brand": "NXP Semicon"}
    hit, info = _gate("74ZZ14", tmp_path / "store", [nxp, NX],
                      [(SOIC14[0], 14)], [SOIC14])
    assert hit["mpn"] == "74ZZ14D,653" and "gate" not in info
    assert not hit.get("multi_maker")


def test_each_nexperia_outline_is_its_cited_drawings_numbers():
    """Every row names its SOT drawing and is two rows of its pins."""
    (brands, table, source), = [m for m in lb.MAKER_OUTLINES
                                if m[0] == ("nexperia", "nxp")]
    assert "74HC_HCT14" in source
    for (code, pins), pkg in table.items():
        assert "(SOT" in pkg["name"] and pkg["pins"] == pins
        assert sum(pkg["rows"]) == pins and pkg["span"][0] < pkg["span"][1]


# ------------------------------------------- Microchip package outlines by code

MC = {"lcsc": "C61", "mpn": "MCZZ02T-I/SN", "brand": "Microchip Tech",
      "package": "SOIC-8", "datasheet": "https://example.com/mczz.pdf"}
DIP8 = ("Package_DIP:DIP-8_W7.62mm", _two_rows(4, 4, 2.54, 7.62))
DIP14 = ("Package_DIP:DIP-14_W7.62mm", _two_rows(7, 7, 2.54, 7.62))


def test_the_microchip_grammar_reads_packing_before_grade():
    """T (tape and reel) comes before the grade, so the part is the grade
    and package that follow it: -I/ and SN."""
    assert lb.grammar_parts("MCZZ02", MC) == ("-I/", "SN")
    assert lb.grammar_parts("MCZZ02", {**MC, "mpn": "MCZZ02-I/SN"}) == ("-I/", "SN")
    assert lb.grammar_parts("MCZZ02", {**MC, "mpn": "MCZZ02-I/SNX"}) is None


def test_another_pinout_is_never_read_as_the_value(no_table, tmp_path):
    """The prefix trap. Planted: MCZZ01 listed only as MCZZ01RT-I/OT: R is
    another pinout in the same SOT-23-5, no part of the grammar, so nothing
    is taken. Quiet twin: MCZZ01T-I/OT lands on C04-091-OT."""
    store = tmp_path / "store"
    r = {**MC, "lcsc": "C62", "mpn": "MCZZ01RT-I/OT", "package": "SOT-23-5"}
    hit, info = _gate("MCZZ01", store, [r], SOT23_5_FP, [SOT23_5])
    assert hit is None and not info["gate"].startswith(("other:suffix", "other:code"))
    ot = {**r, "lcsc": "C63", "mpn": "MCZZ01T-I/OT"}
    _value_rows(store, "MCZZ01", [ot])
    hit, why = lb.value_listing("MCZZ01", store, footprints=SOT23_5_FP, lands=[SOT23_5])
    assert hit["mpn"] == "MCZZ01T-I/OT" and "-> SOT-23-5 (C04-091-OT)" in why


def test_microchip_packing_twins_land_and_two_grades_do_not(no_table, tmp_path):
    """-I/SN and T-I/SN differ only in packing: one part, the lowest LCSC
    listing. -E/SN beside -I/SN is a second grade: no pick."""
    store = tmp_path / "store"
    tube = {**MC, "lcsc": "C64", "mpn": "MCZZ02-I/SN"}
    hit, info = _gate("MCZZ02", store, [tube, MC], [(SO8_FP, 8)], [SO8])
    assert hit["mpn"] == "MCZZ02T-I/SN" and "gate" not in info
    ext = {**MC, "lcsc": "C65", "mpn": "MCZZ02-E/SN"}
    hit, info = _gate("MCZZ02", store, [MC, ext], [(SO8_FP, 8)], [SO8])
    assert hit is None and info["gate"] == "other:suffix_ambiguous"


def test_microchip_same_family_at_another_pin_count(no_table, tmp_path):
    """Planted: SL (SOIC-14) on SOIC-8 pads is refused pad count against pad
    count. SN listed as a SOIC-14 and P as a PDIP-14 have no drawing at 14
    pins, so their names are fit. Quiet twins: SL on SOIC-14 pads and P on
    DIP-8 pads land by drawing, SN as SOIC-14 and P as PDIP-14 by name."""
    store = tmp_path / "store"
    sl = {**MC, "mpn": "MCZZ02-I/SL", "package": "SOIC-14"}
    hit, info = _gate("MCZZ02", store, [sl], [(SO8_FP, 8)], [SO8])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    hit, info = _gate("MCZZ02", store, [sl], [(SOIC14[0], 14)], [SOIC14])
    assert hit["mpn"] == "MCZZ02-I/SL" and "gate" not in info
    hit, info = _gate("MCZZ02", store, [{**MC, "package": "SOIC-14"}],
                      [(SOIC14[0], 14)], [SOIC14])
    assert hit["mpn"] == "MCZZ02T-I/SN" and "gate" not in info
    p = {**MC, "mpn": "MCZZ02-I/P", "package": "PDIP-8"}
    hit, info = _gate("MCZZ02", store, [p], [(DIP8[0], 8)], [DIP8])
    assert hit["mpn"] == "MCZZ02-I/P" and "gate" not in info
    hit, info = _gate("MCZZ02", store, [{**p, "package": "PDIP-14"}],
                      [(DIP14[0], 14)], [DIP14])
    assert hit["mpn"] == "MCZZ02-I/P" and "gate" not in info


@pytest.mark.parametrize("mpn, package, lands", [
    ("MCZZ02T-I/MS", "MSOP-8", False),     # MS: listed, not drawn here
    ("MCZZ02T-E/MC", "DFN-8(2x3)", True),  # MC: listed, not drawn here
])
def test_a_microchip_code_with_no_drawing_is_fit_by_its_name(no_table, tmp_path,
                                                              mpn, package, lands):
    """Planted: MS and MC, with no drawing here, on SOIC-8 pads are refused
    by their names. Quiet twin: on a footprint of its own package, MC
    (DFN-8(2x3), a body) lands by its name; MS's bare MSOP-8 states no
    pitch or body, so it reads as fitting SOIC pads too and is not taken."""
    row = {**MC, "lcsc": "C66", "mpn": mpn, "package": package}
    hit, info = _gate("MCZZ02", tmp_path / "store", [row], [(SO8_FP, 8)], [SO8])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    own = ("MSOP-8_3x3mm_P0.65mm" if "MSOP" in package
           else "DFN-8-1EP_2x3mm_P0.5mm_EP0.61x2.2mm")
    hit, info = _gate("MCZZ02", tmp_path / "store", [row], [(own, 8)], [])
    if lands:
        assert hit["mpn"] == mpn and "gate" not in info
    else:
        assert hit is None and info["gate"] == "other:suffix_footprint_misfit"


def test_each_microchip_outline_is_its_cited_drawings_numbers():
    (brands, table, source), = [m for m in lb.MAKER_OUTLINES if m[0] == ("microchip",)]
    assert "DS20001733L" in source
    for (code, pins), pkg in table.items():
        assert "(C04-0" in pkg["name"] and pkg["pins"] == pins
        assert sum(pkg["rows"]) == pins and pkg["span"][0] < pkg["span"][1]


def test_a_package_named_short_and_fully_is_one_package():
    """TQFP-144 and TQFP-144(20x20) on a 20x20 footprint are one package;
    14x14 and 20x20 differ in what both state and stay two."""
    short = {"lcsc": "C1", "package": "TQFP-144"}
    full = {"lcsc": "C2", "package": "TQFP-144(20x20)"}
    rows, why = lb.by_footprint([short, full], [("LQFP-144_20x20mm_P0.5mm", 144)])
    assert rows == [short, full] and "named more and less fully" in why
    small = {"lcsc": "C3", "package": "TQFP-144(14x14)"}
    rows, why = lb.by_footprint([small, full], [("LQFP-144_P0.5mm", 144)])
    assert rows == [] and "more than one" in why


def test_the_flags_say_prefix_and_maker_brand(no_table, tmp_path):
    """#1695: value_is_family_prefix when the nearest MPN starts with the
    Value; maker_brand_listing when such a row is under the maker's brand
    (None when no table or prefix names the maker)."""
    store = tmp_path / "store"
    other = {**TI_ROW, "mpn": "74AHCT1G125DBVR", "brand": "TECH PUBLIC"}
    _, info = _gate("74AHCT1G125", store, [other], [("SOT-23-5", 5)], [SOT23_5])
    assert info == {"gate": "other:table_code_other_brand",
                    "value_is_family_prefix": True, "maker_brand_listing": False}
    _, info = _gate("74AHCT1G125", store, [other, {**TI_ROW, "mpn": "74AHCT1G125DCKR"}],
                    [("SOT-23-5", 5)], [SOT23_5])
    assert info["maker_brand_listing"] is True
    _, info = _gate("SO8X1", store, [{**SO8X_ROW, "mpn": "SO8X2"}], [(SO8_FP, 8)])
    assert info["value_is_family_prefix"] is False
    assert info["maker_brand_listing"] is None


def test_a_refused_part_carries_its_gate_into_the_report(stand_ins, no_table):
    """#1695: read_part's report has the gate and the flags, and the
    summary counts refused parts by gate (one refused with no gate set
    gets `other:` and its status); a kept part has neither."""
    out, store, reader, calls, pages, readings = stand_ins
    value = "74HCU04"
    _value_rows(store, value, [HCU_ROW])
    part = {**_by_value("U7", value), "footprint": DIP14[0], "pad_xy": DIP14[1]}
    rep = lb.read_part("mpn:" + value, [part], out, store, reader)
    assert rep["status"] == "not one listing for its Value"
    assert rep["gate"] == "code_drawing_misfit"
    assert rep["value_is_family_prefix"] is True and "maker_brand_listing" in rep

    pages[value], readings[value] = SO8_PAGES, so8_reading()
    part = {**part, "footprint": SOIC14[0], "pad_xy": SOIC14[1]}
    kept = lb.read_part("mpn:" + value, [part], out, store, reader)
    assert kept["status"] == "kept" and "gate" not in kept

    late = {"status": "no datasheet found"}
    summary = lb.summarize([rep, kept, late])
    assert summary == {"status": {"kept": 1, "no datasheet found": 1,
                                  "not one listing for its Value": 1},
                       "gate": {"code_drawing_misfit": 1,
                                "other:no_datasheet_found": 1}}
    assert late["gate"] == "other:no_datasheet_found"


# ------------------------------------------- multi_maker land (L)

def test_two_makers_in_one_package_land_with_no_maker_chosen(no_table, tmp_path):
    """Planted pair, the half that lands: TI and ST both list LM358X in
    SOIC-8, which the footprint fits; the lowest LCSC code's listing gives
    the land, and the listing names both makers."""
    hit, info = _gate("LM358X", tmp_path / "store", [LM_ST, LM_TI], [(SO8_FP, 8)])
    assert hit["lcsc"] == "C21" and "gate" not in info
    assert hit["multi_maker"] == ["STMicroelectronics", "Texas Instruments"]


def test_two_makers_in_two_packages_land_on_the_one_it_fits(no_table, tmp_path):
    """SOIC-8 under TI, TSSOP-8 under ST, 8 pins each: a part sold in two
    packages, and the SOIC-8 footprint fits one; it lands as SOIC-8,
    chosen among several."""
    hit, info = _gate("LM358X", tmp_path / "store",
                      [LM_TI, {**LM_ST, "package": "TSSOP-8"}], [(SO8_FP, 8)])
    assert hit["lcsc"] == "C21" and "gate" not in info
    assert hit["chosen_among"] == "SOIC-8, TSSOP-8"


LM_ON = {**LM_TI, "lcsc": "C25", "mpn": "LM358XMTR", "brand": "onsemi",
         "datasheet": "https://example.com/lm-on.pdf"}


@pytest.mark.parametrize("rows, fp, lcsc", [
    # gull-wing at two pitches plus no-lead with a pad
    ([LM_TI, {**LM_ST, "package": "TSSOP-8"}, {**LM_ON, "package": "DFN-8-EP(3x3)"}],
     SO8_FP, "C21"),
    ([LM_TI, {**LM_ST, "package": "TSSOP-8"}, {**LM_ON, "package": "DFN-8-EP(3x3)"}],
     "Package_SO:TSSOP-8_4.4x3mm_P0.65mm", "C22"),
    ([LM_TI, {**LM_ST, "package": "TSSOP-8"}, {**LM_ON, "package": "DFN-8-EP(3x3)"}],
     "Package_DFN_QFN:DFN-8-1EP_3x3mm_P0.5mm_EP1.66x2.38mm", "C25"),
    # through hole, gull-wing and a metal can
    ([{**LM_TI, "package": "DIP-8"}, LM_ST, {**LM_ON, "package": "TO-99-8"}],
     "Package_DIP:DIP-8_W7.62mm", "C21"),
])
def test_a_part_sold_in_several_packages_lands_as_the_one_it_fits(
        no_table, tmp_path, rows, fp, lcsc):
    hit, info = _gate("LM358X", tmp_path / "store", rows, [(fp, 8)])
    assert hit["lcsc"] == lcsc and "gate" not in info
    assert hit["chosen_among"] == ", ".join(sorted(r["package"] for r in rows))


@pytest.mark.parametrize("rows, fp, said", [
    # planted: a 0.5 mm footprint pitch fits none of the listed packages
    ([LM_TI, {**LM_ST, "package": "TSSOP-8"}, {**LM_ON, "package": "DFN-8-EP(3x3)"}],
     "Package_SO:VSSOP-8_2.3x2mm_P0.5mm", "fits none"),
    # fits two: a footprint that names no body width fits 150 and 208 mil
    ([{**LM_TI, "package": "SOIC-8_150mil"}, {**LM_ST, "package": "SOIC-8-208mil"}],
     "SOIC-8", "more than one"),
    # fits one, but its name gives no pitch or body: not judged
    ([LM_TI, {**LM_ST, "package": "VSSOP-8"}], "Package_SO:MSOP-8_3x3mm_P0.65mm",
     "not judged: the one it fits, VSSOP-8 gives no pitch or body"),
    # the listings disagree on the pin count
    ([LM_TI, {**LM_ST, "package": "TSSOP-14"}], SO8_FP, "disagree on the pin count"),
])
def test_a_part_sold_in_several_packages_refused(no_table, tmp_path, rows, fp, said):
    store = tmp_path / "store"
    _value_rows(store, "LM358X", rows)
    info = {}
    hit, why = lb.value_listing("LM358X", store, footprints=[(fp, 8)], info=info)
    assert hit is None and info["gate"] == "multi_maker"
    assert said in why, why


def test_a_name_with_no_pitch_merged_into_one_package_gives_no_land(no_table, tmp_path):
    """Planted (adfbe's review of #1787): VSSOP-8 (C20) and SOIC-8 (C21) on
    SOIC-8 pads. by_footprint keeps both as one package named more and less
    fully, so the one-package path took C20, VSSOP-8, as the land for SOIC-8
    pads. The land now comes from the listing whose name fixes it, as on the
    several-package path; with a TSSOP-8 row as well, that path picks C21."""
    vssop = {**LM_ST, "lcsc": "C20", "package": "VSSOP-8"}
    hit, info = _gate("LM358X", tmp_path / "store", [vssop, LM_TI], [(SO8_FP, 8)])
    assert hit["lcsc"] == "C21" and "gate" not in info
    assert "chosen_among" not in hit
    three = [vssop, LM_TI, {**LM_ON, "package": "TSSOP-8"}]
    hit, info = _gate("LM358X", tmp_path / "store3", three, [(SO8_FP, 8)])
    assert hit["lcsc"] == "C21" and "gate" not in info


def test_one_package_named_only_with_no_pitch_is_not_judged(no_table, tmp_path):
    """Quiet twin of the above: when every listing kept for the pads is a
    name with no pitch or body (VSSOP-8 under two makers), nothing fixes
    the land, so the part stays multi_maker, not judged, rather than landing
    on a guess; two makers both naming SOIC-8 still land."""
    rows = [{**LM_TI, "package": "VSSOP-8"}, {**LM_ST, "package": "VSSOP-8"}]
    store = tmp_path / "store"
    _value_rows(store, "LM358X", rows)
    info = {}
    hit, why = lb.value_listing("LM358X", store, footprints=[(SO8_FP, 8)], info=info)
    assert hit is None and info["gate"] == "multi_maker"
    assert "not judged: VSSOP-8 gives no pitch or body" in why, why
    hit, info = _gate("LM358X", tmp_path / "store2", [LM_TI, LM_ST], [(SO8_FP, 8)])
    assert hit["lcsc"] == "C21" and "gate" not in info


def test_multi_maker_quiet_twin(no_table, tmp_path):
    """Quiet twin: the same package spelled two ways (SOIC-8, SOIC-8_150mil),
    a reel code, and a longer part number (LM3580) in another package that
    is not this family (a digit after the Value) still land."""
    rows = [LM_TI, {**LM_ST, "package": "SOIC-8_150mil"},
            {**LM_ST, "lcsc": "C23", "mpn": "LM358XDT-REEL"},
            {**LM_TI, "lcsc": "C24", "mpn": "LM3580DGK", "package": "VSSOP-8"}]
    hit, info = _gate("LM358X", tmp_path / "store", rows, [(SO8_FP, 8)])
    assert hit["lcsc"] == "C21" and "gate" not in info


@pytest.mark.parametrize("fps, rows", [
    # one package, but not the one the copies' footprint is
    ([("Package_DIP:DIP-8_W7.62mm", 8)], [LM_TI, LM_ST]),
    # a copy on another footprint: the package must fit every copy
    ([(SO8_FP, 8), ("Package_SO:TSSOP-8_3x3mm_P0.65mm", 8)], [LM_TI, LM_ST]),
    # one package, no listing names a datasheet
    ([(SO8_FP, 8)], [{**LM_TI, "datasheet": ""}, {**LM_ST, "datasheet": ""}]),
])
def test_multi_maker_refusals(no_table, tmp_path, fps, rows):
    hit, info = _gate("LM358X", tmp_path / "store", rows, fps)
    assert hit is None and info["gate"] == "multi_maker"


TSSOP8_FP = "Package_SO:TSSOP-8_3x3mm_P0.65mm"


def test_makers_on_one_land_write_it_shared_not_landed(no_table, tmp_path):
    """Planted: two makers both list the family in SOIC-8 (1.27 mm, 8 pins)
    and the copies' footprint is a 0.65 mm TSSOP-8: refused as before, the
    maker not chosen, but the land both state is written for the footprint
    checks."""
    hit, info = _gate("LM358X", tmp_path / "store",
                      [LM_TI, {**LM_ST, "package": "SOP-8"}], [(TSSOP8_FP, 8)])
    assert hit is None and info["gate"] == "multi_maker"
    sl = info["shared_land"]
    assert (sl["pitch"], sl["pad_count"]) == (1.27, 8)
    assert sl["packages"] == ["SOIC-8", "SOP-8"]
    assert sl["makers"] == ["STMicroelectronics", "Texas Instruments"]
    assert [r["lcsc"] for r in sl["listings"]] == ["C21", "C22"]


@pytest.mark.parametrize("rows", [
    # quiet twin: the makers disagree on the pitch (SOIC-8 and TSSOP-8)
    [LM_TI, {**LM_ST, "package": "TSSOP-8"}],
    # or on the pin count
    [LM_TI, {**LM_ST, "package": "SOIC-14"}],
    # a name that states no pitch (MSOP-8): nothing shared is known
    [LM_TI, {**LM_ST, "package": "MSOP-8"}],
    # one maker only, under two listings: not several makers
    [LM_TI, {**LM_TI, "lcsc": "C29", "mpn": "LM358XDRG4"}],
])
def test_makers_that_disagree_share_no_land(no_table, tmp_path, rows):
    fp = ("Package_SO:VSSOP-8_2.3x2mm_P0.5mm", 8)
    _, info = _gate("LM358X", tmp_path / "store", rows, [fp])
    assert "shared_land" not in info


def test_a_shared_land_is_on_the_report_line_not_landed(stand_ins, no_table):
    out, store, reader, calls, pages, readings = stand_ins
    value = "LM358X"
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    _value_rows(store, value, [LM_TI, LM_ST])
    part = {**_by_value("U7", value), "footprint": TSSOP8_FP}
    rep = lb.read_part("mpn:" + value, [part], out, store, reader)
    assert rep["status"] != "kept" and rep["gate"] == "multi_maker"
    assert rep["shared_land"]["pitch"] == 1.27
    assert not list(out.rglob("LM358X*.json"))  # no ext record: not landed


def test_a_multi_maker_land_says_the_part_to_order_is_unresolved(stand_ins, no_table):
    out, store, reader, calls, pages, readings = stand_ins
    value = "LM358X"
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    _value_rows(store, value, [LM_TI, LM_ST])
    part = {**_by_value("U7", value), "footprint": SO8_FP}
    rep = lb.read_part("mpn:" + value, [part], out, store, reader)
    assert rep["order_part"] == "unresolved"
    assert rep["listing_from"] == (
        "pads from listing LM358XDR (C21): makers STMicroelectronics, Texas "
        "Instruments all list the Value in this one package; maker not chosen")


def test_a_land_chosen_among_several_packages_says_which(stand_ins, no_table):
    out, store, reader, calls, pages, readings = stand_ins
    value = "LM358X"
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    _value_rows(store, value, [LM_TI, {**LM_ST, "package": "TSSOP-8"}])
    part = {**_by_value("U7", value), "footprint": SO8_FP}
    rep = lb.read_part("mpn:" + value, [part], out, store, reader)
    assert rep["order_part"] == "unresolved"
    assert rep["chosen_among"] == "SOIC-8, TSSOP-8"
    assert rep["listing_from"] == (
        "pads from listing LM358XDR (C21): makers STMicroelectronics, Texas "
        "Instruments list the Value in several packages (SOIC-8, TSSOP-8); "
        "landed as SOIC-8, the one its footprint fits, chosen among several; "
        "maker not chosen")


# --------------------------------------------- the lower-case x placeholder

@pytest.mark.parametrize("value, want", [
    ("STM32H743IGTx", ("STM32H743IGT", "")),
    ("XC6206P33xMR", ("XC6206P33", "MR")),
    ("W9825G6KH-x", ("W9825G6KH-", "")),
    ("STM32H743IGT6", None),     # no x
    ("XC6206PxxxMR", None),      # three unknowns, not one
    ("STM32xH7x", None),         # two x
    ("ATmega32x", None),         # another lower-case letter
    ("LM3x", None),              # fewer than 4 before the x
    ("ABCDx", None),             # no digit before the x
])
def test_placeholder_reads_one_lowercase_x(value, want):
    assert lb.placeholder(value) == want


LQFP176_FP = ("Package_QFP:LQFP-176_24x24mm_P0.5mm", 176)
ST_ROW = {"lcsc": "C31", "mpn": "STM32Q901ZGT6", "brand": "STMicroelectronics",
          "package": "LQFP-176(24x24)", "datasheet": "https://example.com/q901.pdf"}


def _placeholder_gate(value, before, store, rows, footprints):
    _value_rows(store, before, rows)
    info = {}
    hit, why = lb.value_listing(value, store, footprints=footprints, info=info)
    return hit, info, why


def test_placeholder_quiet_twin(no_table, tmp_path):
    """Quiet twin: the maker lists one filling (6). A second-source row with
    another filling, a packing-code row (T6TR, two characters, not one), a
    row with no datasheet and the bare prefix do not count; the land comes
    from the maker's one filling, the grade left unchosen."""
    rows = [{**ST_ROW, "lcsc": "C30", "mpn": "STM32Q901ZGT6TR"},
            {**ST_ROW, "lcsc": "C29", "mpn": "STM32Q901ZGT7", "brand": "UMW"},
            {**ST_ROW, "lcsc": "C28", "mpn": "STM32Q901ZGT3", "datasheet": ""},
            {**ST_ROW, "lcsc": "C27", "mpn": "STM32Q901ZGT"},
            ST_ROW]
    hit, info, why = _placeholder_gate("STM32Q901ZGTx", "STM32Q901ZGT",
                                       tmp_path / "store", rows, [LQFP176_FP])
    assert hit["lcsc"] == "C31" and hit["placeholder"] == "6", why
    assert "gate" not in info


@pytest.mark.parametrize("rows, fps, gate", [
    # planted: the maker lists two fillings, a grade the Value leaves open
    ([ST_ROW, {**ST_ROW, "lcsc": "C32", "mpn": "STM32Q901ZGT7"}], [LQFP176_FP],
     "other:placeholder_ambiguous"),
    # planted: only a second source lists the filling, so no maker row
    ([{**ST_ROW, "brand": "UMW"}], [LQFP176_FP], "other:placeholder_no_listing"),
    # the one filling is in a package the copies' footprint is not
    ([ST_ROW], [("Package_QFP:LQFP-144_20x20mm_P0.5mm", 144)],
     "other:placeholder_footprint_misfit"),
])
def test_placeholder_refusals(no_table, tmp_path, rows, fps, gate):
    hit, info, _ = _placeholder_gate("STM32Q901ZGTx", "STM32Q901ZGT",
                                     tmp_path / "store", rows, fps)
    assert hit is None and info["gate"] == gate


def test_placeholder_needs_a_maker(no_table, tmp_path):
    hit, info, _ = _placeholder_gate("QQ1234x", "QQ1234", tmp_path / "store",
                                     [{**ST_ROW, "mpn": "QQ12345"}], [LQFP176_FP])
    assert hit is None and info["gate"] == "other:placeholder_no_maker"


# The three training Values, on JLC's rows for what comes before the x
# (searched 2026-12-03; trimmed to the rows that bear on the call)
H743 = [{"lcsc": "C730182", "mpn": "STM32H743IGT6", "brand": "STMicroelectronics",
         "package": "LQFP-176(24x24)", "datasheet": "https://example.com/h743.pdf"}]
W9825 = [{"lcsc": c, "mpn": m, "brand": "Winbond Elec", "package": p,
          "datasheet": "https://example.com/w9825.pdf"} for c, m, p in (
    ("C62246", "W9825G6KH-6", "TSOP-54-10.2mm"),
    ("C2641238", "W9825G6KH-5", "TSOPII-54-10.2mm"),
    ("C97572", "W9825G6KH-6I", "TSOPII-54-10.2mm"),
    ("C2456276", "W9825G6KH-6 TR", "TSOPII-54-10.2mm"))]
XC6206 = [{"lcsc": c, "mpn": m, "brand": b, "package": p,
           "datasheet": "https://example.com/xc6206.pdf"} for c, m, b, p in (
    ("C347376", "XC6206P332MR", "UMW(Youtai Semiconductor Co., Ltd.)", "SOT-23"),
    ("C5148692", "XC6206P332MR", "HXY MOSFET", "SOT-23"),
    ("C5446", "XC6206P332MR-G", "Torex Semicon", "SOT-23-3L"),
    ("C526275", "XC6206P332PR-G", "Torex Semicon", "SOT-89-3"))]


@pytest.mark.parametrize("value, before, rows, fp, gate", [
    ("STM32H743IGTx", "STM32H743IGT", H743, LQFP176_FP, "C730182"),
    ("W9825G6KH-x", "W9825G6KH-", W9825,
     ("Package_SO:TSOP-II-54_22.2x10.16mm_P0.8mm", 54), "other:placeholder_ambiguous"),
    ("XC6206P33xMR", "XC6206P33", XC6206, ("Package_TO_SOT_SMD:SOT-23", 3), "C5446"),
])
def test_placeholder_training_values(no_table, tmp_path, value, before, rows, fp, gate):
    hit, info, why = _placeholder_gate(value, before, tmp_path / "store", rows, [fp])
    if gate.startswith("C"):
        assert hit["lcsc"] == gate and "gate" not in info, why
    else:
        assert hit is None and info["gate"] == gate, why


# Torex's -G says RoHS only (XC6206 datasheet p.2), so XC6206P332MR-G is the
# one filling of XC6206P33xMR. Planted: a -G under another maker, and another
# suffix under Torex, are not marks and leave the Value with no filling.
TOREX_ROW = {"lcsc": "C5446", "mpn": "XC6206P332MR-G", "brand": "Torex Semicon",
             "package": "SOT-23-3L", "datasheet": "https://example.com/xc6206.pdf"}


@pytest.mark.parametrize("value, before, row, lcsc", [
    ("XC6206P33xMR", "XC6206P33", TOREX_ROW, "C5446"),                  # quiet twin
    ("XC6206P33xMR", "XC6206P33", {**TOREX_ROW, "mpn": "XC6206P332MR-Q"}, None),
    ("W9825G6KH-x", "W9825G6KH-",
     {**W9825[0], "mpn": "W9825G6KH-6-G"}, None),                        # not Torex
])
def test_placeholder_drops_only_the_makers_own_rohs_mark(no_table, tmp_path, value,
                                                         before, row, lcsc):
    hit, info, why = _placeholder_gate(value, before, tmp_path / "store", [row],
                                       [("Package_TO_SOT_SMD:SOT-23", 3)] if lcsc
                                       else [("Package_SO:TSOP-II-54_22.2x10.16mm_P0.8mm", 54)])
    if lcsc:
        assert hit["lcsc"] == lcsc and hit["placeholder"] == "2", why
    else:
        assert hit is None and info["gate"] == "other:placeholder_no_listing", why


def test_a_placeholder_land_leaves_the_part_to_order_unresolved(stand_ins, no_table):
    out, store, reader, calls, pages, readings = stand_ins
    value = "STM32Q801Jx"
    rows = [{"lcsc": "C41", "mpn": "STM32Q801J7", "brand": "STMicroelectronics",
             "package": "SOIC-8", "datasheet": "https://example.com/so8q.pdf"}]
    _value_rows(store, "STM32Q801J", rows)
    pages[value], readings[value] = SO8_PAGES, so8_reading()
    part = {**_by_value("U7", value), "footprint": SO8_FP}
    rep = lb.read_part("mpn:" + value, [part], out, store, reader)
    assert rep["order_part"] == "unresolved", rep
    assert rep["listing_from"] == (
        "pads from listing STM32Q801J7 (C41): the Value's x read as 7, the one "
        "filling STMicroelectronics lists; grade not chosen")


def test_widened_names_pick_one_package_and_near_twins_stay_refused():
    """gaps 300: UFQFPN (ST's QFN) and LQFP listed for one name, on a QFN
    footprint, is the UFQFPN (it was unread before); a DSBGA listed alone on
    a TFBGA footprint of the same balls, body and pitch fits none."""
    qfn = {"lcsc": "C1", "package": "UFQFPN-48(7x7)"}
    qfp = {"lcsc": "C2", "package": "LQFP-48(7x7)"}
    rows, why = lb.by_footprint([qfn, qfp],
                                [("QFN-48-1EP_7x7mm_P0.5mm_EP5.6x5.6mm", 49)])
    assert rows == [qfn] and "of 2 packages" in why
    rows, why = lb.by_footprint([qfn, qfp], [("LQFP-48_7x7mm_P0.5mm", 48)])
    assert rows == [qfp]
    ds = {"lcsc": "C3", "package": "DSBGA-10"}
    rows, why = lb.by_footprint([ds], [("TFBGA-10_1.36x1.86mm_P0.5mm", 10)])
    assert rows == [] and "fits none" in why


SOIC20W = ("Package_SO:SOIC-20W_7.5x12.8mm_P1.27mm", _two_rows(10, 10, 1.27, 9.4))
TSSOP20 = ("Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm", _two_rows(10, 10, 0.65, 5.8))


def test_a_gull_wing_name_under_an_undrawn_code_reads_as_on_the_base(no_table, tmp_path):
    """The regression after the maker outlines: 74ZZ245 listed by TI as DW
    (no drawing here) under JLC's plain SOIC-20-300mil name read fine by
    its name before the outlines, and lands so again on SOIC-20W pads.
    Planted: the same listing on TSSOP-20 pads is refused by its name.
    Quiet twin: a cited code still wins over the name - PW (PW0020A) listed
    under the same SOIC-20-300mil name is refused on SOIC-20W pads by its
    drawing, and beside the DW listing it lands on TSSOP-20 pads."""
    store = tmp_path / "store"
    dw = {"lcsc": "C51", "mpn": "74ZZ245DWR", "brand": "Texas Instruments",
          "package": "SOIC-20-300mil", "datasheet": "https://example.com/zz245.pdf"}
    hit, info = _gate("74ZZ245", store, [dw], [(SOIC20W[0], 20)], [SOIC20W])
    assert hit["mpn"] == "74ZZ245DWR" and "gate" not in info
    hit, info = _gate("74ZZ245", store, [dw], [(TSSOP20[0], 20)], [TSSOP20])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    pw = {**dw, "lcsc": "C52", "mpn": "74ZZ245PWR"}
    hit, info = _gate("74ZZ245", store, [pw], [(SOIC20W[0], 20)], [SOIC20W])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    hit, info = _gate("74ZZ245", store, [dw, {**pw, "package": "TSSOP-20"}],
                      [(TSSOP20[0], 20)], [TSSOP20])
    assert hit["mpn"] == "74ZZ245PWR" and "gate" not in info


def test_several_packages_read_the_land_from_a_name_that_fixes_it(no_table, tmp_path):
    """A VSSOP-8 listing (lowest LCSC code) reads as a less full SOIC-8 and
    joins the SOIC-8 group the footprint fits; the land is read from the
    SOIC-8 listing, whose name fixes it, never from the VSSOP-8 one."""
    rows = [{**LM_ON, "lcsc": "C19", "package": "VSSOP-8"}, LM_TI,
            {**LM_ST, "package": "DFN-8-EP(3x3)"}]
    hit, info = _gate("LM358X", tmp_path / "store", rows, [(SO8_FP, 8)])
    assert hit["lcsc"] == "C21" and hit["package"] == "SOIC-8"


def test_suffix_misfit_writes_the_listings_it_judged(no_table, tmp_path):
    """check_fp_package --land raises the misfit as a finding from these:
    each listing with how it was read (name, vague, drawing)."""
    ts = "Package_SO:TSSOP-16_4.4x5mm_P0.65mm"
    hit, info = _gate("AD724", tmp_path / "store", [AD_ROWS[2]], [(ts, 16)],
                      [(ts, _two_rows(8, 8, 0.65, 5.8))])
    assert hit is None and info["gate"] == "other:suffix_footprint_misfit"
    assert info["listings"] == [{"mpn": "AD724JRZ", "lcsc": "C33",
                                 "package": "SOIC-16-300mil", "by": "name"}]
    # quiet twin: on SOIC pads it lands, no listings written
    hit, info = _gate("AD724", tmp_path / "store2", [AD_ROWS[2]],
                      [(SOIC16W, 16)], [(SOIC16W, _two_rows(8, 8, 1.27, 9.3))])
    assert hit and hit["mpn"] == "AD724JRZ" and "listings" not in info


def _disc(ref, n=3, lcsc="", mpn="", value=""):
    return {**_board_part(ref, n, lcsc), "mpn": mpn, "value": value}


@pytest.mark.parametrize("p, want", [
    (_disc("Q1", value="AOD4184"), True),
    (_disc("LED3", n=2), True),
    (_disc("R5", n=2, value="SS34"), True),       # a ref off the list, a diode's number
    (_disc("U1", value="2N7002"), False),          # an IC ref stays on the IC path
    (_disc("Q1", n=1), False),                     # one pad: nothing to judge
    (_disc("R5", n=2, value="10k"), False),
    ({**_disc("Q1"), "in_bom": False}, False),
])
def test_which_parts_take_the_discrete_path(p, want):
    assert lb.is_discrete(p) is want


def _rows(monkeypatch, rows):
    monkeypatch.setattr(lb.amb, "search_rows", lambda q, store: rows)
    monkeypatch.setattr(lb.amb, "find_listing",
                        lambda k, store: next((r for r in rows if r["lcsc"] == k), None))


def test_a_discrete_listed_in_one_package_is_landed(monkeypatch, tmp_path):
    _rows(monkeypatch, [{"lcsc": "C10", "mpn": "AOD4184", "package": "TO-252-2(DPAK)"},
                        {"lcsc": "C11", "mpn": "AOD4184A", "package": "SOT-223"}])
    rep = lb.land_discrete("mpn:AOD4184", [_disc("Q1", mpn="AOD4184")], tmp_path)
    assert rep["status"] == "landed_discrete" and rep["package"] == "TO-252"
    land = rep["discrete_land"]
    assert land["tab"]["metal_min_mm"] == 4.57 and "onsemi DPAK-3" in land["source"]
    rep = lb.land_discrete("C10", [_disc("Q1", lcsc="C10")], tmp_path)
    assert rep["status"] == "landed_discrete" and rep["package"] == "TO-252"


def test_a_discrete_sold_in_several_packages_is_not_landed(monkeypatch, tmp_path):
    """SS54 is listed as SMA, SMB and SMC: no one land to judge by."""
    _rows(monkeypatch, [{"lcsc": "C1", "mpn": "SS54", "package": "SMA(DO-214AC)"},
                        {"lcsc": "C2", "mpn": "SS54", "package": "SMB(DO-214AA)"}])
    rep = lb.land_discrete("mpn:SS54", [_disc("D1", n=2, value="SS54")], tmp_path)
    assert rep["status"] == "discrete: listings name several packages"
    assert "discrete_land" not in rep


@pytest.mark.parametrize("rows, why", [
    ([], "discrete: no exact listing"),
    ([{"lcsc": "C1", "mpn": "BSS84", "package": "SOT-23-6"}],
     "discrete: package not in discrete_lands"),
])
def test_a_discrete_with_no_known_land_is_not_landed(monkeypatch, tmp_path, rows, why):
    _rows(monkeypatch, rows)
    rep = lb.land_discrete("mpn:BSS84", [_disc("Q1", value="BSS84")], tmp_path)
    assert rep["status"] == why


@pytest.mark.parametrize("name, row", [
    ("SOT-23", "SOT-23"), ("SOT-23-3L", "SOT-23"), ("SOT23-3L", "SOT-23"), ("SC-70", "SOT-323"),
    ("SOT-223-3L", "SOT-223"), ("TO-252-2(DPAK)", "TO-252"), ("DPAK", "TO-252"),
    ("TO-263-2(D2PAK)", "TO-263"), ("TO-220-3", "TO-220"), ("TO-92", "TO-92"),
    ("SOD-123FL", "SOD-123"), ("SOD-323", "SOD-323"), ("SMA(DO-214AC)", "SMA"),
    ("SMB", "SMB"), ("DO-214AB", "SMC"), ("PDFN-5x6-8L", "DFN5x6"),
    ("Plugin,D=3mm", "LED T-1 3 mm"), ("Plugin,D=5mm", "LED T-1 3/4 5 mm"),
    ("SOT-89", "SOT-89"), ("SOT-89-3", "SOT-89"), ("SOT-89-3L", "SOT-89"),
    ("0603", "LED 0603 (1608)"), ("LED_0603", "LED 0603 (1608)"),
    ("0402", "LED 0402 (1005)"), ("DFN1006-2(0402)", "DFN1006-2"),
    ("SOD-882", "DFN1006-2"), ("X1-DFN1006-2", "DFN1006-2"),
    ("SOT-23-6", None), ("Plugin,D=8mm", None), ("SMD0603", None), ("0805", None),
])
def test_each_package_name_names_one_row(name, row):
    import discrete_lands
    hits = [r["name"] for r in discrete_lands.rows()
            if r["_re"].match(name.replace(" ", ""))]
    assert hits == ([row] if row else [])
