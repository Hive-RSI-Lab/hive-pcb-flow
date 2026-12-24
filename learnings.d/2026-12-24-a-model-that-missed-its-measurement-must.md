## 2026-12-24 [power][check] A model that missed its measurement must not pass boards

The averaged boost loop was 47 deg and 2.2 times in crossover off on the one
board we have a loop plot for, yet a block with that number still came out as a
pass. Stepping the circuit cycle by cycle gave the averaged answer again, so the
averaging is fine and the miss is in the inputs or the board's own data: its
loop plot and its load steps disagree by about two in gain. With no correction
to derive, the bound now carries `no_pass`: its good number is reported, not
judged, and its bad number is still a finding. Before correcting a model to one
plot, check the correction against the same board's other measurements: halving
the gain fitted the plot and broke the load steps by 40 to 60 %.

Triage: now L3 | target L3 | owner eng/sim | status done | note `no_pass` in eng/sim/bench.py, eng/tests/test_sim_switched.py::test_a_boosts_phase_margin_is_never_a_pass
