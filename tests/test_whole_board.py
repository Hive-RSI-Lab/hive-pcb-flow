"""A fault of the whole board is one finding, first in the report: the print of
a side off its parts (lib/print_shift.py) and every via bare (check_wicking)."""
import json
import sys
from pathlib import Path

import pytest
import sexpdata
import yaml
from shapely.geometry import box

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "golden"
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "lib"),
                str(GOLDEN / "mutations")]
import check_silk  # noqa: E402
import check_wicking  # noqa: E402
import checklib  # noqa: E402
import cluster_violations  # noqa: E402
import dfm_check  # noqa: E402
import print_shift  # noqa: E402
import silk_layer_shifted  # noqa: E402
import verify_all  # noqa: E402
import via_hole_too_big  # noqa: E402
import vias_all_open  # noqa: E402

BLINKY = GOLDEN / "blinky2" / "blinky2.kicad_pcb"
TEXT = BLINKY.read_text(encoding="utf-8")


def silk(tmp_path, text):
    p = tmp_path / "blinky2.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return check_silk.run(["--pcb", str(p)])[0]["violations"]


def wick(tmp_path, text):
    p = tmp_path / "blinky2.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    vios, _seen = check_wicking.check(p)
    return checklib.report("check_wicking", p, vios)["violations"]


@pytest.mark.parametrize("move", [(1.27, 2.54), (-0.5, 0.0), (0.0, -3.0)])
def test_a_shifted_print_is_one_finding_and_the_rest_stays(tmp_path, move):
    clean = silk(tmp_path, TEXT)
    first, *rest = silk(tmp_path, silk_layer_shifted.surgery(TEXT, move)[0])
    assert (first["kind"], first["severity"]) == ("silk_layer_shifted", "error")
    assert first["offset_mm"] == pytest.approx(move, abs=0.05)
    assert first["layer"] == "F.SilkS"
    # what was wrong before the move is still told, nothing else is
    assert [(v["kind"], v["refs"]) for v in rest] == \
        [(v["kind"], v["refs"]) for v in clean]


def test_the_message_says_where_to_move_it(tmp_path):
    msg = silk(tmp_path, silk_layer_shifted.surgery(TEXT)[0])[0]["msg"]
    assert "1.27 mm too far right and 2.54 mm too low" in msg
    assert "Move everything on F.SilkS 1.27 mm left and 2.54 mm up" in msg
    assert "9 findings about single pieces of print go away" in msg


def test_moved_back_gives_the_board_as_it_was():
    def places(root):
        return [tuple(round(c, 3) for c in s.geom.bounds)
                for s in check_silk.parse_silk(root)]
    moved = sexpdata.loads(silk_layer_shifted.surgery(TEXT)[0])
    before = json.dumps(places(moved))
    back = places(print_shift.moved_back(
        moved, {"F": {"dx": 1.27, "dy": 2.54}}))
    want = places(sexpdata.loads(TEXT))
    assert len(back) == len(want) > 30
    for a, b in zip(back, want):
        assert a == pytest.approx(b, abs=0.002)
    assert json.dumps(places(moved)) == before    # the input isn't touched


def test_a_print_in_place_is_not_called_shifted(tmp_path):
    for pcb in sorted(GOLDEN.glob("*/*.kicad_pcb")):
        assert not print_shift.find(sexpdata.loads(
            pcb.read_text(encoding="utf-8"))), pcb.name
    # inside what a fab's own print wanders
    near = silk_layer_shifted.surgery(TEXT, (0.15, 0.1))[0]
    assert "silk_layer_shifted" not in {v["kind"] for v in silk(tmp_path, near)}


def part(name, x, off, n):
    return (f'(footprint "{name}" (layer "F.Cu") (at {x} 0 {90 * n})'
            f'(fp_line (start {-1 + off} 1) (end {1 + off} 1) (layer "F.SilkS"))'
            f'(fp_line (start {-1 + off} -1) (end {1 + off} -1) (layer "F.SilkS"))'
            '(fp_rect (start -1 -1) (end 1 1) (layer "F.Fab")))')


def board(parts):
    return sexpdata.loads("(kicad_pcb " + " ".join(
        part(name, 5 * i, off, turn)
        for i, (name, off, turn) in enumerate(parts)) + ")")


def test_parts_that_differ_are_no_shift():
    abcd = "abcd"
    assert print_shift.find(board([(n, 1.0, 0) for n in abcd]))
    # one library part drawn off its middle, used many times
    assert not print_shift.find(board([("a", 1.0, 0)] * 9 + [("b", 0, 0)]))
    # the same offset in each part's own frame, the parts turned: not a layer's
    assert not print_shift.find(board([(n, 1.0, i) for i, n in enumerate(abcd)]))
    # half of the parts
    assert not print_shift.find(board(
        [(n, 1.0, 0) for n in abcd] + [(n + "2", 0, 0) for n in abcd]))
    # too few to tell
    assert not print_shift.find(board([(n, 1.0, 0) for n in "abc"]))


class Layer:
    def __init__(self, shape):
        self.shape, self.trace_lines = shape, []

    def union(self):
        return self.shape


class Fab:
    def __init__(self, print_, openings):
        self.s, self.m = print_, openings

    def silk(self, side):
        return Layer(self.s) if side == "F" else None

    def mask(self, side):
        return Layer(self.m) if side == "F" else None


def test_dfm_check_folds_the_gerber_findings_too(tmp_path):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb " + " ".join(
        part(n, 5 * i, 1.0, 0) for i, n in enumerate("abcde")) + ")")
    # five pads the moved print now covers, and one it covers either way
    pads = [box(5 * i + 1.6, 0.8, 5 * i + 2, 1.2) for i in range(5)]
    both = box(40, 0, 43, 1)
    ink = [box(5 * i, 0.9, 5 * i + 2, 1.1) for i in range(5)] + [box(40, 0, 43, 1)]
    union = dfm_check.unary_union
    vios = []
    dfm_check.check_silk(Fab(union(ink), union([*pads, both])), {}, vios, pcb=pcb)
    assert [v["kind"] for v in vios] == ["silk_layer_shifted", "dfm_silk_over_pad"]
    assert vios[0]["left_out"] == 5 and vios[1]["pos"][0] > 39
    # a print that is off in the board but not in the gerbers folds nothing
    ink = [box(5 * i + 1.6, 0.8, 5 * i + 1.9, 1.2).buffer(1.2) for i in range(5)]
    vios = []
    dfm_check.check_silk(Fab(union(ink), union(pads)), {}, vios, pcb=pcb)
    assert {v["kind"] for v in vios} == {"dfm_silk_over_pad"}


# ---------------------------------------------------------------------- vias

def test_all_vias_open_is_one_finding_first(tmp_path):
    first, *rest = wick(tmp_path, vias_all_open.surgery(TEXT)[0])
    assert (first["kind"], first["severity"]) == ("vias_all_open", "warning")
    assert (first["vias"], first["vias_open"]) == (25, 25)
    assert first["sides"] == ["F", "B"]
    assert "each via says otherwise by itself" in first["msg"]
    # the two that drain a pad keep their place, and the first one counts them
    assert {v["kind"] for v in rest} == {"wick_via_mask_web"}
    assert f"{len(rest)} places where an open via does harm" in first["msg"]


def test_open_by_the_board_setting_on_one_side(tmp_path):
    text = TEXT.replace("(tenting\n\t\t\t(front yes)", "(tenting\n\t\t\t(front no)")
    assert text != TEXT
    first = wick(tmp_path, text)[0]
    assert first["kind"] == "vias_all_open" and first["sides"] == ["F"]
    assert "open on the top" in first["msg"]
    assert "Set the vias to tented in the board setup" in first["msg"]


def test_some_open_or_all_closed_is_no_whole_board_fault(tmp_path):
    def kinds(text):
        return {v["kind"] for v in wick(tmp_path, text)}
    assert "vias_all_open" not in kinds(TEXT)
    assert "vias_all_open" not in kinds(vias_all_open.surgery(TEXT, 0.8)[0])
    filled = vias_all_open.surgery(TEXT)[0].replace(
        "\t\t(filling no)", "\t\t(filling yes)")
    assert "vias_all_open" not in kinds(filled)


OPEN = vias_all_open.OPEN
AT = "\t\t(at 117.5 122)\n"


def big(text, **size):
    return via_hole_too_big.surgery(text, **size)[0]


def test_a_covered_via_with_a_large_hole(tmp_path):
    (v,) = [v for v in wick(tmp_path, big(TEXT))
            if v["kind"] == "via_hole_too_big_for_mask"]
    assert (v["severity"], v["vias"], v["drill_mm"], v["net"]) == (
        "warning", 1, 0.7, "GND")
    assert tuple(v["pos"]) == (117.5, 122) and v["at"] == [[117.5, 122]]
    assert "1 via with a hole of 0.7 mm is to be covered by solder mask" \
        in v["msg"]
    # the limit is the fab table's
    caps = yaml.safe_load((ROOT / "reference" / "jlc_capabilities.yaml")
                          .read_text(encoding="utf-8"))
    assert v["max_mm"] == caps["board"]["max_covered_via_hole_mm"]


def test_two_large_vias_are_one_finding_the_larger_first(tmp_path):
    text = big(TEXT).replace(
        "\t\t(at 110.1 103.7)\n\t\t(size 0.6)\n\t\t(drill 0.3)",
        "\t\t(at 110.1 103.7)\n\t\t(size 1.5)\n\t\t(drill 1)")
    (v,) = [v for v in wick(tmp_path, text)
            if v["kind"] == "via_hole_too_big_for_mask"]
    assert v["vias"] == 2 and v["at"] == [[110.1, 103.7], [117.5, 122]]
    assert "2 vias with a hole of 0.7 to 1 mm are" in v["msg"]


@pytest.mark.parametrize("text", [
    TEXT,
    big(TEXT, hole=0.5),                                     # JLC covers it
    big(TEXT).replace(AT, AT + OPEN),                        # open both sides
    big(TEXT).replace(AT, AT + "\t\t(filling yes)\n"),       # filled
], ids=["as it was", "0.5 mm", "open", "filled"])
def test_holes_mask_need_not_close(tmp_path, text):
    assert "via_hole_too_big_for_mask" not in {
        v["kind"] for v in wick(tmp_path, text)}


def test_a_large_hole_covered_on_one_side_only(tmp_path):
    one = OPEN.replace("back no", "back yes")
    assert "via_hole_too_big_for_mask" in {
        v["kind"] for v in wick(tmp_path, big(TEXT).replace(AT, AT + one))}


def test_it_leads_the_merged_report_and_the_clusters():
    def v(kind, sev, **more):
        return checklib.violation("c", sev, (1, 1), None, None, [], kind, "c",
                                  kind=kind, **more)
    small = [v("clearance", "error"), v("clearance", "error")]
    whole = v("vias_all_open", "warning", scope="board")

    def res(name, vios):
        return {"name": name, "status": "violations", "violations": vios,
                "counts": {}, "report": None}
    merged = verify_all.merge("b", [res("a", small), res("c", [whole])])
    assert [x["kind"] for x in merged["violations"]] == \
        ["vias_all_open", "clearance", "clearance"]
    got = cluster_violations.cluster([*small, whole], 5)
    assert [c["kinds"] for c in got] == [["vias_all_open"], ["clearance"]]
