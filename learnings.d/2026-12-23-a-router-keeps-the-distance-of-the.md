## 2026-12-23 [route-finish][stitching] A router keeps the distance of the two nets it places

`route_group` returned success with two nets' vias 0.15 mm apart: it kept
each net's track path off the other's, and a via was one more point of a
path. The stitcher read one clearance for the whole board, so a GND via
landed 0.3 mm from a motor phase whose class asks 0.6 mm. Both passed their
own checks and failed DRC afterwards. The same run found a critical pair
named CANH/CANL ending `route_critical` for every net after it (KRT pairs
nets by `_P/_N`, `P/N`, `DP/DM`, `+/-`), and the maze's default layers
running signals on an inner plane that was not poured yet.
Lesson: judge each new piece of copper against each neighbour by the rule for those two nets and those two shapes (track to track, via to track, via to via, drill to drill), including the copper laid in the same run.
Triage: now L2 | target L2 | owner scripts/lib/mazeroute.py | status done | note tests/test_mazeroute.py, tests/test_stitch_vias.py, tests/test_route_critical.py, tests/test_power_layers.py
