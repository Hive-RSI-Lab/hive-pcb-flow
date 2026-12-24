## 2026-12-24 [power][check] A phase margin on a made-up network is not the board's

`sim_blocks.py` never passed a board's compensation to the regulator bench, so
the bench designed one and then judged the phase margin of its own design. All
14 buck blocks on our boards had such a verdict, pass or fail, and none said
anything about the board. Correcting the model turned three of them into
failures, which is how it was noticed. Without `rc` and `cc` the margin is now
reported, neither a finding nor a pass, and the load step says the network could
change it. When a tool fills in an input by designing it, don't judge the
quantity it designed for.

Triage: now L3 | target L3 | owner eng/sim | status done | note `_OWN_LOOP` in eng/sim/blocks/regulator.py, eng/tests/test_sim_blocks_ngspice.py::test_a_network_the_bench_designed_is_not_judged
