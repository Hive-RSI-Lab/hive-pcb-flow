"""eng/ stays domain-neutral: no KiCad, no pcb-flow scripts."""
import re
from pathlib import Path

ENG = Path(__file__).resolve().parents[1]
BANNED = re.compile(r"^\s*(?:from|import)\s+(pcbnew|kicad|scripts|checklib|"
                    r"simlib|engcalc|boardlib|sexp)\b", re.M)


def test_eng_imports_nothing_from_pcb_flow():
    bad = [f"{p.relative_to(ENG)}: {m.group(0).strip()}"
           for p in ENG.rglob("*.py") for m in BANNED.finditer(p.read_text())]
    assert not bad, bad
