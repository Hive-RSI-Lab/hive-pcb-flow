# How far the simulator is from a real circuit

Fifteen circuits that TI built, measured and published, predicted by this
engine from the schematic alone. We have not measured any of them ourselves.
The allowed errors (`cases/allowed.yaml`) were committed first, then the
predictions, and only then did someone who had not seen them read the plots.
The engine was then fixed where it was wrong, so read the two error columns
differently: "blind" is what it did on circuits it had never seen, "now" is
after the fixes. Cases marked hold were not used to make a fix.

## How much margin to keep

| Number | What to expect | Margin to keep |
|---|---|---|
| Buck crossover | the real one was 1.3 to 2.1 times higher on four of four | keep twice the predicted crossover under fsw/5 |
| Buck phase margin | two within 5 deg, two read about 20 deg too high | ask for 65 deg predicted to get 45 |
| Buck gain margin | 8 to 10 dB too high on the two that could be scored; no value on the other two | don't rely on it |
| Buck load-step dip | within 20 % on three of four when the load edge is known; 80 % too deep on the fourth, whose real step was slower than its text says | 30 %, and enter the real edge |
| Boost loop | crossover up to 2.2 times too high, phase margin 47 deg too low, cause not found | don't use it, measure the loop |
| Boost load-step dip | within 10 % on one, about 4 times too deep on the other | too deep is the safe side, but don't size from it |
| LDO load-step dip | half the real one, on one part | double it |
| Soft-start time | within 11 % | 25 % |
| Sequencer gap | within 14 %, but it leaves out a converter's own turn-on delay when the spec doesn't give it (60 % short on one gap) | 25 %, and enter each converter's delay |
| Filter and op-amp gain | within 0.1 dB | 0.3 dB |
| Filter corner | within 10 % | 10 % plus the parts' tolerance |
| Op-amp noise, 0.1 to 10 Hz | 8 % low with the sheet's 1/f figure (`en_lf_pp`), 69 % low without it | 20 %, and enter the figure |
| TVS clamp voltage | 5 to 13 % high, on two weak cases | 15 % |

Never checked against a measurement: ESD peaks, inrush current, output
ripple, anything over temperature.

These are few circuits, one to four of each kind, all from TI's own
boards. Treat the margins as the best we have, not as limits.

## Checking a change

`python -m eng.sim.measured table` reruns every case and prints the tables
below; `--write` puts them here. `eng/tests/test_sim_measured.py` fails when a
number gets further from its measurement than the error recorded in its case.
After a change that brings numbers closer, run
`python -m eng.sim.measured accept ID...` to record the new errors. Never
change `blind` or widen `allowed.yaml`. The plots were read by eye; each
number's reading error is in its case file, with the link to the source.

<!-- table -->
