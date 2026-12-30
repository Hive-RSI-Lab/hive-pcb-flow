"""bin/hwde test --shard K/N (tests/_shard.py): every test in one part, and CI's last job says so."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import _shard

REPO = Path(__file__).resolve().parents[1]
THIS = "tests/test_shard.py"


@pytest.mark.parametrize("case", range(6))
def test_cases_to_deal_out(case):
    """Cases for the runs below to split."""


def _collect(tmp_path, k, n):
    rec = tmp_path / f"{k}.json"
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-m", "not slow", "--shard", f"{k}/{n}",
                        "--shard-record", str(rec), f"--basetemp={tmp_path / f'b{k}'}", THIS],
                       cwd=REPO, capture_output=True, text=True)
    return r, rec


def test_the_parts_make_the_whole_and_a_lost_part_fails(tmp_path):
    recs = []
    for k in (1, 2, 3):
        r, rec = _collect(tmp_path, k, 3)
        assert r.returncode in (0, 5), r.stdout + r.stderr  # 5: a part that got no test
        recs.append(rec)
        kept = json.loads(rec.read_text())["kept"]
        assert sum("test_cases_to_deal_out" in t for t in kept) == 2
        assert all(t in r.stdout for t in kept)
    assert _shard.main(["3", *map(str, recs)]) == 0
    assert _shard.main(["3", *map(str, recs[:2])]) == 1
    assert _shard.main(["3"]) == 1


def test_a_test_lost_doubled_or_seen_by_one_part_only_fails():
    def rec(part, kept, suite="s", total=3):
        return {"part": part, "of": 2, "suite": suite, "total": total, "kept": kept}
    assert _shard.problems(2, [rec(1, ["a"]), rec(2, ["b", "c"])]) == []
    assert "kept 2 tests of 3" in _shard.problems(2, [rec(1, ["a"]), rec(2, ["b"])])[0]
    assert "more than one part" in _shard.problems(2, [rec(1, ["a", "b"]), rec(2, ["b", "c"])])[0]
    assert "different suites" in _shard.problems(2, [rec(1, ["a"]), rec(2, ["b", "c"], suite="t")])[0]


@pytest.mark.parametrize("bad", ["0/3", "4/3", "2", "a/b", "1/0"])
def test_a_part_that_does_not_exist_is_refused(bad):
    with pytest.raises(ValueError, match="want K/N"):
        _shard.parse(bad)


def test_sys_path_keeps_one_of_each_in_order():
    import conftest
    path = ["b", "a", "b", "", "a", "c"]
    same = path
    conftest.one_of_each(path)
    assert path == ["b", "a", "", "c"] and path is same


@pytest.mark.parametrize("again", [1, 2])
def test_a_test_that_repeats_sys_path_leaves_no_repeats(again):
    assert len(sys.path) == len(set(sys.path))
    sys.path.extend(sys.path * 50)
