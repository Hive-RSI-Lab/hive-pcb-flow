## 2026-12-26 [power][check] From no load a buck that skips pulses shifts, and the shift belongs in the rail's budget

A TPS563201 on TI's PMP21065 board holds its 5 V output 87 mV higher at no load
than at 1 A (1.7 %), and 20 mV higher at 0.1 A on its 1.05 V data sheet circuit
(1.9 %). The SY8089A1 does the same, 18 mV on 1.8 V (1 %). With no load they skip
pulses and stay at the top of their ripple. On the 5 V board nothing dips below the
loaded level when the load comes, so it isn't a load-step number, and
`sim_blocks.py` doesn't have it: its bench lets the inductor current run
backwards and gives a dip of 256 mV instead. When you budget a rail with one of
these chips, add 2 % on the high side for a light load to the divider's own
tolerance, or read it off the sheet's load regulation or load-step plot. The same
work tried to set a loop speed from one load-step plot and predict another
circuit: 0 of 4 numbers came within 30 %, on the unsafe side. That is the
second time (see the LDO learning of the same day), so don't fit one again.

Triage: now L0 | target L2 | owner scripts/sim_blocks.py | status open | note a report would widen the steady range by the sheet's light-load shift for a chip that skips pulses; the rows in reference/buck_load_step.yaml leave the shift out today
