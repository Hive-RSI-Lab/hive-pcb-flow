"""check_tie_path: a tied net's copper on its net tie, away from its own pad."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS / "lib")]

import check_tie_path  # noqa: E402
import geom  # noqa: E402
from test_check_net_tie import GOLD, MUTANTS, art, board, jumper  # noqa: E402

MUT = MUTANTS / "net-tie-crossed" / "blinky2.kicad_pcb"


def bar(layer="F.Cu"):
    """A shunt bar: 20 x 2 mm of copper, a pad at each end (IN, OUT), and a
    sense pad on its lower edge near each end (KP at x -8, KN at x 8)."""
    pads = (("1", -9.5, 0, "IN"), ("2", 9.5, 0, "OUT"),
            ("3", -8, 1.4, "KP"), ("4", 8, 1.4, "KN"))
    return jumper("NT1", groups=("1, 2, 3, 4",), pads=(), bridges={}, extra=[
        art("bar", -10, 10, -1, 1, layer=layer), *(
            f'(pad "{n}" smd rect (at {x} {y}) (size 0.8 0.8) (layers "{layer}") '
            f'(net "{net}") (uuid "NT1-p{n}"))' for n, x, y, net in pads)])


def seg(x0, y0, x1, y1, net, layer="F.Cu"):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width 0.2) '
            f'(layer "{layer}") (net "{net}") (uuid "s{x0}{y0}{x1}{y1}{layer}"))\n')


def _crossed(tmp_path, name, *items):
    p = tmp_path / f"{name}.kicad_pcb"
    p.write_text(board(*items), encoding="utf-8")
    return check_tie_path.crossed(geom.load_board(p))[0]


def test_mutant_sense_trace_through_its_bar_is_caught():
    viols, judged = check_tie_path.crossed(geom.load_board(MUT))
    (v,) = viols
    assert v["kind"] == "net_tie_crossed" and v["severity"] == "error"
    assert v["refs"] == ["NT1"] and v["layer"] == "F.Cu" and v["net"] == "/BOOT0"
    assert v["copper"] == {"track": 1} and v["reach_mm"] > 8 and judged == 2


def test_a_sense_trace_along_its_bar_is_an_error(tmp_path):
    # the bar stands at (50, 40): KP's pad at (42, 41.4), KN's at (58, 41.4)
    (v,) = _crossed(tmp_path, "along", bar(), seg(42, 41.4, 43.4, 40, "KP"),
                    seg(43.4, 40, 56, 40, "KP"), seg(56, 40, 58, 42.5, "KP"))
    assert v["severity"] == "error" and v["net"] == "KP" and v["pads"] == ["3"]
    assert v["reach_mm"] == pytest.approx(14.4, abs=0.3) and "nearer another" in v["msg"]


def test_taps_beside_the_bar_or_under_it_are_quiet(tmp_path):
    assert _crossed(tmp_path, "beside", bar(), seg(42, 41.4, 43, 43, "KP"),
                    seg(43, 43, 60, 43, "KP"), seg(58, 41.4, 58, 43.5, "KN"),
                    seg(35, 40, 40.5, 40, "IN")) == []
    assert _crossed(tmp_path, "under", bar(), seg(42, 40, 56, 40, "KP", "In2.Cu")) == []
    assert len(_crossed(tmp_path, "inner", bar("In2.Cu"),
                        seg(42, 40, 56, 40, "KP", "In2.Cu"))) == 1


def test_a_run_onto_the_bar_nearer_its_own_pad_warns(tmp_path):
    (v,) = _crossed(tmp_path, "short", bar(), seg(58, 41.4, 55.8, 39.5, "KN"))
    assert v["severity"] == "warning" and v["net"] == "KN"
    assert 1 < v["reach_mm"] < 3 and "nearer another" not in v["msg"]


def test_a_via_through_the_bar_counts(tmp_path):
    via = ('  (via (at 50 40) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
           '(net "KP") (uuid "v1"))\n')
    (v,) = _crossed(tmp_path, "via", bar(), via)
    assert v["copper"] == {"via": 1}


def test_cli_contract(tmp_path):
    def cli(pcb):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "check_tie_path.py"), "--pcb", str(pcb)],
            capture_output=True, text=True, timeout=120)
    bad, good, gone = cli(MUT), cli(GOLD), cli(tmp_path / "nope.kicad_pcb")
    assert bad.returncode == 1
    assert [v["kind"] for v in json.loads(bad.stdout)["violations"]] == ["net_tie_crossed"]
    rep = json.loads(good.stdout)
    assert good.returncode == 0 and rep["status"] == "pass"
    assert "no net tie" in rep["nothing_to_judge"]
    assert gone.returncode == 2 and json.loads(gone.stdout)["status"] == "error"
