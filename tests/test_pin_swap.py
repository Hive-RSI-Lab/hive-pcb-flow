"""pin_swap: open lines of a part trade interchangeable pins.

Choosing runs without KiCad (--dry-run) on a synthetic part whose lines cross.
The slow tests write the board and have kicad-cli judge it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
import env  # noqa: E402
import geom  # noqa: E402
import pin_swap  # noqa: E402
from test_route_escape import _fp, _pad, board  # noqa: E402

pytest.importorskip("scipy.optimize")

NETS = ["/A", "/B", "/C", "/D"]
GROUP = "1,2,3,4"


def _seg(x0, y0, x1, y1, net, uid, more=""):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width 0.2){more}'
            f' (layer "F.Cu") (net "{net}") (uuid "{uid}"))\n')


def _uid(k):
    return f"00000000-0000-4000-8000-00000000000{k}"


def crossed(tmp_path, nets=NETS, extra="", more=""):
    """U2's pins 1..4 at x 10..16, each with a 2 mm stub down; J2 below has
    the same nets in the opposite order, so every open line crosses."""
    n = len(nets)
    u = "".join(_pad(str(k + 1), 2.0 * k, 0, net, 0.8)
                for k, net in enumerate(nets))
    j = "".join(_pad(str(k + 1), 2.0 * k, 0, net, 0.8)
                for k, net in enumerate(reversed(nets)))
    stubs = "".join(_seg(10 + 2 * k, 20, 10 + 2 * k, 22, net, _uid(k), more)
                    for k, net in enumerate(nets))
    return board(tmp_path, n=2, connector=False, extra=(
        _fp("U2", 10, 20, u, (2 * n, 1)) + _fp("J2", 10, 32, j, (2 * n, 1))
        + stubs + extra))


def swap(pcb, *more, group=GROUP):
    rep, _ = pin_swap.run(["--pcb", str(pcb), "--ref", "U2",
                           "--group", group, *more])
    return rep


def pairs(rep):
    return {s["net"]: (s["from"], s["to"]) for s in rep["swaps"]}


def test_crossed_lines_uncross(tmp_path):
    pcb = crossed(tmp_path)
    before = pcb.read_bytes()
    rep = swap(pcb, "--dry-run")
    assert pairs(rep) == {"/A": ("1", "4"), "/B": ("2", "3"),
                          "/C": ("3", "2"), "/D": ("4", "1")}
    assert rep["crossings"] == {"before": 6, "after": 0}
    assert rep["left_mm"]["after"] < rep["left_mm"]["before"]
    assert pcb.read_bytes() == before and rep["written"] is False


def test_a_pins_stub_goes_with_the_pin(tmp_path):
    ops = swap(crossed(tmp_path), "--dry-run")["ops"]
    pad = {o["pad"]: o["net"] for o in ops if o["op"] == "set_pad_net"}
    stub = {o["uuid"]: o["net"] for o in ops if o["op"] == "set_net"}
    assert pad == {"4": "/A", "3": "/B", "2": "/C", "1": "/D"}
    assert stub == {_uid(int(p) - 1): net for p, net in pad.items()}


def test_groups_do_not_mix(tmp_path):
    rep = swap(crossed(tmp_path), "--group", "3,4", "--dry-run", group="1,2")
    assert pairs(rep) == {"/A": ("1", "2"), "/B": ("2", "1"),
                          "/C": ("3", "4"), "/D": ("4", "3")}


def test_lines_that_do_not_cross_stay(tmp_path):
    rep = swap(crossed(tmp_path), "--dry-run", group="1")
    assert rep["swaps"] == [] and rep["ops"] == []


def test_a_connected_pin_is_left_alone(tmp_path):
    # /A runs all the way: round the others, from pin 1 to J2 pin 4 at x 16
    path = [(10, 22), (6, 22), (6, 36), (16, 36), (16, 32)]
    wire = "".join(_seg(*a, *b, "/A", f"w{k}")
                   for k, (a, b) in enumerate(zip(path, path[1:])))
    rep = swap(crossed(tmp_path, extra=wire), "--dry-run")
    assert rep["fixed"] == {"1": "connected already"}
    assert set(pairs(rep)) == {"/B", "/D"}      # /C is best where it is


@pytest.mark.parametrize("nets, why", [
    (["/A", "/B", "/X_P", "/X_N"], "a pair with /X_"),
    (["/A", "/B", "/C", ""], "nothing else to reach")])
def test_a_pin_that_must_stay_says_why(tmp_path, nets, why):
    rep = swap(crossed(tmp_path, nets=nets), "--dry-run")
    assert why in rep["fixed"]["4"]
    assert set(pairs(rep)) == {"/A", "/B"} or why == "nothing else to reach"
    assert not any(o.get("pad") == "4" for o in rep["ops"])


def test_locked_copper_stays(tmp_path):
    rep = swap(crossed(tmp_path, more=" (locked yes)"), "--dry-run")
    assert set(rep["fixed"].values()) == {"locked copper"}
    assert rep["ops"] == []


def test_net_classes_do_not_mix(tmp_path):
    pcb = crossed(tmp_path)
    pro = pcb.with_suffix(".kicad_pro")
    doc = json.loads(pro.read_text()) if pro.is_file() else {}
    ns = doc.setdefault("net_settings", {})
    ns.setdefault("classes", []).append({"name": "Wide", "track_width": 0.5})
    ns["netclass_patterns"] = [{"pattern": n, "netclass": "Wide"}
                               for n in ("/A", "/B")]
    pro.write_text(json.dumps(doc))
    assert pairs(swap(pcb, "--dry-run")) == {
        "/A": ("1", "2"), "/B": ("2", "1"), "/C": ("3", "4"),
        "/D": ("4", "3")}


def test_bad_arguments_are_refused(tmp_path):
    pcb = crossed(tmp_path)
    for group in ("1,99", "1,2,1"):
        with pytest.raises(pin_swap.CheckError):
            swap(pcb, "--dry-run", group=group)


needs_kicad = pytest.mark.skipif(env.find_kicad_cli() is None,
                                 reason="KiCad not installed")


@needs_kicad
def test_live_swapped_board_is_clean_and_settled(tmp_path):
    pcb = crossed(tmp_path)
    rep = swap(pcb)
    assert rep["violations"] == [] and rep["written"] is True
    bg = geom.BoardGeom.from_file(pcb)
    want = {"1": "/D", "2": "/C", "3": "/B", "4": "/A"}
    assert {p.number: p.net for p in bg.pads_of(ref="U2")} == want
    assert {p.number: p.net for p in bg.pads_of(ref="J2")} == want
    assert {t.uuid: t.net for t in bg.tracks_of()} == {
        _uid(int(p) - 1): net for p, net in want.items()}
    assert swap(pcb, "--dry-run")["swaps"] == []


@needs_kicad
def test_live_fault_leaves_the_board_as_it_was(tmp_path, monkeypatch):
    # a plan that also draws a wire from pin 1 onto pin 2
    pcb = crossed(tmp_path)
    before = pcb.read_bytes()
    real = pin_swap.ops_of
    monkeypatch.setattr(pin_swap, "ops_of", lambda *a: [
        *real(*a), {"op": "add_track", "start": [10, 20], "end": [12, 20],
                    "width": 0.2, "layer": "F.Cu", "net": "/D"}])
    rep = swap(pcb)
    assert rep["written"] is False
    msgs = " ".join(v["msg"] for v in rep["violations"])
    assert "1 new tracks_crossing: the board is unchanged" in msgs, msgs
    assert pcb.read_bytes() == before
