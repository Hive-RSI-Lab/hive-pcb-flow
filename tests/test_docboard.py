"""lib/docboard.py through report_gen.py: do the documents and the layout still
say the same? (#1617)

  - a requirements.md pin table that puts another net on a connector pin than
    its pad carries -> req_pin_table_mismatch, exit 1
  - a pole list beside a connector that is not its pads in order, in the .md
    files and in the built .tex -> connector_pole_order_mismatch, exit 1
  - a part number beside a refdes that parts.json does not have there
    -> doc_part_number_mismatch, a warning, exit 0
  - each with the document that says it right, and the ones that say nothing
    the check can tie to a pad
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import report_gen  # noqa: E402
from lib import docboard  # noqa: E402

BOARD = {
    "J1": ("Conn:Term_1x02", "DC", ["+12V", "GND"], None),
    "J2": ("Conn:Term_1x03", "AUDIO", ["/amp/IN_R", "GND", "/amp/IN_L"], None),
    "J4": ("Conn:Term_1x02", "SPK", ["SPK_L_P", "SPK_L_N"], None),
    "U1": ("Package_SO:HTSSOP-32", "TPA3118", ["+12V", "GND", "SPK_L_P"],
           "C50144"),
    "D1": ("LED_SMD:LED0805-R-RD", "RED", ["+12V", "GND"], "C84256"),
}
PARTS = {"parts": [
    {"mpn": "TPA3118D2DAPR", "lcsc": "C50144", "refdes": ["U1"]},
    {"mpn": "KT-0805R", "lcsc": "C84256"},      # refdes from the LCSC number
]}


def board_text(parts: dict = BOARD) -> str:
    out = ['(kicad_pcb (version 20240108) (generator "test")']
    for ref, (lib, value, nets, lcsc) in parts.items():
        out.append(f'  (footprint "{lib}" (layer "F.Cu")\n'
                   f'    (property "Reference" "{ref}" (at 0 0 0))\n'
                   f'    (property "Value" "{value}" (at 0 1 0))')
        if lcsc:
            out.append(f'    (property "LCSC" "{lcsc}" (at 0 2 0))')
        out += [f'    (pad "{n}" smd rect (at {n} 0) (size 1 1) '
                f'(layers "F.Cu") (net {n} "{net}"))'
                for n, net in enumerate(nets, 1)]
        out.append("  )")
    return "\n".join(out) + "\n)\n"


def workspace(tmp_path: Path, req: str = "", blocks: str = "",
              board: str | None = None) -> Path:
    ws = tmp_path / "amp"
    for d in ("kicad", "architecture", "brief"):
        (ws / d).mkdir(parents=True)
    # P1: no later artifact is due, so only the documents can fail the build
    (ws / "state.json").write_text(json.dumps(
        {"board": "amp", "phase": "P1", "gates": {}, "human": []}),
        encoding="utf-8")
    (ws / "brief" / "brief.md").write_text("# Brief: amp\n\nAn amplifier.\n",
                                           encoding="utf-8")
    (ws / "requirements.md").write_text("# Requirements\n\n" + req + "\n",
                                        encoding="utf-8")
    (ws / "architecture" / "blocks.md").write_text(
        "# Blocks\n\n" + blocks + "\n", encoding="utf-8")
    (ws / "kicad" / "amp.kicad_pcb").write_text(board or board_text(),
                                                encoding="utf-8")
    (ws / "kicad" / "parts.json").write_text(json.dumps(PARTS),
                                             encoding="utf-8")
    return ws


def findings(tmp_path, **docs) -> list[tuple[str, str]]:
    return [(f["kind"], f["ref"]) for f in docboard.check(
        workspace(tmp_path, **docs), "amp")["findings"]]


def build(ws: Path, tmp_path: Path, capsys) -> tuple[int, dict]:
    out = tmp_path / "report.json"
    code = report_gen.main(["--workspace", str(ws), "--tex-only",
                            "--out", str(out)])
    capsys.readouterr()
    return code, json.loads(out.read_text(encoding="utf-8"))


# ------------------------------------------------------- through report_gen

GOOD_TABLE = ("| Ref | Pin | Net |\n|---|---|---|\n| J1 | 1 | +12V |\n"
              "| J1 | 2 | GND |\n")
SWAPPED_TABLE = ("| Ref | Pin | Net |\n|---|---|---|\n| J1 | 1 | GND |\n"
                 "| J1 | 2 | +12V |\n")


def test_agreeing_documents_pass(tmp_path, capsys):
    ws = workspace(tmp_path, req=GOOD_TABLE + "\nJ2 takes R / GND / L.\n",
                   blocks="U1 (TPA3118D2DAPR) drives J4 (+ / -).")
    code, payload = build(ws, tmp_path, capsys)
    assert (code, payload["status"]) == (0, "pass")
    assert payload["doc_check"]["findings"] == []
    assert payload["doc_check"]["board"] == "kicad/amp.kicad_pcb"
    assert payload["doc_check"]["docs"] == [
        "requirements.md", "architecture/blocks.md", payload["tex"]]


def test_pin_table_mismatch_fails_the_build(tmp_path, capsys):
    code, payload = build(workspace(tmp_path, req=SWAPPED_TABLE), tmp_path,
                          capsys)
    assert (code, payload["status"]) == (1, "violations")
    found = payload["doc_check"]["findings"]
    assert [(f["kind"], f["severity"], f["ref"], f["pin"], f["line"])
            for f in found] == [
        ("req_pin_table_mismatch", "error", "J1", "1", 5),
        ("req_pin_table_mismatch", "error", "J1", "2", 6)]
    assert "puts GND on J1 pin 1" in found[0]["msg"]
    assert "carries +12V" in found[0]["msg"]


def test_pole_order_mismatch_fails_the_build(tmp_path, capsys):
    ws = workspace(tmp_path, req="Audio comes in on J2 (L / GND / R).")
    code, payload = build(ws, tmp_path, capsys)
    assert (code, payload["status"]) == (1, "violations")
    # the .tex may quote requirements.md: the same list is told once
    (f,) = payload["doc_check"]["findings"]
    assert (f["kind"], f["severity"], f["doc"], f["ref"]) == (
        "connector_pole_order_mismatch", "error", "requirements.md", "J2")
    assert "pad 1 carries /amp/IN_R" in f["msg"]


def test_part_number_mismatch_is_a_warning(tmp_path, capsys):
    ws = workspace(tmp_path, blocks="The amplifier U1 (TPA3116D2) runs at 12 V.")
    code, payload = build(ws, tmp_path, capsys)
    assert (code, payload["status"]) == (0, "pass")
    (f,) = payload["doc_check"]["findings"]
    assert (f["kind"], f["severity"], f["ref"], f["said"], f["mpn"]) == (
        "doc_part_number_mismatch", "warning", "U1", "TPA3116D2",
        "TPA3118D2DAPR")
    assert f["msg"] in payload["warnings"]


def test_no_board_yet_judges_nothing(tmp_path, capsys):
    ws = workspace(tmp_path, req=SWAPPED_TABLE)
    (ws / "kicad" / "amp.kicad_pcb").unlink()
    code, payload = build(ws, tmp_path, capsys)
    assert code == 0
    assert payload["doc_check"] == {"board": None, "docs": [], "findings": []}


# ------------------------------------------------------------ 1. pin tables

PIN = ("req_pin_table_mismatch", "J1")


@pytest.mark.parametrize("table", [
    # the connector is named by the heading, the net column is "Signal"
    "## Power input J1\n\n| Pin | Signal |\n|---|---|\n| 1 | GND |\n",
    # by the line above, pin and refdes in one cell, a merged cell
    "The DC input:\n\n| Pad | Net |\n|:--|:--|\n| J1.1 | `GND` |\n",
    "| Conn | Pin | Net |\n|---|---|---|\n| J1 | 2 | GND |\n| | 1 | GND |\n",
])
def test_pin_table_forms(tmp_path, table):
    assert findings(tmp_path, req=table) == [PIN]


@pytest.mark.parametrize("table", [
    GOOD_TABLE,
    # a net's hierarchy path and case are not a difference
    "| Ref | Pin | Net |\n|---|---|---|\n| J2 | 1 | in_r |\n",
    # a signal column in words is not a net of the board
    "| Ref | Pin | Signal |\n|---|---|---|\n| J1 | 1 | supply |\n",
    # no connector is named, or the pin is not on it
    "| Pin | Net |\n|---|---|\n| 1 | GND |\n",
    "| Ref | Pin | Net |\n|---|---|---|\n| J1 | 7 | GND |\n",
])
def test_pin_tables_left_alone(tmp_path, table):
    assert findings(tmp_path, req=table) == []


# ------------------------------------------------------------ 2. pole lists

POLES = "connector_pole_order_mismatch"


@pytest.mark.parametrize("text, ref", [
    ("Speaker left on J4: - / +.", "J4"),
    ("J2 is a 3-way terminal with poles (L, GND, R).", "J2"),
    ("| J1 | GND / +12V | screw terminal |", "J1"),
    ("J1 has poles (+12V, GND, EN).", "J1"),       # a pole the board lacks
])
def test_pole_order_forms(tmp_path, text, ref):
    assert findings(tmp_path, blocks=text) == [(POLES, ref)]


@pytest.mark.parametrize("text", [
    "J2 R / GND / L, J4 + / -, J1 (+12V / GND).",
    "J2 has poles (IN_R, GND, IN_L).",
    "J2 was L / GND / R on the first board.",       # said of an older board
    "J2 is not L / GND / R.",
    "J1 or J2 / J4 take 0.5 / 1.5 mm2 wire.",
    "J2 accepts L / R signals.",                    # shorter than J2
])
def test_pole_lists_left_alone(tmp_path, text):
    assert findings(tmp_path, blocks=text) == []


def test_pole_list_in_the_tex(tmp_path):
    ws = workspace(tmp_path)
    tex = ws / "amp-design-doc.tex"
    tex.write_text(r"J2 & audio in & L / GND / R \\" + "\n", encoding="utf-8")
    (f,) = docboard.check(ws, "amp", tex)["findings"]
    assert (f["kind"], f["doc"], f["line"]) == (POLES, tex.name, 1)


# ---------------------------------------------------------- 3. part numbers

PART = "doc_part_number_mismatch"


@pytest.mark.parametrize("text, ref", [
    ("| U1 | TPA3116D2DAD | amplifier |", "U1"),
    ("D1 is the KT-0603R indicator.", "D1"),        # refdes by LCSC number
])
def test_part_number_forms(tmp_path, text, ref):
    assert findings(tmp_path, blocks=text) == [(PART, ref)]


@pytest.mark.parametrize("text", [
    "U1 is the TPA3118D2.",                         # the same base part
    "| D1 | KT-0805R | LED0805-R-RD |",             # its own footprint
    "U1 replaces the TPA3116D2.",
    "U1 was a TPA3116D2 before.",
    "U1 meets IEC 62368-1 and runs at 400kHz from 3V3.",
    "| 5 | U1 switching | `0.5*12*3*20n*500k` | 0.180 |",   # a sum, not a part
])
def test_part_numbers_left_alone(tmp_path, text):
    assert findings(tmp_path, blocks=text) == []
