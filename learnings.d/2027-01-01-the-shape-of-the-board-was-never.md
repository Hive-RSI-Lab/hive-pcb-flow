## 2027-01-01 [fab] The shape of the board was never checked
Four faults planted in the outline of a power board passed every check: a strip
0.5 mm wide beside a tie slot, a notch with square inside corners, a rail on two
solid tabs, and countersinks deeper than the board is thick. DRC asks only that
the outline is closed and the copper stays off it.

`dfm_check` now has a `board_shape` family for them, with the limits from JLC's
pages. It also refuses a counterbore, which JLC doesn't make.

The first version warned about sharp corners on 32 of 169 other boards. Nearly
all were isolation slots and the gaps between the pieces of a panel, where
nothing square goes in. Counting only openings wider than the 2 mm panel gap, or
those a note asks about, left 5 boards.

Lesson: run a new check over every board at hand before its tests are written,
and look at a picture of what it flags.

Triage: now L2 | target L2 | owner scripts/dfm_check.py | status done | note tests/test_dfm_board_shape.py
