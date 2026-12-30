## 2026-12-30 [schematic][drawing] A name that leaves a sheet didn't say where it goes
Three fresh readers rated the 12 busiest sheets of our boards, 2026-12-30. Two
sheets reached 4 of 5. The complaint on most of the others: a name leaves the
page and nothing says which page has the other end, and every arrow says
"input", even on the chip that drives the line. The generators gave each
hierarchical label the shape "input" and the drawing tool copied it.

schem_draw.py now prints the page after the name ("p 5"), and takes the arrow
from the pin types on every sheet the net reaches. When all the pins are
"passive" it draws a plain box, because nothing in the files says the way. The
numbers never make the page bigger.

Lesson: a sheet is read on its own. Check it by giving one page to somebody who
hasn't seen the board, not by looking at the set you drew.

Triage: now L1 | target L1 | owner scripts/schem_draw.py | status done | note tests/test_schem_draw.py (a family of three sheets; numbers in the way; paper size; ten cases for the arrow)
