## 2026-12-25 [schematic][check] Words off the page were never counted
A redraw of three wide sheets looked like a win: 20 faults down to 7, 69 down
to 8. The drawings ran off their paper. The lint reads words from the printed
PDF, and the printer drops what lies past the edge, so the words that were cut
off had no overlaps to count. On a page that held everything the same redraws
counted about twice to seven times as many faults.

Lesson: check that the whole drawing is on the page before you compare any
count. A drawing wider than the largest standard sheet gets a page of its own
size, and a redraw is kept only if nothing more runs off the page.
Triage: now L1 | target L1 | owner scripts/schem_lint.py | status done | note off_page counts wires, parts, labels and words past the paper; schem_layout gives a cut-off sheet a page first and refuses a redraw with more off it; tests/test_schem_lint.py test_off_page_*, tests/test_schem_layout.py test_a_drawing_off_its_paper_*
