## 2026-12-21 [power][vias][constraints] A board could declare its own via rating
Found working #2035, 2026-12-21. check_current asks for one via per
`via_amps` at a layer change, and took any figure the board's own
constraints.json gave. A mains supply declared `via_amps: 6.0` on its 6 A
nets, so four places where the whole line current goes through a single
0.3 mm via passed. The number had been set to quiet the rule; nothing
compared it with what a plated barrel carries, about 1.4 A at the 20 C rise
that board allows.

Now a raised `via_amps` counts only up to what the smallest barrel in the
group carries at the entry's dt_c (20 um plating, the same IPC-2152 curve as
the tracks), and the message says the declared figure was too high. The
0.5 A default is never lowered, so a board that sets nothing is judged as
before.

Lesson: a limit the board may set for itself needs a physical ceiling, or it
is an off switch.

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note tests/test_t2_current.py (a 6 A declaration on one 0.3 mm via errors; the default is unchanged)
