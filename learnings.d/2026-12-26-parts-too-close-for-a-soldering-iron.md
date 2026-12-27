## 2026-12-26 [pcb][place] Parts too close for a soldering iron passed every check

A brief said "Hand-soldered: keep room for an iron". Two reviewers of the
finished board marked down three spots with pads 0.40, 0.65 and 0.76 mm apart
between parts. No check looked: every spacing rule here is the fab's or the
placing machine's, and a machine is fine with 0.3 mm. dfm now has a family
`iron_room` (check_iron_room.py). It warns under 1.27 mm, the low end of what
Sierra Circuits advises for hand soldering, and only where the papers say the
board is built by hand or a part is classed as fitted by hand. On 24 of our own
boards it says nothing. Forced on, it would list 14 to 161 pairs on most of the
seven looked at closely, so who builds the board has to decide whether it runs.

Lesson: read who solders the board before choosing the spacing between parts.

Triage: now L2 | target L2 | owner scripts/check_iron_room.py | status done | note tests/test_iron_room.py
