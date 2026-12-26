## 2026-12-26 [pcb][constraints] A pair the router cannot name

KiCadRoutingTools takes no list of pairs. It couples two nets whose names
differ only at the end (_P/_N, P/N, DP/DM, +/-, _t/_c). A bench board declared
CLK_ACP/CLK_ACM, ADC_INP/ADC_INM and FDA_OUTP/FDA_OUTM, the lint passed them,
and route_critical said it could not pair them after 22 minutes in the queue.
constraints_lint now fails such a pair and gives the names to use. It asks
lib/krt_pairs.py, a copy of the router's own rule that a test holds to the
installed router. A pair declared with its two nets the other way round was
reported as not detected even when it was routed; it is kept now.

Lesson: where a tool finds its work by a naming rule, check the names against
that rule when they are written down, not when the tool runs.

Triage: now L2 | target L2 | owner scripts/constraints_lint.py | status done | note tests/test_krt_pairs.py, tests/test_constraints_lint.py
