## 2026-12-22 [schematic][layout] A dual transistor in one body always has a half that reads backwards
Found on the schem-readable cold rating, 2026-12-22 (fix U). Three readers put
the back-and-forth of pd-trigger's D6/R9/R8/Q1/D5 block first among what hurts.

Cause: Q1 (BC847BS) was drawn as one body with its two transistors facing each
other. Whatever goes round it, one half faces right, and the stage it drives
sits back to its left. No placing or wiring pass can mend that; the symbol has
to change. `_split_duals` draws the part as two units of the same symbol, base
left and collector up. `_stage_pairs` and `_stand_loads` then set the stage
that drives and the one it drives on one row, each load over its collector.

`_backward_signals` counts what still runs right to left: a base on the far
side of its own collector, a series part crossed leftward on the way to a
base, an output that goes back left to what it feeds. pd-trigger went from 3
to 0. Counting only the last kind gave 1 and missed the other two.

A split changes the netlist entry of the part by one unit stamp, so the plain
netlist gate cannot be used. `_same_but_split` lets that one stamp differ and
nothing else. `_split_if_forward` draws the sheet unsplit first and keeps the
split drawing only when the count falls and no schem_lint count, ERC count or
page size rises. Only a --out-dir copy is ever split.

Cost: a sheet with a dual that reads backwards is drawn twice.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (a dual is split, only one stamp may differ, a worse split is put back)
