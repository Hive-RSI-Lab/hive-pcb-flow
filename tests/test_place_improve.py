"""place_improve: several refines at once, and only a better one is kept."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import checklib  # noqa: E402
import place_improve as pi  # noqa: E402


def _rep(wiring=0.4, cross=100, wire=1000.0, **verdicts):
    judges = {"wiring": {"verdict": "pass", "value": wiring, "limit": 0.6},
              "heat": {"verdict": "pass", "value": 60.0, "limit": 70.0},
              "legal": {"verdict": "pass", "value": 0, "limit": 0}}
    for k, v in verdicts.items():
        judges[k]["verdict"] = v
    return {"verdict": "pass", "judges": judges,
            "facts": {"wire_mm": wire, "crossings_signal": cross}}


def _improve(tmp_path, start, results, **kw):
    """results: per call of the mover, a report or an error text."""
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("input", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    seen = []

    def tries(board, d, _side, seed, reach, _moves, _flips):
        seen.append((board.read_text(encoding="utf-8"), seed))
        got = results[seed - 1]
        if isinstance(got, str):
            return {"seed": seed, "reach_mm": reach, "error": got}
        d.mkdir(parents=True)
        out = d / board.name
        out.write_text(f"seed {seed}", encoding="utf-8")
        return {"seed": seed, "reach_mm": reach, "pcb": out, "report": got}

    best, first, end, rows = pi.improve(
        pcb, [], work, tries=tries, score=lambda *_a: start, **kw)
    return best.read_text(encoding="utf-8"), end, rows, seen


def test_keeps_the_best_and_builds_on_it(tmp_path):
    text, end, rows, seen = _improve(
        tmp_path, _rep(), [_rep(cross=95), _rep(cross=80),
                           _rep(cross=79), _rep(cross=85)],
        jobs=2, rounds=2)
    assert text == "seed 3" and end["facts"]["crossings_signal"] == 79
    assert [r["kept"] for r in rows] == [False, True, True, False]
    # round 2 starts from round 1's winner, with fresh seeds
    assert sorted(seen) == [("input", 1), ("input", 2),
                            ("seed 2", 3), ("seed 2", 4)]


def test_stops_when_a_round_finds_nothing(tmp_path):
    text, _end, rows, _seen = _improve(
        tmp_path, _rep(), [_rep(), _rep(cross=101)], jobs=2, rounds=5)
    assert text == "input" and len(rows) == 2
    assert not any(r["kept"] for r in rows)


@pytest.mark.parametrize("verdict", ["fail", "unjudged"])
def test_a_lost_pass_is_never_kept(tmp_path, verdict):
    # far better by the total, but one judge no longer passes
    text, _end, rows, _seen = _improve(
        tmp_path, _rep(), [_rep(cross=10, heat=verdict)], jobs=1, rounds=1)
    assert text == "input" and rows[0]["worse"] == ["heat"]


def test_a_judge_that_still_fails_may_not_get_worse():
    old = _rep(wiring=0.7)
    old["judges"]["wiring"]["verdict"] = "fail"
    new = _rep(wiring=0.72)
    new["judges"]["wiring"]["verdict"] = "fail"
    assert pi.worse(new, old) == ["wiring"]
    new["judges"]["wiring"]["value"] = 0.65
    assert pi.worse(new, old) == []
    del new["judges"]["heat"]
    assert pi.worse(new, old) == ["heat"]


def test_a_small_give_can_be_paid_for():
    start = _rep()
    assert pi.total(_rep(wiring=0.41, cross=90), start) < pi.total(
        start, start) < pi.total(_rep(wiring=0.41, cross=99), start)


def test_failed_tries_are_reported_not_hidden(tmp_path):
    text, _end, rows, _seen = _improve(
        tmp_path, _rep(), ["no legal candidate", _rep(cross=90)],
        jobs=2, rounds=1)
    assert text == "seed 2" and rows[0]["error"] == "no legal candidate"
    (tmp_path / "two").mkdir()
    with pytest.raises(checklib.CheckError, match="every try failed"):
        _improve(tmp_path / "two", _rep(), ["boom"], jobs=1, rounds=1)


def test_board_is_only_written_with_apply(tmp_path, monkeypatch):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("input", encoding="utf-8")
    win = tmp_path / "win.kicad_pcb"
    win.write_text("better", encoding="utf-8")
    monkeypatch.setattr(pi, "improve", lambda *_a, **_k: (
        win, _rep(), _rep(cross=90), [{"kept": True}]))
    out = tmp_path / "r.json"
    best = tmp_path / "best.kicad_pcb"
    assert pi.main([str(pcb), "--best", str(best), "--out", str(out)]) == 0
    assert pcb.read_text(encoding="utf-8") == "input"
    assert best.read_text(encoding="utf-8") == "better"
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["improved"] and not rep["applied"]
    assert rep["total_after"] < rep["total_before"]
    assert pi.main([str(pcb), "--apply", "--out", str(out)]) == 0
    assert pcb.read_text(encoding="utf-8") == "better"


def test_a_missing_sidecar_is_an_error(tmp_path):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("input", encoding="utf-8")
    assert pi.main([str(pcb), "--constraints", str(tmp_path / "no.json")]) == 2


def test_every_try_carries_the_project_file(tmp_path, monkeypatch):
    # without the .kicad_pro place_judge can't score the escape
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("board", encoding="utf-8")
    pcb.with_suffix(".kicad_pro").write_text("{}", encoding="utf-8")
    seen = []

    def call(script, *args):
        out = args[args.index("--out-report" if script == "place_anneal.py"
                              else "--out") + 1]
        board = args[1] if script == "place_anneal.py" else args[0]
        seen.append((script, board.with_suffix(".kicad_pro").is_file()))
        out.write_text(json.dumps(_rep()), encoding="utf-8")
        return ""

    monkeypatch.setattr(pi, "_call", call)
    work = tmp_path / "work"
    work.mkdir()
    pi.improve(pcb, [], work, jobs=1, rounds=1)
    assert len(seen) == 3 and all(has for _s, has in seen)


def test_a_fault_gone_beats_shorter_wire(tmp_path):
    # both still break rules; the longer board breaks fewer
    def rep(faults, **kw):
        r = _rep(legal="fail", **kw)
        r["judges"]["legal"]["value"] = faults
        return r
    text, end, _rows, _seen = _improve(
        tmp_path, rep(5), [rep(5, cross=60, wire=700.0), rep(2, cross=110)],
        jobs=2, rounds=1)
    assert text == "seed 2" and end["judges"]["legal"]["value"] == 2
