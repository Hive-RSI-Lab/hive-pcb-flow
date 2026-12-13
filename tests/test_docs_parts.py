"""#1566: the procedures name parts_search and lib_pull for every part.

A Haiku-only run that never saw parts_search scraped LCSC/JLC/EasyEDA pages,
got empty shells and 403s, and asked the person for part codes; one that never
ran lib_pull stopped at "pin tables don't exist".
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_playbook_names_parts_search_and_lib_pull():
    s = _text("docs/playbook.md")
    assert "parts_search.py" in s
    assert "lib_pull.py" in s
    assert s.index("parts_search.py") < s.index("lib_pull.py")


def test_docs_readme_names_parts_search_and_lib_pull():
    s = _text("docs/README.md")
    assert "pcb-flow parts_search" in s
    assert "pcb-flow lib_pull" in s


def test_procedures_warn_off_scraping():
    for rel in ("docs/playbook.md", "docs/README.md"):
        s = _text(rel)
        assert "403" in s and "EasyEDA" in s, rel
