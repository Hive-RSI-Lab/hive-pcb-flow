"""A route that falls short is tried again at the next placement seed before
any change of strategy (#1666): the guides say so, in commands that run."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


def _section(text: str, head: str) -> str:
    return text[text.index(head):].split(" ## ", 1)[0]


def _help(*cmd: str) -> str:
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / cmd[0]), *cmd[1:], "--help"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_placement_reruns_the_same_flow_from_the_same_start():
    text = _read("agents/placement.md")
    stage2 = _section(text, "## Stage 2 - anneal")
    again = _section(text, "## Next seed")
    # the start is kept before the first anneal and restored before the next
    kept = re.search(r"`scripts/state\.py snapshot ([^`]+)`", stage2)
    back = re.search(r"`scripts/state\.py restore ([^`]+)`", again)
    assert kept and back
    label = re.compile(r"--label (\S+)")
    assert label.search(kept[1])[1] == label.search(back[1])[1]
    assert stage2.index("snapshot") < stage2.index("scripts/place_anneal.py")
    anneal = re.search(r"`scripts/place_anneal\.py ([^`]+)`", again)
    assert anneal and again.index(back[0]) < again.index(anneal[0])
    assert "--seed 2" in anneal[1] and "--out-dir" in anneal[1]
    assert "before any change of strategy" in again

    for cmd, args in ((("state.py", "snapshot"), kept[1]), (("state.py", "restore"), back[1]),
                      (("place_anneal.py",), anneal[1])):
        known = set(re.findall(r"--[a-z][a-z-]*", _help(*cmd)))
        assert set(re.findall(r"--[a-z][a-z-]*", args)) <= known, (cmd, args)


def test_router_asks_and_the_recipe_answers():
    router = _section(_read("agents/router.md"), "## When nets remain unrouted")
    recipe = _read("reference/recipes/full-run.md")
    p7 = recipe[recipe.index("**P7 Routing**"):recipe.index("**P8 Verification**")]
    for text in (router, p7):
        assert "next_seed" in text
    assert "before you suggest another strategy" in router
    assert '"Next seed" step' in p7 and "keep the board with fewer unconnected" in p7
    # the first board can come back: the recipe and the placement guide name one label
    assert "routed-s<N>" in p7 and "routed-s1" in _read("agents/placement.md")
