## 2026-12-24 [power][check] A pin that carries no current failed its ESD check

On bms-4s, D405 guards a net with about 30 uF on it, so the pin behind it carries
2 nA in a strike. ngspice's INTEG of that current squared rounded to -6e-29, the
bench took its square root, got no number, and read the measure as one that never
came back, which is a finding. An integral of a square is floored at 0 before its
root. A measure that is really missing still fails.

Triage: now L3 | target L3 | owner eng/sim/blocks/protect.py | status done | note `_tlp_post`, eng/tests/test_sim_bench.py::test_a_pin_with_no_current_has_a_t100_current_of_zero
