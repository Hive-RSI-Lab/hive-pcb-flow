## 2026-12-26 [rules][route] A pair's new width rule refused the router's own pair

The outer width rule (#2107, #2316) allowed 10 % around the width solved at the
outer layer's own spacing, 0.0948 mm for 100 ohm on JLC's 6-layer board.
route_critical holds one spacing on every layer, the widest one, so it draws
0.1054 mm on the outer layers there, and that is right for 100 ohm. DRC called
the pair 12 track_width errors and route_critical took it back. rules_gen now
solves the width at the pair's widest spacing too (the stripline layers' or its
`gap_mm`) and lets the rule's maximum reach it. CI skips the live test that
shows this, because it has no KiCadRoutingTools.

Lesson: when a rule is added for what a tool draws, run that tool's live test.

Triage: now L2 | target L2 | owner scripts/rules_gen.py | status done | note tests/test_pair_outer_width.py::test_the_width_for_a_wider_pitch_is_let_through, tests/test_zroute.py::test_live_route_critical_pair_l1_l3_drc_clean
