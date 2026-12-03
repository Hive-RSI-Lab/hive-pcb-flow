## 2026-12-03 [sim][eng.sim][vendor-model][convergence] A shifted vendor op-amp stage still finds false operating points at some corners: check every run's inputs, retry from a seeded nodeset
Found closing #1699 (follow-up to #1685), branch a33f7/false-dc, 2026-12-03.
After the ground shift (#1700), core's U11A/U11B (OPA1678 at +5 V) still
converged to a false DC point at 42 of the stage's runs (temperature
corners, Monte Carlo samples), with no error. The op-amp's inputs sat
0.1 to 0.5 V apart where a linear stage holds them within an offset (mV).
Their results looked like data: MC gain down to -44 dB, loop gain -31 dB.
Before the fix, two varied points gave no PM (the check was unjudged) and
MC yield was 0.94. None of the convergence options rescued them, because
the solver had converged. Each false point solved correctly when its
.nodeset was seeded with the nominal run's node voltages, or with
gminsteps=100.

The fix is a spec `op_guard` that every linear-analysis run is checked
against (stage.py emits one for each vendor op-amp: v(inp) - v(inn)
within +-50 mV). A false run is run again from the bench's own nominal
node voltages (`seed`), then with `.options gminsteps=100`, then both.
A point that is still false is an error with the reason, which counts in
converge.false_point and is left out of the MC statistics and yield, and
is not read as a gain. On core, all 42 were rescued: PM is judged at
every point (77.5 to 78.1 deg), and MC yield is 1.0 with gain -3.43 to
-3.20 dB. The bench takes about twice as long (8 to 16 s per stage);
the other 5 boards were unchanged.

Where else it applies: any bench whose solver can converge to a
nonphysical point. Check a physical invariant on every run, not only the
fallback run. A stage the design itself saturates fails the 50 mV check
too, and then reads as an error and not as gain.

Triage: now L2 | target L2 | owner eng/sim/bench.py | status done | note op_guard in stage.py, retry ladder in bench.py _Runner._linear, tests in eng/tests/test_sim_bench.py (FalseDC) and eng/tests/test_sim_blocks_ngspice.py (toy vendor model)
