"""lib/routeruns.py: a routing run says when another run won't help. The counts
are one board's, whose router was started again and again for a day while the
open count hardly moved; the runs are route_close against its stand-in router
(route_close_fake.py) and route_finish with its router and DRC stood in for."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
import route_close as rc  # noqa: E402
import route_finish as rf  # noqa: E402
import test_route_close as trc  # noqa: E402

# what each run ended with, in order; the runs from SPEAKS on should have said so
ENDS = [215, 202, 126, 122, 97, 65, 63, 61, 29, 29, 29]
SPEAKS = [7, 10]    # 65, 63, 61 and 29, 29, 29


def _parts(first_x=20, nets=("SIG",) * 8):
    """Eight one-pad parts in a row; the first can be moved."""
    return "".join(
        f'  (footprint "R" (layer "F.Cu") (at {first_x if i == 0 else 30 + i} 20)\n'
        f'    (property "Reference" "R{i}" (at 0 0) (layer "F.SilkS"))\n'
        '    (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu")'
        f' (net "{net}")))\n' for i, net in enumerate(nets))


def _ids(n, kind="n"):
    return [f"{kind}{i:03d}:x" for i in range(n)]


def _close(tmp_path, run, left, *extra, start=None, parts=_parts(), shut=0):
    """route_close in run's own folder, on a board it leaves at `left`, `shut`
    of them walled in at a pad. Returns its facts."""
    world = {c: "walled" if i < shut else "fail"
             for i, c in enumerate(_ids(left))}
    world.update({c: "ok" for c in _ids((start or left + 1) - left, "z")})
    pcb = trc._setup(tmp_path, world, tracks=parts)
    home = tmp_path / "runs" / run
    home.mkdir(parents=True, exist_ok=True)
    pcb = Path(shutil.copy2(pcb, home / "t.kicad_pcb"))
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("FAKE_WORLD", str(tmp_path / "world.json"))
        mp.setenv("FAKE_CALLS", str(tmp_path / "calls.jsonl"))
        payload, _ = rc.run(["--pcb", str(pcb), "--chunk-conns", "500",
                             "--runner", f"{sys.executable} {trc.FAKE}", *extra])
    assert payload["facts"]["unconnected_left"] == left
    return payload["facts"]


def test_route_close_says_so_when_two_runs_in_a_row_move_nothing(tmp_path, capsys):
    """Each run in a new folder, as the real ones were."""
    spoke = []
    start = 230
    for i, left in enumerate(ENDS):
        f = _close(tmp_path, f"s{i}", left, start=max(start, left))
        err = capsys.readouterr().err
        start = left
        assert f.get("run_counts") == ENDS[:i + 1]
        if f["stalled"]:
            spoke.append(i)
            assert "Another run won't help" in f["next"]
            assert "Another run won't help" in err
            assert ", ".join(map(str, ENDS[i - 2:i])) in f["next"]
            assert "placement" in f["next"] and "loops" in f["next"]
        else:
            assert "Another run won't help" not in err
    assert spoke == SPEAKS


def test_runs_on_the_real_boards_with_parts_moved_in_between(tmp_path):
    """The saved boards of five of those runs ended with these. Some parts were
    moved before the last two, and as many connections stayed open."""
    for i, left in enumerate([97, 65, 54, 55, 54]):
        f = _close(tmp_path, f"s{i}", left, parts=_parts(max(20, 18 + i)))
        assert bool(f["stalled"]) == (i == 4)
    assert "though parts moved between them" in f["next"]
    assert "bigger change to the placement" in f["next"]


def test_a_move_that_helps_and_another_board_are_not_stalled(tmp_path):
    for i in range(3):
        f = _close(tmp_path, f"s{i}", 30)
    assert f["stalled"] and "moved" not in f["stalled"]
    f = _close(tmp_path, "moved", 12, parts=_parts(25))
    assert f["run_counts"] == [30, 30, 30, 12] and f["stalled"] is None
    one_loop = ("PAIR_P",) + ("SIG",) * 7
    f = _close(tmp_path, "looped", 5, parts=_parts(25, one_loop))
    assert f["run_counts"][-2:] == [12, 5] and f["stalled"] is None
    f = _close(tmp_path, "other", 30, parts=_parts(nets=("PAIR_N",) * 8))
    assert f["run_counts"] == [30] and f["stalled"] is None


def test_stalled_runs_tell_shut_in_pads_from_ones_blocked_further_out(tmp_path):
    """#1960: which review to do depends on where the open ones stop."""
    said = {}
    for shut in (0, 4, 12):
        (tmp_path / str(shut)).mkdir()
        for i in range(3):
            f = _close(tmp_path / str(shut), f"s{i}", 12, shut=shut)
        assert len(f["walled"]) == shut
        said[shut] = f["stalled"]
    pads, layers = "Review the placement and the", "another routing layer"
    assert pads not in said[0] and layers in said[0]
    assert "None is shut in at a pad" in said[0]
    assert "4 of the 12 can't leave their own pads" in said[4]
    assert pads in said[4] and "The other 8 aren't" in said[4]
    assert layers in said[4]
    assert "12 of the 12 can't leave" in said[12]
    assert layers not in said[12]


def test_a_run_out_of_budget_in_its_first_round_is_not_counted(tmp_path):
    """It didn't get to every connection, so its count says nothing."""
    pcb = trc._setup(tmp_path, {c: "ok" for c in _ids(30)})
    _, f = trc._run(tmp_path, pcb, "--budget", "0.01")
    assert f is None or (f["stop_reason"] == "budget"
                         and f["run_counts"] == [])


@pytest.mark.parametrize("at, counted", [(3, []), (4, [5])])
def test_a_run_stopped_by_a_job_limit_counts_after_a_round(
        tmp_path, at, counted):
    """Chunk 1 measures, 2 and 3 are the first round and 4 the second."""
    world = {**{c: "fail" for c in _ids(5)}, "z:x": "ok", "term_at": at}
    pcb = trc._setup(tmp_path, world, tracks=_parts())
    p, f = trc._run(tmp_path, pcb, chunk_conns=500, check=False)
    assert p.returncode == 128 + 15 and f is None
    kept = pcb.parent / "route_runs.jsonl"
    runs = kept.read_text().splitlines() if kept.exists() else []
    assert [json.loads(x)["open"] for x in runs] == counted


def test_runs_on_a_few_nets_each_are_not_counted(tmp_path):
    for i in range(3):
        f = _close(tmp_path, f"s{i}", 30, "--nets", f"n00{i}", start=30)
        assert f["open_by_net"] and f["run_counts"] == []
        assert f["stalled"] is None


def test_a_copied_folder_does_not_count_its_runs_twice(tmp_path):
    _close(tmp_path, "s0", 30)
    shutil.copytree(tmp_path / "runs" / "s0", tmp_path / "runs" / "s1")
    f = _close(tmp_path, "s1", 30, "--fresh")
    assert f["run_counts"] == [30, 30] and f["stalled"] is None


@pytest.fixture
def finish(tmp_path, monkeypatch, capsys):
    """route_finish.run on a board its router leaves at `left`."""
    state = {}

    def drc(*_a, **_k):
        v = [{"source": "unconnected", "net": c, "severity": "error",
              "items": [{}, {}]} for c in _ids(state["left"])]
        return {"counts": {"total": len(v)}, "violations": v}

    monkeypatch.setattr(rf.env, "find_kicad_cli", lambda: "kicad-cli")
    monkeypatch.setattr(rf.kc, "run_drc", drc)
    monkeypatch.setattr(rf, "finish_staged", lambda *a, **k: {
        "kept": False, "passes": state.get("passes", [])})

    def go(run, left, *extra):
        state["left"] = left
        home = tmp_path / run
        home.mkdir(exist_ok=True)
        pcb = home / "t.kicad_pcb"
        pcb.write_text(trc.HDR + _parts() + ")\n")
        payload, _ = rf.run(["--pcb", str(pcb), *extra])
        return payload["facts"], capsys.readouterr().err

    go.state = state
    return go


def test_route_finish_says_so_when_two_runs_in_a_row_move_nothing(finish):
    spoke = []
    for i, left in enumerate(ENDS):
        f, err = finish(f"s{i}", left)
        assert f.get("run_counts") == ENDS[:i + 1]
        assert bool(f["stalled"]) == ("Another run won't help" in err)
        spoke += [i] if f["stalled"] else []
    assert spoke == SPEAKS


def test_route_finish_counts_the_shut_in_pads_of_its_last_pass(finish):
    """A last pass that tried nothing doesn't stand for the one before it, and
    a run with no pass at all says nothing about pads."""
    open_ = {"status": "failed"}
    finish.state["passes"] = [
        {"connections": [{**open_, "walled": True}] * 3},
        {"connections": [{**open_, "walled": True}] * 2 + [open_] * 28},
        {"error": "stopped"}]
    for i in range(3):
        f, err = finish(f"s{i}", 30)
    assert "2 of the 30 can't leave their own pads" in f["stalled"]
    assert "The other 28 aren't" in err
    finish.state["passes"] = []
    f, _ = finish("s3", 30)
    assert f["stalled"] and "pads" not in f["stalled"]


@pytest.mark.parametrize("flags", [
    ["--max-conns", "5"], ["--plan-seconds", "60"], ["--dry-run"],
    ["--measure-only"], ["--nets", "n001:x"]])
def test_a_part_run_of_route_finish_is_not_counted(finish, flags):
    for _ in range(4):
        f, err = finish("s", 30, *flags)
        assert "run_counts" not in f and err == ""


def test_a_line_cut_short_is_skipped(finish, tmp_path):
    finish("s", 30)
    with (tmp_path / "s" / "route_runs.jsonl").open("a") as fh:
        fh.write('{"at": 1, "boa\n[]\n')
    assert finish("s", 30)[0]["run_counts"] == [30, 30]
    kept = (tmp_path / "s" / "route_runs.jsonl").read_text().splitlines()
    assert json.loads(kept[-1])["open"] == 30
