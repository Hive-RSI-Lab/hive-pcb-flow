## 2026-12-24 [schematic][layout] A shortened wire was drawn through the next port's arrow
Found on the fmcw-radar io sheet, 2026-12-24. The pass that takes out long
detours redrew I2C_SCL straight through the arrow of the I2C_SDA port, so the
two read as tied. The nets were equal and every count on the sheet passed: the
lint did not see arrows yet.

The pass routes round parts and power marks only. Counting arrows in the lint
stops the bad drawing, but the pass then keeps the long way round, because it
only ever tries that one route. Now each port's arrow and name are blocked
cells, all but the tip where its own wire ends, and the route goes past them.

Lesson: when a check starts seeing a new shape, the code that draws has to know
the shape too. A check alone turns a bad drawing into no change at all.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_name_room.py runs the pass on a detour with a port in the straight way
