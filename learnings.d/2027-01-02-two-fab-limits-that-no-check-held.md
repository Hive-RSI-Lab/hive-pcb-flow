## 2027-01-02 [checks] Two fab limits that no check held
Two faults were planted on a finished board. Four vias got a hole of 1.0 mm and stayed
covered by solder mask. The gap of the ground pour's thermal relief went from 0.3 to
0.10 mm. Every check passed both.

JLC covers via holes up to 0.5 mm. `check_wicking` read each via's hole and whether mask
covers it, and never put the two together. It does now (`via_hole_too_big_for_mask`).
`route_finish.thermal_pads` hands out the relief gap with the spoke width.
`lib/acid_trap.py` judged the width and threw the gap away. It now holds the gap to the
clearance of the board's copper (`what: gap`). DRC and the Gerber clearance check can't
see it, because pad and pour are one net.

The limit for the gap is the clearance row, not the 0.25 mm JLC asks between two tracks
of one net: a good four-layer board in KiCad's own examples has 0.13 mm.

Lesson: when a check reads a number and doesn't use it, ask what the fab says about that
number.

Triage: now L2 | target L2 | owner scripts/check_wicking.py | status done | note tests/test_whole_board.py, tests/test_dfm_1637_boards.py
