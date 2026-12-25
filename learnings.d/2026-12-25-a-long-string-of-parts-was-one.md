## 2026-12-25 [schematic][layout] A long string of parts was one line on the page
hv-ballast is 105 resistors in series. The redraw set them in one row, on a page
1.7 m wide and 0.1 m tall. No lint count was up, because nothing overlapped, but
the words were too small to read on any screen. Cut into rows it fits an A3.

Lesson: a drawing wider than an A0 is folded into rows before anything else is
tried. Cut it only where one level wire joins the two sides, and move each piece
whole. Step the return wires out by turns: in one column, two nets' wires end to
end read as one wire.
Triage: now L1 | target L1 | owner scripts/schem_layout.py | status done | note _fold_wide folds a drawing on User paper onto the smallest sheet that holds its rows, undone if the netlist moves or a lint count rises; tests/test_schem_layout.py test_a_long_row_of_parts_folds_into_rows and the four after it
