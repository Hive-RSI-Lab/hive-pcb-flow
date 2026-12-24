## 2026-12-24 [pcb][verify] The brief was never read again after the constraints were written
Found on a two-layer controller for a mains oven, 2026-12-24 (hive-pcb-flow
#1706). Its brief asked for four corner holes and four thermocouple converters.
The board reached release with two holes well inside their corners and three
converters, and every gate passed. constraints.json never held either number,
so no check knew them. The mains barriers were graded functional and one gap
passed with 3.6 % to spare; nothing said so. The design notes gave two trip
points and listed open connections the board didn't have.

Now check_brief compares requirements.md and the design notes with the finished
board, and lists every HARD line it can't check. check_isolation fails a mains
barrier graded functional without a reason, and warns on a gap with under 10 %
to spare.

Lesson: hold the finished board to the brief's own words, not only to the
constraints somebody copied out of it.

Triage: now L2 | target L2 | owner scripts/check_brief.py, scripts/check_isolation.py | status done | note tests/test_check_brief.py, mutants brief-hole-off-corner, brief-part-short, brief-outline-off, notes-open-wrong, notes-two-trips, iso-grade-low, iso-thin-margin
