## 2026-12-22 [mech][placement] Big ceramics sat where the board bends
Found working #1644, 2026-12-22. A board bends most along the line it is broken
from its panel and beside a screw pulled down onto a boss. A ceramic capacitor
there cracks, often with nothing to see or measure until it shorts. No check
looked at how far one sat from an edge or a hole.

check_mounting now warns (mlcc_flex_zone) for each ceramic capacitor of 0805 or
longer, and each BGA, with a pad under 5 mm from the board's outer edge or from
a mounting hole. A relief slot in between clears it, and so does a
soft-termination part. On 41 saved boards it named 36 capacitors on 12 boards,
the closest 0.7 mm from the edge, and no BGA. Two of our three golden boards
have such capacitors too.

Lesson: keep big ceramics 5 mm from the board's edge and its screw holes. Where
one has to sit closer, lay it along the edge, cut a slot beside it, or buy the
soft-termination part.

Triage: now L2 | target L2 | owner scripts/check_mounting.py | status done | note tests/test_check_mounting.py (edge, hole, BGA, slot and soft termination), golden mutant mlcc-by-mounting-hole
