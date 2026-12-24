"""Checkpoint 3 (placement) waits for the tools' scores and 4 (routing) for the
person (lib/stoplib.py, scripts/picture_stop.py, state.py, order_submit.py).

  - what makes an approval stale and what doesn't       -> test_changes_*
  - an answer needs the person's words, and an approval
    needs pictures of the board as it is                -> test_answer_*
  - routing waits for stop 3; later phases don't        -> test_phase_*
  - the scores open stop 3 for the board they are about,
    and the person's no outranks them                   -> test_judged_*
  - a mark opens an issue that closes only by saying
    what it became                                      -> test_mark_*
  - an order waits for stop 4                           -> test_order_*
  - the pictures, their squares and what they number    -> test_picture_*
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
import order_submit  # noqa: E402
import picture_stop as ps  # noqa: E402
import state as state_mod  # noqa: E402
import stoplib  # noqa: E402
import task_router as tr  # noqa: E402
from _stops import show_board  # noqa: E402

BOARD = "bee"
PARTS = {"R1": (5, 5), "R2": (45, 5), "R3": (5, 20)}


def _fp(ref, at, net, turn=0, layer="F.Cu"):
    return (f'(footprint "R" (layer "{layer}") (at {at[0]} {at[1]} {turn}) '
            f'(property "Reference" "{ref}") (pad "1" smd rect (at 0 0) '
            f'(size 1 1) (layers "{layer}") (net "{net}")))\n')


def _track(pts, net, layer="F.Cu", width=0.25):
    return "".join(
        f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {width}) '
        f'(layer "{layer}") (net "{net}") (uuid "{net}{i}"))\n'
        for i, (a, b) in enumerate(zip(pts, pts[1:])))


def _via(at, net, size=0.6):
    return (f'(via (at {at[0]} {at[1]}) (size {size}) (drill 0.3) '
            f'(layers "F.Cu" "B.Cu") (net "{net}") (uuid "v{at[0]}"))\n')


def text(parts=None, turn=0, side="F.Cu", tracks="", wide=50, drop=()):
    at = {**PARTS, **(parts or {})}
    body = "".join(
        _fp(r, at[r], "GO" if r != "R3" else "ALONE",
            turn if r == "R1" else 0, side if r == "R1" else "F.Cu")
        for r in at if r not in drop)
    return ('(kicad_pcb (version 20240108) (generator "t") '
            '(general (thickness 1.6))\n(layers (0 "F.Cu" signal) '
            '(31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
            f'(gr_rect (start 0 0) (end {wide} 25) (stroke (width 0.1) '
            '(type solid)) (fill none) (layer "Edge.Cuts") (uuid "e"))\n'
            + body + tracks + ")\n")


STRAIGHT = _track([(5, 5), (45, 5)], "GO")


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "boards" / BOARD
    st = state_mod.State.init(w, BOARD)
    st.save()
    put(w, text())
    return w


def put(w, body):
    (w / "kicad" / f"{BOARD}.kicad_pcb").write_text(body, encoding="utf-8")


def cli(w, *args):
    return state_mod.main([args[0], "--workspace", str(w), *args[1:]])


def data(w):
    return json.loads((w / "state.json").read_text(encoding="utf-8"))


def to_phase(w, phase):
    st = state_mod.State.load(w / "state.json")
    st.data["phase"] = phase
    st.save()


def snap(tmp_path, body, cp="4"):
    p = tmp_path / "s.kicad_pcb"
    p.write_text(body, encoding="utf-8")
    return stoplib.snapshot(geom.BoardGeom.from_file(p), cp)


# ----------------------------------------------------------------- changes
@pytest.mark.parametrize("new, says", [
    (dict(parts={"R1": (8, 5)}), "R1 moved 3.0 mm"),
    (dict(turn=90), "R1 turned 90 degrees"),
    (dict(side="B.Cu"), "R1 moved to the back"),
    (dict(drop=("R3",)), "R3 was removed"),
    (dict(parts={"R9": (30, 15)}), "R9 was added"),
    (dict(wide=60), "the board outline or a cutout changed"),
])
def test_changes_that_need_a_new_look_at_the_parts(tmp_path, new, says):
    a, b = snap(tmp_path, text(), "3"), snap(tmp_path, text(**new), "3")
    assert says in stoplib.changes(a, b, "3")
    assert stoplib.changes(a, a, "3") == []


def test_changes_a_nudge_is_not_one(tmp_path):
    a = snap(tmp_path, text(), "3")
    b = snap(tmp_path, text(parts={"R1": (5.5, 5.5)}), "3")
    assert stoplib.changes(a, b, "3") == []


def test_changes_to_the_wiring_count_at_stop_4_only(tmp_path):
    a = snap(tmp_path, text(tracks=STRAIGHT))
    b = snap(tmp_path, text(tracks=_track(
        [(5, 5), (5, 12), (45, 12), (45, 5)], "GO")))
    assert [c.split(" (")[0] for c in stoplib.changes(a, b, "4")] \
        == ["GO was rerouted"]
    assert stoplib.changes(a, b, "3") == []
    # moved to the other layer, taken away, or a little wider and nudged
    other = snap(tmp_path, text(tracks=_track([(5, 5), (45, 5)], "GO", "B.Cu")))
    assert "rerouted" in stoplib.changes(a, other, "4")[0]
    assert "rerouted" in stoplib.changes(a, snap(tmp_path, text()), "4")[0]
    near = snap(tmp_path, text(tracks=_track(
        [(5, 5), (5.4, 5.4), (44.6, 5.4), (45, 5)], "GO", width=0.3)))
    assert stoplib.changes(a, near, "4") == []


def _wavy(step, high, x0=5.0, x1=45.0, y=5.0):
    n = round((x1 - x0) / step)
    return [(x0, y)] + [(round(x0 + i * step, 3), y + high * (i % 2))
                        for i in range(1, n)] + [(x1, y)]


def test_changes_zigzags_stubs_and_widths_need_a_new_look(tmp_path):
    a = snap(tmp_path, text(tracks=STRAIGHT))

    def says(tracks):
        got = stoplib.changes(a, snap(tmp_path, text(tracks=tracks)), "4")
        return got[0] if got else ""

    # none of these leaves the approved path by more than a nudge
    assert "GO got less tidy" in says(_track(_wavy(1, 0.4), "GO"))
    assert "GO got less tidy" in says(
        STRAIGHT + _track([(20, 5), (20, 5.9)], "GO")
        + _track([(30, 5), (30, 5.9)], "GO"))
    assert "GO has another width" in says(
        _track([(5, 5), (45, 5)], "GO", width=1.25))
    assert says(_track([(5, 5), (25, 5.2), (45, 5)], "GO")) == ""


def test_changes_tidying_the_same_path_keeps_the_answer(tmp_path):
    rough = snap(tmp_path, text(tracks=_track(_wavy(1, 0.4), "GO")))
    assert stoplib.changes(
        rough, snap(tmp_path, text(tracks=STRAIGHT)), "4") == []


def test_changes_many_small_ones_add_up(tmp_path):
    parts = {f"T{i}": (5, 8 + 2 * i) for i in range(8)}

    def board(bend):
        body = "".join(_track(
            [(5, y), (20, y)] + ([(21, y + 0.4), (22, y)] if bend else [])
            + [(45, y)],
            f"N{y}") for _x, y in parts.values())
        return snap(tmp_path, text(tracks=body))

    got = stoplib.changes(board(False), board(True), "4")
    assert got and "less tidy in many small places" in got[0]


def test_changes_a_cutout_needs_a_new_look(tmp_path):
    hole = ('(gr_circle (center 25 15) (end 28 15) (stroke (width 0.1) '
            '(type solid)) (fill none) (layer "Edge.Cuts") (uuid "h"))\n')
    a = snap(tmp_path, text(), "3")
    b = snap(tmp_path, text(tracks=hole), "3")
    assert stoplib.changes(a, b, "3") == [
        "the board outline or a cutout changed"]
    # and the drawing shows it
    bg = geom.BoardGeom.from_file(tmp_path / "s.kicad_pcb")
    sh = ps.Sheet(bg, "front")
    at = tuple(int(v) for v in sh.px(25, 15))
    assert sh.im.getpixel(at) == ps.BG


def test_changes_parts_that_share_a_name(tmp_path):
    a = snap(tmp_path, text(), "3")
    a["parts"]["REF**"] = [[1, 1, 0, "front", "M"], [40, 20, 0, "front", "M"]]
    b = copy.deepcopy(a)
    b["parts"]["REF**"].reverse()
    assert stoplib.changes(a, b, "3") == []
    b["parts"]["REF**"][0][0] = 30
    assert "REF** moved 10.0 mm" in stoplib.changes(a, b, "3")


def test_changes_a_new_layer_change_counts_but_not_a_pour_stitch(tmp_path):
    a = snap(tmp_path, text(tracks=STRAIGHT))
    b = snap(tmp_path, text(tracks=STRAIGHT + _via((20, 5), "GO")))
    assert stoplib.changes(a, b, "4") == ["GO changes layer somewhere else"]
    for s in (a, b):
        s["pours"] = {"GO": {"F.Cu": 400.0}}
    assert stoplib.changes(a, b, "4") == []


def test_changes_to_a_pour(tmp_path):
    a = snap(tmp_path, text(tracks=STRAIGHT))
    a["pours"] = {"GND": {"B.Cu": 400.0}}
    b = copy.deepcopy(a)
    b["pours"]["GND"]["B.Cu"] = 390.0
    assert stoplib.changes(a, b, "4") == []
    b["pours"]["GND"]["B.Cu"] = 300.0
    assert stoplib.changes(a, b, "4") == ["the GND pour on B.Cu changed"]
    b["pours"]["GND"]["B.Cu"] = 0
    assert "refill the zones" in stoplib.changes(a, b, "4")[0]


def _pour(x, net="GND", wide=10):
    pts = " ".join(f"(xy {a} {b})" for a, b in
                   ((x, 10), (x + wide, 10), (x + wide, 20), (x, 20)))
    return (f'(zone (net "{net}") (layer "B.Cu") (uuid "z{x}") '
            f'(polygon (pts {pts})) (filled_polygon (layer "B.Cu") '
            f'(pts {pts})))\n')


def test_changes_a_pour_that_moved_but_kept_its_size(tmp_path):
    a = snap(tmp_path, text(tracks=STRAIGHT + _pour(10)))
    assert a["pours"]["GND"]["B.Cu"] == 100
    b = snap(tmp_path, text(tracks=STRAIGHT + _pour(30)))
    assert stoplib.changes(a, b, "4") == ["the GND pour on B.Cu moved"]
    near = snap(tmp_path, text(tracks=STRAIGHT + _pour(10.5)))
    assert stoplib.changes(a, near, "4") == []
    # an answer from before middles were kept still reads
    del a["pour_middles"]
    assert stoplib.changes(a, b, "4") == []


def test_changes_a_via_of_another_size(tmp_path):
    def board(size, more=""):
        return snap(tmp_path, text(
            tracks=STRAIGHT + _via((20, 5), "GO", size) + more))
    a = board(0.6)
    assert stoplib.changes(a, board(1.2), "4") == [
        "GO has a via of another size"]
    assert stoplib.changes(board(1.2), a, "4") == [
        "GO has a via of another size"]
    assert stoplib.changes(a, board(0.7), "4") == []
    # also on a net with a pour, where only a new via is let through
    assert stoplib.changes(board(0.6, _pour(10, "GO")),
                           board(1.2, _pour(10, "GO")), "4") == [
        "GO has a via of another size"]
    a["vias"]["GO"] = [v[:2] for v in a["vias"]["GO"]]
    assert stoplib.changes(a, board(1.2), "4") == []


def test_changes_a_save_that_reorders_the_file_is_the_same_set(tmp_path):
    rows = (STRAIGHT + _track([(5, 5), (5, 12), (45, 12)], "GO")
            + _via((20, 5), "GO") + _via((30, 5), "GO")).splitlines(True)
    a, b = (snap(tmp_path, text(tracks="".join(r)))
            for r in (rows, rows[::-1]))
    assert stoplib.set_id(a, "4") == stoplib.set_id(b, "4")


# ----------------------------------------------------------------- answers
def test_answer_needs_words_and_pictures(ws, capsys):
    def human(status, *more, cp="3"):
        rc = cli(ws, "human", "--checkpoint", cp, "--status", status, *more)
        return rc, capsys.readouterr().out

    for status in ("approved", "rejected", "skipped"):
        rc, out = human(status)
        assert rc == 2 and "--note" in out
    rc, out = human("approved", "--note", "looks right")
    assert rc == 2 and "picture_stop.py" in out
    assert "3" not in data(ws)["human"]
    shown = show_board(ws, BOARD, "3")
    rc, out = human("approved", "--note", "looks right")
    assert rc == 2 and "--shown" in out
    assert human("approved", "--note", "looks right", "--shown", shown)[0] == 0
    assert data(ws)["human"]["3"]["answer_sha256"]
    # 1 and 2 stay reports: no words, no pictures
    assert human("approved", cp="1")[0] == 0


def test_answer_refused_for_a_board_other_than_the_one_shown(ws, capsys):
    shown = show_board(ws, BOARD, "3")
    put(ws, text(parts={"R1": (9, 5)}))
    assert cli(ws, "human", "--checkpoint", "3", "--status", "approved",
               "--note", "ok", "--shown", shown) == 2
    assert "R1 moved" in capsys.readouterr().out


def test_answer_about_an_older_picture_set(ws, capsys):
    old = show_board(ws, BOARD, "3")
    put(ws, text(parts={"R1": (9, 5)}))
    new = show_board(ws, BOARD, "3")
    assert old != new
    args = ("human", "--checkpoint", "3", "--note", "ok", "--shown", old)
    assert cli(ws, *args, "--status", "approved") == 2
    assert "3" not in data(ws)["human"]
    # a no is kept: it stops the board either way
    assert cli(ws, *args, "--status", "rejected") == 0
    assert data(ws)["human"]["3"]["status"] == "rejected"
    # pictures of the same board made twice are one set
    assert show_board(ws, BOARD, "3") == new


@pytest.mark.parametrize("body", [
    "", "[]", "3", '{"pictures": []}',
    '{"id": "3-000000", "snapshot": {}, "pictures": ["front.png"]}',
    '{"id": "3-000000", "snapshot": {}, "pictures": 4}'])
def test_answer_a_broken_packet_is_no_packet(ws, body):
    show_board(ws, BOARD, "3")
    (stoplib.stop_dir(ws, "3") / "packet.json").write_text(body,
                                                           encoding="utf-8")
    assert stoplib.load_packet(ws, "3") is None


def test_answer_refused_when_a_picture_was_swapped(ws):
    shown = show_board(ws, BOARD, "3")
    (stoplib.stop_dir(ws, "3") / "front.png").write_bytes(b"another")
    assert stoplib.load_packet(ws, "3") is None
    assert cli(ws, "human", "--checkpoint", "3", "--status", "approved",
               "--note", "ok", "--shown", shown) == 2


def test_answer_goes_stale_and_an_edited_copy_does_not_count(ws):
    shown = show_board(ws, BOARD, "3")
    assert cli(ws, "human", "--checkpoint", "3", "--status", "approved",
               "--note", "ok", "--shown", shown) == 0
    assert stoplib.standing(ws, data(ws), "3")["ok"]
    put(ws, text(parts={"R1": (5.5, 5)}))
    assert stoplib.standing(ws, data(ws), "3")["ok"]
    put(ws, text(parts={"R1": (9, 5)}))
    s = stoplib.standing(ws, data(ws), "3")
    assert not s["ok"] and "R1 moved 4.0 mm" in s["why"]
    put(ws, text())
    p = stoplib.answer_path(ws, "3")
    p.write_text(p.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert not stoplib.standing(ws, data(ws), "3")["ok"]


@pytest.mark.parametrize("rec", [
    None, {"status": "skipped"}, {"status": "approved", "note": "ok"},
    {"status": "rejected", "note": "R1"}, {"status": "??"}])
def test_answer_that_does_not_stand(ws, rec):
    d = {**data(ws), "human": {"3": rec} if rec else {}}
    assert not stoplib.standing(ws, d, "3")["ok"]


# ------------------------------------------------------------------ phases
def test_phase_routing_waits_for_the_scores_or_the_person(ws, capsys):
    to_phase(ws, "P6")
    for more in ([], ["--force"]):
        assert cli(ws, "set-phase", "--phase", "P7", *more) == 2
        assert "has not been judged" in capsys.readouterr().out
    assert data(ws)["phase"] == "P6"
    st = state_mod.State.load(ws / "state.json")
    assert [s["checkpoint"] for s in st.resume_summary()["stops_waiting"]] \
        == ["3"]
    shown = show_board(ws, BOARD, "3")
    assert cli(ws, "human", "--checkpoint", "3", "--status", "rejected",
               "--note", "R1 is miles away") == 0
    capsys.readouterr()
    assert cli(ws, "set-phase", "--phase", "P7") == 2
    assert "R1 is miles away" in capsys.readouterr().out
    assert cli(ws, "human", "--checkpoint", "3", "--status", "approved",
               "--note", "fine now", "--shown", shown) == 0
    assert cli(ws, "set-phase", "--phase", "P7") == 0
    assert state_mod.State.load(ws / "state.json").resume_summary()["stops_waiting"] == []


def test_phase_a_skip_with_a_reason_lets_an_unattended_run_go(ws):
    to_phase(ws, "P5")
    assert cli(ws, "human", "--checkpoint", "3", "--status", "skipped",
               "--note", "benchmark run") == 0
    assert cli(ws, "set-phase", "--phase", "P7") == 0
    assert data(ws)["history"][-1]["event"] != "human"
    assert any(h.get("note") == "benchmark run" for h in data(ws)["history"])


def test_phase_past_placement_does_not_stop(ws):
    to_phase(ws, "P7")
    assert cli(ws, "set-phase", "--phase", "P8") == 0
    st = state_mod.State.load(ws / "state.json")
    assert [s["checkpoint"] for s in st.resume_summary()["stops_waiting"]] \
        == ["4"]


# ------------------------------------------------------------------ scores
LATE = "2099-01-01T00:00:00+00:00"


def test_judged_good_goes_on_with_nobody_asked(ws):
    to_phase(ws, "P6")
    show_board(ws, BOARD, "3", "pass")
    assert state_mod.State.load(
        ws / "state.json").resume_summary()["stops_waiting"] == []
    assert cli(ws, "set-phase", "--phase", "P7") == 0
    assert data(ws)["human"] == {}          # never an answer in their name


@pytest.mark.parametrize("verdict, says", [
    ("fail", "heat fail"), ("unjudged", "heat unjudged"),
    (None, "has not been judged")])
def test_judged_anything_but_a_pass_holds(ws, verdict, says):
    show_board(ws, BOARD, "3", verdict)
    s = stoplib.standing(ws, data(ws), "3")
    assert not s["ok"] and says in s["why"]


def test_judged_is_about_one_exact_board_and_its_constraints(ws):
    show_board(ws, BOARD, "3", "pass")
    assert stoplib.standing(ws, data(ws), "3")["ok"]
    put(ws, text(parts={"R1": (5.2, 5)}))   # an approval would survive this
    s = stoplib.standing(ws, data(ws), "3")
    assert not s["ok"] and "changed since" in s["why"]
    put(ws, text())
    assert stoplib.standing(ws, data(ws), "3")["ok"]
    cons = ws / "kicad" / "constraints.json"
    cons.write_text("{}", encoding="utf-8")
    assert not stoplib.standing(ws, data(ws), "3")["ok"]
    show_board(ws, BOARD, "3", "pass")
    assert stoplib.standing(ws, data(ws), "3")["ok"]
    cons.write_text('{"placement": {}}', encoding="utf-8")
    assert not stoplib.standing(ws, data(ws), "3")["ok"]


def test_judged_does_not_open_the_order(ws):
    put(ws, text(tracks=STRAIGHT))
    show_board(ws, BOARD, "4", "pass")
    s = stoplib.standing(ws, data(ws), "4")
    assert not s["ok"] and "has not seen the routing" in s["why"]


def test_judged_a_no_holds_until_it_is_dealt_with(ws, capsys):
    def why():
        s = stoplib.standing(ws, data(ws), "3")
        assert not s["ok"] and "too far out" in s["why"]
        return s["why"]

    shown = show_board(ws, BOARD, "3", "pass")
    # a no with no mark on the picture still leaves something to close
    assert cli(ws, "human", "--checkpoint", "3", "--status", "rejected",
               "--note", "R1 is too far out", "--shown", shown) == 0
    issue = str(json.loads(capsys.readouterr().out)["issues"][0]["id"])
    assert "still open" in why()
    assert cli(ws, "issue", "--id", issue, "--status", "fixed",
               "--became", "check: long hops") == 0
    assert "not been judged since" in why()
    show_board(ws, BOARD, "3", "pass", made=LATE)
    assert "still the one they turned down" in why()
    put(ws, text(parts={"R1": (12, 5)}))
    assert "changed since" in why()
    show_board(ws, BOARD, "3", "fail", made=LATE)
    assert "heat fail" in why()
    show_board(ws, BOARD, "3", "pass", made=LATE)
    assert stoplib.standing(ws, data(ws), "3")["ok"]
    assert data(ws)["human"]["3"]["status"] == "rejected"


def test_judged_reads_the_state_files_local_time(ws):
    """state.py writes local time without a zone, the packet writes UTC."""
    from datetime import datetime, timedelta, timezone
    shown = show_board(ws, BOARD, "3", "pass")
    assert cli(ws, "human", "--checkpoint", "3", "--status", "rejected",
               "--note", "no", "--shown", shown) == 0
    assert cli(ws, "issue", "--id", "1", "--status", "waived",
               "--became", "one-off") == 0
    put(ws, text(parts={"R1": (12, 5)}))
    for mins, ok in ((-5, False), (5, True)):
        at = datetime.now(timezone.utc) + timedelta(minutes=mins)
        show_board(ws, BOARD, "3", "pass", made=at.isoformat())
        assert stoplib.standing(ws, data(ws), "3")["ok"] is ok


def test_judged_by_the_real_judge_from_the_cli(ws, capsys):
    assert ps.main(["--workspace", str(ws), "--checkpoint", "3",
                    "--no-3d"]) == 0
    rep = json.loads(capsys.readouterr().out)
    d = stoplib.stop_dir(ws, "3")
    full = json.loads((d / "judge.json").read_text(encoding="utf-8"))
    assert rep["judge"]["verdict"] == full["verdict"]
    assert set(rep["judge"]["scores"]) == set(ps.SCORES)
    msg = (d / "message.md").read_text(encoding="utf-8")
    assert ("routing goes ahead" in msg) == (full["verdict"] == "pass")
    assert stoplib.standing(ws, data(ws), "3")["ok"] \
        == (full["verdict"] == "pass")


# ------------------------------------------------------------------- marks
def test_mark_closes_only_by_saying_what_it_became(ws, capsys):
    show_board(ws, BOARD, "3")
    assert cli(ws, "human", "--checkpoint", "3", "--status", "rejected",
               "--note", "two things", "--mark", "A1: R1 is too far",
               "--mark", "B2: lonely") == 0
    out = json.loads(capsys.readouterr().out)
    assert [i["text"] for i in out["issues"]] == ["A1: R1 is too far",
                                                  "B2: lonely"]
    one, two = (str(i["id"]) for i in out["issues"])
    for status in ("fixed", "waived"):
        assert cli(ws, "issue", "--id", one, "--status", status) == 2
    assert cli(ws, "issue", "--id", one, "--status", "fixed", "--became",
               "check: long hops") == 0
    # said first, closed after
    assert cli(ws, "issue", "--id", two, "--became", "one-off") == 0
    assert cli(ws, "issue", "--id", two, "--status", "waived") == 0
    assert [i["became"] for i in data(ws)["open_issues"]] \
        == ["check: long hops", "one-off"]


# ------------------------------------------------------------------- order
def test_order_problem_reads_the_answer_to_stop_4(ws):
    put(ws, text(tracks=STRAIGHT))
    fab = ws / "fab"
    assert "has not seen the routing" in order_submit.picture_problems(fab)[0]
    shown = show_board(ws, BOARD, "4")
    assert cli(ws, "human", "--checkpoint", "4", "--status", "approved",
               "--note", "ok", "--shown", shown) == 0
    assert order_submit.picture_problems(fab) == []
    mine = ws / "kicad" / f"{BOARD}.kicad_pcb"
    assert order_submit.picture_problems(fab, mine) == []
    other = ws / "other.kicad_pcb"
    other.write_text(text(), encoding="utf-8")
    assert "is not the board" in order_submit.picture_problems(fab, other)[0]
    put(ws, text(tracks=_track([(5, 5), (5, 12), (45, 12), (45, 5)], "GO")))
    got = order_submit.picture_problems(fab)
    assert got[0].startswith("LAYOUT NOT SEEN:") and "GO was rerouted" in got[0]
    (ws / "state.json").write_text("{", encoding="utf-8")
    assert "could not check" in order_submit.picture_problems(fab)[0]


def test_order_router_precondition(ws):
    ctx = {"exists": True, "workspace": str(ws), "state": data(ws)}
    spec = {"preconditions": ["picture_ok:4"]}
    assert not tr.check_preconditions(spec, ctx, None)[0]["ok"]
    ctx["state"]["human"] = {"4": {"status": "skipped", "note": "bench"}}
    assert tr.check_preconditions(spec, ctx, None)[0]["ok"]


# ---------------------------------------------------------------- pictures
def test_picture_packet_from_the_cli(ws, capsys):
    from PIL import Image
    assert ps.main(["--workspace", str(ws), "--checkpoint", "3",
                    "--no-3d"]) == 0
    d = stoplib.stop_dir(ws, "3")
    pk = stoplib.load_packet(ws, "3")
    assert [Path(p["path"]).name for p in pk["pictures"]] \
        == ["front.png", "back.png"]
    assert Image.open(d / "front.png").size[0] > ps.LONG_PX
    msg = (d / "message.md").read_text(encoding="utf-8")
    assert "1. R1 and R2 sit 40 mm apart" in msg and "A1 to " in msg
    assert "P6" not in msg and "gate" not in msg       # for a person
    assert f"Picture set {pk['id']}." in msg
    capsys.readouterr()
    assert cli(ws, "human", "--checkpoint", "3", "--status", "rejected",
               "--note", "no", "--mark", "A1: too far",
               "--shown", pk["id"]) == 0
    # the next set says what changed and what became of the mark
    put(ws, text(parts={"R1": (30, 5)}))
    assert ps.main(["--workspace", str(ws), "--checkpoint", "3",
                    "--no-3d"]) == 0
    msg = (d / "message.md").read_text(encoding="utf-8")
    assert "R1 moved 25.0 mm" in msg and '"A1: too far": still open' in msg


def test_picture_of_a_board_with_no_tracks_or_no_outline_is_refused(ws,
                                                                    capsys):
    assert ps.main(["--workspace", str(ws), "--checkpoint", "4",
                    "--no-3d"]) == 2
    assert stoplib.load_packet(ws, "4") is None
    put(ws, "\n".join(ln for ln in text().splitlines()
                      if "gr_rect" not in ln and "solid" not in ln))
    assert ps.main(["--workspace", str(ws), "--checkpoint", "3",
                    "--no-3d"]) == 2


def test_picture_numbers_traces_that_wander_or_are_chopped_up(tmp_path):
    zig = [(5, 5)] + [(5 + i, 5 + 6 * (i % 2)) for i in range(1, 40)] + [(45, 5)]
    chop = [(5 + 0.4 * i, 20 + 0.1 * (i % 2)) for i in range(20)]
    p = tmp_path / "z.kicad_pcb"
    p.write_text(text(parts={"R4": (12.6, 20.1)}, tracks=_track(zig, "GO")
                      + _track(chop, "ALONE")).replace(
        '"R4") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "GO"',
        '"R4") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
        '(net "ALONE"'), encoding="utf-8")
    got = ps.make(p, "4", tmp_path / "out", render=False)
    by = {m["net"]: m for m in got["marks"]}
    assert by["GO"]["wanders"] and by["ALONE"]["short"] == 19
    assert "19 pieces shorter than 0.5 mm" in got["message"]
    line = next(ln for ln in got["message"].splitlines() if "ALONE" in ln)
    assert "on the front, the trace joining R3 and R4" in line


def _pass(w, *gates):
    st = state_mod.State.load(w / "state.json")
    for g in gates:
        st.record_gate(g, {"status": "pass", "failing_count": 0,
                           "counts": {"total": 0},
                           "coverage": {"strict": False, "skipped_error": {}}},
                       "P7")
    st.save()


def test_picture_at_stop_4_says_whether_the_board_is_routed(ws, capsys):
    def msg():
        assert ps.main(["--workspace", str(ws), "--checkpoint", "4",
                        "--no-3d"]) == 0
        rep = json.loads(capsys.readouterr().out)
        got = (stoplib.stop_dir(ws, "4") / "message.md").read_text(
            encoding="utf-8")
        assert rep["routing"]["line"] in got        # word for word
        assert got.splitlines()[-1].startswith("Picture set ")
        return got

    (ws / "kicad" / f"{BOARD}.kicad_sch").write_text("(kicad_sch)",
                                                     encoding="utf-8")
    put(ws, text(tracks=STRAIGHT))
    # the wiring is all there and its own check passed; the rest never ran
    _pass(ws, "drc_routed")
    got = msg()
    assert "NOT ROUTED: verify has never been run" in got
    assert got.startswith("The wiring is drawn but not finished")
    assert "order once the checks pass." in got
    _pass(ws, "verify")
    got = msg()
    assert got.startswith("The board is wired and has passed its checks.")
    assert " record: ROUTED: " in got and "NOT ROUTED" not in got
    # an edit after the checks takes it back
    put(ws, text(tracks=_track([(5, 5), (25, 6), (45, 5)], "GO")))
    got = msg()
    assert "changed since" in got and "not finished" in got


def test_picture_of_a_board_with_no_readable_record_is_not_called_routed(
        tmp_path):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(text(tracks=STRAIGHT), encoding="utf-8")
    got = ps.make(p, "4", tmp_path / "o", render=False)
    assert "NOT ROUTED: no state.json above this file" in got["message"]
    (tmp_path / "state.json").write_text("{", encoding="utf-8")
    got = ps.make(p, "4", tmp_path / "o", render=False)
    assert "NOT ROUTED: the record of the checks could not be read" \
        in got["message"]
    assert "not finished" in got["message"]
    # at stop 3 nothing is routed yet, and the message doesn't bring it up
    got = ps.make(p, "3", tmp_path / "o3", render=False)
    assert got["routing"] is None and "ROUTED" not in got["message"]


def test_picture_number_of_a_net_on_an_inner_layer_only(tmp_path):
    p = tmp_path / "i.kicad_pcb"
    p.write_text(text(tracks=_track([(5, 5), (45, 5)], "GO", "In1.Cu")).replace(
        '(31 "B.Cu" signal)', '(1 "In1.Cu" signal) (31 "B.Cu" signal)'),
        encoding="utf-8")
    assert list(ps.spots(geom.BoardGeom.from_file(p), "GO")) == ["front"]


def test_picture_squares_match_on_both_sides(tmp_path):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(text(), encoding="utf-8")
    bg = geom.BoardGeom.from_file(p)
    cells = ps.grid_of(bg)
    assert ps.cell(bg, cells, (5, 5)) == "A1"
    assert ps.cell(bg, cells, (50, 25)) == f"{ps.col_name(cells[0] - 1)}{cells[1]}"
    assert [ps.col_name(i) for i in (0, 25, 26)] == ["A", "Z", "AA"]
    front, back = ps.Sheet(bg, "front"), ps.Sheet(bg, "back")
    assert front.px(0, 0)[0] == pytest.approx(back.px(50, 0)[0])


def test_picture_needs_an_outline_folder_pair(tmp_path, capsys):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(text(), encoding="utf-8")
    assert ps.main(["--pcb", str(p), "--checkpoint", "3"]) == 2
    out = tmp_path / "o"
    assert ps.main(["--pcb", str(p), "--out", str(out), "--checkpoint", "3",
                    "--no-3d"]) == 0
    assert (out / "message.md").is_file()
    assert not (out / "packet.json").exists()


def test_picture_leaves_other_files_in_the_folder_alone(tmp_path, monkeypatch):
    import render
    p = tmp_path / "b.kicad_pcb"
    p.write_text(text(), encoding="utf-8")
    out = tmp_path / "o"
    (out / "render").mkdir(parents=True)
    mine = [out / "render" / "keep.txt", out / "3d-mine.png"]
    for f in mine:
        f.write_text("mine", encoding="utf-8")
    (out / "3d-top.png").write_text("last time's", encoding="utf-8")

    def views(_pcb, names, folder, **_kw):
        got = [{"view": n, "path": str(Path(folder) / f"{n}.png")}
               for n in names]
        for r in got[1:]:                       # the top one fails
            Path(r["path"]).write_bytes(b"new")
        return {"outputs": got}

    monkeypatch.setattr(render, "render_views", views)
    got = ps.make(p, "3", out)
    assert [f.read_text(encoding="utf-8") for f in mine] == ["mine", "mine"]
    assert not (out / "3d-top.png").exists()    # no stale picture either
    assert (out / "3d-bottom.png").read_bytes() == b"new"
    assert got["warnings"] == ["no 3D top picture"]
    assert sorted(f.name for f in out.iterdir() if f.is_dir()) == ["render"]
