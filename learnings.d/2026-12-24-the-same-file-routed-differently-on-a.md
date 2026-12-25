## 2026-12-24 [routing][tool] The same file routed differently on a slower machine

Two machines ran the same Freerouting job, same jar, same settings, and ended with
different boards: ULX3S had 396 open connections after round 4 on one and 392 on the
other. I tried fixed Java hash codes, the processor count and the round count, and
none of them mattered. The cause was a wall clock inside the router: each tidy-up
after a connection stops after 1 s. The slower machine ran out once, in the middle of
an ordinary tidy-up, and every connection after that met different copper.

The overlay now gives a tidy-up 30 s and logs a line when one still runs out. Three
boards then came out the same byte for byte on both machines. The slowest tidy-up took
between 8 and 16 s.

Lesson: when a tool should repeat and doesn't, look for a time limit in its inner
loop before you blame threads or random numbers. Log every time one is reached: a run
where none was can be compared with a run on another machine.

Triage: now L3 | target L3 | owner scripts/lib/routelib.py | status done | note tests/test_fr_fixed_overlap.py::test_live_a_tidy_up_gets_30_s_and_says_when_it_runs_out
