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
| Buck phase margin | two within 5 deg, two read about 20 deg too high | ask for 70 deg predicted to get 45. That needs the board's own `rc`, `cc` and `gm`: without them the bench designs a network, and the margin is reported, never judged. `sim_blocks.py` cannot read them off a netlist, so it judges no switcher's margin |
| Buck gain margin | 8 to 10 dB too high on the two that could be scored; no value on the other two. The boards have lag the model has no input for (next section) | don't rely on it |
| Buck load-step dip | within 20 % on three of four when the load edge is known; 80 % too deep on the fourth, whose real step was slower than its text says | 30 %, and enter the real edge (`slew`; the report warns when it is left out) |
| Boost loop | crossover up to 2.2 times too high, phase margin 47 deg too low; not the averaging (see the boost section) | measure the loop. A report never passes a boost's phase margin; one under the floor is still a finding |
| Boost load-step dip | within 10 % on one, about 4 times too deep on the other | too deep is the safe side, but don't size from it |
| LDO load-step dip | under half the real one, on one part, with the generic 300 kHz loop. The dip goes as 1/`ugf`: 29 mV at 100 kHz, 9 at 300, 4 at 600, against 20 measured | enter the part's `ugf` (the report warns when it is left out); then take 2.5 to 3 times the dip |
| Soft-start time | within 11 % | 25 % |
| Sequencer gap | within 14 %, but it leaves out a converter's own turn-on delay when the spec doesn't give it (60 % short on one gap) | 25 %, and enter each converter's delay (`en.delay`; the report warns when it is left out) |
| Filter and op-amp gain | within 0.1 dB | 0.3 dB |
| Filter corner | within 10 % | 10 % plus the parts' tolerance |
| Op-amp noise, 0.1 to 10 Hz | 8 % low with the sheet's 1/f figure (`en_lf_pp`), 69 % low without it | 20 %, and enter the figure |
| TVS clamp voltage | a little high on two weak cases, both far under the rated current. Near it the model can read low: compare with the sheet's maximum there | 15 % |

Never checked against a measurement: ESD peaks, inrush current, output
ripple, anything over temperature.

These are few circuits, one to four of each kind, all from TI's own
boards. Treat the margins as the best we have, not as limits.

## Buck gain margin: the model or the parts?

`python -m eng.sim.switched` steps the same four boards cycle by cycle, with no
averaging, and prints both answers beside the measured one. The two circuits
agree within 1 % on crossover, 3 deg on phase margin and 2 dB on gain margin,
and neither finds a gain margin on the TPS54424 or TPS54620. So the averaged
model is right for the values it is given. Where the miss comes from, in dB:

| Board | Miss | Default ESR | Higher real loop gain | Lag in neither circuit | Averaging |
|---|---|---|---|---|---|
| TPS54331 | +8.0 | +2.0 | +2.7 | +4.6 | -1.2 |
| TPS54360 | +10.3 | +2.9 | +2.1 | +6.9 | -1.6 |

The ESR part can be fixed by the user: enter `esr` as about 4 mOhm divided by the number
of output ceramics, not the default 5. The largest part is phase lag on the
real board, equal to a delay of 170 to 610 ns over the four. Comparator and
driver delay, the error amp's bandwidth and a steeper slope ramp than we assume
would all add lag; we have not told them apart. Both circuits assume the same
ramp, so this comparison does not test it. No delay was added to the model: one
read off these boards would be a fit.

## Boost loop: the model or the boards?

`python -m eng.sim.switched boost` does the same for the two boosts, load steps
included.

| Board | Number | Measured | Stepped cycle by cycle | Averaged |
|---|---|---|---|---|
| TPS55340, 12 V in | crossover, phase, gain margin | 11.6 kHz, 74.5 deg, 11.7 dB | 20.0 kHz, 26.6 deg, 5.5 dB | 18.3 kHz, 27.1 deg, 5.8 dB |
| TPS55340, 12 V in | step dip, overshoot | 0.59, 0.57 V | 0.49, 0.49 V | 0.54, 0.55 V |
| TPS55340, 5 V in | crossover, phase, gain margin | 3.8 kHz, 77.8 deg, 14.4 dB | 8.9 kHz, 30.7 deg, 5.6 dB | 8.4 kHz, 30.3 deg, 5.7 dB |
| TPS55340, 5 V in | step dip, overshoot | 0.79, 0.74 V | 0.74, 0.70 V | 0.73, 0.72 V |
| LM3478 | step dip, overshoot | 0.085, 0.078 V | 0.33, 0.35 V | 0.33, 0.35 V |

The averaging is not the cause: both circuits miss together. On the TPS55340
the loop plot fits half the model's gain, while the load steps on the same board
fit the full gain, so its two measurements disagree and we can't tell which is
right. The LM3478 misses the other way: its real loop is stiffer than the model.
No one correction fits both, so none was made. Until a boost loop is measured
that settles it, its phase margin can fail a board but never pass one.

## Checking a change

`python -m eng.sim.measured table` reruns every case and prints the tables
below; `--write` puts them here. `eng/tests/test_sim_measured.py` fails when a
number gets further from its measurement than the error recorded in its case.
After a change that brings numbers closer, run
`python -m eng.sim.measured accept ID...` to record the new errors; it refuses
a larger one unless you add `--worse`. A report says the buck,
boost and LDO margins above beside the check, and `sim_blocks.json` lists under
`thin` a buck phase margin or LDO dip that passes without them; the limits
themselves (45 deg, 5 %) are not raised. A boost's phase margin over the floor
goes under `reported`, not judged. The default sampling Q of 0.45 is a fit to three of these
bucks, so their phase margins are not a test of it; the tps54620 is. Never
change `blind` or widen `allowed.yaml`. The plots were read by eye; each
number's reading error is in its case file, with the link to the source.

<!-- table -->
31 of 52 numbers are inside their allowed error now; 29 were when predicted blind.

| case | number | measured | blind | error | now | error | allowed | |
|---|---|---|---|---|---|---|---|---|
| lm3478-boost | dip | 0.085 | 0.3329 | +292 % | 0.3329 | +292 % | ±30 % | MISS |
| lm3478-boost | ovs | 0.078 | 0.3467 | +344 % | 0.3466 | +344 % | ±30 % | MISS |
| lm3881-seq | gap_1v8_1v35 | 0.0101 | 0.008822 | -13 % | 0.008822 | -13 % | ±25 % | ok |
| lm3881-seq | gap_1v35_3v3 | 0.0102 | 0.008756 | -14 % | 0.008756 | -14 % | ±25 % | ok |
| lm3881-seq | gap_3v3_1v1 | 0.00035 | 0.0001386 | -60 % | 0.0001386 | -60 % | ±25 % | MISS |
| opa172-electret | g_1k | -4.49 | -4.432 | +0.1 | -4.432 | +0.1 | ±0.3 | ok |
| opa172-electret | g_20 | -4.94 | -4.812 | +0.1 | -4.812 | +0.1 | ±0.3 | ok |
| opa172-electret | g_20k | -4.6 | -4.48 | +0.1 | -4.48 | +0.1 | ±0.3 | ok |
| opa320-tia | f_hi | 1.59e+06 | 1.443e+06 | -9 % | 1.443e+06 | -9 % | ±10 % | ok |
| opa320-tia | peak | 0.116 | 0 | -0.1 | 0 | -0.1 | ±1.0 | ok |
| opa827-noise-filter | g_1 | 39.85 | 39.97 | +0.1 | 39.97 | +0.1 | ±0.3 | ok |
| opa827-noise-filter | f_lo | 0.1035 | 0.09948 | -4 % | 0.09948 | -4 % | ±10 % | ok |
| opa827-noise-filter | f_hi | 9.7 | 9.96 | +3 % | 9.96 | +3 % | ±10 % | ok |
| opa827-noise-pp | vn_pp | 0.027 | 0.008349 | -69 % | 0.02477 | -8 % | ±20 % | ok |
| sm6t36ca-surge | v_1000 | 41.05 | 46.22 | +13 % | 46.22 | +13 % | ±15 % | ok |
| smaj33a-surge | v_8a4 | 42.16 | 50.59 | +20 % | 45.36 | +8 % | ±15 % | ok |
| tlv9062-sallen-key | g_100 | 0 | -0.0004547 | -0.0 | -0.0004547 | -0.0 | ±0.3 | ok |
| tlv9062-sallen-key | f_hi | 1086 | 997.7 | -8 % | 997.7 | -8 % | ±10 % | ok |
| tps54331-evm | fc | 2.51e+04 | 1.905e+04 | -24 % | 1.89e+04 | -25 % | ±25 % | ok |
| tps54331-evm | pm | 56.1 | 63.19 | +7.1 | 58.55 | +2.5 | ±10.0 | ok |
| tps54331-evm | gm | 14.15 | 23.32 | +9.2 | 22.18 | +8.0 | ±4.0 | MISS |
| tps54331-evm | dip | 0.091 | 0.1564 | +72 % | 0.1641 | +80 % | ±30 % | MISS |
| tps54331-evm | ovs | 0.092 | 0.1564 | +70 % | 0.164 | +78 % | ±30 % | MISS |
| tps54331-evm | t_ss | 0.00324 | 0.003601 | +11 % | 0.003601 | +11 % | ±25 % | ok |
| tps54360-evm | fc | 2.51e+04 | 1.988e+04 | -21 % | 1.971e+04 | -21 % | ±25 % | ok |
| tps54360-evm | pm | 70.8 | 79.47 | +8.7 | 74.88 | +4.1 | ±10.0 | ok |
| tps54360-evm | gm | 16.3 | 22.47 | +6.2 | 26.59 | +10.3 | ±4.0 | MISS |
| tps54360-evm | dip | 0.15 | 0.1695 | +13 % | 0.1726 | +15 % | ±30 % | ok |
| tps54360-evm | ovs | 0.166 | 0.1697 | +2 % | 0.1727 | +4 % | ±30 % | ok |
| tps54424-evm | fc | 7.9e+04 | 3.909e+04 | -51 % | 3.82e+04 | -52 % | ±25 % | MISS |
| tps54424-evm | pm | 49.5 | 77.68 | +28.2 | 70.11 | +20.6 | ±10.0 | MISS |
| tps54424-evm | gm | 14.15 |  | no value |  | no value | ±4.0 | MISS |
| tps54424-evm | dip | 0.0695 | 0.07541 | +9 % | 0.07908 | +14 % | ±30 % | ok |
| tps54424-evm | ovs | 0.066 | 0.07539 | +14 % | 0.07917 | +20 % | ±30 % | ok |
| tps54424-evm | t_ss | 0.001 | 0.0008856 | -11 % | 0.0008857 | -11 % | ±25 % | ok |
| tps54620-evm | fc | 4.37e+04 | 3.21e+04 | -27 % | 3.106e+04 | -29 % | ±25 % | MISS |
| tps54620-evm | pm | 51.6 | 80.79 | +29.2 | 71.81 | +20.2 | ±10.0 | MISS |
| tps54620-evm | gm | 31 |  | no value |  | no value | ±4.0 | MISS |
| tps54620-evm | dip | 0.097 | 0.08651 | -11 % | 0.09114 | -6 % | ±30 % | ok |
| tps54620-evm | ovs | 0.092 | 0.08663 | -6 % | 0.09129 | -1 % | ±30 % | ok |
| tps55340-evm | fc_12v | 1.164e+04 | 1.832e+04 | +57 % | 1.832e+04 | +57 % | ±25 % | MISS |
| tps55340-evm | pm_12v | 74.5 | 27.36 | -47.1 | 27.36 | -47.1 | ±10.0 | MISS |
| tps55340-evm | gm_12v | 11.7 | 5.918 | -5.8 | 5.918 | -5.8 | ±4.0 | MISS |
| tps55340-evm | fc_5v | 3805 | 8373 | +120 % | 8373 | +120 % | ±25 % | MISS |
| tps55340-evm | pm_5v | 77.8 | 30.37 | -47.4 | 30.37 | -47.4 | ±10.0 | MISS |
| tps55340-evm | gm_5v | 14.4 | 5.775 | -8.6 | 5.775 | -8.6 | ±4.0 | MISS |
| tps55340-evm | dip_12v | 0.594 | 0.5429 | -9 % | 0.5429 | -9 % | ±30 % | ok |
| tps55340-evm | ovs_12v | 0.566 | 0.5465 | -3 % | 0.5465 | -3 % | ±30 % | ok |
| tps55340-evm | dip_5v | 0.79 | 0.7314 | -7 % | 0.7314 | -7 % | ±30 % | ok |
| tps55340-evm | ovs_5v | 0.74 | 0.7176 | -3 % | 0.7176 | -3 % | ±30 % | ok |
| tps7a47-evm | dip | 0.0198 | 0 | -100 % | 0.009033 | -54 % | ±30 % | MISS |
| tps7a47-evm | ovs | 0.0217 | 0 | -100 % | 0.009033 | -58 % | ±30 % | MISS |

| kind of number | cases | typical error blind | worst blind | typical now | worst now |
|---|---|---|---|---|---|
| corner | 4 | 6 % | -9 % | 6 % | -9 % |
| gain | 5 | 0.1 dB | +0.1 dB | 0.1 dB | +0.1 dB |
| loop_fc | 6 | 39 % | +120 % | 40 % | +120 % |
| loop_gm | 4 | 7.4 dB | +9.2 dB | 8.3 dB | +10.3 dB |
| loop_pm | 6 | 28.7 deg | -47.4 deg | 20.4 deg | -47.4 deg |
| noise | 1 | 69 % | -69 % | 8 % | -8 % |
| peaking | 1 | 0.1 dB | -0.1 dB | 0.1 dB | -0.1 dB |
| step_dv | 16 | 12 % | +344 % | 14 % | +344 % |
| t_gap | 3 | 14 % | -60 % | 14 % | -60 % |
| t_start | 2 | 11 % | -11 % | 11 % | -11 % |
| v_clamp | 2 | 16 % | +20 % | 10 % | +13 % |

## Why the misses

- **lm3478-boost** dip, ovs: Not the averaging: the same circuit stepped cycle by cycle gives the same step (0.332 V dip, 0.346 V overshoot). The error amp's gm spread (365 to 1265 uS) is too small to explain it. A current sense gain four times higher from COMP would (0.10 V), but the sheet does not state that gain, so this is a guess. The guide states no load edge either, and the plotted spike is 1 to 3 pixels wide.
- **lm3881-seq** gap_3v3_1v1: Input: the converter's power-good and enable delays. The sheets give a 40 us delay for a falling output only, and nothing for the rising one or from enable to the first switching. The block took 40 us and 0; the plot is 0.21 ms longer.
- **opa827-noise-pp** vn_pp: Model: the op-amp had only its flat noise. The block now takes the sheet's 0.1 to 10 Hz peak-to-peak noise as en_lf_pp, and says so when it is missing.
- **smaj33a-surge** v_8a4: Model: the sheet rates the clamp voltage for a 10/1000 us pulse, and the block read it as an 8/20 us one. ipp_wave now says which. The conversion comes from 44 types on Vishay's SM6T and ST's SMAJ sheets, not from this case.
- **tps54331-evm** gm: Not the averaging: the same circuit stepped cycle by cycle (eng.sim.switched) reads 21.4 dB. Of the 8.0 dB, the default 5 mOhm ESR is 2.0 (two ceramics are nearer 2 mOhm), the board's higher crossover 2.7, and phase lag that neither circuit has 4.6; the averaging takes 1.2 back. The lag is that of a 530 ns delay. The sheet gives no value that would explain it.
- **tps54331-evm** dip, ovs: Input: the block steps the load at its default 1 A/us. The plot's load has an RC-like edge of about 90 us and goes from 0.5 to 2.45 A. With that edge and those currents the block gives 0.085 V and 0.085 V, 7 % under the plot. The model is not at fault; the default edge is harsher than this board's test.
- **tps54360-evm** gm: Not the averaging: the same circuit stepped cycle by cycle (eng.sim.switched) reads 25.3 dB. Of the 10.3 dB, the default 5 mOhm ESR is 2.9 (two ceramics are nearer 2 mOhm), the board's higher crossover 2.1, and phase lag that neither circuit has 6.9; the averaging takes 1.6 back. The lag is that of a 610 ns delay. The sheet gives no value that would explain it.
- **tps54424-evm** fc: The board crosses over higher than the output capacitance we derate to allows. The dip, which follows the same mid-band gain, agrees within 20 %, so the gm, Rc and current gain look right. No factor was added: one made from these boards would be a fit.
- **tps54424-evm** pm: Model: the block took a sampling Q of 1.0. The default is now 0.45, made from the three find bucks. The rest is read at half the board's crossover, where less lag has built up.
- **tps54424-evm** gm: Not the averaging: the same circuit stepped cycle by cycle (eng.sim.switched) has no gain margin below fsw/2 either, even with its gain raised to the board's crossover. The board has more phase lag than either circuit, about that of a 240 ns delay, and its loop gain is 2.2 times higher.
- **tps54620-evm** fc: The board crosses over higher than the output capacitance we derate to allows. The dip, which follows the same mid-band gain, agrees within 20 %, so the gm, Rc and current gain look right. No factor was added: one made from these boards would be a fit.
- **tps54620-evm** pm: Model: the block took a sampling Q of 1.0. The default is now 0.45, made from the three find bucks. This board was held back from that fix, and its error fell from 29 to 20 deg.
- **tps54620-evm** gm: Not the averaging: the same circuit stepped cycle by cycle (eng.sim.switched) has no gain margin below fsw/2 either, even with its gain raised to the board's crossover. The board has more phase lag than either circuit, about that of a 170 ns delay. The plot's phase also flattens near zero from 250 to 310 kHz, so the reading is loose.
- **tps55340-evm** fc_12v, pm_12v, gm_12v, fc_5v, pm_5v, gm_5v: Not the averaging: the same circuit stepped cycle by cycle misses the same way (20.0 kHz, 26.6 deg, 5.5 dB at 12 V; 8.9 kHz, 30.7 deg, 5.6 dB at 5 V). The plot fits a loop with about half the gain, but this board's own load steps fit the full gain: at half they come out about 40 to 60 % too deep. The two measurements disagree with each other about the gain, and the guide's text (15.6 kHz, 59.6 deg; 5.3 kHz, 66.5 deg) disagrees with its own plot. Which is right is not known, so no fix was made and a boost's phase margin never counts as a pass.
- **tps7a47-evm** dip, ovs: Model: the LDO's error amp had a flat gain, so the rail sagged and stayed there, and no dip was left. It now has an integrator. What remains is the generic 300 kHz loop bandwidth, as the sheet gives none, and the plot does not state its input voltage or output capacitor.
