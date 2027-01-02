## 2027-01-02 [schematic] Page one is read for the supply path, and a row of steps can't show it
New readers tried page 1 of the 25 boards with four pages or more. They gave 20 of them 3 or
less. The pages were neat. Nearly all lacked the same two things: where each supply comes
from and what it feeds, and the whole way of the main signal, its return included. `flow()`
draws one row of boxes, so a branch, a loop or a supply had no place on the page and the
plans left it out without saying so.

`s.blocks()` draws signals and supplies on one grid, in two colours, with branches and
returns, and puts the page number in each box.

Lesson: when many pages miss the same thing, look at what the drawing tool can't draw.

Triage: now L2 | target L2 | owner scripts/schem_blocks.py | status done | note tests/test_schem_blocks.py
