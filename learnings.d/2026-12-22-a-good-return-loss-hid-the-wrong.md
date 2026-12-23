## 2026-12-22 [rf][power] A good return loss hid the wrong load for the amplifier
Found working #1598, 2026-12-22. check_rf_match judged every network by its
return loss into 50 ohm. An RF power stage does not want 50 ohm: the 20 MHz
amplifier on PCB-0007-A needs 4.13 ohm at the drain and 403-449 pF across the
switch. Its first build carried 455 pF and a matching capacitor that left the
load 0.5 ohm out, and only a hand calculation in the review saw either.

rf_match now takes both figures. `z_target` with `z_tol_ohm` is an error when
the populated network misses it; `c_shunt` warns when the FETs' Coss, the
capacitors and the switch copper together leave their band. On that board the
check gives the review's own numbers: 455.4 pF, 27 pF of it copper, and 46 pF
of copper on the output pour that no part list shows.

Two traps on the way. The extraction held a small-signal Coss of 110 pF where
the full swing sees 158; summed, it put the node at 442 pF, inside the band.
So only Coss(tr), Coss(er) or a stated figure counts, and without one the
check says it cannot judge. And seven trim sites were empty by a line in the
notes but not marked DNP on the board, so the check counts them.

Lesson: judge a network against what its source needs, not against 50 ohm. On
rf4 one step up on a capacitor improves the return loss to 20 dB and moves the
load 14 ohm. Count the copper as a part, and mark empty sites on the board.

Triage: now L2 | target L2 | owner scripts/check_rf_match.py | status done | note tests/test_check_rf_match.py (mutants rf-match-ztarget and rf-match-cshunt fail, the golden passes with the same constraints)
