## 2026-12-26 [pcb][route] Two vias left the board because their tracks had gone first

route_edit reported two vias "not in saved board" and a pass of 851 changes
was thrown away (#2100). The vias were in the saved file under the uuids they
were given, on GND and on 3V3_LEG in place of their own nets. The maze pass
works out both ends of every open join before its first search. A later join
ripped the two tracks a via was meant to bridge, and the via was laid anyway.
No copper of its own net touched it, so KiCad saved it on the net of a pour
there. route_finish now looks at the ripped nets again after each rip: a join
not laid yet goes for what is left of its two ends, one laid on copper that is
gone is routed again, and one whose end is all gone is left to the next pass.
route_edit's message says when nothing of its net touches a missing via.

Lesson: when a step deletes things, go back over the plans already made that
end on them.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_route_finish_rip_ends.py, tests/test_route_edit_verify_says.py
