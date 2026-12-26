## 2026-12-26 [power][check] One load-step plot does not give an LDO its loop speed

A report assumes 300 kHz for every LDO's loop. We tried reading the speed off
one load-step plot in the data sheet and predicting the chip's other plots with
it: 7 of 22 numbers came within 30 %, 6 of 22 with one speed for dips and one
for overshoots, 2 of 22 at 300 kHz. Both ways were committed before those plots
were opened, against a rule that asked for 15 of 22. The TPS7A20 shows why: its
dip is 39 mV from 1 mA with a 1 us edge, 79 mV with a 200 ns edge and 169 mV
from no load, and the model's linear loop gives nearly the same for all three.
For a design, use the plot in the sheet whose starting load, edge and output
capacitor are the closest to the board's, then measure. A step that starts from
no load is the bad case.

Triage: now L3 | target L3 | owner scripts/sim_blocks.py | status done | note reference/ldo_load_step.yaml, quoted beside the bench's number; tests/test_sim_blocks.py (the TPS7A20, TLV757 and TLV767, and two parts with no row)
