## 2026-12-24 [routing][tool] Half the router's processor time was a thread waiting in a busy loop

On a 10-layer board a two-hour Freerouting run left 484 connections open. A Java
Flight Recorder profile showed half of the processor samples in the queue thread,
which loops with no pause while a job runs, and about a third of the routing
thread's time in a recount of every net for a trace message.

Both are patched in the overlay. I expected the recount to be why the route was
slow, and it wasn't: over the same 3:40 the patched router ended with 759 open
connections against 762. The rest of the time is the maze search itself. What the
patch gives is a free core, which matters when several routes run side by side.

Lesson: profile a slow tool before you guess, and compare finished work (wires
joined) and not only the share of time saved. Check that two builds route alike on
a run that ends by itself: runs cut off by a time limit differ anyway.

Triage: now L3 | target L3 | owner scripts/lib/routelib.py | status done | note tests/test_fr_fixed_overlap.py::test_live_queue_thread_does_not_spin_while_a_job_runs
