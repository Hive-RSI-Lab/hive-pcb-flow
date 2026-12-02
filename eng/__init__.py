"""eng - the domain-neutral engineering core of pcb-flow.

Calcs (eng.calcs), the design ledger (eng.ledger), tolerance analysis
(eng.tolerance) and circuit simulation behind one solver interface
(eng.sim), with no KiCad, no scripts/ import and nothing about boards.
pcb-flow reaches it through thin adapters (scripts/lib/engcalc.py,
scripts/eng_calc.py, scripts/check_calcs.py, scripts/lib/tolerance.py,
scripts/sim_blocks.py). See eng/README.md and eng/sim/README.md.
"""
