## 2026-12-09 [schem][lint] A KiCad PDF word box is a guess when poppler reads it
Found while gating the port-name PR (#1804), 2026-12-09. On network-switch the
net label `100` grew from 7.1 pt to 11.6 pt tall between two exports of the same
text, so schem_lint counted a new text-on-wire crossing that no drawing change
made. kicad-cli writes text as a Type 3 font whose glyphs are named g01, g02...
and orders each subset by first use. poppler (pdftotext -bbox) sizes a Type 3
font by looking for a glyph named `m`, then any one-letter name; with none it
takes the first glyph with a nonzero width and divides by 0.5. That glyph
changes from sheet to sheet, so every box on the sheet scaled with it (factor
1.52 in one export, 2.48 in the other).

The fix (scripts/schem_lint.py words) reads page 1 with pypdf, follows the text
matrix itself, and makes each word's box the union of its glyphs' ink boxes
from their `d1` operators. Boxes no longer depend on subset order; the
network-switch before and after exports give identical boxes.

Where else it applies: any check that measures text in a KiCad PDF. Don't trust
pdftotext or pdfplumber boxes for Type 3 fonts; read the glyph ink.

Triage: now L2 | target L2 | owner scripts/schem_lint.py | status done | note tests/test_schem_layout.py (a word's box is its ink whatever order the font subset took)
