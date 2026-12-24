## 2026-12-23 [pcb] The ground net the check never finished still passed
Found on a dense tester board, 2026-12-23 (#2089). check_current ran 42 minutes
on the ground net, reached 5.6 GB and was stopped with no report. Its ground
pours split into 215 and 256 groups at the width 8 A needs, and each group cost
one graph of the whole net, all kept. A net that ran out the time budget was
only listed: the run said pass, and so did the release gate.

Now a group's copper is found when a caller asks for it, and only that group's
copper is kept. The same net finishes in 190 s at 611 MB, and reports 24 necks
as errors. Under --strict verify_all makes each net check_current ran out of
time on an error (power_net_unjudged).

Lesson: read `timed_out_nets` before trusting a pass from check_current. A net
listed there was not judged, and it is usually the biggest one.

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note tests/test_t2_current.py, the split-pour tests and the strict-gate test
