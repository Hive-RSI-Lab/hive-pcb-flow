"""parts_enrich.py: parts.json attributes from the LCSC listing (#467).
The JLC search is stubbed; no network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import parts_enrich  # noqa: E402
import partslib  # noqa: E402

LISTING = {
    "C185817": {"lcsc": "C185817", "model": "RLM25FEER005",
                "description": "2W 5mΩ Current Sense Resistor 2512",
                "datasheet": "https://x/ds.pdf",
                "attributes": [{"name": "Power(Watts)", "value": "2W"},
                               {"name": "Resistance", "value": "5mΩ"}]},
}


@pytest.fixture
def stub(monkeypatch, tmp_path):
    calls = []

    def live_search(code, page=1, page_size=25, part_type=None, strict=False):
        calls.append(code)
        hit = LISTING.get(code)
        # JLC's fuzzy search returns neighbours too: only the exact code counts
        rows = [{"lcsc": code + "9", "attributes": []}]
        return (rows + [hit] if hit else rows), 2
    monkeypatch.setattr(partslib, "live_search", live_search)
    monkeypatch.setattr(partslib, "endpoint_reachable", lambda timeout=8: True)
    monkeypatch.setenv("HWDE_LCSC_CACHE", str(tmp_path / "cache"))
    return calls


def _ws(tmp_path, parts):
    (tmp_path / "parts").mkdir()
    pj = tmp_path / "parts" / "parts.json"
    pj.write_text(json.dumps({"parts": parts}, indent=1), encoding="utf-8")
    return pj


def test_fills_and_keeps_hand_values(tmp_path, stub):
    pj = _ws(tmp_path, [
        {"refdes": ["RS1"], "lcsc": "C185817", "mpn": "RLM25FEER005",
         "attributes": [{"name": "Power(Watts)", "value": "3W"}]},
        {"refdes": ["U9"], "lcsc": "C000001", "mpn": "GONE"},
        {"refdes": ["J1"], "mpn": "no code"}])
    out = tmp_path / "r.json"
    rc = parts_enrich.main(["--workspace", str(tmp_path), "--out", str(out)])
    assert rc == 1                      # C000001 unknown to JLC
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["filled"] == 1 and rep["written"] is True
    (v,) = rep["violations"]
    assert v["kind"] == "lcsc_unknown" and v["refs"] == ["U9"]
    rs1 = json.loads(pj.read_text(encoding="utf-8"))["parts"][0]
    assert rs1["attributes"] == [{"name": "Power(Watts)", "value": "3W"},
                                 {"name": "Resistance", "value": "5mΩ"}]
    assert rs1["description"].startswith("2W") and rs1["datasheet"]
    assert pj.read_text(encoding="utf-8").startswith('{\n "parts"')
    # second run: from the cache, nothing new
    stub.clear()
    rc = parts_enrich.main(["--workspace", str(tmp_path), "--out", str(out)])
    assert stub == [] and json.loads(out.read_text())["filled"] == 0


def test_dry_run_writes_nothing(tmp_path, stub):
    pj = _ws(tmp_path, [{"refdes": ["RS1"], "lcsc": "C185817"}])
    before = pj.read_text(encoding="utf-8")
    out = tmp_path / "r.json"
    assert parts_enrich.main(["--parts", str(tmp_path / "parts"),
                              "--dry-run", "--out", str(out)]) == 0
    assert pj.read_text(encoding="utf-8") == before
    assert json.loads(out.read_text())["rows"][0]["added"][:2] == \
        ["Power(Watts)", "Resistance"]


def test_a_refused_search_is_not_kept_as_no_such_part(tmp_path, monkeypatch):
    """#2176: a search JLC refuses came back empty, and with the site itself
    up that was cached as "no such code" for good."""
    def live_search(code, page=1, page_size=25, part_type=None, strict=False):
        if strict:
            raise ConnectionError("429 Too Many Requests")
        return [], 0
    monkeypatch.setattr(partslib, "live_search", live_search)
    monkeypatch.setattr(partslib, "endpoint_reachable", lambda timeout=8: True)
    monkeypatch.setenv("HWDE_LCSC_CACHE", str(tmp_path / "cache"))
    with pytest.raises(partslib.PartsError, match="429"):
        parts_enrich.listing("C185817", tmp_path / "cache")
    assert not (tmp_path / "cache" / "C185817.json").exists()


def test_unreachable_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(partslib, "live_search", lambda *a, **k: ([], 0))
    monkeypatch.setattr(partslib, "endpoint_reachable", lambda timeout=8: False)
    monkeypatch.setenv("HWDE_LCSC_CACHE", str(tmp_path / "cache"))
    _ws(tmp_path, [{"refdes": ["RS1"], "lcsc": "C185817"}])
    assert parts_enrich.main(["--workspace", str(tmp_path),
                              "--out", str(tmp_path / "r.json")]) == 2
    assert not (tmp_path / "cache" / "C185817.json").exists()


# ------------------------------------------ a board that came with no list

def _board(tmp_path, fps) -> Path:
    """fps: (ref, {property: value})"""
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb (version 20240108)\n" + "".join(
        f'  (footprint "x" (property "Reference" "{ref}")'
        + "".join(f' (property "{k}" "{v}")' for k, v in props.items())
        + ")\n" for ref, props in fps) + ")\n", encoding="utf-8")
    return pcb


def _from_board(tmp_path, pcb, capsys):
    d = tmp_path / "parts" / "listings"
    rc = parts_enrich.main(["--parts", str(d), "--pcb", str(pcb)])
    pj = d / "parts.json"
    return rc, json.loads(capsys.readouterr().out), (
        json.loads(pj.read_text(encoding="utf-8"))["parts"]
        if pj.is_file() else None)


def test_a_board_with_no_list_gets_one_from_its_part_codes(tmp_path, stub, capsys):
    pcb = _board(tmp_path, [
        ("RS2", {"LCSC": "C185817"}), ("RS1", {"LCSC Part": "C185817"}),
        ("U9", {"LCSC": "C000001"}),       # JLC does not know it
        ("Q1", {"MPN": "AO3400A"}),        # named by its MPN alone
        ("H1", {})])
    rc, rep, parts = _from_board(tmp_path, pcb, capsys)
    assert rc == 1 and [v["refs"] for v in rep["violations"]] == [["U9"]]
    # a row with no attributes would read as one nobody filled in, an error
    (row,) = parts
    assert row["refdes"] == ["RS1", "RS2"] and row["lcsc"] == "C185817"
    assert row["mpn"] == "RLM25FEER005"
    assert {"name": "Power(Watts)", "value": "2W"} in row["attributes"]
    assert sorted(set(stub)) == ["C000001", "C185817"]
    # made afresh: a part taken off the board leaves the list too
    _board(tmp_path, [("RS1", {"LCSC": "C185817"})])
    rc, _, parts = _from_board(tmp_path, pcb, capsys)
    assert rc == 0 and [p["refdes"] for p in parts] == [["RS1"]]


def test_a_board_naming_no_part_code_asks_nothing(tmp_path, stub, capsys):
    rc, rep, parts = _from_board(tmp_path, _board(
        tmp_path, [("R1", {}), ("Q1", {"MPN": "AO3400A"})]), capsys)
    assert (rc, rep["rows"], parts, stub) == (0, [], None, [])


def test_a_list_from_anywhere_else_is_never_replaced(tmp_path, stub):
    pcb = _board(tmp_path, [("RS1", {"LCSC": "C185817"})])
    d = tmp_path / "parts" / "listings"
    d.mkdir(parents=True)
    mine = json.dumps({"parts": [{"refdes": ["RS1"], "lcsc": "C1"}]})
    (d / "parts.json").write_text(mine, encoding="utf-8")
    assert parts_enrich.main(["--parts", str(d), "--pcb", str(pcb)]) == 2
    assert (d / "parts.json").read_text(encoding="utf-8") == mine


def test_a_dead_search_is_not_asked_for_every_part(tmp_path, stub,
                                                   monkeypatch, capsys):
    """Two failures in a row end the asking. What is cached is still read, what
    was found is written, and the exit says the list is not whole."""
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "C100009.json").write_text(json.dumps(
        {"mpn": "NINE", "attributes": [{"name": "Voltage Rated",
                                        "value": "9V"}]}), encoding="utf-8")
    asked = []

    def dead(code, page=1, page_size=25, part_type=None, strict=False):
        asked.append(code)
        raise ConnectionError("no route to host")
    monkeypatch.setattr(partslib, "live_search", dead)
    pcb = _board(tmp_path, [(f"C{i}", {"LCSC": f"C10000{i}"})
                            for i in range(1, 10)])
    rc, rep, parts = _from_board(tmp_path, pcb, capsys)
    assert rc == 2 and len(asked) == 2
    assert "8 of 9 codes not cached" in rep["error"]
    assert [p["mpn"] for p in parts] == ["NINE"]


def test_one_failed_search_does_not_end_the_asking(tmp_path, stub,
                                                   monkeypatch, capsys):
    real, asked = partslib.live_search, []

    def flaky(code, *a, **k):
        asked.append(code)
        if len(asked) % 2:
            raise ConnectionError("timed out")
        return real(code, *a, **k)
    monkeypatch.setattr(partslib, "live_search", flaky)
    pcb = _board(tmp_path, [
        ("C1", {"LCSC": "C100001"}), ("C2", {"LCSC": "C185817"}),
        ("C3", {"LCSC": "C100003"}), ("C4", {"LCSC": "C100004"}),
        ("C5", {"LCSC": "C100005"})])
    rc, _, parts = _from_board(tmp_path, pcb, capsys)
    assert rc == 2 and len(asked) == 5 and parts[0]["mpn"] == "RLM25FEER005"
