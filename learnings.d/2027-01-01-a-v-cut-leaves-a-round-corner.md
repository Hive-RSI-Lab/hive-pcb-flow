## 2027-01-01 [dfm] A V-cut leaves a round corner square
Two planted faults passed every check. Notes and lines on a drawing layer asked for V-cuts
on all four sides of a board with 4 mm round corners. A V-cut is one straight line, so each
corner stays square and sticks out 1.66 mm. Nothing held those words to the outline:
`panel_lint` reads only panel.json. The other was two bare test pads, +12V and GND, 1.25 mm
apart. `check_testpoints` measured that distance already, and used it only when a brief
asks for a test fixture.

`dfm_check` now reads the V-cut words and the lines on their layer (`vcut_round_corner`).
`check_testpoints` tells every pair of test points under 1.27 mm (`tp_too_close`), one
warning for a row. Of 469 boards, 181 have test points and one puts them that close. None
of the 469 has a V-cut note, so that rule has met only boards made for it.

Lesson: when a check measures something and says it only on request, ask who else is hurt
by it.

Triage: now L2 | target L2 | owner scripts/lib/vcut_lines.py | status done | note tests/test_vcut_lines.py
