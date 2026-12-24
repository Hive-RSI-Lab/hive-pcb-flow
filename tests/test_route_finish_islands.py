"""#939: route_finish's board rip-up must not leave a ripped net in pieces.

Ripping net B's track to free a path for A joins A, and B comes back
unconnected for the next pass to route again. When no path brings B back,
the board-wide unconnected count can still drop (A had more open items than
B gained), and the pass was kept with B cut in two. The island guard
compares each ripped net's DRC unconnected count with its count before the
rip and sends the run back to the board before its first rip when one went
up. These tests script the passes, so no KiCad is needed.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import route_finish as rf  # noqa: E402

ITEMS = [{"pos": [0, 0]}, {"pos": [1, 1]}]


def _drc(**open_by_net):
    return {"violations": [{"source": "unconnected", "net": n, "items": ITEMS,
                            "severity": "error"}
                           for n, k in open_by_net.items() for _ in range(k)]}


def _script(monkeypatch, passes):
    """passes: [(board text after, jobs, drc after)]; each fake pass writes
    its text to the staged board, as route_edit would."""
    it = iter(passes)

    def one_pass(cli, staged, cur, opts, **kw):
        text, jobs, after = next(it)
        staged.write_text(text)
        return jobs, after, None, ["F.Cu"]
    monkeypatch.setattr(rf, "_one_pass", one_pass)
    monkeypatch.setattr(rf, "_rules_facts", lambda r: {})
    monkeypatch.setattr(rf, "_sweep_dangling",
                        lambda cli, staged, nets, cur, **kw: cur)


def _rip_job(net, ripped):
    return {"net": net, "status": "routed", "rip_uuids": ["u1"],
            "ripped_nets": ripped}


def test_a_ripped_net_left_split_is_undone(tmp_path, monkeypatch):
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    # A had 3 open items; ripping B joins all of A, B ends in 2 pieces and
    # the next pass finds no way back for it
    _script(monkeypatch, [
        ("ripped", [_rip_job("A", ["B"])], _drc(B=1)),
        ("ripped+retry", [{"net": "B", "status": "failed"}], _drc(B=1)),
    ])
    facts = rf.finish_staged(Path("kicad-cli"), staged, _drc(A=3),
                             passes=3)
    assert facts["rip_split_undone"] == {"B": [0, 1]}
    assert staged.read_text() == "start"
    assert facts["kept"] is False
    assert facts["unconnected_after"] == 3
    assert not list(tmp_path.glob("preripnets_*"))


def test_a_ripped_net_routed_back_is_kept(tmp_path, monkeypatch):
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    _script(monkeypatch, [
        ("ripped", [_rip_job("A", ["B"])], _drc(B=1)),
        ("B back", [{"net": "B", "status": "routed"}], _drc()),
    ])
    facts = rf.finish_staged(Path("kicad-cli"), staged, _drc(A=3),
                             passes=3)
    assert "rip_split_undone" not in facts
    assert staged.read_text() == "B back" and facts["kept"] is True


def test_earlier_passes_survive_the_undo(tmp_path, monkeypatch):
    """Only the copper from the first rip on goes: a plain pass before it
    stays."""
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    _script(monkeypatch, [
        ("C routed", [{"net": "C", "status": "routed"}], _drc(A=3)),
        ("ripped", [_rip_job("A", ["B"])], _drc(B=1)),
        ("ripped+retry", [{"net": "B", "status": "failed"}], _drc(B=1)),
    ])
    facts = rf.finish_staged(Path("kicad-cli"), staged, _drc(A=3, C=1),
                             passes=4)
    assert facts["rip_split_undone"] == {"B": [0, 1]}
    assert staged.read_text() == "C routed" and facts["kept"] is True
    assert facts["unconnected_after"] == 3


def test_a_net_already_open_before_its_rip_may_stay_open(tmp_path,
                                                         monkeypatch):
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    _script(monkeypatch, [
        ("ripped", [_rip_job("A", ["B"])], _drc(B=1)),
    ])
    facts = rf.finish_staged(Path("kicad-cli"), staged, _drc(A=3, B=1),
                             passes=1)
    assert "rip_split_undone" not in facts and staged.read_text() == "ripped"


def test_at_the_drc_cap_the_split_is_reported_not_undone(tmp_path,
                                                         monkeypatch):
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    cap = rf.DRC_UNCONNECTED_CAP
    _script(monkeypatch, [
        ("ripped", [_rip_job("A", ["B"])], _drc(B=1, Z=cap - 1)),
    ])
    facts = rf.finish_staged(Path("kicad-cli"), staged,
                             _drc(A=3, Z=cap), passes=1)
    assert facts["rip_split_capped"] == {"B": [0, 1]}
    assert staged.read_text() == "ripped"


def _apply_fakes(monkeypatch, drcs):
    """Joins laid again go through route_edit and DRC: the board text gets
    one word per op, and each DRC is the next of drcs."""
    import route_edit

    laid = []

    def apply_ops(staged, ops):
        laid.append(ops)
        words = [o["op"] + ":" + str(o.get("name") or o.get("uuid"))
                 for o in ops]
        staged.write_text(" ".join([staged.read_text(), *words]))
        return [{"uuid": "id-" + o["name"]} if "name" in o else {}
                for o in ops]
    monkeypatch.setattr(route_edit, "apply_ops", apply_ops)
    it = iter(drcs)
    monkeypatch.setattr(rf.kc, "run_drc", lambda *a, **k:
                        {"violations": []} if k.get("save_board")
                        else next(it))
    return laid


def _join(net):
    return {"net": net, "a": "x", "b": "y", "status": "routed",
            "ops": [{"op": "track", "name": net}]}


def _split_run(tmp_path, monkeypatch, drcs):
    """C and D join without a rip, A by ripping B, and B never comes back."""
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    rip = {**_rip_job("A", ["B"]), "ops": [{"op": "track", "name": "A"}]}
    _script(monkeypatch, [
        ("ripped", [_join("C"), rip, _join("D")], _drc(B=1)),
        ("ripped+retry", [{"net": "B", "status": "failed"}], _drc(B=1)),
    ])
    laid = _apply_fakes(monkeypatch, drcs)
    facts = rf.finish_staged(Path("kicad-cli"), staged,
                             _drc(A=2, C=1, D=1), passes=3)
    assert facts["rip_split_undone"] == {"B": [0, 1]}
    assert not list(tmp_path.glob("*_maze_*"))
    return staged, facts, laid


def test_joins_that_ripped_nothing_outlive_the_undo(tmp_path, monkeypatch):
    """The 10-layer card lost 371 joins of 461 to four split nets."""
    staged, facts, laid = _split_run(tmp_path, monkeypatch, [_drc(A=2)])
    assert staged.read_text() == "start track:C track:D"
    assert facts["kept"] is True and facts["unconnected_after"] == 2
    assert facts["rip_joins_back"] == {
        "tried": 2, "laid": 2, "kept": True, "grew": {},
        "unconnected_before": 4, "unconnected_after": 2}


def test_a_join_that_used_the_ripped_room_is_left_out(tmp_path, monkeypatch):
    """D ran where B's track was: DRC names it against the B that is back,
    so D goes and C stays."""
    short = {"source": "drc", "check": "shorting_items", "severity": "error",
             "net": "D", "items": [{"uuid": "id-D", "pos": [0, 0]}]}
    bad = _drc(A=2)
    bad["violations"].append(short)
    monkeypatch.setattr(rf, "_named_conns", lambda drc, conn: {
        conn[i["uuid"]]: ["shorting_items"] for v in drc["violations"]
        for i in v["items"] if i.get("uuid") in conn})
    staged, facts, laid = _split_run(tmp_path, monkeypatch,
                                     [bad, _drc(A=2, D=1)])
    assert laid[1] == [{"op": "remove", "uuid": "id-D"}]
    assert facts["rip_joins_back"]["laid"] == 1
    assert facts["kept"] is True and facts["unconnected_after"] == 3


def test_joins_that_help_nothing_or_add_an_error_are_not_kept(tmp_path,
                                                              monkeypatch):
    worse = _drc(A=2)
    worse["violations"].append({"source": "drc", "check": "clearance",
                                "severity": "error", "net": "C",
                                "items": ITEMS})
    for i, after in enumerate((_drc(A=2, C=1, D=1), worse)):
        d = tmp_path / str(i)
        d.mkdir()
        staged, facts, _ = _split_run(d, monkeypatch, [after])
        assert staged.read_text() == "start"
        assert facts["kept"] is False and facts["unconnected_after"] == 4
        assert facts["rip_joins_back"]["kept"] is False
