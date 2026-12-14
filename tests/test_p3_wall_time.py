"""D6g: the librarian starts with the extractors, not after them.

Replay of three usbc_ldo runs put the librarian on the P4 critical path:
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


def test_librarian_does_not_wait_or_resource():
    text = _flat("agents/librarian.md")
    assert "## Timing and scope" in text
    for line in ("waiting: <lcsc>", "resource: <ref> <lcsc> <why>", "re-extract: <lcsc> <field>"):
        assert line in text
    assert "no `sleep` loops" in text
    assert "Do not run parts_search, edit `parts/parts.json`" in text
