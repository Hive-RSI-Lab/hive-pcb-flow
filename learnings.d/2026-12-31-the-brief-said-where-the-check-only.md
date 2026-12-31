## 2026-12-31 [checks] The brief said where, the check only counted
Two faults planted in a finished power board passed every check, though its
brief ruled out both in plain words:

- "Four M3 mounting holes (H1 to H4, tied to GND) 4 mm in from each edge: 92 x
  22 mm apart." One hole was moved 0.5 mm. check_brief gave up at the names in
  the brackets, and allows 1 mm when it looks for a hole in a corner.
- "Every part on the front." One LED was put on the back. The check read no
  sentence about sides, and never opened section 7, where most briefs say it.

A hole in reach is now held to the distance within 0.2 mm, the four to their
pattern, and the parts to the side the brief names.

Lesson: the slack for finding a thing is not the slack for its place. Look for
it widely, then hold what was found to the number in the brief.

Triage: now L2 | target L2 | owner scripts/check_brief.py | status done | note tests/test_check_brief.py
