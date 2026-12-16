"""D6g: the librarian starts with the extractors, not after them.

Replay of three usbc_ldo runs (d6-opus1/2/3) put the librarian on the P4 critical path:
spawned only after every extractor returned, then sleep-polling for
extracts and re-sourcing parts itself. The fix lives in prose (the
orchestrator is the model following docs/playbook.md), so these tests pin
the prose that carries it.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _flat(path: str) -> str:
    return re.sub(r"\s+", " ", (ROOT / path).read_text(encoding="utf-8"))


def test_playbook_spawns_librarian_with_extractors():
    text = _flat("docs/playbook.md")
    assert "spawns the datasheet-extractors AND the librarian in the same message" in text
    assert "each extractor's return goes straight to the librarian" in text


def test_playbook_routes_librarian_open_lines():
    text = _flat("docs/playbook.md")
    assert "`resource:` line goes to the part-sourcer" in text
    assert "`re-extract:` line to that part's extractor" in text


def test_p4_waits_on_open_librarian_lines():
    text = _flat("docs/playbook.md")
    assert "never two librarians at once" in text
    assert "wait until no librarian `waiting:`, `re-extract:` or `resource:` line is open" in text
    assert "once its OPEN clears, `datasheet_extract.py --screen" in _flat("reference/recipes/full-run.md")


def test_recipe_no_longer_runs_librarian_after_extractors():
    text = _flat("reference/recipes/full-run.md")
    assert "then `librarian`" not in text
    assert "AND `librarian` at once" in text


def test_librarian_does_not_wait_or_resource():
    text = _flat("agents/librarian.md")
    assert "## Timing and scope" in text
    for line in ("waiting: <lcsc>", "resource: <ref> <lcsc> <why>", "re-extract: <lcsc> <field>"):
        assert line in text
    assert "no `sleep` loops" in text
    assert "Do not run parts_search, change a pick in `parts/parts.json`" in text
    assert "run steps 2-3 for that part only" in text
    # the trap fixes stay the librarian's (THT drill check, hand-install CPL)
    assert "missing `mechanical` block on a THT part" in text
    assert "still a human flag" in text


def test_librarian_open_contract_names_the_new_lines():
    text = (ROOT / "agents/librarian.md").read_text(encoding="utf-8")
    contract = text[text.index("## Output contract"):]
    for line in ("waiting: <lcsc>", "resource: <ref> <lcsc> <why>", "re-extract: <lcsc> <field>"):
        assert line in contract


def test_playbook_waits_in_short_steps():
    """d6fh-1: fixed 150-280 s sleeps held agent returns 1-2 min each (~7 min of P3)."""
    text = _flat("docs/playbook.md")
    assert "a return reaches you only when your current tool call ends" in text
    assert "wait in steps of `sleep 30` at most" in text
    assert "never a fixed multi-minute sleep" in text
    # d6fi-3: the steps were chained into 100 s calls
    assert "The 30 s is the whole tool call, not each pass of a loop" in text
    assert "is a 100 s sleep and holds returns just the same" in text
    assert "No tool call that blocks past 30 s in total" in text
    for way in ("`until`", "`tail -f`", "`inotifywait`", "bare `wait`"):
        assert way in text


def test_sim_analyst_spawns_at_part_sourcer_return():
    """D6k: the analyst starts in P3, not at P4 START (d6fj: it was the critical path)."""
    play = _flat("docs/playbook.md")
    assert "the librarian in the same message, plus one `sim-analyst` per regulator" in play
    recipe = _flat("reference/recipes/full-run.md")
    assert "spawns `sim-analyst` when the `part-sourcer` returns" in recipe
    assert "spawned when the part-sourcer returns" in _flat("reference/tasks.yaml")
    assert "At P4 START, with `schematic-block`" not in recipe
    assert "resumes its analyst with the new id" in recipe
    agent = _flat("agents/sim-analyst.md")
    assert "## Scope and budget (P3/P4)" in agent
    assert "When the part-sourcer returns (P3)" in agent
    assert "up to 30 min" in agent and "up to 15 min" not in agent
