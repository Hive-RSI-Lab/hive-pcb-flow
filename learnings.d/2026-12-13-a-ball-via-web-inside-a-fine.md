## 2026-12-13 [layout][current][bga][plane-fed] A ball-via web inside a fine-pitch BGA carries one ball's share, not the rail
Found on bench-linux imx6ull-sbc (6-layer, JLC06161H-3313), followup 2, 2026-12-13.
The i.MX6ULL is a 0.8 mm pitch 289-ball BGA with a 0.25/0.15 via in every
ball pad. +3V3 (0.8 A, plane_fed) and +1V35 (0.6 A) pour on In3.
check_current failed both rails at the narrowest copper web between two
ball vias: +3V3 0.14 mm against 0.921 mm needed, +1V35 0.46 mm against
0.691 mm. At 0.8 mm pitch no inner pour can leave a 0.92 mm web between
ball vias, so no layout passes this check.

The leaf bound doesn't rescue it. `neck_leaf_bound` drops the bound when
more than one side of the cut reaches an unbounded load (`mains > 1`).
The SoC has balls on several sides of every web cut and is the rail's
big load with no per-ball share, so every side counts as a main and the
full rail budget is charged to the web.

Per ball (IPC-2152, inner 0.5 oz, dT 10 C): +3V3 0.8 A over 11 SoC balls
is ~0.073 A per ball and needs 0.084 mm (webs >= 0.14 mm). +1V35 is 0.1 A
per ball on the SoC (6 balls), needing 0.115 mm, and 0.033 A per ball on the
DDR3L (18 balls), needing 0.038 mm. The webs are >= 0.46 mm. The board's
notes carry these numbers instead of an override, since a region override or
a lowered budget would also hide real necks outside the BGA.

Proposed: when a neck lies inside a BGA courtyard, or between vias that each
land on a ball of one part, split that part's load evenly over its balls on
the net and judge the web against the balls on the smaller side of the cut.
Necks outside courtyards keep the full-budget check.

Triage: now L0 | target L2 | owner scripts/check_current.py | status open | note per-ball share for pour necks inside fine-pitch BGA fields; mains>1 in neck_leaf_bound; issue #2106
