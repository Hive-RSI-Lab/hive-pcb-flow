## 2026-12-02 [sim][eng.sim][vendor-model][convergence] A vendor model that fails to converge returns ok with no data: make the abort an error, then retry with other options
Found building per-block simulation (eng/sim, scripts/sim_blocks.py), branch a33f7/design-sim, 2026-12-02.
The OPA1678 vendor model (TI SBOMAC3, PSpice dialect) failed its DC
operating point at scattered corners of a temperature and Monte Carlo
sweep: 85 °C failed while 84 °C and 86 °C both converged. ngspice printed
"run simulation(s) aborted" but the shared library still came back as a
normal run with no vectors. Those corners' measures were simply missing,
with nothing to say why. Two things needed judgement: whether a missing
measure means "no convergence" (the log says so; an empty result alone
does not), and which options to try. Gear integration rescued every one of
129 failing corners on the test board. The ladder also tries a looser
reltol, .optran and gmin, in that order. A deck that no option rescues
stays a run error, so it is never dropped quietly.

Where else it applies: any batch of solver runs whose failures can look
like empty successes (field solvers, FEA, any sweep where a worst case is
taken over the runs that came back). Count what came back against what was
asked before reducing, and make a missing result loud.

What was missing: vendor models beyond the OPA1678 (#1685). The vendor
stage takes about 37 s against about 2 s on the generic model, so the
retry cost is worth timing for each new model.

Triage: now L2 | target L2 | owner eng/sim/bench.py | status done | note CONVERGE ladder in bench.py, abort -> error in ngspice.py, tests in eng/tests/test_sim_bench.py
