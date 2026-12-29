## 2026-12-28 [sim][regulator] The D-CAP2 loop failed again, with the droop and the real load edge put in

The averaged D-CAP2 loop missed its first blind test, and the board's droop and the plot's own load edge looked like the
reasons. Both went in (`droop`, V/A, is new in `blocks/regulator.py`), and then six dips and overshoots of the TPS564201's
data-sheet board were predicted before anyone read them: 2 of 6 within 30 %, where the rule wanted 5. So no report uses the
loop, and a D-CAP2 chip's load step stays under `not_checked`. Measure it.

For any load-step prediction, read the edge first: with the default 1 A/us in place of the plot's 0.09, the same
loop gives dips six times deeper. The droop took off only about 2.5 mV. Scale a scope figure with care: one of the three prints 10 mV/div
where its neighbours print 20 and 25, and its ripple fits only 20. The score fails either way.

Triage: now L2 | target L2 | owner eng/sim/blocks/regulator.py | status done | note eng/sim/MEASURED.md "A D-CAP2 buck", cases/tps564201-ds.yaml
