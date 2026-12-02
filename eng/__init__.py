"""eng - the domain-neutral engineering core of pcb-flow.

Tolerance analysis (eng.tolerance) and circuit simulation behind one
solver interface (eng.sim), with no KiCad, no scripts/ import and nothing
about boards. pcb-flow reaches it through thin adapters
(scripts/lib/tolerance.py, scripts/sim_blocks.py). See eng/sim/README.md.
"""
