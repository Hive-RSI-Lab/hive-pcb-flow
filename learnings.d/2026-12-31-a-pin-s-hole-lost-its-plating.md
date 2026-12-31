## 2026-12-31 [checks] A pin's hole lost its plating and no tool said so
Two faults of 28 on a list no check had seen (`projects/layout-test`):

- A screw terminal's +12V pin was set to an unplated hole. KiCad drops such a
  pad's number and net when it saves, so its DRC has no net to miss, and
  `check_mounting` only read plated holes. It now fails with
  `pin_hole_not_plated` when a wired part has an unplated hole with 0.1 mm or
  more of copper round it on both sides. A locating peg's hole has no ring:
  1014 saved boards, none with one.
- A +12V pour ran to 3.3 mm from an M3 hole's centre. The washer was taken as
  one drill diameter, 3.2 mm, and an M3 washer reaches 3.5 mm (ISO 7089, 7 mm
  wide). `copper_under_washer` now uses the washer of the screw that
  `mechanical.screws`, the brief or the footprint names.

Lesson: a fault that drops a pad's net hides it from every check that goes by
nets. Ask of the metal too: is there copper round a hole with no plating?

Triage: now L2 | target L2 | owner scripts/check_mounting.py | status done | note tests/test_check_mounting.py
