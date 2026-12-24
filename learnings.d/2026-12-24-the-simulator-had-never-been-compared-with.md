## 2026-12-24 [power][check] The simulator had never been compared with a measured circuit

Every margin on our boards came from `eng/sim`, and no test compared it with
anything measured. Fifteen published TI circuits, predicted blind, put 29 of 52
numbers inside the error we had allowed beforehand. The misses were real faults:
the LDO model had no loop integrator, so it showed no load-step dip at all; the
current-mode sampling Q defaulted to 1.0 and flattered phase margin; op-amps had
no 1/f noise; and `sim_blocks.py` passed a TVS's 10/1000 us current with a slope
the model read as 8/20 us, so family clamps read a too-low clamp voltage.

The unit tests all passed throughout, because they checked the engine against
its own equations.

Lesson: a model that agrees with its own equations has not been checked. Compare
it with a published measurement, fix the allowed error first and predict before
reading the plot. Then check that CI really runs the comparison: it skipped
without a word until a reviewer looked, because nothing gave `eng/` the ngspice
library. Read `eng/sim/MEASURED.md` before trusting a margin.

Triage: now L2 | target L2 | owner eng/sim | status done | note eng/tests/test_sim_measured.py
