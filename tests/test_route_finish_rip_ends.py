"""k5346: a join must not end on copper the same pass ripped.

The maze pass found the two ends of every open join before its first search.
When a later join ripped one of those ends off the board, the join still aimed
at it: on optics-lite two vias were laid where the ripped tracks had met.
Nothing of their own net touched them, KiCad saved them on the pour's net, and
route_edit's check threw the pass away (#2100).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parent / "scripts" / "lib"))

import geom  # noqa: E402
import route_finish as rf  # noqa: E402
from test_route_finish import _board, _pad, _pair, _plan, _seg  # noqa: E402

B_PAIR = ("Track [BUS] on F.Cu, length 14 mm", "Track [BUS] on B.Cu, length 9 mm")


def _wall(gap_f, gap_b, top_pad=True):
    """A wall down x=15 on both layers. BUS holds F.Cu above gap_f and B.Cu
    below gap_b, W (locked) the rest, so SIG gets across only by ripping
    BUS's F.Cu track."""
    body = _pad("U1", 12, 10, "SIG") + _pad("U2", 18, 10, "SIG")
    if top_pad:
        body += _pad("U3", 15, 2, "BUS")
    body += _pad("U4", 15, 27, "BUS").replace('"F.Cu"', '"B.Cu"')
    body += _seg(15, 0.4, 15, gap_f, 0.25, "F.Cu", "BUS", "u-bf")
    body += _seg(15, gap_b, 15, 27, 0.25, "B.Cu", "BUS", "u-bb")
    for y1, y2, ly in ((gap_f + 0.6, 29.9, "F.Cu"), (0.1, gap_b - 0.6, "B.Cu")):
        body += _seg(15, y1, 15, y2, 0.25, ly, "W", f"u-w{ly[0]}").replace(
            " (uuid", " (locked yes) (uuid")
    return body


def _run(tmp_path, body, gap_f, gap_b):
    rip: list = []
    pcb = _board(tmp_path, body, dru=None)
    _, jobs = _plan(pcb, [
        _pair("SIG", (12, 10), (18, 10)),
        _pair("BUS", (15, gap_f), (15, gap_b), *B_PAIR)],
        rip_board=True, ripped_out=rip)
    assert rip == ["u-bf"]
    return {j["net"]: j for j in jobs}


def _after(tmp_path, body, jobs):
    """The board with the rip and the ops in it."""
    text = "".join(ln for ln in body.splitlines(True) if '"u-bf"' not in ln)
    for j in jobs.values():
        for op in j.get("ops", []):
            if op["op"] == "add_track":
                text += _seg(*op["start"], *op["end"], op["width"],
                             op["layer"], op["net"])
            else:
                x, y = op["at"]
                text += (f'  (via (at {x} {y}) (size {op["size"]}) (drill '
                         f'{op["drill"]}) (layers "F.Cu" "B.Cu")'
                         f' (net "{op["net"]}"))\n')
    d = tmp_path / "after"
    d.mkdir()
    return geom.BoardGeom.from_file(_board(d, text, dru=None))


def test_a_join_laid_on_copper_ripped_later_is_laid_again(tmp_path):
    # BUS wants only a via at (15, 15) and goes first; SIG then takes the
    # track above it
    body = _wall(15, 15)
    jobs = _run(tmp_path, body, 15, 15)
    assert jobs["SIG"]["ripped_nets"] == ["BUS"]
    assert jobs["BUS"]["status"] == "routed"
    assert len(rf.net_islands(_after(tmp_path, body, jobs), "BUS")) == 1


def test_a_join_searched_after_the_rip_goes_for_what_is_left(tmp_path):
    body = _wall(15, 23)        # SIG's 5 mm gap is the shorter, so it's first
    jobs = _run(tmp_path, body, 15, 23)
    assert jobs["BUS"]["status"] == "routed"
    assert len(rf.net_islands(_after(tmp_path, body, jobs), "BUS")) == 1


def test_a_join_whose_end_is_all_ripped_is_not_laid(tmp_path):
    for i, gap_b in enumerate((15, 23)):
        d = tmp_path / str(i)
        d.mkdir()
        jobs = _run(d, _wall(15, gap_b, top_pad=False), 15, gap_b)
        assert jobs["SIG"]["status"] == "routed"
        assert jobs["BUS"]["status"] == "skipped"
        assert "ops" not in jobs["BUS"]
        assert jobs["BUS"]["reason"] == "its copper was ripped in this pass"


def test_a_join_clear_of_the_rip_stays_as_laid(tmp_path):
    """BUS's second join, between U4's track and a pad beside it, doesn't use
    the ripped track."""
    body = _wall(15, 15) + _pad("U5", 18, 25, "BUS")
    pcb = _board(tmp_path, body, dru=None)
    pairs = [_pair("BUS", (18, 25), (15, 25), "Pad 1 [BUS] of U5 on F.Cu",
                   B_PAIR[1])]
    _, alone = _plan(pcb, pairs, rip_board=True, ripped_out=[])
    _, jobs = _plan(pcb, pairs + [_pair("SIG", (12, 10), (18, 10))],
                    rip_board=True, ripped_out=[])
    assert jobs[0]["status"] == alone[0]["status"] == "routed"
    assert jobs[0]["ops"] == alone[0]["ops"]
