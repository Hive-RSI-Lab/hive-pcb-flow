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
    assert "Each later extractor's return spawns that part's per-part librarian" in text


def test_playbook_routes_librarian_open_lines():
    text = _flat("docs/playbook.md")
    assert "`resource:` line goes to the part-sourcer" in text
    assert "`re-extract:` line to that part's extractor" in text


def test_p4_waits_on_open_librarian_lines():
    text = _flat("docs/playbook.md")
    assert "never two leads at once" in text
    assert "wait until no librarian `verify:`, `waiting:`, `lead:`, `re-extract:` or `resource:` line is open, every per-part librarian has returned, and so has the lead's final `lib_pin_types`" in text
    assert "once every librarian's OPEN clears, `datasheet_extract.py --screen" in _flat("reference/recipes/full-run.md")


def test_recipe_no_longer_runs_librarian_after_extractors():
    text = _flat("reference/recipes/full-run.md")
    assert "then `librarian`" not in text
    assert "AND `librarian` at once" in text


def test_librarian_does_not_wait_or_resource():
    text = _flat("agents/librarian.md")
    assert "## Timing and scope" in text
    for line in ("waiting: <footprint> <ref>/<lcsc>", "resource: <ref> <lcsc> <why>", "re-extract: <lcsc> <field>"):
        assert line in text
    assert "no `sleep` loops" in text
    assert "Do not run parts_search, change a pick in `parts/parts.json`" in text
    assert "the orchestrator spawns that part's per-part librarian" in text
    # the trap fixes stay the librarian's (THT drill check, hand-install CPL)
    assert "missing `mechanical` block on a THT part" in text
    assert "still a human flag" in text


def test_librarian_open_contract_names_the_new_lines():
    text = (ROOT / "agents/librarian.md").read_text(encoding="utf-8")
    contract = text[text.index("## Output contract"):]
    for line in ("waiting: <footprint> <ref>/<lcsc>", "resource: <ref> <lcsc> <why>", "re-extract: <lcsc> <field>"):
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


def test_sim_analyst_starts_early_and_is_resumed():
    """D6k: the analyst drafts in P3 and is resumed after export (d6fj: the
    P4-start analyst ended 5-11 min after the schematic in 2 of 3 runs)."""
    play = _flat("docs/playbook.md")
    assert "a first-pass extractor's return for a regulator, amplifier or analog-input part also spawns that part's early `sim-analyst`" in play
    recipe = _flat("reference/recipes/full-run.md")
    assert "first-pass extractor return (or reused extraction passing `--validate`) spawns an early `sim-analyst`" in recipe
    assert "`SCOPE: <lcsc> (<block>)`" in recipe and "`log/sim-drafts/`" in recipe
    assert "RESUME each early analyst with `SCOPE: <every ref of that id>`" in recipe
    assert "a CHANGED part: drafts discarded, fresh one now with refs" in recipe
    assert "a part with none gets one at P4 START" in recipe
    assert "spawned early when that part's first-pass extractor returns" in _flat("reference/tasks.yaml")
    agent = _flat("agents/sim-analyst.md")
    assert "## Scope and budget (P3/P4)" in agent
    assert "never run `datasheet_extract.py --fetch`" in agent
    assert "(never `kicad/sims/` yet)" in agent
    assert "Do not wait or poll." in agent
    assert "RESUMES you (or, if you ended, briefs a fresh analyst with your `drafted:` line)" in agent
    assert "`kicad/sims/<ref>_*` with a `* covers:` line" in agent
    # the P4-start fallback keeps its bounded wait
    assert "up to 15 min" in agent


def test_librarian_fans_out_per_part():
    """D6n: d6fm-2's one librarian verified footprints part after part for
    8.6 min and its end set P4 entry; per-part librarians run in parallel,
    only the lead writes the shared library files."""
    agent = _flat("agents/librarian.md")
    assert "## Lead and per-part librarians (D6n)" in agent
    assert "`verify: <footprint> <ref>/<lcsc>[,<ref>/<lcsc>...]`" in agent
    assert "`lead: <lcsc> <change>`" in agent
    assert "brief `PART: <footprint> <ref>/<lcsc>,...`" in agent
    assert "Never write a shared file: `aiee.kicad_sym`, the lib tables, `parts/parts.json`" in agent
    assert "Never run `lib_pull` or `lib_pin_types`" in agent
    assert "`re-extract: <lcsc> mechanical`" in agent
    assert "the DF12NB symbol clash, an absent EasyEDA CAD record" in agent
    assert "closes when that footprint's per-part librarian returns with no OPEN line of its own" in agent
    contract = agent[agent.index("## Output contract"):]
    assert "`verify: <footprint> <ref>/<lcsc>,...` (lead)" in contract
    assert "`lead: <lcsc> <change>` (per-part)" in contract
    play = _flat("docs/playbook.md")
    assert "at most one per footprint" in play
    assert "While the lead runs, queue per-part spawns until it returns" in play
    assert "and so has the lead's final `lib_pin_types`" in play
    assert "never resume the lead while a per-part librarian runs" in play
    assert "a re-pulled or new part is checked again" in play
    assert "After the last extractor and the last per-part librarian return, the lead runs a final `lib_pin_types`" in play
    assert "spawns a per-part librarian, all in parallel" in _flat("reference/recipes/full-run.md")
    for path in ("agents/part-sourcer.md", "reference/recipes/full-run.md", "reference/tasks.yaml"):
        assert "per-part librarian" in _flat(path), path
