## 2026-12-21 [power][vias][constraints] A board could declare its own via rating
Found working #2035, 2026-12-21. check_current asks for one via per
`via_amps` at a layer change, and took any figure the board's own
constraints.json gave. A mains supply declared `via_amps: 6.0` on its 6 A
nets, so four places where the whole line current goes through a single
0.3 mm via passed. The number had been set to quiet the rule; nothing
compared it with what a plated barrel carries, about 1.4 A at the 20 C rise
that board allows.

Now each via counts for the raised `via_amps` only up to what its own barrel
carries at the entry's dt_c (20 um plating, the same IPC-2152 curve as the
tracks), the group is judged on the sum, and the message says the declared
figure was too high. The 0.5 A default is never lowered, so the ceiling
changes nothing for a board that sets nothing.

The first version rated the whole group at its smallest barrel. Review found
that adding a 0.3 mm via beside a 1.2 mm one then turned a pass into an error.
The next two also changed how clusters that feed one part share its current,
which #2035 never asked for. Review found holes in both, so that part came out
again. What is left can add an error and never takes one away: a cluster short
only by its barrels lends its vias to no other, and has no thin track near it
judged again. A third review still found a way to lose an error: the ceiling
sent a capacitor's via to the branch-load bound, which let it off at the small
load beyond it instead of its ripple. That case is held to the ripple now.

Lesson: a limit the board may set for itself needs a physical ceiling, or it
is an off switch. And when a fix keeps failing review outside what the issue
asked, take that part out and file it; do not patch it a third time.

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note tests/test_t2_current.py (a 6 A declaration on one 0.3 mm via errors; a small via beside a big one never lowers the group; a cluster short by its barrels takes no other finding away; the default is unchanged)
