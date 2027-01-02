## 2027-01-02 [fab] The outline itself is checked, not only its cutouts
Three planted faults passed every check: two notches that leave a finger of board 1.2 mm
wide, an outline drawn with a line 1 mm wide, and the outline of a second board under the
first. `board_shape` measured the strips beside cutouts and said in its own text that it
didn't see a tongue of the outline. Every other check takes the largest closed shape as
the board and drops the rest without a word.

`scripts/lib/board_shape.py` now rolls a 2 mm disc round inside the outline, names each
closed shape that isn't inside the board, and reads the width of the outline's line. All
three come from the outline Gerber, which is what the fab gets. Of 592 board files of
ours and KiCad's, only the three planted ones get one of these findings.

Lesson: when a reader picks the largest of several shapes, something must name the ones it
left out.

Triage: now L2 | target L2 | owner scripts/lib/board_shape.py | status done | note tests/test_dfm_board_shape.py
