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

import pytest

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


# ---------------------------------------------------------------- #2100

def _width(net, n=1):
    return [{"source": "drc", "check": "track_width", "severity": "error",
             "net": net, "items": ITEMS}] * n


def _with(drc, *errors):
    return {"violations": drc["violations"] + [e for es in errors for e in es]}


def _run(tmp_path, start, **kw):
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    facts = rf.finish_staged(Path("kicad-cli"), staged, start, **kw)
    assert not list(tmp_path.glob("*_maze_*"))
    return staged, facts


def test_one_net_with_a_new_error_costs_only_its_own_join(tmp_path,
                                                          monkeypatch):
    """The 248-net board: two track-width errors undid 136 joins. Of five
    joins E's ends too narrow, so E goes and the other four stay."""
    five = [_join(n) for n in "ABCDE"]
    _script(monkeypatch, [("pass", five, _with(_drc(), _width("E")))])
    laid = _apply_fakes(monkeypatch, [_drc(E=1)])
    staged, facts = _run(tmp_path, _drc(A=1, B=1, C=1, D=1, E=1), passes=1)
    assert staged.read_text() == "start track:A track:B track:C track:D"
    assert facts["kept"] is True and facts["unconnected_after"] == 1
    assert facts["dropped_nets"] == ["E"]
    entry = facts["passes"][0]
    assert entry["kept"] is True and entry["dropped_nets"] == ["E"]
    assert entry["by_status"] == {"routed": 4, "dropped": 1}
    assert len(laid) == 1


def test_a_pass_still_worse_without_the_bad_net_is_undone(tmp_path,
                                                          monkeypatch):
    """Without E the error only moves to another net each time: after
    OWNER_TRIES the pass goes, as it did before."""
    five = [_join(n) for n in "ABCDE"]
    _script(monkeypatch, [("pass", five, _with(_drc(), _width("E")))])
    laid = _apply_fakes(monkeypatch, [_with(_drc(E=1), _width("D")),
                                      _with(_drc(E=1, D=1), _width("C"))])
    staged, facts = _run(tmp_path, _drc(A=1, B=1, C=1, D=1, E=1), passes=1)
    assert staged.read_text() == "start" and facts["kept"] is False
    assert facts["unconnected_after"] == 5 and "dropped_nets" not in facts
    assert facts["passes"][0]["kept"] is False
    assert len(laid) == rf.OWNER_TRIES


def test_an_error_no_join_of_the_pass_owns_undoes_the_pass(tmp_path,
                                                           monkeypatch):
    _script(monkeypatch, [("pass", [_join("A")],
                           _with(_drc(), _width("Z")))])
    laid = _apply_fakes(monkeypatch, [])
    staged, facts = _run(tmp_path, _drc(A=1), passes=1)
    assert staged.read_text() == "start" and facts["kept"] is False
    assert laid == []


def test_a_join_that_ripped_the_bad_net_goes_with_its_rip(tmp_path,
                                                          monkeypatch):
    """E's error came from A's rip of it: A and its rip are left out, and E
    isn't counted as ripped."""
    rip = {**_join("A"), "rip_uuids": ["u1"], "ripped_nets": ["E"]}
    _script(monkeypatch, [("pass", [rip, _join("B")],
                           _with(_drc(E=1), _width("E")))])
    laid = _apply_fakes(monkeypatch, [_drc(A=2)])
    staged, facts = _run(tmp_path, _drc(A=2, B=1), passes=1)
    assert staged.read_text() == "start track:B"
    assert facts["dropped_nets"] == ["A"] and "rip_split_undone" not in facts
    assert laid == [[{"op": "track", "name": "B"}]]


def test_a_net_dropped_then_joined_later_is_not_reported(tmp_path,
                                                         monkeypatch):
    _script(monkeypatch, [
        ("pass", [_join("A"), _join("E")], _with(_drc(), _width("E"))),
        ("E by another way", [_join("E")], _drc()),
    ])
    _apply_fakes(monkeypatch, [_drc(E=1)])
    staged, facts = _run(tmp_path, _drc(A=1, E=1), passes=2)
    assert facts["unconnected_after"] == 0 and "dropped_nets" not in facts


def test_a_split_goes_back_to_the_last_pass_that_left_all_whole(tmp_path,
                                                                monkeypatch):
    """Pass 1 rips B, pass 2 brings it back: that board is safe. The split
    of D in pass 3 goes back to it, not to before the first rip."""
    _script(monkeypatch, [
        ("A in", [_rip_job("A", ["B"])], _drc(B=1, C=2)),
        ("B back", [{"net": "B", "status": "routed"}], _drc(C=2)),
        ("C in", [_rip_job("C", ["D"])], _drc(D=1)),
        ("D fails", [{"net": "D", "status": "failed"}], _drc(D=1)),
    ])
    staged, facts = _run(tmp_path, _drc(A=3, C=2), passes=5)
    assert facts["rip_split_undone"] == {"D": [0, 1]}
    assert staged.read_text() == "B back" and facts["kept"] is True
    assert facts["unconnected_after"] == 2


def _two_rips(monkeypatch, drcs):
    """A rips B, which comes back in pass 2; C rips D, which never does."""
    a = {**_join("A"), "rip_uuids": ["uB"], "ripped_nets": ["B"]}
    c = {**_join("C"), "rip_uuids": ["uD"], "ripped_nets": ["D"]}
    b = {**_join("B"), "laid": ["id-B"]}
    _script(monkeypatch, [
        ("rips", [a, c], _drc(B=1, D=1)),
        ("B back", [b, {"net": "D", "status": "failed"}], _drc(D=1)),
    ])
    return _apply_fakes(monkeypatch, drcs)


def test_a_rip_whose_net_came_back_outlives_another_nets_split(tmp_path,
                                                               monkeypatch):
    laid = _two_rips(monkeypatch, [_drc(C=2)])
    staged, facts = _run(tmp_path, _drc(A=3, C=2), passes=2)
    assert facts["rip_split_undone"] == {"D": [0, 1]}
    assert staged.read_text() == "start track:A track:B remove:uB"
    assert facts["rip_joins_back"]["with_rips"] is True
    assert facts["unconnected_after"] == 2 and facts["kept"] is True
    assert facts["dropped_nets"] == ["C"] and len(laid) == 1


def test_rips_laid_again_that_split_a_net_fall_back_to_plain_joins(
        tmp_path, monkeypatch):
    """Laid again, A's rip leaves B open: only joins that ripped nothing
    may stay, and here B's own join is one of A's making, so none is."""
    _two_rips(monkeypatch, [_drc(B=1, C=2)])
    staged, facts = _run(tmp_path, _drc(A=3, C=2), passes=2)
    assert facts["rip_joins_back"]["split"] == {"B": [0, 1]}
    assert staged.read_text() == "start" and facts["kept"] is False
    assert facts["unconnected_after"] == 5


def test_a_rip_of_copper_an_earlier_pass_laid_is_not_laid_twice():
    """Pass 2's rip took one of the two tracks pass 1 laid for A."""
    a = {**_join("A"), "ops": [{"name": "A1"}, {"name": "A2"}],
         "laid": ["i1", "i2"]}
    b = {**_join("B"), "rip_uuids": ["i2", "old"], "ripped_nets": ["A"],
         "laid": ["i3"]}
    again, out = rf._pick_joins([[a], [b]], set(), True)
    assert [j["ops"] for j in again] == [[{"name": "A1"}], b["ops"]]
    assert again[1]["rip_uuids"] == ["old"] and out == set()


def test_joins_come_back_after_a_provisional_undo(tmp_path, monkeypatch):
    """A's rip never pays off, so the provisional passes go. B's join in
    the same pass had nothing to do with it and is laid again."""
    a = {**_join("A"), "rip_uuids": ["uD"], "ripped_nets": ["D"]}
    _script(monkeypatch, [
        ("rips", [a, _join("B")], _drc(D=2)),
        ("D fails", [{"net": "D", "status": "failed"}], _drc(D=2)),
    ])
    _apply_fakes(monkeypatch, [_drc(A=1)])
    staged, facts = _run(tmp_path, _drc(A=1, B=1), passes=2)
    assert facts["provisional_undone"] is True
    assert staged.read_text() == "start track:B"
    assert facts["kept"] is True and facts["unconnected_after"] == 1


def _apply(tmp_path, monkeypatch, jobs, rip, answers):
    """_apply_jobs with route_edit giving the answers in turn."""
    import route_edit
    staged = tmp_path / "b.kicad_pcb"
    staged.write_text("start")
    seen, it = [], iter(answers)

    def apply_ops(staged, ops):
        seen.append([o.get("name") or o["uuid"] for o in ops])
        said = next(it)
        if said:
            raise rf.CheckError(said)
        return [{"uuid": "id-" + o["name"]} if "name" in o else {}
                for o in ops]
    monkeypatch.setattr(route_edit, "apply_ops", apply_ops)
    monkeypatch.setattr(rf.kc, "run_drc", lambda *a, **k: _drc())
    rf._apply_jobs(Path("kicad-cli"), staged, jobs, rip, {"drc_s": 0.0},
                   parity=False, refill=False)
    return seen


def test_a_join_route_edit_cannot_place_is_left_out(tmp_path, monkeypatch):
    """One via not in the saved board threw a whole pass away. Its join goes
    with the rip only it asked for; the rip B shares stays."""
    jobs = [{**_join("A"), "rip_uuids": ["u1", "u2"]},
            {**_join("B"), "rip_uuids": ["u2"]}]
    seen = _apply(tmp_path, monkeypatch, jobs, ["u1", "u2"], [
        "post-apply verify failed: ops[0]: via at (1, 2) (A) not in saved "
        "board, no via there", None])
    assert seen == [["A", "B", "u1", "u2"], ["B", "u2"]]
    assert jobs[0]["status"] == "not_placed"
    assert "no via there" in jobs[0]["reason"]
    assert jobs[1]["status"] == "routed" and jobs[1]["laid"] == ["id-B"]


@pytest.mark.parametrize("said", [
    "post-apply verify failed: ops[2]: uuid u1 still in saved board",
    "refusing: board is open in KiCad"])
def test_an_apply_error_no_join_owns_is_still_an_error(tmp_path, monkeypatch,
                                                       said):
    jobs = [_join("A"), _join("B")]
    with pytest.raises(rf.CheckError):
        _apply(tmp_path, monkeypatch, jobs, ["u1"], [said])
    assert [j["status"] for j in jobs] == ["routed", "routed"]
