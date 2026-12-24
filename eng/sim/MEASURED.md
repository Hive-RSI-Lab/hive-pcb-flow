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
| Buck crossover | the real one was 1.3 to 2.1 times higher on four of four | keep 2.5 times the predicted crossover under fsw/5 |
| Buck phase margin | two within 5 deg, two read about 20 deg too high | ask for 70 deg predicted to get 45 |
| Buck gain margin | 8 to 10 dB too high on the two that could be scored; no value on the other two | don't rely on it |
| Buck load-step dip | within 20 % on three of four when the load edge is known; 80 % too deep on the fourth, whose real step was slower than its text says | 30 %, and enter the real edge |
| Boost loop | crossover up to 2.2 times too high, phase margin 47 deg too low, cause not found | don't use it, measure the loop |
| Boost load-step dip | within 10 % on one, about 4 times too deep on the other | too deep is the safe side, but don't size from it |
| LDO load-step dip | under half the real one, on one part, with the generic 300 kHz loop. The dip goes as 1/`ugf`: 29 mV at 100 kHz, 9 at 300, 4 at 600, against 20 measured | enter the part's `ugf`; then take 2.5 to 3 times the dip |
| Soft-start time | within 11 % | 25 % |
| Sequencer gap | within 14 %, but it leaves out a converter's own turn-on delay when the spec doesn't give it (60 % short on one gap) | 25 %, and enter each converter's delay |
| Filter and op-amp gain | within 0.1 dB | 0.3 dB |
| Filter corner | within 10 % | 10 % plus the parts' tolerance |
| Op-amp noise, 0.1 to 10 Hz | 8 % low with the sheet's 1/f figure (`en_lf_pp`), 69 % low without it | 20 %, and enter the figure |
| TVS clamp voltage | a little high on two weak cases, both far under the rated current. Near it the model can read low: compare with the sheet's maximum there | 15 % |

Never checked against a measurement: ESD peaks, inrush current, output
ripple, anything over temperature.

These are few circuits, one to four of each kind, all from TI's own
boards. Treat the margins as the best we have, not as limits.

## Checking a change

`python -m eng.sim.measured table` reruns every case and prints the tables
below; `--write` puts them here. `eng/tests/test_sim_measured.py` fails when a
number gets further from its measurement than the error recorded in its case.
After a change that brings numbers closer, run
`python -m eng.sim.measured accept ID...` to record the new errors; it refuses
a larger one unless you add `--worse`. A report says the buck,
boost and LDO margins above beside the check, and `sim_blocks.json` lists under
`thin` a buck phase margin or LDO dip that passes without them; the limits
themselves (45 deg, 5 %) are not raised. The default sampling Q of 0.45 is a fit to three of these
bucks, so their phase margins are not a test of it; the tps54620 is. Never
change `blind` or widen `allowed.yaml`. The plots were read by eye; each
number's reading error is in its case file, with the link to the source.

<!-- table -->
