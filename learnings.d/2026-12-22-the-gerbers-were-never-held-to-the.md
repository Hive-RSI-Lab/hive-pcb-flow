## 2026-12-22 [dfm][fab] The gerbers were never held to the board they came from
Found working #1637, 2026-12-22. Five ways a board goes to the fab wrong had
no rule in dfm_check: a pour left at the old size when the board grew, a net
class asking for more clearance or width than a part's pads leave, an outline
or drill file that differs from the board, sharp notches and thin thermal
spokes in the etched copper, and a panel with thin rails or nothing joining
its boards.

Now dfm_check has five more families: pour_edge (dfm_zone_short_of_edge),
class_fit (dfm_class_unmeetable), parity (export_parity), acid_trap and panel
(dfm_panel). class_fit and parity are errors, the rest warnings. On 41 saved
boards class_fit named one, rf-plasma, where a 0.8 mm high-voltage clearance
rule reaches two transistors whose own pads are 0.37 mm apart; KiCad's DRC
says the same.

The issue started from a 70 degree notch. That named every 45 degree joint,
so the limit is 35, measured again 0.3 mm out from the corner. An area 1% off
was also too blunt: a corner arc written as its chord moves the edge 1.5 mm
and the area 0.3%, so the edge itself is held to 0.25 mm.

Lesson: open the exported files and compare them with the board. A package
can be complete and well formed and still be of another board.

Triage: now L2 | target L2 | owner scripts/dfm_check.py | status done | note tests/test_dfm_1637_boards.py (each family flags a planted fault and is quiet on its twins)
