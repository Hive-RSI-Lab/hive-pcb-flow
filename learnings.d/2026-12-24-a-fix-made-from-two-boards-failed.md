## 2026-12-24 [power][check] A fix made from two boards failed on the next one

The LDO model was corrected from two boards with tantalum output capacitors and
its reports then asked for a margin (2.5 times the dip) read off the same boards.
On a third such board, with the capacitor's ESR and the sheet's bandwidth given
and the predictions committed before the plot was opened, the real dip was 5
times the predicted one and the overshoot 21 times. A margin taken from the
boards a fix was made from says nothing about the next board: test it blind
before a report leans on it. No input explains the miss, so nothing was fitted;
the bound carries `no_pass` like the boost's phase margin, so a small dip is
reported, not judged, and a big one is still a finding.

Triage: now L3 | target L3 | owner eng/sim | status done | note `no_pass` in eng/sim/blocks/regulator.py, eng/tests/test_sim_blocks_ngspice.py::test_an_ldos_load_step_is_never_a_pass
