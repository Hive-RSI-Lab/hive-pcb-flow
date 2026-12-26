## 2026-12-26 [pcb][route] Two bad tracks cost a pass 136 good ones

On a 248-net board the maze finish laid 136 joins, two of them ended with a
track-width error, and the whole pass was undone. A via that route_edit could
not find in the saved board threw another whole pass away, and one ripped net
left split took every pass since the first rip with it. KRT had run 1 batch of
11 when its 600 s were up; no flag raised that and no warning said so.
route_finish now lays such a pass again without the joins of the nets that own
the new errors, leaves out a join route_edit can't place, and after a split goes
back to the last pass that left every ripped net whole and lays the harmless
joins on it again. The nets left out are named (`dropped_nets`). route_auto has
`--krt-finish-s` and says how many batches and nets the clock cut off.
Why the via wasn't in the saved board is still not known: route_edit's message
now says what is there instead.

Lesson: when a batch fails its check, find who owns the failure and drop only
that, then check again; undo the batch only when that doesn't help.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_route_finish_islands.py, tests/test_route_auto.py (the KRT budget and its warning), tests/test_route_edit_verify_says.py
