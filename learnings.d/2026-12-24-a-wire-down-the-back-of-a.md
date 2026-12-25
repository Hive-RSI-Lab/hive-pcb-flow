## 2026-12-24 [schematic][layout] A wire down the back of a port's arrow counted nowhere
Found on the vna mcu sheet, 2026-12-24. An upright wire ran between the arrows
of RX_LF and SW_SRC_BAND and their names, and schem_lint's text_wire said 0.
The count looks at printed words, and the arrow a port's name hangs on is no
word.

The arrow is 1.27 mm long and wide at 1.27 mm text, and the name starts 1.48 mm
from the tip. Drawings sit on a 1.27 mm grid, so a wire one step past the tip
lies on the arrow's flat back, clear of the letters. text_wire now also looks at
a box from each port's tip to its first letter. A wire that ends on the tip
still counts 0.

On 17 older sheets the count went from 9 to 28, on 6 of them. All 19 new
spots were looked at in the drawing and all are real: 9 are a port's own wire
turning its corner on the arrow's back, 10 are another wire running past.

Lesson: a check that reads the printed words does not see the drawn shapes. A
box measured to the shape's edge alone misses the wire that sits on that edge,
and on a grid that is the usual place.

Triage: now L2 | target L2 | owner scripts/schem_lint.py | status done | note tests/test_schem_lint.py draws the wire at both distances for all four directions
