# How far the simulator is from a real circuit

Ninety-seven circuits that TI, Renesas, Nexperia, Diodes, Silergy, onsemi, Linear Technology, Analog Devices, Richtek, Microchip, Bourns and Pololu measured and published, predicted by
this engine from the schematic alone. (Three more cases have no plot that counts: the guides of the
TPS54623 and the TPS54318 print another chip's, and the AP63203's doesn't fit its own caption.)
We have not measured any of them ourselves.
The allowed errors (`cases/allowed.yaml`) were committed first, then the
predictions, and only then did someone who had not seen them read the plots.
(On the AP63356, the five small LDOs, the last four bucks, the last boost and the first four plug-in papers one agent did both, in separate commits. For the TPS7H1111 and TPS7H1121, the six fast load steps, the last three LDOs and the last five plug-in papers a second agent did the reading; on the papers it read the plots first and kept the peaks sealed. Fourteen of the 32 plug-in voltage rows aren't blind at all: their value was in the document's text or known. They are marked `seen`, and the blind count leaves them out. The plug-in currents, the surge current and the last five of the eight rail gaps were predicted in a commit of their own, and then a second agent that was not told the predictions read the plots.)
The engine was then fixed where it was wrong, so read the two error columns
differently: "blind" is what it did on circuits it had never seen, "now" is
after the fixes. Cases marked hold were not used to make a fix, but some of them
decided one: nine, whether to keep a factor on the output capacitors ("The 77 %"
below), one, whether a buck takes its chip's own slope ramp ("Buck phase margin"), five,
whether an LDO takes a loop speed read off its sheet ("LDO load step on five small parts"), two more,
whether it takes one from its sheet's loop plot ("LDO loop speed from the sheet's own loop plot"), three, whether two load-step plots set
the speed of its gate ("LDO load step: a gate that moves at a limited speed"), two,
whether a fast buck does ("Two fast bucks"), two, whether a report uses the block's D-CAP2 loop
("A D-CAP2 buck"), two, whether an ESD clamp takes its loop from its package ("ESD: the first
peak and the value at 30 ns"), two, whether it follows its sheet's pulse curve (the same section), and six,
whether the output capacitors' inductance goes into a load step ("The needle on a fast load step").

## How much margin to keep

A report lists a pass with less room than this under `thin`, and `prelayout.py` shows it as a note:
a surge clamp, a plug-in peak, a FET's plug-in current, the inrush through a switch or into a buck, output ripple (on a rail
whose constraints state `ripple_pct`), a buck's and a boost's load step, and a buck's phase margin.

| Number | What to expect | Margin to keep |
|---|---|---|
| Buck crossover | with the generic DC-bias curve the real one was 0.8 to 2.1 times the prediction over thirteen boards, and higher on seven; with the capacitor makers' curves 0.8 to 1.5 times on the four that have them (next two sections). On five more with the makers' curves, blind, it was 0.41 to 1.7 times, and inside 25 % on one only ("Five new bucks") | keep 2.5 times the predicted crossover under fsw/5. `sim_blocks.py` uses the maker's DC and AC curves for a part in `mlcc_dcbias.yaml`, else the generic DC curve alone; its report names which parts got which |
| Buck phase margin | eleven of thirteen boards within 8 deg; the TPS54424 reads 14 deg too high (7 with a separate load-step measurement) and the TPS54319 11 too low. Seven of the thirteen take their chip's own slope ramp, by part name (`RAMP_A` in `blocks/regulator.py`). For a chip that is not in that table the ramp is assumed, and with it the same boards read up to 29 deg too high (see the phase margin section). On five more, blind and with the ramp assumed: within 4 deg on four, 24 too low on the fifth ("Five new bucks"). With a feed-forward capacitor and the chips' own ramps: 4 to 23 deg too low on four boards, and none of the four loops inside ("A buck with a feed-forward capacitor") | a good number here is no pass: measure the loop. A low one is still a finding, unless the board has a feed-forward capacitor: then it is reported and not judged. It needs the board's own `rc`, `cc` and `gm`: without them the bench designs a network, and the margin is reported, never judged. Give the output ceramics' `esr` as well: the default 5 mOhm alone put up to 13 deg on five of them side by side. Give `q_sample` too when the chip is not in `RAMP_A` and its maker publishes the ramp. `sim_blocks.py` cannot read them off a netlist, so it judges no switcher's margin, not even with a loop from the data sheet: no loop plot has checked one |
| Buck gain margin | within 4 dB on seven of twelve boards, 4.4 to 12 dB too high on four, 4 too low on one. The boards have more lag than the model (see the gain margin section). On four more, blind: within 2.7 dB on three, 9.9 too low on the fourth ("Five new bucks") | don't rely on it |
| Buck load-step dip, with the board's own `rc`, `cc` and `gm` | 22 to 27 % too deep on three of four when the load edge is known, and the overshoot 10 to 33 %; twice too deep on the fourth, whose real step was slower than its text says. On five more, blind, with the edge known: 0 to 19 % too shallow on three, 44 and 51 % too deep on two ("Five new bucks") | 35 %, and enter the real edge (`slew`; the report warns when it is left out) |
| Buck load-step dip with the loop drawn in the chip's data sheet, as a `sim_blocks.py` report has it for the AP6320x and AP6335x | two chips of one maker: the dip 9 and 36 % too deep, the overshoot 7 % too small and 9 % too deep (next section) | 40 %, and measure the step. It is still a guess for another maker's chip. Where the sheet prints no `gm` the report says 200 uA/V was taken, and the dip goes as about 1/`gm` |
| Buck load-step dip without any of these, as in a `sim_blocks.py` report on every other buck | on four chips of ours: 34 % too deep on one, less than half the real dip on one, 3 to 9 times too deep on two (next section). On a sister of one of them the dip was right and the overshoot a third too small, and a second board with another had no dip at all where the block gives 259 mV ("Two fast bucks") | not to be relied on: measure the step. On two more, both peak current mode at 2 MHz, the real dip and overshoot were 1.2 to 1.4 times the block's ("The needle on a fast load step"). The real step was worse than the prediction on 10 of 16 numbers. A report never passes one under its limit, lists one over it as undecided, and gives no number at all for a chip it knows isn't peak current mode. The block has a trial loop for D-CAP2, but it failed both its blind tests ("A D-CAP2 buck"). For the SY8089A1, the TPS563201 and the TPS564201 it says what their own sheets measured |
| Boost loop | right on two boards of five: phase margin within 2 deg, gain margin within 3 dB, crossover 9 and 16 % low, and 44 % high once at a low input. The other three all carry the TPS55340: crossover 1.4 to 2.2 times too high on two and 3.6 and 7.8 times on the third, and phase margin 27 to 49 deg too low (see the boost section) | measure the loop. A report never passes a boost's phase margin; one under the floor is still a finding, but on a TPS55340 the real margin is likely higher |
| Boost load-step dip | within 12 % on three boards and about 4 times too deep on the fourth. On the fifth, a TPS55340, the real dip was 1.4 to 1.5 times the block's and the overshoot 1.3 times. None of these is a chip without peak current control: on the TPS61023, constant on-time, the real step was 3.1 to 3.3 times the block's, so a report gives it no number (see "The boosts on our own boards") | keep the limit 1.6 times over the predicted step; a report lists a pass with less under `thin`. Don't size from it |
| LDO load step | no better than a guess. On eighteen parts the real number was anywhere from a fifteenth of the block's to 34 times it. With 1 to 10 uF of ceramic on four small parts the block at its assumed 300 kHz is mostly too deep, 2 to 15 times. On the LP2985 it is 3 to 8 times too shallow, and on four bigger parts mostly too shallow as well: 0.8 to 2.3 times on the three a fix was made from, with the loop speed two of their sheets plot, and 5 and 21 times on the fourth. Two more big parts with tantalums came out anywhere from 3.5 times too deep to 2.3 times too shallow, with the sheet's speed as well . Four fast ones with ceramics, blind: 1.8 to 8 times too deep on three, and 1.6 to 2.4 times too shallow on the fourth. Three more with 1 uF, blind: mostly 1.3 to 5 times too shallow on the TPS7A02, 3 to 34 times on the TPS7A05, and on the TPS7A21 up to 8 times too deep (see the four LDO sections and "The needle on a fast load step") | don't size from it, and don't act on a finding from it before looking at the sheet: use the load-step plot in the part's own data sheet with the nearest output capacitor, step, edge and starting load, then measure the step. A report never passes an LDO's step. A `ugf` read off a sheet's load-step or loop plot didn't make it good enough, nor did a gate speed from two load-step plots |
| Output ripple, without the switching spikes | with the generic DC-bias curve the real one was higher on all seven plots: 1.1 to 1.4 times on three, 1.6 to 2.2 times on three, 5.9 times on the seventh. The makers' curves bring three of them, 1.7, 2.2 and 5.9, to 1.2, 1.5 and 4.8 (see the ripple section). On five chips of ours it was 0.9, 1.0, 1.4, 1.6 and 3.3 times (next section), 1.5 and 2.3 times on the two last bucks, and 1.9 and 2.0 times on the two plots of a second TPS55340 board. On the TPS61023 it was 0.95 times. A chip without a clock gets no ripple from the block; the calc `pfm_boost` was 10 and 16 % low on two plots of a TPS61040. On two more bucks, the TPS54260 and the TPS40040, it was 1.3 and 1.1 times. The capacitors' own inductance does not explain what is missing (see the ripple section). On five more, blind: 0.7 to 1.7 times ("Five new bucks") | keep the limit 2.5 times over the predicted ripple, which covers seventeen of the nineteen, and measure it. The spikes are not in the number: they made the plots 1.0 to 7 times taller |
| Soft-start time | within 22 % on nine converters of ten when the chip's own time is entered (`tss`), and 35 % long on the tenth, which starts faster than its sheet's typical time. On an eleventh board the input came up slower than the chip starts, and the output followed the input. `sim_blocks.py` takes it from `reference/converter_control.yaml`, which has the bucks on our own boards; a chip that isn't there gets 1 ms, and the report says so. On five eFuse starts: within 11 % on three, 17 % short on one, 30 % long on one whose slew rate came from a table row at another input voltage | 30 %, and take the slew rate at your own input voltage. Away from 25 C add 20 %: a load switch started that much faster hot and 15 % slower cold (see "Over temperature") |
| Inrush into the output capacitors (eFuse, load switch) | five starts on four boards, 0.3 to 55 A, all predicted blind: within 10 % on four, 28 % too low on the fifth, for the same slew rate (see the inrush section) | 40 %. The block has no current limit and does not see the short spike when a live supply is plugged in (next row) |
| A buck's own input current while it soft-starts, its load included | two small TI bucks, 0.13 and 0.17 A, both predicted blind: 9 and 22 % too low. The part above the settled current, which charges the output capacitors, was 1.2 and 1.6 times the block's (see the inrush section) | 40 %, and enter the shortest soft start the sheet allows, since a faster ramp takes more current. Not checked above 0.2 A, or on a chip that starts at its current limit instead of along a ramp. A boost is the next row |
| A boost's own input current while it soft-starts, its load included | three TI boosts, 1.7 to 5.4 A, all predicted blind: right on one (0.5 %), 85 % too high on one whose figure doesn't fit its own caption, and 66 % too low on one that first charges its output up to the input (see the inrush section) | not to be relied on: one of three was 2.9 times the prediction. It was a chip that cuts its output off, and its first charge-up was 2.7 times the peak of the ramp. Use the sheet's start-up plot and measure. A report never passes this current |
| Peak voltage when a live supply is plugged onto a ceramic (`hotplug`) | sixteen measurements from nine papers. With the capacitor held at its DC-bias value the real peak was 0.79 to 1.8 times the sum, and above twice the supply on five. With `c_nom` as well, so that the capacitor shrinks as it rings, it was 0.57 to 1.32 times: the sum is too high on ten, and the real peak at most 32 % above it (see the plug-in section) | give `c_nom`, and keep the pin's or capacitor's limit 35 % over the peak. Without `c_nom` the peak is not to be relied on: the real one was higher on 9 of 16. A fail with `c_nom` may be a false one, most of all with a small resistance entered: look at the real board with a scope before adding parts for it |
| Highest current in the cable when a live supply is plugged onto a ceramic (`hotplug`'s `i_peak_a`, with `c_nom`) | thirteen currents from five papers, 7 to 63 A, all predicted blind. Most are too high: the real one was 0.60 to 0.98 times the sum on ten, and 0.29 times on an eleventh. On two it was higher, by 4 and 24 % (see "The current in the cable") | 5 %. One of the thirteen was beyond that. A report notes a FET whose pulsed rating (IDM) is less than 5 % over its plug-in current under `thin` |
| A clamp's highest current in a surge | 2 % too high, twice. Both are one Bourns part at one test voltage | not to be relied on with two values. Pick a clamp rated for the generator's short-circuit current, its test voltage over its source resistance: a report passes only that, and otherwise gives the number without a verdict |
| Sequencer gap | eight gaps on three boards. Four were within 25 %, one 60 % short because its converter's own turn-on delay wasn't in the spec, and the three of the ISL6123 were all wrong: 12 ms where the two rails rise together, 15 where it was 75, and 58 where it was 37. Its data sheet lists other delay capacitors than its picture was taken with (see "Gaps between rails") | not to be relied on. Let each rail's power good enable the next: a report passes only that order, and otherwise gives the gap without a verdict. Measure a gap that must have a length |
| Filter and op-amp gain | within 0.1 dB | 0.3 dB |
| Filter corner | within 10 % | 10 % plus the parts' tolerance |
| Op-amp noise, 0.1 to 10 Hz | 8 % low with the sheet's 1/f figure (`en_lf_pp`), 69 % low without it | 20 %, and enter the figure |
| TVS clamp voltage | a little high on two weak cases, both far under the rated current. Near it the model can read low: compare with the sheet's maximum there. Three TI flat clamps at 35 A, all predicted blind: within 4 % at -40 and 25 C, and 6 to 11 % too high at 125 C (see "Over temperature") | 15 %, from -40 to 125 C |
| First peak on a line behind an ESD diode, 8 kV strike | eight diodes. The real peak was 0.68 to 1.51 times the block's on seven. The eighth, the ESD441, was 5.1 times, most likely from TI's test setup (see the ESD section). On a board the loop also has your own track and via, never measured | not to be relied on. Two of the eight, predicted blind, were more than 55 % over, and no margin covers the ESD441. A report never passes a pin against a limit for its first peak (`vf_it2_a`, `vmax_esd`). Without one it holds the peak to the lower 100 ns limit, and a pass there is a hint only. Pick the clamp by its voltage at 30 ns. The peak is the loop's inductance times the current's rise. Give the clamp's `package` and `loop_mm`, or your own `l_pkg` |
| Voltage on that line 30 ns into the strike | nine diodes. Seven with their sheet's pulse curve entered: 0.89 to 1.37 times the block's, five of them within 15 %. Two sheets without one: 0.63 and 0.76 times | 50 %, and enter `tlp`, the sheet's 100 ns pulse curve at 8 A and 16 A. Without it a table's maximum can give twice the real voltage |

Over temperature, only two of these have been checked: a clamp's voltage and a load switch's rise
time ("Over temperature"). Never checked there: every loop, load step, ripple, inrush and filter,
and a converter's own soft start.

These are few circuits, twenty-seven bucks, eighteen LDOs, nine boosts (three of them only at start-up) and one to five of each other kind, all from the chip
makers' own papers. Treat the margins as the best we have, not as limits.

## How often a pass is wrong

A limit that stands exactly the margin above a predicted number is the tightest pass a designer
should accept. This table counts how often the real circuit was worse than that, for each kind of
number a report judges. `python -m eng.sim.measured margins` prints it, and `margins --write` puts
it here. The margins are in [margins.yaml](margins.yaml). A kind over 1 in 10 gets a larger margin,
or is marked as not to be relied on. Then a number inside its limit is no pass, and the count is for
the bare prediction. "Worst" is how far past the prediction the worst real number was. "Could still be"
is the largest share of boards that fits the count (95 % sure).

<!-- margins -->
| kind of number | margin | blind: beyond it | worst | with today's engine | boards with one beyond, blind | could still be | a pass |
|---|---|---|---|---|---|---|---|
| buck load step, with the board's own `rc`, `cc` and `gm` | 35 % | 0 of 20 | 23 % | 0 of 20 | 0 of 10 | 26 % | holds |
| buck load step, with the loop its chip's data sheet draws | 40 % | 0 of 4 | 8 % | 0 of 4 | 0 of 2 | 78 % | holds |
| buck load step, with a loop the bench designed | none | 10 of 16 | 159 % | 5 of 12 | 5 of 7 | 95 % | not to be relied on: the real loop is not known: measure the step |
| boost load step, with the board's own `rc`, `cc` and `gm` | 60 % | 0 of 18 | 52 % | 0 of 18 | 0 of 5 | 45 % | holds |
| load step of a chip with no peak current loop (D-CAP2, constant on-time, PFM) | none | 4 of 25 | 229 % | 4 of 25 | 3 of 6 | 85 % | not to be relied on: a report gives no number: use the plot in the data sheet and measure |
| LDO load step | none | 49 of 81 | none was predicted | 49 of 82 | 10 of 18 | 76 % | not to be relied on: use the load-step plot in the data sheet and measure |
| buck phase margin | 45 deg | 0 of 21 | 39 deg | 0 of 21 | 0 of 21 | 13 % | holds |
| boost phase margin | none | 3 of 10 | 3 deg | 1 of 10 | 2 of 5 | 81 % | not to be relied on: measure the loop |
| output ripple, without the switching spikes | 150 % | 2 of 25 | 490 % | 2 of 26 | 2 of 22 | 26 % | holds |
| clamp voltage in a surge | 15 % | 0 of 11 | 4 % | 0 of 11 | 0 of 5 | 45 % | holds |
| line voltage 30 ns into an ESD strike | 50 % | 0 of 9 | 42 % | 0 of 9 | 0 of 9 | 28 % | holds |
| first peak on a line in an ESD strike | none | 5 of 8 | 158 % | 6 of 8 | 5 of 8 | 89 % | not to be relied on: pick the clamp by its voltage at 30 ns and keep its loop short |
| plug-in peak, the capacitor given `c_nom` | 35 % | 0 of 9 | 32 % | 0 of 16 | 0 of 8 | 31 % | holds |
| plug-in peak, the capacitor held at one value | none | 5 of 9 | 79 % | 9 of 16 | 5 of 8 | 89 % | not to be relied on: give `c_nom` |
| inrush through an eFuse or load switch | 40 % | 0 of 5 | 39 % | 0 of 5 | 0 of 5 | 45 % | holds |
| a buck's input current while it starts | 40 % | 0 of 2 | 28 % | 0 of 2 | 0 of 2 | 78 % | holds |
| a boost's input current while it starts | none | 2 of 3 | 194 % | 2 of 3 | 2 of 3 | 98 % | not to be relied on: use the start-up plot in the data sheet and measure |
| highest current in the cable at plug-in, the capacitor given `c_nom` | 5 % | 1 of 13 | 24 % | 1 of 13 | 1 of 5 | 66 % | holds |
| a clamp's highest current in a surge | none | 0 of 2 | -2 % | 0 of 2 | 0 of 1 | 95 % | not to be relied on: pick a clamp rated for the generator's short-circuit current, the test voltage over its source resistance |
| gap between two rails at start-up | none | 4 of 8 | 126 % | 4 of 8 | 2 of 3 | 98 % | not to be relied on: let each rail's power good enable the next, and measure a gap that must have a length |
<!-- /margins -->

Three kinds were over 1 in 10 when this was first counted. The voltage 30 ns into a strike went from
40 to 50 %. The first ESD peak and a boost's input current at start are no longer relied on. A buck's
load step on a loop the bench designed was already in the table above as not to be used, and a report
no longer passes one.

The count has limits. The margins were set after the plots were read, so "0 beyond" partly says that
the margin was drawn round these boards. The boards are few: 0 of 5 still fits a kind that is wrong on
45 % of boards. Most boards give two or more numbers, which are not independent, so "could still be"
counts boards.

## The buck chips on our own boards

The first fourteen bucks are TI chips that none of our boards carries. These five are ours, or
the nearest one with a plot: the AP63200 stands in for the AP63203, the fixed 3.3 V part of the same
data sheet, which switches at 1.1 MHz instead of 500 kHz, and the AP63356 for its car-grade
twin, the AP63356Q. Each was predicted and committed before its plots were opened (062500f3; the
AP63356 in 1c508020, its plots read in e6c23c73). For the TPS54302 the author had already seen the
guide's rounded summary (150 mV, under 30 mVpp, 5 ms), and no input was chosen because of it.

Each cell is what a `sim_blocks.py` report would give for that circuit, then what the plot shows:

| Number | TPS54302 | AP63200 | AP63356 | SY8089A1 | TPS563201 |
|---|---|---|---|---|---|
| load-step dip | 166, 124 mV | 236, 216 mV | 180, 132 mV | 203, 64 mV | not checked, 11 mV |
| load-step overshoot | 166, 136 mV | 236, 253 mV | 180, 165 mV | 203, 73 mV | not checked, 14 mV |
| output ripple | 8.0, 8.0 mV | 4.2, 6.0 mV | 7.6, 12.5 mV | 7.6, 6.7 mV | 4.2, 12.8 mV |
| start-up to 90 % | 4.5, 5.4 ms | 3.6, 3.65 ms | 3.6, 3.45 ms | 0.9, 0.79 ms | 0.9, 1.04 ms |

These differ a little from the cases, which also enter the load edge where the sheet gives it. Since
2026-12-26 a report takes the ceramics' ESR by their size too ("Two inputs the documents give"). A report takes the soft start, the control mode and a loop drawn in the sheet from
`reference/converter_control.yaml` and the frequency from `reference/converter_fsw.yaml`. When the
first four chips' plots were read it took none of these: every chip got 1 ms, the AP63200's dip and
overshoot were 98 mV, and the TPS563201 got 500 kHz, a dip of 117 mV and an overshoot of 118 mV.

What can be trusted in a report on them:

- **Ripple: yes, with the 2.5 times margin, on four of the five.** There the real one was 0.9 to 1.6
  times the report's. On the TPS563201 it was 3.0 times, past the margin, and we don't know why.
  Before the ceramics' own ESR went in it was 2.3: the default 5 mOhm hid part of it.
- **Load step: with 40 % to spare on a chip whose loop is in `converter_control.yaml`, else no.**
  These chips keep `rc`, `cc` and `gm` inside. Without them the bench designs its own network, and
  that isn't the chip's: it can be off either way, and on the AP63200 the real dip was more than
  twice what it gave, which is the unsafe side.
- **Start-up time: yes for a chip in `converter_control.yaml`, within 16 % on all five.** For any
  other chip it is a made-up 1 ms, and the block's `assumed` list says so.
- **Phase margin, gain margin and crossover: not checked.** Neither the sheets nor the guides
  of these chips show a loop plot. A report never judges the phase margin without `rc` and `cc`, or
  with a pair that was read off a data sheet's drawing.

**A loop from the sheet helps where the sheet has one.** Three cases hold a second prediction made
before their plots were opened, with the loop as far as the sheet gives it (`sheet:`). As committed then:

| Chip, load step | Dip: bench's own network, sheet's loop, plot | Overshoot: the same |
|---|---|---|
| AP63200, 1 to 2 A, no `gm` in the sheet, 200 uA/V taken | 98, 232, 216 mV | 98, 235, 253 mV |
| AP63356, 2.5 to 3.5 A, `gm` 300 uA/V from the sheet | 109, 179, 132 mV | 109, 179, 165 mV |
| the same, 0.05 to 0.5 A, not scored | 49, 80, 63 mV | 49, 81, 76 mV |

For the AP63200 the rule, written before, was: above 165 mV the sheet's loop is the better guess, and
a table of such loops is worth making. But the block's 200 uA/V is part of that match (at 300 the dip
is 162 mV), so the AP63356, whose sheet prints the whole loop, had to agree first. Its rule was: the
sheet's loop wins if the mean of the dip and the overshoot is above 144 mV. It was 148 mV. **That is
a win by less than the plot can be read to (12 mV)**, and on the dip alone the bench's own network was
nearer. So the table is not in there because it is more exact on both chips. It is in there because it
errs on the safe side: over the six numbers above it was at worst 7 % too small, and the bench's own
network was too small on all six, by up to 61 %.

Read it with care. Both chips are from one maker and print the same 18 kohm and 7.6 nF, so another
maker's drawing is not tested. The AP63356 has a pin for an outside network: its row counts only with
that pin at ground, and a board with parts on it still gets the bench's own. Only these two families
have a row so far. A sheet that prints part of a loop, like the TPS54302's `gm`, has none.

On the TPS54302 the two predictions are 8 % apart and both inside, so it can't tell them apart. It
does show that the feed-forward capacitor (`cff`) counts: without it the sheet's loop gives 220 mV.
A report reads that capacitor off the board when it uses a sheet's loop.

**The TPS563201 isn't a peak-current chip.** It is D-CAP2: no error amplifier, no clock, and a
new pulse as soon as the output sags. The block's own loop for that mode failed both its blind tests
("A D-CAP2 buck"), so a report on one of our boards doesn't use it. The report
checks its start-up, steady volts and ripple, and lists its load step, loop and start-up overshoot
under `not_checked`. The SCT2A25 and the LM5164 are constant on-time and get the same. The case here
was predicted with the peak current block, and scored what that costs: 102 mV for a dip of 11. Since
2026-12-28 it runs the D-CAP2 loop, which gives 36. In place of a
number the report says what the sheet's own plots show ("Two fast bucks").

**The SY8089A1 answers faster than the bench's network too**, and its maker gives no loop values. The plot's load edge isn't shown. With 0.2 A/us and the 22 pF feed-forward capacitor
the block is still 1.6 to 2.9 times too deep. A report says the sheet's own dip beside the bench's.

**The AP63203's own plot isn't counted.** Its guide says 12 V to 3.3 V, 2 A. The switch node on it is
high 42 to 43 % of the time, about 5 V out, at 488 kHz. This chip runs at 1.1 MHz, so it looks
like the 500 kHz part. We left it out for that, not for its size, but the size was a
bad miss: 5.7 mV against 1.1 predicted.

## Buck crossover: the capacitor makers' own curves

All four bucks crossed over 1.3 to 2.1 times higher than predicted. The output
capacitance was the repo's generic DC-bias curve. It is now read off the makers'
curves (`reference/mlcc_dcbias.yaml`), as an input: nominal, times what the DC
bias leaves, times what is left at 10 mVrms AC. The second step matters because
makers rate a ceramic at 0.5 Vrms, and a loop or ripple swings it by millivolts.

| Board | Curve used | Capacitance: generic, DC bias, DC and AC | Crossover error: generic, DC bias, DC and AC |
|---|---|---|---|
| TPS54331 | [Samsung CL31A476MQHNNN](https://weblib.samsungsem.com/mlcc/mlcc-ec-data-sheet.do?partNumber=CL31A476MQHNNN), standing in for the TDK part fitted | 64.1, 54.8, 42.3 uF | -25, -13, +10 % |
| TPS54360 | [Samsung CL32A476MPJNNN](https://weblib.samsungsem.com/mlcc/mlcc-ec-data-sheet.do?partNumber=CL32A476MPJNNN); the guide names no maker | 69.8, 55.3, 43.9 uF | -21, -2, +23 % |
| TPS54424 | [Murata GRM32ER60J107ME20](https://www.farnell.com/datasheets/2048637.pdf), the part fitted | 89.2, 88.0, 62.5 uF | -52, -51, -33 % |
| TPS54620 (hold) | [Samsung CL32A107MQVNNN](https://weblib.samsungsem.com/mlcc/mlcc-ec-data-sheet.do?partNumber=CL32A107MQVNNN); the guide names no maker | 142.3, 126.4, 100.0 uF | -29, -21, -2 % |

Read this with care. We knew the measured values when we chose the curves, so it
is not a blind result, and `blind` is unchanged. The rule was fixed before any
crossover was computed: the exact part if its curve is published, else Samsung's
part of the same size, value and rating; both losses for every board. DC bias alone would have been
better on the TPS54360. Only one board of four uses the curve of the part it
is known to carry, and that one is still 33 % low. Multiplying the two losses
assumes they are independent, which no maker says.

It made some numbers worse: the load-step dip is 6 to 27 points further off on
the three boards where it was already too deep.

The table is from before the slope ramp work below. The TPS54620 now takes TI's
ramp, and its crossover reads 13 % low instead of 2.

`sim_blocks.py` counts both losses for an output ceramic that is in the table. For a
while it gave every other part the generic DC-bias curve times 0.77, the mean of the four
parts above at 10 mVrms. Put into these four bucks, that read the real crossover at 1.05,
0.99, 1.62 and 1.10 times the prediction, in the table's order. That was no test of the
0.77, which comes from the parts used for these boards. The next section is the test, and
the 0.77 lost.

The value with both losses goes into the load step too, where it makes the dip deeper (the safe
side), and into the start-up, where it takes a little off the inductor's peak current.
The power-up sequence charges its rails through volts, so it keeps the DC-bias loss
alone, as `mlcc_dcbias.py` does. If you write a spec by hand, enter `cout` from the
maker's curves both ways.

## The 77 % on boards that did not supply it

The 0.77 above came from the parts on the boards it was then tried on. So here are
nine more TI buck boards whose output capacitors have no curve in
`mlcc_dcbias.yaml`. Each was predicted twice, from its schematic and the chip's
data sheet: with the generic DC-bias curve alone, and with that times 0.77, which is
what `sim_blocks.py` did then. The case files hold both (`dc_only`, and `blind`).

These rules were written down before any of the plots was read:

- A board's miss is the size of ln(measured / predicted) for its crossover. The 0.77
  stays if the average miss is smaller with it than without it. If not, or if the two
  are within 0.02, it comes out.
- Two pairs are one board with two chips: TPS54388 and TPS57114, TPS54622 and
  TPS54623. Each pair counts once, at its average. That leaves seven.
- The four boards of 1.2 and 1.8 V are also shown on their own. Their capacitors lose
  about 2 % or less to the DC bias, so the DC curve can't be what is wrong there.

| Board | Output capacitors | Capacitance: DC bias, with 0.77 | Predicted crossover: DC bias, with 0.77 | Measured |
|---|---|---|---|---|
| TPS54218 | 2 x 22 uF 10 V 1210 | 43.1, 33.2 uF | 45.1, 57.8 kHz | 45.2 kHz |
| TPS54618 | 5 x 22 uF 10 V 1210 | 107.8, 83.0 uF | 30.5, 39.1 kHz | 60.4 kHz |
| TPS54388-Q1 | 5 x 22 uF 10 V 1210 (TDK) | 109.0, 83.9 uF | 111.2, 141.9 kHz | 88.2 kHz |
| TPS57114-Q1 | 5 x 22 uF 10 V 1210 (TDK) | 109.0, 83.9 uF | 111.2, 141.9 kHz | 88.1 kHz |
| TPS54622 | 100 uF 6.3 V 1206 | 49.8, 38.3 uF | 42.7, 53.9 kHz | 45.0 kHz |
| TPS54623 | 100 uF 6.3 V 1206 | 49.8, 38.3 uF | 42.7, 53.9 kHz | the TPS54622's plot, printed again |
| TPS54340-Q1 | 2 x 47 uF 16 V 1210 (Murata) | 73.7, 56.7 uF | 15.7, 20.2 kHz | 13.4 kHz |
| TPS54361 | 2 x 47 uF 16 V 1210 (Murata) | 73.7, 56.7 uF | 18.7, 24.1 kHz | 17.2 kHz |
| TPS54561 | 3 x 47 uF 16 V 1210 (Murata) | 110.5, 85.1 uF | 22.5, 28.7 kHz | 19.9 kHz |

**The 0.77 does worse, so it is out.** Over the seven, the average miss is 0.19 without
it and 0.35 with it, and six of the seven are closer without it. On the three low-voltage
votes it is 0.31 against 0.39. Real crossover over predicted, without and with it:
TPS54218 1.00 and 0.78, TPS54618 1.98 and 1.54, TPS54388 and TPS57114 0.79 and 0.62,
TPS54622 1.05 and 0.84, TPS54340-Q1 0.85 and 0.66, TPS54361 0.92 and 0.71, TPS54561 0.88
and 0.69.

What this does and doesn't say:

- `sim_blocks.py` now gives a part with no figure of its own the DC-bias loss alone, and
  its report names the parts whose small-ripple loss is unknown. A part whose maker
  publishes that loss keeps it (`ac_10mv` in the table). No board here tests those.
- Ceramics do lose capacitance at small ripple. The makers' curves show it. What failed is
  one number for every part, on top of a DC-bias curve that is itself a guess to 25 %.
- All of this was worked out with the assumed slope ramp. With each chip's own (see "Buck
  phase margin") the average miss is 0.20 without the 0.77 and 0.26 with it, so it stays
  out. On the three low-voltage votes it now turns round: 0.30 without, 0.22 with.
- Add the four boards of the last section, whose values we knew, and the two come out level:
  0.27 without and 0.28 with, over eleven. Those four are why the 0.77 looked right.
- The TPS54618 crosses over at twice the prediction, and nothing here explains it. It
  carries the same capacitors as the TPS54388, which crosses over lower than predicted.
- The TPS54623's guide prints the TPS54622's plot again, the same at every point read. It
  is one measurement, and its numbers are not counted in the table below.

**Phase margin read far too high on four of the eight**, and that mattered more than the
0.77 did. With the assumed slope ramp the block said 71 to 86 deg without the 0.77 for the
TPS54218, TPS54618, TPS54388 and TPS57114; the real ones are 55, 58, 42 and 43. The other
four were within 7 deg. The four take 3 to 6 V in and cross over at 45 to 88 kHz. The
missing lag equalled a delay of 0.7 to 1.4 us. The TPS54424 and TPS54620 missed by 15 deg
too, so it was not only the low-voltage chips. "Buck phase margin: the slope ramp" below
has the part of it we can explain.

Boards left out, all before a plot was read. The measured values of seven had turned up in
search results, so they could not be blind: TPS54231, 54232, 54332, 54418, 54540,
54540-Q1 and 54560. Six carry a capacitor that is in the table, or one of the same size,
value and rating: TPS54140, 54240, 54260, 54341, 54478 and 54519. Two have a capacitor
across the upper divider resistor, which the block had no input for then: TPS54320 and 54678.
The TPS54240, 54519, 54478 and 54678 have been read since ("Five new bucks", "A buck with a
feed-forward capacitor").
The TPS54521 has an electrolytic output.

## Buck gain margin: the model or the parts?

`python -m eng.sim.switched` steps the same four boards cycle by cycle, with no
averaging, and prints both answers beside the measured one. The two circuits
agree within 1 % on crossover, 1.7 deg on phase margin and 2 dB on gain margin
where both have one. On the TPS54620 the stepped circuit finds no
gain margin while the averaged one gives 27 dB. On the TPS54424 both now
find a margin with TI's 2 mOhm (20.4 and 18.6 dB). So
the averaged model is right about crossover and phase for the values it is given.
Where the miss came from before the two inputs further down went in, in dB:

| Board | Miss | Default ESR | Real loop gain | Lag in neither circuit | Averaging |
|---|---|---|---|---|---|
| TPS54331 | +3.4 | +1.2 | -0.8 | +4.1 | -1.1 |
| TPS54360 | +4.5 | +1.8 | -1.9 | +6.2 | -1.6 |

The ESR part is gone since every case enters its ceramics' own, by size, and
`sim_blocks.py` does the same for our boards. The TPS54360's data sheet also gives its
error amp's own capacitance, which takes 1.7 dB of the lag. What is left is 2.1 dB
on the TPS54331 and 1.3 on the TPS54360. The largest part was phase lag on the
real board, equal to a delay of 90 to 570 ns over the four. Comparator and
driver delay, the error amp's bandwidth and a steeper slope ramp than the block
has would all add lag. Both circuits are given the same ramp, so this comparison
does not test it; the next section does. No delay was added to the model: one read
off these boards would be a fit.

A steeper ramp lowers the crossover, so it makes the gain margin read higher still.
With TI's ramps and the default 5 mOhm the TPS54218, TPS54319 and TPS54622 read 9, 5 and
4 dB too high; with the ceramics' own ESR they read 4, 0 and 2.

Over all twelve boards with a measured gain margin: seven are inside the allowed 4 dB.
The TPS54424, TPS54618, TPS54388-Q1 and TPS57114-Q1 read 4.4 to 12 dB too high, and the
TPS54620 4.3 too low, off a plot whose phase runs flat near zero. Three of the four had no
gain margin at all in the block with the default 5 mOhm.

## Buck phase margin: the slope ramp

These chips add a ramp to the switch current they sense. The TPS54218's
[data sheet](https://www.ti.com/lit/ds/symlink/tps54218.pdf) says so in 7.3.2, and
in 8.2.2.10 that TI's design steps ignore it, so the real crossover is usually
lower. The other sheets describe the ramp too, and none says how steep it is. A
steeper one lags like one more pole, and costs phase margin.

TI's SPICE models do hold a ramp. The block takes the one in TI's average model, by
part name, for the fourteen chips in `RAMP_A` (`blocks/regulator.py`). For any other chip
it assumes one (`q_sample` 0.45), and the report says so.

`python -m eng.sim.switched ramp` tries each ramp and changes nothing else. Phase
margin error in deg, simulated less measured, averaged block / stepped cycle by cycle:

| Board | Measured | The assumed ramp | TI's average model | TI's switching model |
|---|---|---|---|---|
| TPS54218 | 54.5 | +16.1 / +16.7 | -6.6 / -5.9 | none |
| TPS54618 | 58.0 | +12.8 / +13.1 | +7.8 / +8.1 | +10.5 / +10.8 |
| TPS54388-Q1 | 41.8 | +28.7 / +29.5 | +5.7 / +6.4 | +12.3 / +13.1 |
| TPS57114-Q1 | 42.7 | +27.8 / +28.7 | +4.8 / +5.6 | +11.4 / +12.2 |
| TPS54424 | 49.5 | +14.1 / +15.7 | none | none |
| TPS54620 | 51.6 | +11.6 / +12.8 | -1.6 / -0.4 | +11.4 / +12.6 |
| TPS54331 | 56.1 | -0.6 / +0.1 | none | -13.8 / -13.1 |
| TPS54360 | 70.8 | -4.5 / -3.6 | none | none |
| TPS54340-Q1 | 75.0 | -6.6 / -6.0 | none | none |
| TPS54361 | 76.3 | -3.4 / -3.0 | none | none |
| TPS54561 | 67.4 | -4.4 / -3.5 | none | none |
| TPS54622 | 53.9 | +8.0 / +9.4 | -4.6 / -3.2 | +7.7 / +9.2 |
| TPS54319 | 52.4 | +14.0 / +14.9 | -10.6 / -9.8 | none |

This is with both inputs of "Two inputs the documents give" below. With the default 5 mOhm
and without the amp's own capacitance, the assumed ramp read up to 45 deg too high and the
average models' up to 19.

"None": we found no such model of the chip that can be read (some are encrypted). The
ramps, in A of switch current per whole cycle:

- Average models: 8.56 for the [TPS54618](https://www.ti.com/lit/zip/slvm546) and
  [TPS54388-Q1](https://www.ti.com/lit/zip/slvm780), the second also used for the
  TPS57114-Q1; 8.56 for the [TPS54318](https://www.ti.com/lit/zip/slvm897) and 11 for the
  [TPS54319](https://www.ti.com/lit/zip/slvm373); 5 for the [TPS54418](https://www.ti.com/lit/zip/slvm584), used for the
  TPS54218; 9 for the [TPS54623](https://www.ti.com/lit/zip/slvm662), used for the
  TPS54620 and TPS54622.
- Switching models: 5.76 for the [TPS54618](https://www.ti.com/lit/zip/slvm349), 5.82
  for the [TPS54388-Q1](https://www.ti.com/lit/zip/slvm821) and
  [TPS57114-Q1](https://www.ti.com/lit/zip/slvm819), 3.75 for the
  [TPS54623](https://www.ti.com/lit/zip/slvm387) (from a fifth of the cycle on), 5.25 for
  the [TPS54318](https://www.ti.com/lit/zip/slvm640) (from a tenth of it on), 6.1
  for the [TPS54331](https://www.ti.com/lit/zip/slvm659).

**One of the two blind boards wasn't one.** On 2026-12-26 we found that the TPS54318's guide
([SLVU330](https://www.ti.com/lit/pdf/slvu330)) prints the loop plot of the TPS54218's
([SLVU331](https://www.ti.com/lit/pdf/slvu331)): the same picture, pixel for pixel. The
TPS54218's table fits it (45 kHz, 58 deg). The TPS54318's own table says 35 kHz and 74 deg,
which it doesn't. So the TPS54318 has no plot of its own, its three numbers no longer
count, and we had read that picture before the test. Only the TPS54319 was blind. The
test and the second look are left below as they were run, with that board marked.

**The blind test.** On the first twelve boards we had read the plots before we looked for
the ramps. So the TPS54318 and TPS54319 boards were predicted with the assumed ramp and with
the average model's, and committed, before anybody here opened their plots. The rule was
committed too: the ramp nearer to the plot in both circuits wins the board, and the
average model's goes into the block for every chip that has one only if it wins both boards.
These are the numbers as committed, from before the block had the output resistance below:

| Board | Measured | Assumed ramp: block / stepped | Average model's ramp: block / stepped | Nearer |
|---|---|---|---|---|
| TPS54318 (the TPS54218's plot, doesn't count) | 53.8 deg | 73.1 / 75.1 | 42.6 / 49.5 | the average model's, in both |
| TPS54319 | 52.4 deg | 67.0 / 69.4 | 37.0 / 44.7 | the average model's in the stepped circuit; in the block the assumed one, by 0.8 deg, less than the 1.5 deg the plot can be read to |

It won one board and not the other, so the block kept its assumed ramp that day. The
switching model's ramp in the first table was worked out after the plots were read. The
TPS54319's switching model is encrypted.

What the first table does and doesn't say:

- The ramp is the one cause we found a source for. With the average models' ramps both
  circuits are nearer than with the assumed one on all seven boards that have one. They are
  within 8 deg on six of them, and 11 too low on the TPS54319.
- It was not all of it. With the ramps alone 19, 18 and 13 deg stayed on the TPS54388, TPS57114
  and TPS54618. Each has five output ceramics, and most of that was the default 5 mOhm. The
  TPS54424 has one ceramic and no published ramp to try, and reads 14 deg high.
- TI's two models of one chip disagree, by 1.5 to 2.4 times, and we can't tell which one
  the chip is. The switching models' ramps leave the TPS54620 where it was and put the
  TPS54331, right today, 14 deg too low.
- What still tests the assumed ramp is the TPS54340-Q1, TPS54361 and TPS54561. It is right
  on all three, within 7 deg.

### The current loop's output resistance

A buck with peak current control holds a peak, not an average. When the output rises,
the ripple and the ramp under that peak change, and the average current falls a little. So
the current loop acts like a source with a resistance across it: pi * Q * l * fsw, Q being
`q_sample` (Ridley 1991). The block left it out. The steeper the ramp, the lower
that resistance.

This rule was committed before the term was run on any board:

- The term has no number to fit, and `Q_SAMPLE` is not fitted again.
- It is judged against the stepped circuit only. What the boards measured has no say.
- It stays if the block's phase margin is within 2 deg of the stepped circuit's on all fourteen
  bucks with every ramp in `RAMPS`, and its crossover and gain margin are no further from the
  stepped circuit's than without it, or within the 5 % and 2 dB the test allows. If not, it
  comes out.
- Then the blind test above is printed again. It is a second look, not a blind one: both plots
  have been read. The assumed ramp stays unless the average model's is nearer on both boards in
  both circuits.

Against the stepped circuit, over 29 runs (fourteen bucks, each with every ramp it has):

| Furthest off | Without it | With it |
|---|---|---|
| Phase margin | 7.9 deg | 1.4 deg |
| Crossover | 3.7 % | 0.9 % |
| Gain margin | 4.2 dB | 3.6 dB, and no further off on any run |

So it stays. The stepped circuit was wrong too, and is fixed: it compared the current at
the end of a step with COMP from the step's start, and the TPS54620's margin moved by 4 deg
with the size of the test tone.

**The second look. This one is not blind.** Phase margin in deg, block / stepped:

| Board | Measured | Assumed ramp | Average model's ramp | Nearer |
|---|---|---|---|---|
| TPS54318 (the TPS54218's plot, doesn't count) | 53.8 | 74.6 / 75.2 | 49.0 / 49.6 | the average model's, in both |
| TPS54319 | 52.4 | 68.9 / 69.8 | 44.1 / 44.9 | the average model's, in both |

By the rule, the block now takes the average model's ramp for every chip that has one. The
TPS54319 alone says the same, in both circuits, so the ramp stays. But it's one board, and
this look at it wasn't blind. The TPS54218, TPS54620, TPS54622 and TPS57114 take their
nearest relative's, as in the first table. Numbers inside the allowed error, of the 123 there were
then (before the chips of our own; three of the 123 were the TPS54318's):

| | Inside |
|---|---|
| Predicted blind | 66 |
| Before the output resistance | 73 |
| With it | 74 |
| With it and TI's ramps | 80 |

A steeper ramp also made some numbers worse:

- Gain margin on the three boards named in the section above. The TPS54319's went outside the
  allowed 4 dB; the TPS54218's already was.
- Crossover on the TPS54218, TPS54620 and TPS54622. It now reads 13 to 16 % low,
  inside the allowed 25.
- The TPS54620's dip and overshoot. They were 21 and 28 % too deep, inside the allowed 30. With the
  ceramics' own ESR they are 27 and 32.

### Other causes

What the six boards that read 15 to 45 deg high would need from each. This was worked out
with the assumed ramp, so with TI's ramps they need less:

| Cause | Needed to close the miss | Against it |
|---|---|---|
| Comparator and driver delay | 0.32 to 1.4 us | The delays in TI's TPS54618, TPS54388-Q1 and TPS57114-Q1 switching models are 15 to 151 ns each. A delay that fits the phase margin also leaves 3 to 20 dB less gain margin than measured, on all six |
| Capacitance inside the COMP pin | 100 to 181 pF | 0.2 to 21 pF in TI's models (22 pF by the sheets of four other chips, next section) |
| Capacitance on the feedback pin | 17 to 128 pF, a different value for each chip | no sheet or model gives any such value |
| A slow error amp | a pole at 90 to 490 kHz | none of the six sheets gives a bandwidth; five of the other chips' sheets give 2.5 MHz or more at unity gain (entered since, see "Two inputs the documents give"), and the one TI model with such a pole, the TPS54623's, has it at 2 MHz |
| The averaging | | the stepped circuit misses by the same 16 to 45 deg |

### The missing lag

Is what the board lags by, beyond the simulated loop, a delay (a straight line through zero:
360 * f * Td) or something that bends? This rule was committed before any plot was
read for it. The fourteen plots are not new to us: their crossover and margins have been
read before.

- **Where.** Five frequencies on each of the fourteen bucks, evenly spaced in log f, from the measured
  crossover to 0.4 fsw, or to where the plotted phase curve ends or can't be followed.
- **What.** Simulated phase less measured phase at the same frequency. Simulated is the
  averaged block at the plot's own vin and load, with the ramp the block takes by itself and
  `esr` at 4 mOhm / the number of output ceramics unless the sheet gives it. The part that comes from the
  default 5 mOhm is printed beside it. The stepped circuit is run at the same frequencies as a check.
- **A reading counts** if the same pixels give back the case's own crossover within 5 % and phase
  margin within 2 deg.
- **Three shapes**, one number each, fitted by least squares: a delay, 360 * f * Td; a pole,
  atan(f / fp); and a wrong slope ramp, the sampling term at another Q less the block's, which
  grows, then goes back to nothing at half the switching frequency.
- **A shape fits** a board if no point is more than 3 deg off it. A board with less than 5 deg
  missing at every point has nothing to explain. If two shapes fit, the board can't tell.
- **The answer** is the shape that fits the most boards that have something to explain, with the
  count, and "none" if that is under half of them.
- No number from this goes into the block. Only one from a data sheet or a maker's model may.

**The answer: none.** Eleven of thirteen boards lag 5 deg or more behind the block somewhere. A
delay fits two of them (the TPS54331 with 388 ns, the TPS54424 with 119), a pole fits the
TPS54424 too, and a wrong ramp fits none. The fourteenth board, the TPS54318, has no plot of its
own (see the blind test above). The phases read off the plots are in `loop_phase.yaml`;
`python -m eng.sim.lag` prints this table (about 10 s). A minus sign: the block lags more than the board.
The amp's own capacitance (next section) is in it since 2026-12-26; the counts are the same without it.

| Board | At, kHz | Missing lag, deg | By the stepped circuit | More with the default 5 mOhm | Shape that fits |
|---|---|---|---|---|---|
| TPS54218 | 45, 78, 135, 234, 404 | -12, -10, -2, 19, 44 | -11, -8, 0, 23, 51 | 2, 4, 6, 10, 16 | none |
| TPS54319 | 44, 76, 132, 231, 404 | -9, -5, 1, 19, 44 | -9, -4, 4, 23, 51 | 2, 4, 6, 10, 16 | none |
| TPS54331 | 25, 44, 76, 131, 228 | 1, 7, 12, 21, 30 | 1, 8, 15, 26, 38 | 1, 2, 3, 6, 10 | delay |
| TPS54340-Q1 | 13, 22, 37, 60, 100 | -5, 1, 6, 10, 15 | -5, 2, 7, 13, 20 | 1, 2, 3, 5, 8 | none |
| TPS54360 | 25, 44, 77, 136, 239 | -2, 11, 18, 38, 60 | -1, 12, 21, 43, 69 | 1, 2, 4, 6, 11 | none |
| TPS54361 | 17, 27, 42, 64, 100 | -3, 3, 8, 13, 17 | -2, 4, 10, 15, 20 | 1, 2, 3, 5, 8 | none |
| TPS54388-Q1 | 88, 153, 266, 463, 805 | 5, 9, 15, 39, 89 | 5, 10, 18, 43, 95 | 14, 23, 34, 44, 46 | none |
| TPS54424 | 79, 108, 149, 204, 280 | 5, 7, 8, 9, 10 | 8, 10, 13, 16, 19 | 5, 7, 10, 13, 17 | delay or pole |
| TPS54561 | 20, 30, 45, 67, 100 | -2, 1, 4, 5, 8 | -2, 2, 6, 8, 13 | 3, 4, 6, 10, 14 | none |
| TPS54618 | 60, 99, 161, 263, 430 | -5, -2, -2, -2, 11 | -4, -1, 1, 3, 18 | 10, 16, 24, 34, 43 | none |
| TPS54620 | 44, 63, 92, 133, 192 | -5, -3, 0, 1, 0 | -4, -1, 3, 6, 7 | 5, 7, 10, 13, 18 | nothing to explain |
| TPS54622 | 45, 65, 93, 134, 192 | -10, -11, -9, -6, 1 | -8, -8, -5, -1, 8 | 1, 1, 2, 2, 3 | nothing to explain |
| TPS57114-Q1 | 88, 153, 266, 463, 805 | 4, 17, 61, 83, 77 | 5, 18, 64, 87, 84 | 14, 23, 34, 44, 46 | none |

What it shows besides:

- More than one thing is wrong. On five of the seven chips with TI's average ramp the block lags
  too much at the crossover, by 5 to 12 deg, and on five of the seven too little at the highest
  frequency, by 11 to 89. One number can't do both. A milder ramp and a delay together come
  within 3 deg on five boards (TPS54218, TPS54319, TPS54424, TPS54620, TPS54622), but with
  delays from 35 to 325 ns. We tried that after seeing the table, so it's a hint and no result.
- **The default 5 mOhm is most of the phase margin miss on two boards.** They have five output
  ceramics side by side, nearer 0.8 mOhm. With that the TPS54388-Q1 goes from 19 to 6 deg too
  high and the TPS57114-Q1 from 18 to 5. The TPS54618, five ceramics too, goes from 13 to 8.
  The TPS54424, the fourth board that reads too high, has one ceramic. Its sheet gives 2 mOhm,
  bringing the error down from 16.5 to 14.1 deg. See "The TPS54424 load step".
- **Four cases left out the error amplifier's own capacitance, which their data sheets give.** The
  TPS54340-Q1, TPS54360, TPS54361 and TPS54561 sheets have it as gm / (2 * pi * bandwidth)
  ([TPS54360, equation 16](https://www.ti.com/lit/ds/symlink/tps54360.pdf)), 22 pF at the
  2.5 MHz they print. It sits beside `chf` and explained 6 to 13 deg at the highest frequency,
  from a sixth to just over half of what was missing there: 21, 73, 26 and 18 deg without it, 15, 60, 17
  and 8 with it. The TPS54620 and TPS54622 cases have
  theirs, and those two boards miss nothing.
- The TPS54388-Q1 and TPS57114-Q1 cases are the same circuit, value for value, and their plots are
  46 deg apart at 266 kHz. No model can get both right up there.

Nothing in the block changed for this.

A chip in `RAMP_A` gets its ramp from the spec's `mpn`. For another, with a ramp of A amps
per cycle, enter `q_sample` = 1 / (pi * (0.5 - vout/vin + A * fsw * l / vin)). In a TI average model A is
the number before `{Fs}*{Ri}` on the `ESe` line.

### The TPS54424 load step

The simulator reaches 0 dB too early in the sweep. At 52.9 kHz it gives
63.6 deg. At the board's 79 kHz the **same simulation** gives 54.7 deg.
So 8.9 deg of the 14.1 deg error comes from where we read phase. The
other 5.2 deg remains at the same frequency. The slope ramp is unknown.

1. [TI's data sheet](https://www.ti.com/lit/ds/symlink/tps54424.pdf),
   section 8.2.2.4 and p28, uses 2 mOhm for one 100 uF 6.3 V 1210 X5R in
   this design. Its final compensation matches the evaluation board's.
   The case now uses that design value for ESR instead of the generic
   4 mOhm. We kept the fitted part's own capacitance curves. Using TI's
   80 uF estimate in place of 62.5 uF lowers crossover further to 41.9 kHz.
2. The area under the load transient gives a separate estimate of gain.
   The [evaluation guide](https://www.ti.com/lit/pdf/slvub56) shows both
   edges of a 1 to 3 A step in Fig 2-6. We used neither gain nor phase
   from Fig 2-7 to set the estimate. We had already seen both plots.

| Input | Crossover, kHz | Phase margin, deg | Gain margin, dB |
|---|---:|---:|---:|
| Original 4 mOhm | 53.0 | 66.0 | 21.2 |
| TI's 2 mOhm, schematic only | 52.9 | 63.6 | 18.6 |
| Also using the rising load edge | 80.0 | 54.3 | 14.6 |
| Also using the falling load edge | 69.8 | 57.9 | 15.9 |
| Using the mean area of both edges | 74.5 | 56.2 | 15.3 |
| Fig 2-7, 12 V in and 2 A out | 79.0 | 49.5 | 14.15 |

**How to repeat it.** Extract the 640 by 454 pixel image with
`pdfimages -f 6 -l 6 -png slvub56a.pdf step`. In the extracted image,
before the page flips it vertically, take the median row of the brown
voltage trace in each column (RGB 153,76,0, rows 271 through 424, zero
based). Start at columns 73 and 309. Sum 200 samples on each edge relative
to the mean of its last 50. Keep the sign until after summing. Each pixel
is 0.8 us by 1 mV (40 us and 50 mV per 50 pixels). The areas are 1.68
and 1.96 V us. A one-pixel baseline shift changes each by 0.16 V us.

For a settled peak-current buck with a resistive divider, the error amp
puts charge `gm * beta * area` into the compensation capacitors. They both
change voltage by about `ri * delta_I`. Thus `gm / ri` is approximately
`(cc + comp_cap) * delta_I / (beta * area)`, with `beta = rbot / (rtop + rbot)`.
This ignores DCR, finite output resistance and any lasting regulation error.
With 8.268 nF, a 2 A step and a mean area of 1.82 V us the effective product
is 0.0273 A²/V², 46 % above the 0.0187 from the two typical gains. The trace
cannot tell which gain differs or whether another model error contributes.

`python -m eng.sim.lag` runs both edges and their mean separately. All three
loop readings fall within their original limits even using either edge alone.
Only the schematic row with TI's ESR goes into the score. The step estimate
depends on this board's waveform, so it stays out of the block defaults and
cannot validate its own load step. Measure the loop on a new board.

### Two inputs the documents give

The missing lag showed two inputs that the cases left at a default, though a document gives them.
This rule was committed before the score was counted with them. It isn't blind: every plot has
been read, and the first input's effect on the bucks' margins is in the table above.

- **`esr`.** Where the output capacitors are all ceramic and nothing states their ESR, each gets
  the value its size has in `scripts/lib/pdnlib.py` `ESR_CERAMIC` (makers' curves: 15 mOhm up to
  1 uF, 6 up to 10 uF, 4 above), all of them in parallel. `check_converter.py` reads them the same
  way. Before, the block took 5 mOhm however many there were. For ceramics beside a bulk capacitor
  the same goes into `esr_fast`. It goes into every case, linear regulators and boosts too, and into
  every row of it; the ripple rows lose their own value for it. A stated ESR stays.
- **`c_ea`**, the error amplifier's own capacitance, beside `chf`: gm / (2 * pi * bandwidth), less
  what the sheet says it was measured with. It goes in for each measured chip whose data sheet
  prints a bandwidth, and for no other:

| Chip | gm, uS | Bandwidth | `c_ea` |
|---|---|---|---|
| TPS54340-Q1, TPS54360, TPS54361, TPS54561 | 350 | 2.5 MHz | 22.3 pF |
| TPS54331 | 92 | 2.7 MHz with 5 pF from COMP to ground | 0.4 pF |
| TPS43061 | 1100 | 2 MHz | 87.5 pF |
| TPS55340 | 360 | 500 kHz | 115 pF |
| LM5155 | 2000 | 7 MHz | 45.5 pF |

- The TPS54620, TPS54622 and TPS54623 cases have theirs in `chf` already.
- Both inputs stay whether the score goes up or down, and no other number is touched with them. A
  row that gets worse says so and why.
- `scripts/sim_blocks.py` gives our own boards the same `esr`, and the block looks `c_ea` up by
  the chip's name, as it does the slope ramp.

**The result.** Of all 188 numbers there were then, 104 are inside the allowed error, 98 before. Only regulators
moved across a limit:

| Regulators, 162 numbers | Inside |
|---|---|
| Before | 74 |
| With `c_ea` | 76 |
| With both | 80 |

- Ten came in: the gain margin on the TPS54218, TPS54319, TPS54360 and TPS54561, the phase margin on the
  TPS54388-Q1, TPS54618 and TPS57114-Q1, the SY20149's overshoot, and two dips on PMP10486.
- Four went out, each by a little: the TPS54319's phase margin (8.3 to 10.6 deg too low), the overshoot on
  the TPS54424 (29 to 30.2 % too deep) and the TPS54620 (28 to 32 %), and one gain margin on PMP10486
  (3.5 to 4.7 dB too low). They stay as they are, by the rule.
- Both TPS55340 boards still miss their loop plots, by 2 to 3 deg more. The 115 pF makes the block's loop
  less steady, and the plots show a steadier one.
- The report still asks for 90 deg before it calls a buck's phase margin good (`WANT_BUCK_PM`). That was set
  when the worst miss was 45 deg. It is 29 now, 8 with the chip's own ramp. The 90 was not touched here.

## Output ripple: what is left out

Six boards, seven plots, read without the switching spikes. (The four chips of our own came later
and are in their own section above.) The formula is not
the cause: it matches the cycle-by-cycle circuit within 5 %. Fitting the
ripple's size and its delay behind the switch edges gives what the output
capacitors really were on three bucks:

| Board | Capacitance: generic curve, makers' curves | From the ripple | From the loop crossover |
|---|---|---|---|
| TPS54331 | 64, 42 uF | 43 uF, 1.7 mOhm | about 47 uF |
| TPS54360 | 70, 44 uF | 31 uF, 0.9 mOhm | about 55 uF |
| TPS54620 | 142, 100 uF | 21 uF, 11 mOhm | about 82 uF |

On the first the ripple and the makers' curves agree, and the loop is near them. On the second
the curves fall between the other two. On the third the curves are near the loop,
the ripple disagrees by four to five times and we don't know why. Nothing was fitted to these
boards. The TPS54331 guide gives no input voltage for its plot: the prediction
was frozen for 15 V, the plot turned out to be at about 7.5 V, so the blind
value is not scored and the 7.5 V row counts as a miss when predicted blind.

The sixth board, the TPS43061 boost, read 38 % low. Its guide names no capacitor
maker, so it has only the generic curve: 28 uF. Its data sheet reckons 22 uF for
the same four capacitors, and with that the ripple is 22 % low, inside the
allowed error. That is why, not a fix: the row keeps the generic curve.

### The capacitors' inductance: tried, and not used

The block reads low on 21 of the 26 ripple plots. One rule for the missing part was
committed in 1bf0dc4e before it was computed for any case: each output capacitor has its
body's inductance by package plus 1 nH for a via, and the capacitors of a bank are in
parallel (`ripple_l.py`, packages in `ripple_caps.yaml`). It was then tried blind on two
boards not used before. Both predictions of each, with and without the rule, are in
81c30ab1 (PR #2519), before a second agent who hadn't seen them read the plots.

| Board | Measured | Without the rule | With the rule |
|---|---|---|---|
| TPS54260EVM-597, 12 to 3.3 V, 2.5 A | 8.0 mV | 6.0 mV, -25 % | 5.0 mV, -37 %, a miss |
| TPS40040EVM-001, 5 to 1.8 V, 10 A | 10.2 mV | 9.3 mV, -9 % | 8.7 mV, -15 % |

It had to bring both inside 30 % to go into reports. It didn't, so no report and no block
uses it. Every case, before and after:

| Case | Row | Inductance | Measured | Without | With the rule |
|---|---|---|---|---|---|
| ap63200-ds | ripple | 0.90 nH | 6.0 mV | 4.2 mV, -30 % | 3.1 mV, -48 % MISS |
| ap63356-ds | ripple | 0.90 nH | 12.5 mV | 7.6 mV, -39 % MISS | 6.1 mV, -52 % MISS |
| sy20149-ds | ripple | 0.80 nH | 4.2 mV | 1.9 mV, -56 % MISS | 2.9 mV, -32 % MISS |
| sy8089a1-ds | ripple | 1.60 nH | 6.7 mV | 7.6 mV, +14 % | 12.6 mV, +88 % MISS |
| tps43061-evm | ripple_9v | 0.48 nH | 65.0 mV | 41.7 mV, -36 % MISS | 40.8 mV, -37 % MISS |
| tps54302-evm | ripple | 0.95 nH | 8.0 mV | 8.0 mV, +0 % | 7.2 mV, -10 % |
| tps54331-evm | ripple_7v5 | 0.90 nH | 3.0 mV | 2.6 mV, -14 % | 1.9 mV, -35 % MISS |
| tps54360-evm | ripple | 0.95 nH | 4.4 mV | 3.0 mV, -32 % MISS | 2.6 mV, -41 % MISS |
| tps54424-evm | ripple | 1.90 nH | 5.6 mV | 4.3 mV, -24 % | 15.1 mV, +169 % MISS |
| tps54620-evm | ripple | 0.95 nH | 22.5 mV | 4.7 mV, -79 % MISS | 6.5 mV, -71 % MISS |
| tps55340-evm | ripple_12v | 0.63 nH | 192.0 mV | 159.4 mV, -17 % | 158.6 mV, -17 % |
| tps55340-evm | ripple_5v | 0.63 nH | 148.0 mV | 108.2 mV, -27 % | 107.0 mV, -28 % |
| tps55340-pmp10486 | ripple_4v5 | 4.00 nH | 146.0 mV | 74.2 mV, -49 % MISS | 96.3 mV, -34 % MISS |
| tps55340-pmp10486 | ripple_5v5 | 4.00 nH | 120.0 mV | 61.9 mV, -48 % MISS | 80.0 mV, -33 % MISS |
| tps563201-ds | ripple | 0.90 nH | 12.8 mV | 3.9 mV, -70 % MISS | 5.6 mV, -56 % MISS |
| tps563201-pmp21065 | ripple | 0.48 nH | 41.4 mV | 27.2 mV, -34 % MISS | 25.5 mV, -38 % MISS |
| tps61023-ds | ripple | 0.75 nH | 28.5 mV | 30.1 mV, +6 % | 29.0 mV, +2 % |
| tps54260-evm | ripple | 0.95 nH | 8.0 mV | 6.0 mV, -25 % | 5.0 mV, -37 % MISS |
| tps40040-evm | ripple | 0.95 nH | 10.2 mV | 9.3 mV, -9 % | 8.7 mV, -15 % |
| tps54821-evm | ripple | 0.95 nH | 11.5 mV | 7.3 mV, -36 % MISS | 6.6 mV, -42 % MISS |
| tps54519-evm | ripple | 0.95 nH | 1.9 mV | 2.2 mV, +18 % | 5.8 mV, +208 % MISS |
| tps54240-evm | ripple | 1.90 nH | 2.1 mV | 3.0 mV, +44 % MISS | 9.3 mV, +344 % MISS |
| tps54060-evm | ripple | 1.90 nH | 2.2 mV | 1.3 mV, -42 % MISS | 1.9 mV, -14 % |
| tps54020-evm | ripple | 0.63 nH | 8.4 mV | 5.1 mV, -40 % MISS | 10.6 mV, +27 % |

**Inside 30 %: 11 of 24 without the rule, 7 of 24 with it.** The last five boards came later
("Five new bucks") and were not part of the test: 1 of 5 without, 2 of 5 with. It helps the
TPS54060 and TPS54020, and makes two others 3 and 4 times too high. The two plots of the TPS61040
are not in the table: it has no clock and runs on the calc `pfm_boost`. By hand, 1.5 nH moves
its ripple by about 2 mV in 72 at most, so both stay inside. Over all 26 plots that is 13
before and 9 after.

Why it makes a buck worse: the voltage on the capacitance peaks midway between the switch
edges. The inductance adds a step at each edge, of the opposite sign to the curve that
follows, and that pulls the peak down. The total only grows once the step itself is larger
than the curve. A few nH do that on the TPS54424 and the SY8089A1, which then read 2.7 and
1.9 times too high. The two new plots don't show the step the rule puts in: the TPS40040 has none within
1 mV, and the TPS54260 has one of about 2 mV that points the other way, if its picture is
printed upside down as it seems to be. An independent time-stepped sum of the same
circuit agrees with the formula within 0.2 % on three boards.

Another size doesn't rescue it. After the readings the whole rule was scaled from 0.1 to 5
times: 5 to 11 of the first 19 inside. The best, twice the size, gains one plot and puts the TPS54424
5 times too high and the SY8089A1 3 times. That sweep is not blind and nothing was taken from it.

What is missing is still not known. The large misses are few: the TPS54620 (4.8 times), the
TPS563201 (3.3), the SY20149 (2.2) and the PMP10486 (1.9 and 2.0). The other fourteen
of the first 19 are between 0.9 and 1.6 times, and the five later ones between 0.7 and 1.7.

## Inrush: what was checked

Four TI eFuse boards, five starts. The current that charges the output capacitors
is their capacitance times the slew rate, plus the load's own current at the top
of the ramp. So the block is as good as the slew rate it is given, and that was
the one miss: the TPS25210's data sheet lists 0.5 V/ms for the capacitor fitted,
at 2.7 V in. At 5 V the board rose at about 0.64 V/ms, near the 0.61 from the
sheet's equation. The rise time missed, and the current was 28 % low.

Not covered: a start that hits the current limit, the current spike as a live supply
connects (about three times the plateau on one of these plots; the next section has its
voltage). The block also puts a fixed 0.01 ohm in
series with the output, which costs about 5 % at 50 A.

Two bucks' own inrush in soft start, the TPS62260 (Fig 23 of its sheet) and the TPS62230
(Fig 34), predicted and committed in 29ffcda8 before either figure was opened. One agent did
both. The number is the highest input current averaged over the switching, with the load in
it, as a fuse sees it:

| | TPS62260, 3.6 to 1.8 V, 10 ohm | TPS62230, 3.6 to 2.5 V, 20 ohm |
|---|---|---|
| highest input current, block | 0.119 A | 0.135 A |
| the same, plot | 0.131 A | 0.172 A |
| settled input current, plot | 0.097 A | 0.093 A |
| start to 90 %, block | 250 us | 90 us |
| the same, plot | 274 us | 74 us |

Both are low. The block has no losses but the coil's, which is 6 to 7 mA of it. The TPS62230's
sheet gives 100 us from the enable pin to regulation, and its output rose in about 82: with that
the block gives 0.145 A. The rest would fit an output capacitor of 4.0 uF where the generic
DC-bias curve left 2.8 of the 4.7, but the sheet doesn't say which one was fitted.

About 85 TI sheets were searched by their text for a start-up plot with an input current trace.
The TPS62125's has no label on that trace and the TPS62750 limits its own input current, so
neither was used. The TPS62050's doesn't print its output voltage. The TPS62240, TPS62242,
TPS62243 and TPS62560 carry what looks like the TPS62260's own picture. Analog Devices' site
didn't answer.

Three boosts' own inrush, the TPS61178 (Fig 28 of its sheet), TPS61288 and TPS61372. The
predictions were committed in 74a5a0e7 before any of the figures was opened, and a second agent
that wasn't told them read the plots. The number is the highest coil current averaged over the
switching, with the load in it:

| | TPS61178, 7.2 to 16 V, 32 ohm | TPS61288, 3.6 to 13 V, 10 ohm | TPS61372, 4 to 12 V, 12.5 ohm |
|---|---|---|---|
| highest input current, block | 1.26 A | 5.34 A | 3.21 A |
| the same, plot | 3.7 A | 5.37 A | 1.74 A |
| settled input current, plot | 1.06 A | 5.13 A | 1.55 A |

The TPS61178 cuts its output off from the input when it is off. At start it first charges the
output from 0 to about 8 V in 0.3 ms, and that takes 3.7 A. The block has only the ramp that
follows, whose own peak is 1.39 A on the plot. The TPS61372's plot settles at 1.55 A from 4 V,
which is 6.2 W in, but 12 V into the printed 12.5 ohm is 11.5 W out. The load on the board was not
the printed one, about half of it. We keep it as a miss, since the rule written beforehand counts
all three. Only the TPS61288 is a clean check of the ramp, and most of its peak is the load.

## ESD: the first peak and the value at 30 ns

Nine data sheets print a scope capture of the line behind their diode under an 8 kV strike
(IEC 61000-4-2). The clamp's numbers went in as the sheet has them. Someone else read the plots
after the predictions were committed, and wasn't told them.

The block used to guess 1 nH for the clamp's loop. Now it takes the loop from the diode's package:
the lead inductance its maker or another maker publishes for that outline, plus the board. On a
data sheet's test board that is 0.3 nH, the middle of what the first four plots left over. On our
own boards it is 1 nH per mm of shared track and 1.2 nH for the via to ground. `python -m
eng.sim.esd_loop` prints both ways.

| First peak | Package | Loop | Plot | With 1 nH | With the package |
|---|---|---|---|---|---|
| ESD321 | 0402 | 0.7 nH | 50 V | 66 V, +32 % | 47 V, -6 % |
| TPD1E04U04 | 0402 | 0.7 nH | 46 V | 67 V, +46 % MISS | 48 V, +4 % |
| ESD5Z5.0 | SOD-523 | 0.9 nH | 38 V | 60 V, +61 % MISS | 55 V, +47 % MISS |
| ESD441 | 0201 | 0.5 nH | 176 V | 68 V, -61 % MISS | 37 V, -79 % MISS |
| TPD4E1U06, new | SOT-23-6 | 1.6 nH | 148 V | 71 V, -52 % MISS | 112 V, -24 % |
| ESD1LIN24-Q1, new | SOD-323 | 2.1 nH | 164.5 V | 112 V, -32 % | 187 V, +13 % |
| PESD5V0S1UA, new | SOD-323 | 2.1 nH | over 40 V | 57 V | 132 V |

**First peaks inside ±40 %: 2 of 6 with 1 nH, 4 of 6 with the package.** The first four can't test
the rule, because its 0.3 nH came from them. The two new ones can: 1 of 2 before, 2 of 2 after.

The PESD5V0S1UA's plot is cut off at 40 V, the end of its scope's range. It scores nothing, and we
saw that only after its prediction was committed. The ESD1LIN24-Q1 took its place: the first of five
sheets put in a fixed order before anyone opened them, checked only for a cut-off spike. The rule
had to bring both new peaks inside to go into the block, and that is met with the replacement.

What to keep in mind:

- The ESD441 got worse. Its peak is 4.8 times the block's. "The ESD441's first peak" below says what
  that can and can't be.
- The TPD4E1U06's sheet doesn't say which of its two packages the plot shows. SOT-23-6 was taken.
- Two sheets, for the PESD5V0S1UA and the ESD1LIN24-Q1, don't say the strike was a contact one.
- Packages without a published figure (SMA, SMB, SOD-123, SOT-23-5 and others) stay at 1 nH.

The loop rule was committed in 965e7df3, the predictions in 8c46119a and ec9506bb, the readings
after each (PR 2522). The table above is from then, before the pulse curve below.

### The value at 30 ns: the sheet's pulse curve

The 30 ns value hardly depends on the loop. The block used to draw it from two numbers in the
sheet's table, a breakdown voltage and one clamp voltage. That fails when the part snaps back, and
when the table gives only a maximum. Now it follows the sheet's own 100 ns pulse (TLP) curve at 8 A
and 16 A, the currents 60 ns and 30 ns into an 8 kV strike (`tlp`). A part that snaps back is on its
lower branch there. Surge is far slower and keeps the table's numbers. `python -m eng.sim.esd_tlp`
prints both ways.

| At 30 ns | Curve at 16 A | Plot | Two table numbers | Pulse curve |
|---|---|---|---|---|
| ESD321 | 6.83 V | 6.7 V | 6.1 V, -9 % | 6.6 V, -1 % |
| TPD1E04U04 | 8.47 V | 7.4 V | 7.7 V, +3 % | 8.3 V, +12 % |
| ESD1LIN24-Q1 | 35.4 V | 33 V | 34.8 V, +6 % | 34.8 V, +5 % |
| ESD441 | 7.49 V | 9 V | 7.1 V, -21 % MISS | 7.4 V, -18 % MISS |
| TPD4E1U06 | 20.9 V | 28 V | 19.5 V, -30 % MISS | 20.4 V, -27 % MISS |
| ESD5Z5.0 | none | 16.9 V | 22.3 V, +32 % MISS | the same |
| PESD5V0S1UA | none | 6.6 V | 10.4 V, +58 % MISS | the same |
| TPD1E10B06, new | 16.1 V | 15.2 V | 31.1 V, +105 % MISS | 15.9 V, +5 % |
| ESDM3551, new | 7.46 V | 8.5 V | 7.2 V, -16 % MISS | 7.3 V, -14 % |

**30 ns values inside ±15 %: 3 of 9 with two table numbers, 5 of 9 with the pulse curve.** The first
seven can't test the rule, because their plots were known when it was written, and it moves none of
them in or out. The two new ones can: 0 of 2 before, 2 of 2 after. Both had to pass for the rule to
go into the block.

What to keep in mind:

- The ESDM3551 passes by one point, and its reading is good to 0.4 V, 5 %. At 8.9 V it would miss.
- The TPD1E10B06 rings from 12.6 to 18.5 V around 30 ns. The reading is the middle of that.
- Most of the gain is on one part: the TPD1E10B06's table has only maxima, and the block carried
  them on to 31 V.
- Three plots are above their own sheet's curve at 30 ns, by 14 % (ESDM3551), 20 % (ESD441) and
  34 % (TPD4E1U06). We don't know why. The ESDM3551's and the ESD441's curves snap back.
- First peaks are inside ±40 % on 6 of 8 either way. The curve makes the TPD1E10B06's worse, from
  20 % to 34 % low.
- No clamp on our own boards has a curve to enter (see the next heading), so their reports use the
  table's numbers.

The rule was committed in 50a3e1c7 with the list the new diodes were taken from in order, both
predictions in 9a3ecb2d, and the readings after that (PR 2526). Someone else read the plots and
wasn't told the predictions.

### The clamps on our own boards: none has a pulse curve

Our boards carry five clamp names from seven sheets, because most are second sources sold under the
original's name. Someone else looked at every figure on all seven, on 2026-12-31. None has a 100 ns
pulse curve, or a plot of an 8 kV contact strike, so there is no curve to enter and no new case to
predict.

| Part | On | Maker's sheet | Its clamping numbers, 8/20 us | In the simulator |
|---|---|---|---|---|
| PESD5V0S1BA-ES, C5180216 | PCB-0018-A | ElecSuper Rev-1.5 | 12 V max at 12 A | yes, new |
| PESD5V0S1BA, C2827694 | PCB-0022-A | Tech Public | 7 V at 10 A, 9 V at 20 A, both typical | no: it also gives 7 V as the typical breakdown at 1 mA |
| PESD5V0U2BT, C2905622 | PCB-0015-B, PCB-0020-B | Tech Public | none | no: nothing to go by |
| USBLC6-2SC6, C7519 | PCB-0020-A, PCB-0020-B, PCB-0022-A | ST DS4260 Rev 7 | 17 V max at 5 A | yes |
| USBLC6-2SC6, C2687116 | PCB-0002-A | UMW Nov.2024 | 15 V max at 6 A | yes; it had ST's numbers before |
| PESD3V3L1BA, C2687129 | PCB-0004-A | UMW Jan.2025 | 24 V max at 20 A | yes, new |
| TPD4E1U06DBVR, C19829453 | PCB-0004-A | Tech Public | 14 V max at 3 A | yes, new |

- TI's TPD4E1U06 has a pulse curve and a case above. The part on PCB-0004-A is another maker's, so
  it doesn't get TI's curve. `reference/surge_clamps.yaml` matches by LCSC code first for that reason.
- UMW's PESD3V3L1BA sheet plots clamping voltage against current, but for 8/20 us pulses. That is
  not a pulse curve in this sense.
- ST's strike plots are 15 kV through air. Nexperia's, for the original PESD5V0S1BA and PESD3V3L1BA,
  are 1 kV.
- Most of these numbers are maxima, so the 30 ns voltage in a report is likely too high, as the
  TPD1E10B06's was. Nobody has measured one of these seven parts.
- If a sheet with a curve turns up, or another part is fitted, put `tlp` in its row:
  `sim_blocks.py` passes it on.

### Where the strike lands on our own boards

`sim_blocks.py` used to put the 8 kV strike straight on the clamp. It now walks back through the
series R or L to the connector and strikes there. On PCB-0004-A that took away nine findings about
the current into a pin. None of the nine is a pass: the report still lists each one, because the
simulator can't settle it.

| Clamp | Line | Before the clamp | Pin's second peak, limit 1.33 A | Now |
|---|---|---|---|---|
| D31 | /mcu/ENABLE_M | R103, 1 k, from J4 | 10.1 A arced over, 0.66 A holding | reported |
| D32 | /mcu/FAULT_M | R104, 1 k, from J4 | the same | reported |
| D40 | /ID_ADC | R135, 1 k, from J4 | the same | reported |
| D41 | /ADC0 | R136, 1 k, from J4 | the same | reported |
| D42 | /ADC1 | R137, 1 k, from J4 | the same | reported |
| D10 | /ETH_TXP, /ETH_TXN, /ETH_RXP, /ETH_RXN | the transformer inside J1 | 12.6 A, all of the strike on the board's side | reported |

- **The five 1 k lines** stay in the report because the strike puts up to 8.5 kV across the 0603
  resistor. None of the sheets read here says a 0603 holds that. If it arcs over, the pin sees the
  whole strike. A line passes only if its pin is fine both ways. A part rated for the pulse, or a
  clamp on J4's side of the resistor, would settle it.
- **D10's four lines** stay because nobody publishes how much of a strike crosses the transformer.
  12.6 A is the most it could be. The current that does cross has to be measured at J1.
- The 1.33 A limit is itself assumed, from a 2 kV HBM rating.
- On the other boards, no resistor, inductor or ferrite sits between a connector and its clamp,
  apart from the two 33 ohm ones below, so their strikes are unchanged.
- This is a change in where our boards are struck. The cases above already strike the diode where the
  data sheet's test does, so no score moves. Nobody has measured a strike on one of our boards.

Eight clamps used to have no connector in the report, because the walk stopped at a fuse, a diode or
a transistor. It now goes through those three. The simulator has no model of a fuse, a diode or a
transistor under a strike, so it treats each as wire: the clamp gets the most it could see. The
report's `esd_ports` names the connector and every part on the way, and says which were taken as wire.

| Clamp | Line | Connector | On the way | Taken as wire | Strike now |
|---|---|---|---|---|---|
| PCB-0004-A D1 | V48_RAW | J1 | bridge D2 | D2 | on the clamp, as before |
| PCB-0015-B D1 | +5V | J1 | fuse F1 | F1 | on the clamp, as before |
| PCB-0018-A D101 | VM | none | transistor Q101, then the solder pad TP101 | - | on the clamp, as before |
| PCB-0022-A D6 | VIN_FUSE | J1 | fuse F1 | F1 | on the clamp, as before |
| PCB-0023-A D2 | VIN | J1, J2 | diode D1, fuse F1 | both | on the clamp, as before |
| PCB-0023-A D7 | /data/DOUT_CL | J2 | R18, 33 ohm, then PTC F2 | F2 | at J2, with R18 holding and arced over |
| PCB-0024-A D2 | VIN | J1, J2 | diode D1, fuse F1 | both | on the clamp, as before |
| PCB-0024-A D32 | /data/DOUT_CL | J2 | R33, 33 ohm, then PTC F30 | F30 | at J2, with R33 holding and arced over |

- PCB-0018-A has no connector for its motor supply. The wires are soldered to TP101, so the report
  names the pad.
- The strike puts about 1.0 kV across R18 and across R33 while they hold.
- No check on these six boards changed its verdict: the same findings and the same reported checks
  are there as before.

### Which ports get a surge on our own boards

`sim_blocks.py` used to run a 0.5 kV surge into 2 ohm on every supply line with a clamp. The generic
standards ask for one only on a port with a long cable. It now reads the port from `surge.ports` in
constraints.json: `cable_m`, `level_kv`, or `no_surge` with the reason. A port nothing is stated for
still gets the run, but the result is reported, not judged, and the report names the missing fact.
Ten boards had such a finding. Each port's fact came from that board's own documents:

| Board | Clamp | What feeds the port | Surge now |
|---|---|---|---|
| PCB-0004-A | D1 | PoE on an indoor network cable, 1 kV class in its design document | 1 kV into 42 ohm, passes |
| PCB-0015-A, 0015-B, 0020-B | D1 | USB-C | none |
| PCB-0017-A | D1 | its own 12 V adapter | none |
| PCB-0022-A | D1, D6 | its own external supply; load cables of a few metres | none |
| PCB-0023-A | D2 | a chain of lamps, 25 m at the most | none, the test starts above 30 m |
| PCB-0024-A | D2 | an 11 m cable | none |
| PCB-0018-A | D706, D707 | 5 V fed out to J701 and J702 | not stated: reported |
| PCB-0020-A | D1 | USB-C, a battery, and J5's bare pads | not stated: reported |

Three clamps stay in the report, because no document settles them:

- **PCB-0018-A's D706 and D707** clamp 5 V outputs that leave through a PTC. At 0.5 kV into 2 ohm each
  would carry 194 A against its 12 A rating. No document says how long the cable on J701 or J702 may
  be. With 30 m or less stated, there is no surge to pass.
- **PCB-0020-A's D1** would carry 244 A against 99 A. Its USB-C port and battery lead are stated. J5
  brings the same line out on solder pads, and no document says what gets wired there.

25 m for PCB-0023-A is added up from its power tree: a 5 m lead and ten 2 m links. The levels in
`reference/surge_levels.yaml` are typed from memory and from pages about the standard. Nobody here has
read the standard's own tables. No score moves: the measured cases state their own surge.

### The ESD441's first peak: both polarities compared

All nine sheets also plot a -8 kV strike. On a one-way diode that strike runs through the forward
diode, at a few volts, and nothing has to break down. So a slow breakdown would show on the + strike
only. Each value is counted from its own trace's level before the strike, so a few differ by up to
2 V from the table above.

| Diode | Works | First peak, + / - | 30 ns, + / - |
|---|---|---|---|
| ESD441 | one way | 176 / -177 V | 9.0 / -3.1 V |
| ESD321 | one way | 50 / -51 V | 6.7 / -4.8 V |
| TPD1E04U04 | one way | 46 / -40 V | 7.6 / -4.4 V |
| TPD4E1U06 | one way | 146 / -142 V | 27 / -13 V |
| ESD5Z5.0 | one way | 38 / -31 V | not compared |
| TPD1E10B06 | both ways | 81 / -81 V | 15.6 / -16.2 V |
| ESD1LIN24-Q1 | both ways | 165 / -157 V | 33 / -34 V |
| ESDM3551 | both ways | 34.5 / -35 V | not compared |
| PESD5V0S1UA | one way | both cut off at 40 V | not compared |

**The two peaks are within 5 % of each other on six of the eight that can be read.** On the
TPD1E04U04 the - peak is 13 % smaller, and on the ESD5Z5.0 17 %, on a scope that took a sample every
0.8 ns. That is what a loop's inductance gives: it doesn't care which way the current goes.

What the ESD441's peak can't be:

- **A slow breakdown or snapback.** The - strike peaks as high. From 4 to 11 ns the two traces are
  also alike, 42 V and -36 V on average, though 30 ns in they are 9 V and -3 V.
- **The loop inductance alone.** With 2.6 nH the block does reach 175 V. But then it swings to -32 V
  at 2 ns and is between 7 and 16 V from 4 to 11 ns, where the plot stays at 33 to 62 V.
- **Something in this one die.** TI's ESD451 is a different part, one that works both ways, in the
  same two packages. Its sheet shows 170 / -171 V and the same 36 to 39 V from 4 to 11 ns.

What is left is what the two parts share: the package, or TI's test board, probe and cable. The
package would need five times its published inductance, and still wouldn't give the slow part. **So
the test setup is the most likely cause.** That isn't proven: neither sheet describes the setup.
Other TI sheets don't settle it. The ESD411, ESD501 and ESD601 (2024 to 2026) peak at 175 to 242 V
too, four older ones at 27 to 106 V, and the ESD341 (2022) in between at 103 / -114 V.

The two packages on each sheet don't count as two measurements. The ESD441's plots for DPL and DPY
have the same small wiggles (they correlate at 0.90 and 0.99, against 0.04 and -0.22 between the
ESD441 and the ESD451), so TI seems to print one capture twice. The same goes for the ESD451.

For a board: the block's peak for an ESD441 leaves out whatever this is. If the line can't take
176 V for a nanosecond, measure it.

This was a comparison made after the readings, so it adds no scored rows. The traces came from the
plots' own drawing data on the ESD441, ESD451, ESD321, TPD1E04U04 and TPD4E1U06, and from pixels on the
others.

## Plugging in a live supply: the capacitor shrinks as it rings

A cable's inductance and a ceramic input capacitor ring when a live supply is plugged
in. The `hotplug` calc held the capacitor at one value, and then the peak can't pass
twice the supply. TI (SLLY019) measured 56.3 V on a 1 uF 50 V part fed from 18 V. The LT1936 data sheet has 50 V and AN88 57.2 V, both from 24 V. A smaller
capacitor takes less charge per volt, so the last of the energy lifts it further.

With `c_nom`, the value at 0 V, the calc solves the ring with
C(u) = c_nom / (1 + (u / v_half)^2) through both values. Against a separate energy sum
without loss it gives the same peak to a part in a million.

| Measurement | Peak | Capacitor held | With `c_nom` |
|---|---|---|---|
| SLLY019, 1 uF 50 V, 18 V in | 56.3 V | 35.3 | 55.5 |
| SLLY019, 1 uF 100 V, 18 V in | 32.7 V | 35.1 | 36.3 |
| AND90059, 1 uF 50 V leaded, 30 V in | 54.0 V | 53.7 | 61.5 |
| LT1936, 4.7 uF, 24 V in | 50 V | 35.3 | 41.3 |
| LT1936, the same with 0.7 ohm | 27.2 V | 24.6 | 24.4 |
| AN88, 10 uF, 1 uH, 24 V in | 57.2 V | 40.0 | 47.5 |
| AN88, 22 uF, 1 uH | 41 V | 38.4 | 50.7 |
| AN88, 22 uF, 10 uH | 41 V | 44.4 | 72.2 |
| AN88, 22 uF, 1 uH and a 22 uF + 0.5 ohm leg | 30 V | 31.1 | 34.8 |
| AN88, 22 uF, 1 uH and a 47 uF electrolytic | 25 V | 25.6 | 28.1 |
| AN048, two 10 uF 25 V, 12 V in | 29.2 V | 23.4 | 43.5 |
| 0J16, 10 uF, 12 V in | 39.6 V | 22.1 | 30.0 |
| Analog Devices article, 1 uF, 24 V in | 40 V | 44.9 | 49.7 |
| Analog Devices article, 10 uF, 24 V in | 32.1 V | 40.8 | 52.9 |
| LT3493, 2.2 uF, 24 V in | 46.1 V | 37.4 | 41.6 |
| LT3470, 2.2 uF, 24 V in | 36.2 V | 37.4 | 41.6 |

By the allowed 10 % the old way is right on eight and the new way on two. It is still
the one to use for a stress check: the old way is 19 to 44 % too low on the
six rings that go highest over their supply, where a part breaks. The new way is 24 % too low at worst. It mostly
reads too high, because the real circuits lose more energy than their papers' resistance
says (next section).

Only SLLY019, AND90059 and AN048 give the capacitor, the inductance and the resistance. The other
twelve measurements rest on a guess of the capacitor's curve, most of them on a guess of the inductance or
resistance too. 0J16 shows how far that can go: even with no loss at all the
generic curve gives 35.6 V there, and the scope shows 39.6. Its capacitor shrinks more than
the curve says. The LT3493 and LT3470 sheets describe the same circuit in the same
words and differ by 10 V. AND90059 also says that the peak "is
never more than twice the supply voltage"; that is true of its formula, not of a
ceramic.

`scripts/sim_inrush.py` checks the same plug-in on a whole board. It gives each ceramic on
the plugged net its curve from `scripts/lib/mlcc.py`, not two fixed points. A
board with SLLY019's parts reads 55.5 V in it, where it read 35.3 before.

**Past the capacitor's rating nobody publishes a curve.** The three measured rings that pass it do
so by little: 1.13 times on SLLY019, 1.08 on AND90059 and 1.17 on AN048, where the model reads 43.5 V
for a measured 29.2. A model peak further out has nothing to stand on. Looked for on 2026-12-27 and not found:
a measured capacitance or charge of an X5R or X7R above its rated voltage. The nearest is a 2012 IEEE EMC paper on
ceramics under discharges (Li, doi 10.1109/MEMC.2012.6397056), of which only the abstract could be
opened. So `sim_inrush.py` still fails a capacitor or a pin on such a peak, because the rating itself is
passed on the way up, but says "past the rating, size unknown" and lists the capacitors under
`past_rating`. When a pin's limit is above the capacitor's rating it adds that nobody knows whether the pin's limit is
reached. A C0G keeps its value, so its peak is left as it is.

On our boards on that day, all from the 2 uH cable:

| Board | Source | Peak, a guess | Capacitors past their rating | Pins on that net that fail |
|---|---|---|---|---|
| PCB-0003-A, PCB-0003-B | 20 V, reversed | 55.8 V | C1A, C1B, C2 (50 V) | none |
| PCB-0005-A | 57 V | 179.5 V | C106, C107 (100 V) | none |
| PCB-0010-A | 30 V | 76.1 V | C1, C2, C3, C10 (50 V) | U1, 38 V |
| PCB-0016-A, PCB-0016-B | 20 V, reversed | 65.5 V | C1 (50 V) | U1, 32 V |
| PCB-0022-A | 26 V | 83.9 V | C12 (25 V), C23, C31 (50 V) | U4, 20 V; U8, 7 V |

No finding appeared or went away, and no peak moved. The 432 V on PCB-0007-A's tank is not one of these: its
capacitors there are 1 kV C0G, and none on that board passes its rating.

### The current in the cable

A switch, diode, fuse or connector in the input line carries the ring's current, and five of these
papers show it. With `c_nom` the calc gives the highest one (`i_peak_a`):

| Measurement | Highest current | Predicted |
|---|---|---|
| LT1936, 4.7 uF, 24 V in | 28.2 A | 32.1 |
| LT1936, the same with 0.7 ohm | 16.5 A | 17.7 |
| LT3470, 2.2 uF, 24 V in | 20.4 A | 24.8 |
| LT3470, the same with 1 ohm | 10.7 A | 13.1 |
| LT3493, 2.2 uF, 24 V in | 17.2 A | 24.8 |
| LT3493, the same with 1 ohm | 11.1 A | 13.1 |
| 0J16, 10 uF, 12 V in | 14.6 A | 24.4 |
| 0J16, the same behind a MOSFET | 7.0 A | 24.0 |
| AN048, two 10 uF, 12 V in | 35.5 A | 39.5 |
| AN048, 12 AWG lab cable | 36.4 A | 34.8 |
| AN048, 18 AWG twin cable | 46.0 A | 37.1 |
| AN048, 18 AWG coax | 63.2 A | 64.7 |
| AN048, with a 100 uF electrolytic | 42.2 A | 53.3 |

Twelve of the thirteen are at most 5 % over the sum, so a limit 5 % above it held on all but one: AN048's 18 AWG twin cable,
where the scope shows 46 A and the sum gives 37. Much too high is common. 0J16's capacitor
shrinks further than the generic curve says, and a smaller one draws less. Behind its MOSFET the real
current was 7 A and not 24. The run closes the switch at once, and a MOSFET that turns on over
microseconds holds the current down. The paper doesn't say how fast this one turns on, so that cause is
a guess.

### How fast the ring dies

The decay from swing to swing gives the loss without knowing the inductance. This table
leaves out the first swing, where the capacitor changes most. A damping of 1 would
be no ring at all. The resistance is 2 x damping x 2 pi x L / period, with the paper's L or
the one assumed in its case.

| Ring | Period | Damping read | Damping from the stated values | Resistance read | Resistance stated |
|---|---|---|---|---|---|
| SLLY019 Fig 3, 50 V part | 4.6 us | 0.08 | 0.013 | 0.31 ohm | 0.042 |
| SLLY019 Fig 4, 100 V part | 6.5 us | 0.08 | 0.017 | 0.24 ohm | 0.042 |
| AND90059 Fig 8 | 3.7 us | 0.10 | 0.07 | 0.17 ohm | 0.12 |
| AN048 Fig 11 | 24 us | 0.10 | 0.015 | 0.08 ohm | 0.0125 |
| LT1936 Fig 8a | 13.8 us | 0.12 | 0.23 | 0.12 ohm | 0.31, the wire alone |
| LT3493 Fig 9a | 11.6 us | 0.13 | 0.18 | 0.16 ohm | 0.31, the wire alone |
| LT3470 Fig 6a | 12 us | 0.23 | 0.18 | 0.26 ohm | 0.31, the wire alone |
| 0J16, page 8 | 10.7 us | 0.11 | 0.06 | 0.23 ohm | 0.061, the wire alone |
| Analog Devices, 1 uF | 12.2 us | 0.15 | | | not given |
| Analog Devices, 10 uF (first swing only) | 28 us | 0.4 | | | not given |
| AN88, 10 uF, 1 uH | 18.4 us | 0.11 | | | not given |
| AN88, 10 uF, 10 uH (read by eye) | 40.5 us | 0.05 | | | not given |
| AN88, 22 uF, 1 uH | 39.8 us | 0.15 | | | not given |

On all four rings from papers that state a resistance the real loss is higher: 1.4 times on AND90059 and
6 to 7 times on the other three. Those papers count the cable and leave out the supply, the switch and
most of the ceramic. On the three LT sheets the wire's own resistance is
enough or too much, but there the inductance is a guess. Ten of the thirteen rings lie between 0.08 and 0.15.

SLLY019 Fig 3 reads right in the calc, 55.5 V for 56.3, because two errors cancel. The
calc takes too little loss, and a capacitor that shrinks less than the real one.

The rule tried: never less damping than 0.1, so a resistance of at least 0.2 x sqrt(L / C) with C at its
DC-bias value. It was fixed on the first ten measurements and committed with its predictions before
the last six were opened.

| Measurement | Peak | As stated | With the rule |
|---|---|---|---|
| **AN048, the blind test that decides** | 29.2 V | 43.5 (+49 %) | 31.3 (+7 %) |
| Analog Devices, 1 uF, blind | 40 V | 49.7 (+24 %) | 44.9 (+12 %) |
| 0J16, blind | 39.6 V | 30.0 (-24 %) | 26.6 (-33 %) |
| SLLY019 Fig 3 | 56.3 V | 55.5 (-1 %) | 42.1 (-25 %) |
| SLLY019 Fig 4 | 32.7 V | 36.3 (+11 %) | 31.9 (-2 %) |
| AND90059 | 54 V | 61.5 (+14 %) | 58.5 (+8 %) |
| AN88, 22 uF, 10 uH | 41 V | 72.2 (+76 %) | 60.8 (+48 %) |

It changes nothing on the other nine: the resistance in their case is already above it. AN048 was
chosen to decide because it is the only new paper that states all its values, and the rule brings it
inside 10 %. Over all sixteen, four are then inside 10 % in place of two.

The calc still doesn't use the rule by itself. On 0J16 and SLLY019 Fig 3, the two highest rings for their supply,
it takes the peak from 24 and 1 % too low to 33 and 25 % too low, and a stress check must not
pass a part on that. Use it by hand, as a second look at a fail: run the calc again with
`r` = 0.2 x sqrt(L / C). If the part fails there too, believe it. If it passes
only there, measure the board.

## Gaps between rails

The sequencer block's gap runs from 90 % of the first rail to 10 % of the next. On the MIC68200's board
two gaps were 19 and 23 % too long. On the ISL6123's all three were far off:

| ISL6123, Fig 9 | Read | Predicted, Table 2's capacitors | With Fig 17's, tried afterwards |
|---|---|---|---|
| 5 V to 3.3 V | -3.3 ms (they rise together) | 12.5 ms | -0.5 ms |
| 3.3 V to 2.5 V | 75.3 ms | 14.9 ms | 73.5 ms |
| 2.5 V to 1.5 V | 36.8 ms | 57.8 ms | 39.1 ms |

The sheet contradicts itself. Its parts list has 0.01, 0.022 and 0.068 uF, its schematic 0.01, 0.01,
0.068 and 0.1 uF. The picture fits the schematic. The
prediction was made from the list, so it counts as it stands.

A gap set by a capacitor or a delay from a sheet is therefore reported, not passed. A rail whose enable is the
rail before's power good (`en: {node: "PG:a"}`) still passes: there the chip keeps the order.

## Over temperature

**The rule, written before any plot over temperature was opened.** Every input is the typical value
at 25 C from the sheet's table. The block then runs at the coldest and hottest temperature the plot
has, and at 25 C where the plot has it. A clamp's breakdown drifts by the block's own 1000 ppm/K,
or by the sheet's figure where its table prints one. A start-up time and a load step get no drift
at all, because the block has none: the prediction is the same number at every temperature.
Each row is scored with the allowed error its kind already has. Beside that, the plot's own
change from 25 C is compared with the block's, so an error at 25 C isn't counted as drift. If a kind moves by
less than half its allowed error at both ends on every part, a report can go on giving one number
for it. If not, the worst drift found goes on top of the margin.

**The result.** Six TI parts, eighteen numbers, all inside the allowed error, all predicted blind
and read by someone who had not been told the predictions. Change from the 25 C curve on the same plot:

| Part | What | Plot, cold | Plot, hot | Block, cold | Block, hot | Worst error |
|---|---|---|---|---|---|---|
| TVS0500 | clamp voltage at 35 A, -40 and 125 C | -3.8 % | +6.5 % | -6.2 % | +9.5 % | +6 % hot |
| TVS1400 | the same | -1.4 % | +2.3 % | -6.3 % | +9.7 % | +10 % hot |
| TVS2200 | the same | -0.5 % | +1.3 % | -6.3 % | +9.7 % | +11 % hot |
| TPS22918 | rise time at 5 V, -40 and 105 C | -0.8 % | +3.0 % | 0 | 0 | -3 % hot |
| TPS22810 | rise time at 12 V, -40 and 105 C | +4.3 % | -12.3 % | 0 | 0 | +13 % hot |
| TPS22965 | rise time at 5 V, -40 and 105 C | +14.8 % | -19.7 % | 0 | 0 | +25 % hot, at the edge |

- **Clamp voltage: one number will do.** No part moves by more than 6.5 %, under half of the 15 %
  allowed. The block's 1000 ppm/K is too much for all three, so it reads high when hot, on the safe
  side, and at most 3.5 % low when cold. It stays as it is: three parts of one family are no reason
  to change it for every clamp.
- **Rise time: one number won't do.** The TPS22965 moves by more than half of the 25 % allowed at both
  ends, so by the rule its 20 % goes on top of the margin. The sign can't be guessed: two parts start
  faster when hot, the third slower. The block still has no drift here.
- **Inrush follows from it, unmeasured.** A 20 % shorter rise draws about 25 % more current into the
  same capacitors. The 40 % kept for inrush comes from starts at room temperature only.

What this doesn't show:

- The 25 C rows are easy: the block is given the typical value from the same sheet. The twelve cold
  and hot rows are the test, so don't read these eighteen hits as the simulator getting better.
- The three clamps are TI's flat-clamp parts, which hold their voltage with a transistor. An ordinary
  TVS diode (SMAJ, SMBJ) is a plain avalanche junction and may well drift more. We found no plot of
  one clamping at several temperatures.
- Load step over temperature is still unchecked: the only plots found are of LDOs, where the block's
  load step is no better than a guess at 25 C.
- A sheet's typical curves come from few parts. They say nothing about the spread between parts.

**A bug this found.** The bench ignored a single temperature: `temps: [85]` ran at 25 C and didn't
say so. It now runs at 85 C. One older case had asked for that, smaj33a-surge: its error went from
8 to 13 %, still inside 15 %.

## Boost loop: the model or the boards?

`python -m eng.sim.switched boost` does the same for the first two boosts, load
steps included.

| Board | Number | Measured | Stepped cycle by cycle | Averaged |
|---|---|---|---|---|
| TPS55340, 12 V in | crossover, phase, gain margin | 11.6 kHz, 74.5 deg, 11.7 dB | 19.8 kHz, 25.7 deg, 5.0 dB | 18.3 kHz, 25.3 deg, 5.3 dB |
| TPS55340, 12 V in | step dip, overshoot | 0.59, 0.57 V | 0.50, 0.50 V | 0.55, 0.55 V |
| TPS55340, 5 V in | crossover, phase, gain margin | 3.8 kHz, 77.8 deg, 14.4 dB | 8.8 kHz, 30.7 deg, 5.5 dB | 8.4 kHz, 29.5 deg, 5.5 dB |
| TPS55340, 5 V in | step dip, overshoot | 0.79, 0.74 V | 0.75, 0.70 V | 0.78, 0.75 V |
| LM3478 | step dip, overshoot | 0.085, 0.078 V | 0.33, 0.35 V | 0.35, 0.35 V |

The averaged load steps were redone on 2026-12-26. The block had held each load for 40
cycles of its designed crossover, and a slower loop had not settled by then: on the TPS55340 at
5 V in it read the full-load level 44 mV low. It now waits for the loop it was given. Holding
two and four times longer moves nothing more. Seven cases moved, by 6 points at most where the
block was near the plot, and none crossed its limit.

The averaging is not the cause: both circuits miss together. On the TPS55340
the loop plot fits half the model's gain, while the load steps on the same board
fit the full gain, so its two measurements disagree. A second board with this
chip, further down, sides with the loop plot. The LM3478 misses the other way: its real loop is stiffer than the model.
No one correction fits both, so none was made. A third boost, the LM5155 board,
was then predicted blind: nine of its ten numbers are inside the allowed error,
phase margins within 3 deg. The tenth is the crossover at 6 V in, 44 % high, and
that one looks like the lab's input supply: a notch at 2.2 kHz that fades as the
input rises. The guide does not describe the supply, so this is inferred. A boost at
low input feels its supply, and the block knows only a source resistance (`rsrc`),
no inductance: measure the loop on the supply the board will really have.

A fourth boost, the TPS43061 board, was predicted blind next: five of its six
numbers are inside.

| TPS43061, 9 V in, 2 A | Predicted blind | Measured |
|---|---|---|
| crossover | 16.4 kHz | 19.3 kHz |
| phase margin | 71.9 deg | 68.6 deg |
| gain margin | 15.3 dB | 12.4 dB |
| step dip, overshoot | 0.29, 0.29 V | 0.27, 0.26 V |
| ripple | 0.040 V | 0.065 V |

Then a second board with the TPS55340, to tell whether the first miss was the
chip or that board: PMP10486, 1 A at 15 V out, on the same bare board with
another output capacitor bank and compensation. How the answer would be read was
written down with the prediction (3583f65f), before its plots were opened. Its
author had already seen the phase margins, 61 to 62 deg, in a web search. Four
of its seventeen numbers were inside, and five are with the amp's own capacitance in:

| PMP10486 | Predicted (as it is now) | Measured | With 27.5 mOhm, after the plots |
|---|---|---|---|
| crossover at 4.5, 5, 5.5 V in | 7.0, 7.6, 8.3 kHz | 4.2, 5.1, 5.8 kHz | 4.1, 4.6, 5.0 kHz |
| phase margin | 32, 33, 34 deg | 62, 61, 61 deg | 53, 53, 53 deg |
| gain margin | 6.6, 7.4, 8.1 dB | 13.0, 12.9, 12.8 dB | 11.9, 12.7, 13.3 dB |
| dip, from 0.75, 0.5, 0.25 A to 1 A | 62, 121, 177 mV | 90, 172, 246 mV | 85, 167, 247 mV |
| overshoot, back again | 61, 117, 170 mV | 80, 154, 219 mV | 84, 165, 243 mV |
| ripple at 4.5, 5.5 V in | 74, 62 mV | 146, 120 mV | 74, 62 mV |

**It is the chip, not that one board.** Both boards miss the same way, and here
the load steps agree with the loop plot. The real loop is slower and steadier
than the data sheet's numbers give, and dips deeper. What was looked at:

- The block's loop gain is about 5 dB too high at 5 V in. The resistances it
  leaves out (inductor, switch, diode) explain about 2 of them.
- Fitted one at a time, a higher current sense gain follows all three gain curves
  within 0.3 dB. A lower amp gm or a bigger slope ramp doesn't fit as well.
- With 27.5 mOhm in place of the sheet's 15, all 15 loop and step numbers of this
  board are inside. On the first board three of its six loop numbers are then
  inside, where none was. But its load steps, right at 15, come out 31 to 69 %
  too deep. Why they disagree with its loop plot is still not known.
- The sheet warns that its own model stops holding when the slope ramp is far
  larger than the sensed current's slope. Here it is 24 to 33 times larger.

**27.5 mOhm did not hold on a third board, and is dropped.** It had been picked
with both boards' plots open, so it was tried on a board nobody here had looked
at: PMP11228, 12 V to 28 V at 0.1 A. Both predictions and the rule for reading
them were committed first (58a5ea41): 27.5 holds if it has every loop number
inside at both loads.

| PMP11228, 12 V in | With the sheet's 15 mOhm | With 27.5 mOhm | Measured |
|---|---|---|---|
| crossover at 100, 50 mA | 2.95, 2.98 kHz | 1.33, 1.36 kHz | 0.82, 0.38 kHz |
| phase margin | 85, 85 deg | 110, 110 deg | 129, 125 deg |

- None of the four is inside with either value. The plot has no gain margin: its
  phase turns back up at 3 deg.
- The miss is the same way as on the other two boards: the real loop has less
  gain. Near the crossover the block is 7.5 dB too high at 100 mA and 10 at 50 mA.
  27.5 takes off about 5. The gain curve is nearly flat there, so a few dB move
  the crossover a long way.
- No other single value would do. From 100 to 50 mA the board's gain falls 2.4
  dB and its crossover halves; the block's hardly move with the load.
- By the sheet's numbers the inductor current is still continuous at 50 mA, if
  only just (down to 45 mA). Whether it was on the bench is not known.

So the block keeps the sheet's 15 mOhm, and a report on this chip goes on saying
that its loop is not proven. On all three boards the real one was slower and
steadier than the block's.

What TI's pages on the TPS55340 and TPS55340-Q1 link to was searched for another
loop plot. The text of TIDA-00080, 00171, 00271, 00455, 01005 and 01323 names
none. The data sheet prints one for its example design, with no board named. The
EVM-147 and EVM-148 are a SEPIC and a flyback, and PMP20550 a SEPIC: not opened.
The one boost left is TI's lab kit PMLKBOOSTEVM. Its book (SSQU008) was not
opened either, so it can still serve as a fourth blind board, if it has a loop plot.

Six boosts, then, without the three checked only at start-up. The loop was measured on five of them and is right on two; the
three misses are the TPS55340. The load step was measured on five and is right
on three: on the LM3478 the real one is four times smaller, on PMP10486 up to 1.5
times larger. So a boost's phase margin can still fail a board and never pass
one, and its load step needs the limit 1.6 times over the prediction.

## The boosts on our own boards

PCB-0021-A has a TPS61023 and PCB-0018-A a TPS61040. Neither is a peak current
part, so a report gives neither a load step. Both were predicted blind
(committed in 46716e27 and 05087162, PR #2514) and then compared with the scope
plots in TI's own documents, read by a second agent that hadn't seen the
predictions.

| Plot | Predicted | Measured | Error |
|---|---|---|---|
| TPS61023, ripple at 1 A | 30 mV | 28.5 mV | +6 % |
| TPS61023, 0.8 to 1.5 A, dip | 100 mV | 310 mV | -68 % |
| the same, overshoot | 100 mV | 330 mV | -70 % |
| TPS61040, 1 to 10 mA, dip | 50 mV | 50 mV | 0 % |
| the same, overshoot | 50 mV | 70 mV | -28 % |
| TPS61040EVM-001, ripple at 20 mA, 3.6 V in | 72 mV | 80 mV | -10 % |
| the same, 4.2 V in | 77 mV | 91 mV | -16 % |

The TPS61023 ran on the block's peak current loop, with a network the block
designs for a crossover at a tenth of the clock. The real loop is about three
times slower (some 35 kHz, worked back from the dip), and its compensation is
inside the chip, so nothing on the board or in the sheet's text gives it. No speed
was fitted to this one plot: that failed on the LDOs and bucks below. A report
goes on giving no number and says what the sheet measured, out of
`reference/boost_load_step.yaml`. On 44 uF nameplate a step of 0.7 A moves the 5 V
rail by 6 %. The ripple needs no loop and came out right, with the output
capacitors of TI's evaluation board, because the sheet names none.

The TPS61040 has no clock and no loop. The calc `pfm_boost` follows its sheet's
description one pulse at a time. Without the feed-forward capacitor it agrees with
the sheet's equations 3 and 7, which leave that capacitor out. The capacitor
spaces the pulses unevenly and adds 4 to 14 % to the ripple.
Its load step is no more than its ripple. The calc isn't in the report: it needs
the feed-forward capacitor, the diode's drop and the chip's peak current. The
report points to it, and quotes the sheet's plot.

The TPS61023 stands on one sheet: its evaluation board's guide (SLVUBP5) has no
scope plots. No loop plot was found for either chip.

## LDO load step: the fix failed its blind test

With a tantalum output capacitor the model's loop used to hide most of the drop
across the capacitor's own resistance. That was fixed from the ISL75051A and
ISL75052 boards, then tried on a board nobody had looked at, the ISL75055SLH:
3 A steps into two 150 uF polymer tantalums, ESR and bandwidth given.

| Number | Predicted | Measured |
|---|---|---|
| dip | 0.011 V | 0.060 V |
| overshoot | 0.007 V | 0.150 V |

The predictions were committed before the plot was opened. No input explains
the miss: the plot's edge (7 us) is slower than the one assumed, which makes the
model's dip smaller still, and the capacitors' ESR times the whole step is only
0.0225 V. The real numbers are needles 3 to 5 us long at the edge. They could be
inductance the model does not have, a faster edge the averaged picture hides, or
probe pickup; the picture cannot tell. So nothing was fitted, and an LDO's load
step can fail a board and never pass one.

## LDO load step on five small parts: a speed read off the sheet does not carry over

A report assumes a loop speed (`ugf`) of 300 kHz for every LDO: few sheets print a loop plot (the next section tries those that do). Can
it be read off a load-step plot in the sheet instead? The rule was written first, in
`cases/tps7a20-ds.yaml`: read one plot per chip, set the speed from it, predict the chip's other
plots, and use such a speed in a report only if two thirds of the numbers come within 30 %, more do
than at 300 kHz, and none is predicted at under 60 % of the real one. The predictions were committed
at 300 kHz (d73c9222) and with the sheet's speed (097022ed) before those plots were opened. One
agent did both the predicting and the reading. Way a takes one speed from the read-first plot's dip and
overshoot together. Way b, added after the read-first plots and before the others, takes one for dips and one for
overshoots.

Dip, overshoot in mV:

| Chip | Load step | Measured | At 300 kHz | Way a | Way b |
|---|---|---|---|---|---|
| TPS7A20 | 1 to 300 mA, 200 ns | 79, 20 | 156, 157 | 23.1, 23.3 | 46.3, 12.4 |
| TPS7A20 | 0 to 300 mA, 1 us | 169, none | 163, 145 | 17.4, 6.21 | 42.4, -0.933 |
| TPS7A20 | 0 to 300 mA, 200 ns | 168, 9.8 | 167, 150 | 25.6, 13.6 | 50, 4.96 |
| TPS7A94 | 1.2 V, 0.1 to 1 A | 14.1, 13.1 | 44.4, 44.4 | 17.7, 17.7 | 18.9, 16.6 |
| TPS7A94 | 3.3 V, 0.1 to 0.5 A | 8.8, 7.4 | 23.6, 23.6 | 9.8, 9.8 | 10.4, 9.23 |
| TPS7A94 | 3.3 V, 0.1 to 1 A | 16.2, 13.3 | 52.3, 52.3 | 20.9, 20.9 | 22.3, 19.6 |
| TPS7A94 | 5.2 V, 0.1 to 0.5 A | 9, 6.8 | 29.7, 29.7 | 12.4, 12.4 | 13.2, 11.7 |
| TPS7A94 | 5.2 V, 0.1 to 1 A | 15.9, 13.1 | 65.9, 65.9 | 26.4, 26.4 | 28.1, 24.7 |
| LP2985 | 150 mA, 10 nF bypass | 128, 57 | 16.9, 17 | 95.2, 95.9 | 117, 78.8 |
| LP2985 | 150 mA, no bypass | 128, 55 | 16.9, 17 | 95.2, 95.9 | 117, 78.8 |
| LP5907 | 0 to 250 mA | 48, under 6 | 140, 126 | 106, 95.4 | 106, 95.4 |
| TLV755P | 1 to 500 mA | 31, 72 | 262, 264 | 37, 37.2 | 28.4, 48.6 |

| | within 30 % | under 60 % of the real one |
|---|---|---|
| at 300 kHz | 2 of 22 | 4 |
| way a | 7 of 22 | 4 |
| way b | 6 of 22 | 4 |

Both ways fail: 15 of 22 were needed and none too shallow. (Two overshoots have no number to divide by. Counting
them as right for either way changes nothing.) So a report keeps 300 kHz and says it is assumed. The two hits at
300 kHz are luck: the same setting is 4 times too deep on the TPS7A20 plot that was read first.

Why one speed can't do it: the TPS7A20's own dip is 39 mV from 1 mA with a 1 us edge, 79 mV with a
200 ns edge, and 169 mV from no load at all, while its overshoot stays at 20 mV or less. The
block's loop is linear, so it gives nearly the same dip for all of them. A speed read off the
mildest plot then hides the worst one, on the unsafe side.

For a design: look up the load-step plot in the sheet whose starting load and edge are the closest to the
board's. A step that starts from no load can dip 2 to 4 times deeper than one from 1 mA.

A `sim_blocks.py` report now does the first half of that. For eleven LDOs, from
`reference/ldo_load_step.yaml`, it says beside its own number the worst dip and overshoot the sheet
shows, with the load, edge and capacitor. The words change no number and no verdict. The worst
can be far from the first: the TLV767 (3.3 V, 1 uF) dips 150 mV for 0 to 100 mA and about 375 mV for 1 mA to
1 A at 0.5 A/us. For edges faster than that its sheet asks for 2.2 uF or more.

## LDO loop speed from the sheet's own loop plot: that fails too

Five of the regulators here have a sheet that draws gain against frequency. Does the frequency where
that gain crosses 0 dB give the load step? The rule was committed first (03214571, in
`cases/tps7h1111-ds.yaml`): take the plot with the nearest output capacitor, then the nearest output
voltage and load, and use the speed as read. A report could take such a speed if, of eight new numbers,
two thirds came within 30 %, more than at 300 kHz, and none was predicted at under 60 % of the real one.
The predictions were committed (34ea4497) before the load-step plots were opened. A second agent, who had not seen
the rule or the predictions, then read the plots.

Both new parts have tantalum output capacitors: two of 100 uF, 45 mohm on the TPS7H1111, and one of 47 uF,
65 mohm on the TPS7H1121. In mV:

| Chip, load step | Edge, A/us | Measured | Sheet's speed | At 300 kHz |
|---|---|---|---|---|
| TPS7H1111 (530 kHz), 1 mA to 1.5 A | 10.1 | 63 | 27.1 | 29.9 |
| back | 13.1 | 54.5 | 28.4 | 30.7 |
| 1 mA to 1.5 A | 0.9 | 6.9 | 7.6 | 12.9 |
| back | 1.0 | 4.0 | 8.3 | 13.8 |
| 0.5 to 1.5 A | 8.5 | 37 | 18.9 | 20.4 |
| back | 8.1 | 35.5 | 18.7 | 20.3 |
| TPS7H1121 (230 kHz), 0 to 2 A | 1 | 32.5 to 50 | 61.4 | 49.3 |
| back | 1 | 16 to 36 | 56.4 | 46.4 |

| | within 30 % | under 60 % of the real one |
|---|---|---|
| sheet's speed | 1 of 8 | 4 |
| at 300 kHz | 0 of 8 | 4 |

The rule fails, so a report keeps 300 kHz and says it is assumed. The TPS7H1121's output was still moving at the
plot's right edge. The table of numbers takes the low end; at the high end its dip would be inside, and
2 of 8 is no pass either.

Two things other than the loop decide these steps:

- Fast edges, 8 to 13 A/us: a needle under 0.1 us wide. Its height over the drawn edge is 4.4 to 5.7 nH on all
  four, so it is most likely the inductance of the capacitors, the board and the probe. The block has none.
  That was worked out after reading, and no fix has been made from it.
- Slow edges, 1 A/us: the block is too deep on all four, on one by only 11 %, most likely because the ESR given is the capacitor's limit
  and not its real value. With 30 mohm in place of 65 the TPS7H1121 comes to 38 and 30 mV. On the TPS7H1111 10
  mohm in place of 22.5 brings the overshoot to 4.6 mV but takes the dip to 4.3, so it isn't the whole story.

The ISL75051A and ISL75052 now take their sheets' speeds as well (186 kHz, and 102 and 195 kHz). Their load
steps were known by then, so that is no test. It brought three more of their eight numbers inside, and one that was
10 % under is now 22 % over. The ISL75055 already had its own speed and misses by 5 and 21 times.

For a design with a tantalum or polymer capacitor and a load that steps in under a microsecond: allow for the ESR
times the step, plus about 5 mV for each A/us of the load's edge (the figure from this one board), then measure it.
With ceramics it is less: see "The needle on a fast load step".

## LDO load step: a gate that moves at a limited speed

The block's loop is linear, so it gives nearly the same dip from no load as from 1 mA, while real small
regulators dip 2 to 4 times deeper from no load. A trial beside the block, `eng/sim/ldo_gate.py`, gives the pass
transistor a gate that has to be moved: at one speed when the output is low, at another when it is high, and from
no load only after the output has fallen by a set amount. Those three numbers come from two load-step plots of the chip's own
sheet, one from a light load and one from none. The rule, the three chips and the bar (two thirds
within 30 %, more than at 300 kHz, none under 60 % of the real one) were committed first (7d0667d8), then the
predictions (1fc92fb5). Then a second agent, told neither, read the plots.

Dip, overshoot in mV. 1 us edges, or 50 to 200 mA/us, and 1 uF unless it says otherwise:

| Chip | Load step | Measured | At 300 kHz | Gate rule |
|---|---|---|---|---|
| TPS7A02 | 1 to 50 mA | seen, 42 | seen, 24.2 | seen, 38.9 |
| TPS7A02 | 1 to 200 mA | 125, 90 | 98.3, 98.8 | 182, 98.2 |
| TPS7A02 | 0 to 50 mA | 169, 49 | 34.3, 22.1 | 155, 40.3 |
| TPS7A02 | 0 to 200 mA | 215, 85 | 108, 96.8 | 265, 99.2 |
| TPS7A05 | 0 to 100 mA, 3.3 mA/us | 376, 92 | 11.1, 9.24 | 356, 44.3 |
| TPS7A05 | 0 to 200 mA, 6.6 mA/us | 449, 222 | 19.5, 19 | 415, 66.3 |
| TPS7A05 | 0 to 50 mA | 288, 70 | 34.3, 22.1 | 363, 97.2 |
| TPS7A05 | 0 to 150 mA | 652, 276 | 83.6, 71.9 | 583, 202 |
| TPS7A05 | 0 to 200 mA | 794, 407 | 108, 96.8 | 676, 244 |
| TPS7A05 | 1 to 50 mA | 182, 89 | 24.2, 24.2 | 189, 94 |
| TPS7A05 | 1 to 150 mA | 454, 290 | 73.6, 74 | 415, 200 |
| TPS7A05 | 1 to 200 mA | 582, 418 | 98.3, 98.9 | 505, 242 |
| TPS7A05 | 3 uA to 3 mA, 10 uF | 27, 16 | 1, -3.77 | 9.71, 4.49 |
| TPS7A21 | 1 to 500 mA, 200 ns | 214, 34 | 262, 264 | 110, 29.8 |

| | within 30 % | under 60 % of the real one |
|---|---|---|
| at 300 kHz | 4 of 27 | 22 |
| gate rule | 17 of 27 | 7 |

It fails: 18 were needed, and none too shallow. So no report uses it, and a report keeps 300 kHz and never passes an LDO's
step. The TPS7A02's dip from 1 to 50 mA isn't counted, because its front page prints it. The TPS7A21's last two plots are one
trace under two captions, and so are the two the rule was set from, so that pair counts once and the chip
says nothing about a start from no load.

Where it goes wrong, looked at afterwards, so none of this is tested:

- Dips: 10 of 13 inside, all seven from no load among them. One that is too shallow is the TPS7A21's with a 200 ns edge. The real dip
  grows 3 times from the 1 us edge (72 to 214 mV), the rule's 1.5 times.
- Overshoots: 7 of 14 inside. The TPS7A05's grow faster with the load than the rule's do: 70 to 407 mV for 50 to
  200 mA, where the rule goes from 97 to 244.
- On the two slow-edge plots the load falls 3 times faster than the caption says. With the edge as drawn, one of those
  two overshoots comes inside (79 against 92 mV) and the other still doesn't (110 against 222).
- The 3 mA step is drawn as 1.3 mA, and the rule still gives a third of it.

For a design nothing changes: take the load-step plot in the sheet that is closest in starting load, edge and
capacitor, and measure. A report now quotes these three sheets too. The TPS7A05 is the one to watch: at 1 uF it dips 0.8 V
for 0 to 200 mA.

## The needle on a fast load step: the capacitors' inductance by package fails too

The TPS7H1111 above showed a needle the block doesn't have. Can the block get it from the capacitors alone? The
rule was committed first (b472a957 and 07623d5d, in `needle_l.py`): each output capacitor has its body's inductance by
package plus 1 nH for a via, in parallel by count, as in `ripple_l.py`. Nothing in it comes from a plot of a load step. It was
to go into the block if two thirds of the new numbers came within 30 % with it, and more than without it. The
predictions were committed next (2386d3bf). A second agent, who had seen neither, then read eight plots
on six new parts, every one with an edge over 5 A/us in its caption. In mV:

| Chip, load step | Output capacitors | Edge, A/us | Rule's inductance | Measured, dip and overshoot | Without | With the rule |
|---|---|---|---|---|---|---|
| LT3070, 0.5 to 5 A | 10 + 4.7 + 2.2 uF | 45 | 0.5 nH | 62, 66 | 38, 38 | 38, 38 |
| LT3070, 0.5 to 5 A | 117 uF | 45 | 1.9 and 0.5 nH | 28.5, 24.5 | 12, 12 | 18, 18 (the overshoot inside) |
| LT3073, 0.3 to 3 A | 22 uF | 27 | 1.6 nH | 34, 20.5 | 61, 61 | 62, 62 |
| LT3073, 0.3 to 3 A | 10 uF | 27 | 1.6 nH | 50.5, 26.5 | 135, 135 | 136, 136 |
| LT3078, 0.5 to 5 A | 22 uF | 45 | 1.6 nH | 55.7, 26.7 | 104, 104 | 105, 105 |
| TPS7A57, 0.1 to 5 A | 22 uF | 10 | 1.9 nH | 14.6, 17.3 | 117, 117 | 118, 120 |
| LTC3307A buck, 0.05 to 2.25 A | 2 x 15 uF | 10 | 0.8 nH | 50.4, 54 | 43, 44 (inside) | 42, 42 (inside) |
| LTC3308A buck, 0.05 to 3 A | 2 x 22 uF | 10 | 0.8 nH | 51.6, 55.6 | 40, 41 (inside) | 40, 40 (inside) |

| | within 30 % |
|---|---|
| without | 4 of 16 |
| with the rule | 5 of 16 |
| needed | 11 of 16 |

**The rule fails and stays out.** The block keeps `esl` and `esl_fast` as a trial, off, and no report sets them. On the
TPS7H1111 itself, where the needle was known, the rule gives 2.0 nH where the plots show 4.4 to 5.7.

What the plots say beyond that:

- **It was a weak test of the inductance.** The rule moved only the two numbers with 117 uF by more than 5 %. On the other
  14 the block's own loop dips deeper, a little later, than the edge does. That was written into `needle_l.py` with
  the predictions, before the reading.
- **The loop's speed is the bigger miss.** At the assumed 300 kHz the LT3073, LT3078 and TPS7A57 come out 1.8 to 8 times
  too deep. Afterwards, so no test: at 1 MHz the LT3073 and LT3078 would give 18 to 38 mV, and the TPS7A57 needs about 3 MHz. No
  one speed fits them all, and their sheets give none.
- **The LT3070 goes the other way.** Its sheet says about 1 MHz. Its real spikes are 1.6 to 2.4 times the block's, and ring.
- **With ceramics the needle is smaller than on the TPS7H1111.** On the LT3070, LT3078 and TPS7A57 the whole dip or overshoot, loop, ESR
  and all, over the caption's edge is 0.5 to 1.7 nH. So the inductance there can't be more than that.
  The LT3073 is left out: its load is drawn at 0.3 us, not the caption's 100 ns.
- **The two bucks are inside without the rule,** 15 to 27 % too shallow, with a loop the bench designed at fsw/10.

Left out: the LT3071 (its plots are the LT3070's), the TPS7A4501-SP (no capacitors in the caption), and the LTC3311 and LTC3311S,
whose caption prints the answer, so it was read before the prediction. The capacitors' sizes are stated only
for the TPS7A57 (its evaluation board's) and as "0603 or 0805" for the LT3070 and the bucks; the rest are the rule's own default.

For a design with ceramics and an edge over 5 A/us: allow 2 mV for each A/us of the load's edge. That is the most any of
the three LDOs above showed in all, rounded up. Then look at the sheet's load-step plot and measure.

## Two fast bucks: a speed read off the sheet doesn't carry over there either

The TPS563201 and the SY8089A1 are on our own boards, and the block has their load steps 3 to 9 times
too deep. Can one plot in the sheet set the speed? The rule was written first, in
`cases/tps563201-pmp21065.yaml`. The plot already read sets the crossover, as a fraction of fsw
(a report assumes fsw/10). That predicts a circuit nobody here had seen a plot of. A report may use it
only if three of the four dips and overshoots come within 30 %, more do than at fsw/10, and none is
predicted at under 60 % of the real one. The predictions were committed (a02c3d2c) before the plots
were opened (read in f76297e4). One agent did both. Way a takes one speed from the dip and the overshoot
together, way b one from each.

The TPS563201's second circuit is TI's PMP21065 board at 5 V. **We found no second load-step
plot of the SY8089A1.** The SY20149 stands in for it: a sister chip from the same maker, at 1 MHz
instead of 1.5.

Dip, overshoot in mV, each at the predicted edge nearest the plot's own:

| Chip | Load step | Measured | At fsw/10 | Way a | Way b |
|---|---|---|---|---|---|
| TPS563201 | 5 V, 0 to 1.055 A, 0.025 A/us | under 10, 87 | 114, 114 | 12.5, 10.0 | 12.5, 11.4 |
| SY20149 | 1.8 V, 0.2 to 2 A, 0.2 A/us (edge not shown) | 78, 113 | 58, 58 | 32, 32 | 30, 34 |

| | within 30 % | under 60 % of the real one |
|---|---|---|
| at fsw/10 | 1 of 4 | 1 |
| way a | 0 of 4 | 3 |
| way b | 0 of 4 | 3 |

Both ways fail, on the unsafe side. (The TPS563201's dip has no number to divide by. Counting it as right for
either way changes nothing.) So a report goes on assuming fsw/10.

- **From no load the TPS563201 doesn't dip, it shifts.** With no load it skips pulses and holds its 5 V
  about 87 mV higher. When the load comes the output falls to its loaded level and stays there. When the
  load goes it climbs back. The block has no such state, so no loop speed gives this.
- **The SY20149 is slower than the speed read off its sister.** The real step is 2.4 to 3.5 times
  what that speed gives. Part of it is likely the capacitor: the ripple on the same sheet fits one
  22 uF, not the two in its drawing. With one, that speed gives 64 mV, still too shallow.
- The SY8089A1's own two plots don't agree on a speed either: one asks for 0.16 of fsw, the other for 0.28.

For these two chips a report now says what their sheets measured, from
`reference/buck_load_step.yaml`: the worst dip and overshoot, with the load, edge, capacitor and
inductor. For the SY8089A1 it stands beside the bench's number. For the TPS563201, which gets no
number, it stands under `not_checked`: 11 mV for 0.75 to 2.25 A at 0.13 A/us, 1.05 V out. That is a
slow edge and a low voltage, so measure the step on a board that has neither.

The TPS564201 is a D-CAP2 chip too, so it gets no number either. Under `not_checked` the report quotes
its sheet: 9.3 mV of dip for 0.1 to 2 A and 7.1 mV of overshoot for 2 to 4 A, at 0.09 A/us, 1.05 V out,
44 uF and 2.2 uH. The TPS562200, TPS563200 and TPS563208 get no number and no quote.

## A D-CAP2 buck: its loop fits, its load step does not pass

A D-CAP2 chip has no error amplifier and no clock. It compares the feedback pin with a ramp it makes
from its own switch node, and fires a fixed on-time. `blocks/regulator.py` has an averaged loop for that,
for the TPS563201 alone. **It is a trial: it failed two blind tests, so no report may use it.** It runs only
when a spec says `dcap2: true` or gives the loop's constants itself.

TI's note SLVAE93 measured one TPS563201 board, 12 V to 5 V, with six different output capacitors: first
the loop, then a load step of 1 to 3 A. The four constants (gain 27.7, zero 2.61 us, integrator
6.72 kHz, off time 220 ns) come from the six loop plots and the data sheet. The rule was written before
a load-step figure was opened: a report may use the loop if 9 of the 12 dips and overshoots are within
30 % and none is predicted at under 60 % of the real one. The predictions were committed (4fde2c26)
before the readings (c17ee4f5), and a second agent that wasn't told them read the figures.

| Output capacitor | Dip: predicted, measured | Overshoot: predicted, measured |
|---|---|---|
| 4.7 uF, 1.9 ohm | 111, 110 mV | 111, 67 mV |
| 5.2 uF ceramic | 128, 65 mV | 128, 41 mV |
| 38 uF ceramic | 127, 83 mV | 127, 45 mV |
| 47 uF, 0.9 ohm | 109, 76 mV | 109, 41 mV |
| 100 uF, 25 mohm | 83, 56 mV | 83, 30 mV |
| 100 uF, 220 mohm | 102, 70 mV | 102, 44 mV |

**1 of 12 is inside, so the rule says no.** All twelve err on the deep side.

What we found afterwards, which changes no score:

- **The load's edge is most of it.** The note says 0.25 A/us. On its own figures the current rises at
  about 0.145 A/us and falls at about 0.073. With those edges 8 of the 12 are inside, still one short of
  the rule. The one hit goes: at 4.7 uF the dip comes out 39 % too shallow and the overshoot 46 %. That
  is the unsafe side, and the overshoot is under the 60 % line.
- **The board also droops.** It settles about 40 mV lower at 3 A than at 1 A. The loop's integrator takes
  that out, so the block has none of it. Counted from the level before the step in place of the one it
  settles at, 9 of the 12 would be inside. That doesn't count as a pass: the rows were defined before the
  reading, and this way a load edge that is too fast hides a droop that is missing.
- The loop itself is up to about 5 dB off its own six plots, worst on the 5.2 uF ceramic, where the
  crossover comes out near 100 kHz and the plot has 172.

The peak current block, on the same six, gives dips from 4 % to 650 % too deep.

The two older TPS563201 cases now run the D-CAP2 loop, and their blind values stay as they were:

| Load step | Measured | Peak current block | D-CAP2 loop | the same, with the plot's own edge |
|---|---|---|---|---|
| data sheet, 1.05 V, dip | 11 mV | 105 | 36 | 12 |
| data sheet, 1.05 V, overshoot | 14 mV | 105 | 43 | 12 |
| PMP21065, 5 V from no load, overshoot | 87 mV | 261 | 156 | 12 |

The PMP21065's 87 mV is the shift out of pulse skipping ("Two fast bucks"), which this loop doesn't have
either.

The SY8089A1 stays on the peak current block, because it isn't a D-CAP2 chip. Silergy's
[product page](https://www.silergy.com/productsview/SY20149A1AAC) (the page names both numbers) gives its
control mode as "COT OFF+Ipeak". We read that as peak current with a constant off time. As a what-if,
run before we had opened that page, we gave it the TPS563201's constants, scaled by the switching frequency:

| SY8089A1 | Measured | Peak current block, now | D-CAP2 loop, as a what-if |
|---|---|---|---|
| 0.2 to 2 A, dip | 64 mV | 203 | 88 |
| 0.2 to 2 A, overshoot | 73 mV | 203 | 88 |
| 0 to 1 A, dip | 24 mV | 116 | 54 |
| 0 to 1 A, overshoot | 26 mV | 120 | 55 |

Closer on all four, but it is the wrong kind of loop with another chip's constants, so it says only that
the real loop is faster than fsw/10.

Not covered: pulse skipping at light load, and any other chip or board. The gain is taken as the same at
every output voltage, while TI's note on the TPS54325 (SLVA546) has it rise from 65 at 1.05 V to 114 at
5 V.

### The second blind test: the TPS564201

The first test lacked two things: the board's droop and the load's real edge. So the loop got both, and
then a chip nobody here had seen a plot of. The block takes the droop as `droop`, in V/A. The board is the
reference design in the TPS564201's data sheet (SLVSDJ7B): 12 V to 1.05 V, 2 x 22 uF, 2.2 uH, three load
steps. The rule is in `cases/tps564201-ds.yaml`. It is the first test's, for six numbers: 5 within 30 %,
none predicted at under 60 % of the real one. It was committed (2a657fea) before anyone here opened a figure
of the sheet.

One agent read the current's edges (0.080 to 0.092 A/us) and the droop (1.8 mV/A), and said nothing about
the output voltage. The predictions went to GitHub next (f3dc5abf). Then a second agent, not told them, read
the output (80437a27).

| Load step | Dip: predicted, measured | Overshoot: predicted, measured |
|---|---|---|
| 0.1 to 2 A | 7.6, 9.3 mV | 6.1, 3.5 mV |
| 1 to 3 A | 7.0, 2.5 mV | 6.4, 2.8 mV |
| 2 to 4 A | 7.1, 5.3 mV | 7.1, 7.1 mV |

**2 of 6 are inside, so the rule says no again: a report may not use this loop.** Only one number is
too small, the first dip, and it is 81 % of the real one. All the numbers are a few millivolts, and the
readings are good to 0.3 to 1.5 mV.

What we ran afterwards, which changes no score:

| What the loop is given | Dips, mV | Overshoots, mV |
|---|---|---|
| the prediction | 7.6, 7.0, 7.1 | 6.1, 6.4, 7.1 |
| no droop | 9.7, 9.5, 9.6 | 8.5, 8.9, 9.6 |
| the default edge, 1 A/us | 45, 47, 47 | 65, 68, 66 |
| twice the gain | 3.3, 3.1, 3.1 | 2.7, 2.8, 3.1 |
| the peak current block instead | 90, 92, 92 | 85, 89, 92 |
| measured | 9.3, 2.5, 5.3 | 3.5, 2.8, 7.1 |

- **The edge is the big correction**, six to eleven times. With the default edge the loop is far too deep.
- **The droop takes off about 2.5 mV.** On the first test's six capacitors, with the plot's edges, it leaves
  8 of the 12 inside, the same as without it.
- **No single gain fits.** The loop gives nearly the same dip for all three steps, and the board gives 9.3,
  2.5 and 5.3 mV. Twice the gain fits the middle step and makes the other two dips far too shallow.
- The middle figure's printed scale, 10 mV/div, may be wrong. Its ripple fits the sheet's ripple plot only at
  20, and its droop fits the load regulation plot only at 10. At 20 it would read 5.0 and 5.6 mV, and the
  score would be 3 of 6, still a fail. We kept the printed scale.
- In the 0.1 A step the chip skips pulses at the light end, and this loop doesn't.

What was assumed: this chip has the TPS563201's loop constants (its sheet has no loop plot), the inductor is
10 mohm, and the plots were taken at 12 V in and 1.05 V out, which the figures don't say.

Steps this slow, on an output this low, can't show whether the loop is right on a hard step. A next test
needs a D-CAP2 board with a load edge near 1 A/us or faster, dips well above the ripple, and its own loop
plot to take the constants from. Until one passes, measure the step.

## Five new bucks: does today's engine still guess better than it did?

The blind score above adds up guesses made by every earlier state of this engine, so it can't
show whether the engine got better. Here are five TI peak-current boards it has never been
compared with: TPS54821, TPS54519, TPS54240, TPS54060 and TPS54020. Each gets the same seven
numbers: crossover, phase margin, gain margin, dip and overshoot of a load step, start-up and
ripple. That is 35 numbers.

Written before anybody here had read a plot or a result of these boards:

- The boards were picked by chip name, from those earlier sections left out because their
  capacitors were in the table, plus others in the same families. The TPS54341 was picked too
  and dropped: its guide prints the results beside the schematic, and the author saw them.
- Every input follows the cases already here. No chip gets a slope ramp, as no model of theirs
  was opened: they run on the assumed sampling Q of 0.45, like any new chip.
- A helper read the test conditions first and was told to report no result. The plots are read
  by another one that isn't told the predictions. A plot that can't be read leaves its number
  out, and this section says so.
- The result is how many of the numbers are inside `allowed.yaml`, by kind, beside the share
  the same kinds had when predicted blind before. Nothing is changed in the engine on the way.

**20 of the 34 numbers read were inside, 59 %.** The TPS54020's gain margin lies off the edge of its
plot, so it is left out. The predictions are in commit 191c0ed8 of
PR 2567, older than the readings.

| Kind | These five boards | Blind before: TI peak-current buck boards | Blind before: every case |
|---|---|---|---|
| crossover | 1 of 5 | 3 of 13 | 5 of 23 |
| phase margin | 4 of 5 | 6 of 13 | 9 of 23 |
| gain margin | 3 of 4 | 5 of 7 | 9 of 15 |
| load step, dip and overshoot | 6 of 10 | 8 of 10 | 31 of 105 |
| start-up | 5 of 5 | 3 of 3 | 22 of 25 |
| ripple | 1 of 5 | 3 of 5 | 11 of 20 |
| together | 20 of 34, 59 % | 28 of 51, 55 % | 87 of 211, 41 % |

**This does not show a better engine.** Against every older case it looks like 59 % over 41 %, but most
of those are LDOs, boosts and fast bucks. Against the same sort of board it is 59 % over 55 %, and five
boards can't tell those two apart. Phase margin is the one kind that looks better.

What the misses say:

- Crossover is still the weak one, and it misses both ways. The TPS54020 crosses over 1.7 times
  higher than predicted, and its dip is shallower by about as much. The TPS54240 and TPS54060, with
  one 47 uF capacitor each, cross over lower. Leaving out the capacitors' small-ripple loss puts
  those two inside (55 and 14.0 kHz), but takes the TPS54240's gain margin outside and the TPS54020
  farther off (13.6 kHz). So it stays as it is: one rule for the capacitors does not fix all five.
- The TPS54519 reads as if its 220 pF feed-forward capacitor were not there. With it the block says
  178 kHz; without it 80; the board 73. It is there, and the slope ramp was wrong ("A buck with a
  feed-forward capacitor").
- On the TPS54821 both feed-forward predictions are wrong somewhere, but the crossover (58 kHz
  without, 145 with, 59 read) says it isn't fitted, as its parts list has it. With the chip's own
  ramp that is open again (51 without, 93 with).
- A slow, rounded load edge can be entered as the straight one of the same 10 to 90 % time. On the
  TPS54240 and TPS54060 that gave 47 and 21 mV, and the boards read 48 and 21. Entering the
  steeper start of the edge would have given 64 and 43.

## A buck with a feed-forward capacitor

The TPS54519 read as if the capacitor across its upper divider resistor (`cff`) were not there.
Fitting its measured curve says it is. With the capacitor at its full 220 pF the block's loop
lies within 1 dB and 5 deg of the plot, if the chip's slope ramp is 16 to 23 A of switch current per cycle.
Without the capacitor the best fit is 1.4 dB and 8 deg. The block had assumed 2.3 A, as it does for
any chip it has no ramp for. TI's average model of this chip states 9, and nobody had put it in
`RAMP_A`. So the block was missing the ramp, or most of it. 9 A is only part of what the
fit asks for, and the crossover stays about 40 % too high with it.

**The rule, committed before two more boards were predicted or any plot of theirs was opened:**

- Four chips go into `RAMP_A`, each with the ramp its TI average model states, in A of switch current
  per cycle: 9 for the [TPS54519](https://www.ti.com/lit/zip/slvm377) and the
  [TPS54478](https://www.ti.com/lit/zip/slvm279), 8 for the [TPS54821](https://www.ti.com/lit/zip/slvm427).
  The [TPS54678](https://www.ti.com/lit/zip/slvm610)'s model has its ramp at 0, though the data sheet
  (7.3.2) says the chip adds one. That counts as no source, and it gets 8.56, the ramp of the TPS54618,
  its 6 A relative. They stay whatever the two boards say.
- The boards are the TPS54478EVM-037 (SLVU470) and the TPS54678EVM-155 (SLVU747). Both fit the capacitor
  by schematic and by parts list. Each is predicted with it and without it, and the prediction with
  it is the one that counts. No other number in the engine is touched.
- Another agent reads the plots. It isn't told the predictions or this rule.
- A loop is inside when crossover, phase margin and gain margin all are (`allowed.yaml`). Where the
  block finds no gain margin, as on the TPS54821 with its capacitor, the other two decide. The count is out
  of four: these two blind, the TPS54519 and the TPS54821 with its capacitor looked at again
  with their own ramps.
- A report judges a loop by its phase margin. So a pass on a board with such a capacitor may be relied on
  if both blind boards are inside and the real phase margin is nowhere more than 10 deg under the predicted one on
  all four. Otherwise `sim_blocks.py` says that the loop is not to be relied on, and the count.

**None of the four loops with a capacitor came inside.** Predicted / measured:

| Board | Crossover, kHz | Phase margin, deg | Gain margin, dB | Crossover without the capacitor |
|---|---|---|---|---|
| TPS54478, blind | 76.9 / 79.5 | 53.0 / 64.4, outside | 19.2 / 19.6 | 52.3 |
| TPS54678, blind | 56.6 / 52.7 | 52.0 / 74.8, outside | 13.2 / off the plot | 47.4 |
| TPS54519 | 103.2 / 72.9, outside | 49.8 / 54.1 | 16.3 / 20.3, outside by 0.04 | 63.6 |
| TPS54821, with its capacitor | 92.8 / 58.9, outside | 62.3 / 73.6, outside | none / 17.4 | 50.5 |

**One line of the rule is wrong.** TI's average model of the TPS54678 does state a ramp: 9.08 A a cycle,
written into the block itself. The author had read `SE=0` where the block is called, and the block
never uses `SE`. It was found after the readings. `RAMP_A` has 9.08 now, and the blind numbers stay as they were
predicted. With 9.08 the board gives 55.5 kHz, 51.4 deg and 13.4 dB, so the count is the same.

The rule is in commit 2f917e7a and the predictions in 46b05111, both pushed before the reader
opened a plot. What it says:

- So `sim_blocks.py` neither passes nor fails such a loop. It gives the number and says this.
- The real phase margin was higher on all four, by 4 to 23 deg. The error was on the safe side.
- The chip's own ramp helped. With the assumed one the TPS54478 would have been at 155 kHz and the
  TPS54678 at 70, outside both times. Now they are 3 % low and 7 % high.
- On the two blind boards the capacitor works as the block has it. Without it the crossover would be
  34 % and 10 % low, and the phase margin 28 and 34 deg low.
- The dip of a load step came within 5 % on all three boards that have one: 48 / 50, 54 / 56 and
  122 / 119 mV. Only the TPS54478's was blind.
- The TPS54478's ripple isn't counted: its picture shows the switch node swinging 5 V, and the
  text says 3.3 V in.
- Whether the TPS54821's capacitor is fitted is still open. The dip fits with it and the crossover fits
  without it.
- Looked at afterwards, and nothing in the engine took it: part of the missing phase is a pole the block puts at
  half the switching frequency when nobody states the error amplifier's own capacitance. TI's
  average models state it. With the TPS54678's 1.3 pF, 51 deg becomes 63.

## The error amplifier's own capacitance, from TI's average models

Without `chf` the block puts a pole at half the switching frequency, for whatever sits from COMP to
ground. For the chips in `RAMP_A` that is a guess: TI's average model of each states a
capacitor there. On the four loops with a feed-forward capacitor the real phase margin was 4 to 23 deg
above the block's, and this pole is one suspect.

**The rule, committed before any loop was run with it, and before two new boards were picked:**

- `c_ea` is the capacitor from COMP to ground in the average model that the chip's ramp in `RAMP_A`
  came from. It takes the place of the pole at half the switching frequency. A capacitor fitted on the
  board is added to it. The model's output resistance stays out.

| Chip | Model | `c_ea`, pF |
|---|---|---|
| TPS54218, TPS54418 | TPS54418 | 0.18 |
| TPS54318 | TPS54318 | 1 |
| TPS54678 | TPS54678 | 1.3 |
| TPS54319 | TPS54319 | 5 |
| TPS54388, TPS57114, TPS54618 | TPS54388-Q1, TPS54618 | 8 |
| TPS54478, TPS54519 | each its own | 10 |
| TPS54620, TPS54622, TPS54623, TPS54821 | TPS54623, TPS54821 | 20.7 |

- The TPS54620, TPS54622 and TPS54623 cases have their 20.7 pF in `chf` already, so nothing changes there.
- The table under this has the phase margin error of every measured board with such a chip, before and
  after. Those plots have all been read, so it decides nothing.
- Two boards decide, whose loop plots neither the author nor any helper of theirs has opened. Each has a chip from
  the table with a `c_ea` that changes the block's pole, and a full parts list. No
  feed-forward capacitor: such a loop isn't relied on. They may be evaluation boards or TI reference designs.
- Added on 2027-01-02, still before any plot was opened: on a board that decides, the two predictions are at
  least 3 deg apart. The first one found, TI's PMP10231 (TPS57114-Q1), crosses 0 dB at 23 kHz and switches at
  1.8 MHz, and there the rule moves the phase margin by 0.4 deg. It can't tell the two apart. It stays in the
  table as one more blind board.
- Both are predicted with the block as it is and with the rule, and that is committed and pushed. Then another
  agent, who isn't told the predictions or this rule, reads the plots.
- It goes into the engine if both phase margins come within 10 deg with the rule, and if their two errors
  added up, signs dropped, are smaller than with the block as it is. Otherwise nothing changes.

**Every measured board with such a chip.** Phase margin in deg, with the error against the plot in brackets.
Gain margin in dB:

| Board | Measured | Block as it is | With the rule | Gain margin: measured, as it is, with the rule |
|---|---|---|---|---|
| TPS54218 | 54.5 | 47.9 (-6.6) | 51.9 (-2.6) | 17.8, 21.6, none |
| TPS54319 | 52.4 | 41.8 (-10.6) | 45.8 (-6.6) | 19.8, 19.6, none |
| TPS54388-Q1 | 41.8 | 47.5 (+5.7) | 43.6 (+1.8) | 15.2, 22.3, 16.7 |
| TPS57114-Q1 | 42.7 | 47.5 (+4.8) | 43.6 (+0.9) | 10.5, 22.3, 16.7 |
| TPS54618 | 58.0 | 65.8 (+7.8) | 68.2 (+10.2) | 19.9, 25.9, 36.6 |
| TPS54620 | 51.6 | 50.0 (-1.6) | the same | 31.0, 26.7, the same |
| TPS54622 | 53.9 | 49.3 (-4.6) | the same | 19.3, 21.7, the same |
| TPS54478, feed-forward capacitor | 64.4 | 53.0 (-11.4) | 53.2 (-11.2) | 19.6, 19.2, 19.4 |
| TPS54519, feed-forward capacitor | 54.1 | 49.8 (-4.3) | 52.1 (-2.0) | 20.3, 16.3, 18.6 |
| TPS54678, feed-forward capacitor | 74.8 | 51.4 (-23.4) | 62.5 (-12.3) | off the plot, 13.4, none |
| TPS54821, no capacitor | 73.6 | 37.9 (-35.7) | 36.4 (-37.2) | 17.4, 17.2, 15.2 |
| TPS54821, with its capacitor | 73.6 | 62.3 (-11.3) | 59.7 (-13.9) | 17.4, none, none |

- The phase margin gets nearer on seven boards and farther on two. It explains
  half of what was missing on the TPS54678 and next to nothing on the TPS54478.
- It costs gain margins. On the TPS54218 and the TPS54319 the block's phase never comes down to zero
  any more, so it gives no gain margin, and the boards have 17.8 and 19.8 dB. The pole at half the switching frequency stood
  in for other lag up there ("The missing lag").

**Not decided yet.** PMP10231 came out at 28.2 kHz and 60.2 deg, where the block had said 23.0 and 67.4 (67.0 with the
rule). Both are inside. Its phase reaches zero at 152 kHz with 25.5 dB left. The block as it is finds no gain margin
there, and with the rule it says 50.5 dB. Two boards that can decide are still to be found, so `RAMP_A`'s chips
keep the pole at half the switching frequency. A board can decide if nothing is fitted from COMP to ground
beside the compensation and it crosses 0 dB at 3 % of its switching frequency or more. The rule is in commit
2bd5e0e1 and PMP10231's prediction in fd8c44f3, both pushed before the reader opened the plot.

## Checking a change

`python -m eng.sim.measured table` reruns every case and prints the tables
below; `--write` puts them here. `eng/tests/test_sim_measured.py` fails when a
number gets further from its measurement than the error recorded in its case.
After a change that brings numbers closer, run
`python -m eng.sim.measured accept ID...` to record the new errors; it refuses
a larger one unless you add `--worse`. A report says the buck,
boost and LDO notes above beside the check, and `sim_blocks.json` lists under
`thin` a buck phase margin or a boost load step that passes without it; the limits
themselves (45 deg, 5 %) are not raised. A boost's phase margin over the floor
and an LDO's load step under its limit go under `reported`, not judged. The default sampling Q of 0.45 is a fit to three of these
bucks, so their phase margins are not a test of it; the tps54340q, tps54361 and
tps54561 are. Never
change `blind` or widen `allowed.yaml`. The plots were read by eye; each
number's reading error is in its case file, with the link to the source.

<!-- table -->
211 of 409 numbers are inside their allowed error now; 178 of the 394 predicted blind were then.

| case | number | measured | blind | error | now | error | allowed | |
|---|---|---|---|---|---|---|---|---|
| ap63200-ds | dip | 0.216 | 0.09833 | -54 % | 0.2357 | +9 % | ±30 % | ok |
| ap63200-ds | ovs | 0.253 | 0.0977 | -61 % | 0.2358 | -7 % | ±30 % | ok |
| ap63200-ds | ripple | 0.006 | 0.004228 | -30 % | 0.004228 | -30 % | ±30 % | ok |
| ap63200-ds | t_ss | 0.00365 | 0.003601 | -1 % | 0.003632 | -0 % | ±25 % | ok |
| ap63356-ds | dip | 0.132 | 0.1093 | -17 % | 0.1798 | +36 % | ±30 % | MISS |
| ap63356-ds | ovs | 0.165 | 0.1094 | -34 % | 0.1798 | +9 % | ±30 % | ok |
| ap63356-ds | ripple | 0.0125 | 0.007647 | -39 % | 0.007647 | -39 % | ±30 % | MISS |
| ap63356-ds | t_ss | 0.00345 | 0.003602 | +4 % | 0.003619 | +5 % | ±25 % | ok |
| cdsot23-can-surge | i_plus | 10.9 | 11.07 | +2 % | 11.07 | +2 % | ±15 % | ok |
| cdsot23-can-surge | i_minus | 10.9 | 11.07 | +2 % | 11.07 | +2 % | ±15 % | ok |
| esd1lin24-esd | v_peak | 164.5 | 111.5 | -32 % | 182.5 | +11 % | ±40 % | ok |
| esd1lin24-esd | v_30ns | 33 | 35.13 | +6 % | 34.77 | +5 % | ±15 % | ok |
| esd321-esd | v_peak | 50.1 | 66.33 | +32 % | 44.75 | -11 % | ±40 % | ok |
| esd321-esd | v_30ns | 6.7 | 5.985 | -11 % | 6.634 | -1 % | ±15 % | ok |
| esd441-esd | v_peak | 176 | 68.24 | -61 % | 34.63 | -80 % | ±40 % | MISS |
| esd441-esd | v_30ns | 9 | 6.985 | -22 % | 7.35 | -18 % | ±15 % | MISS |
| esd5z5-esd | v_peak | 37.6 | 60.49 | +61 % | 55.23 | +47 % | ±40 % | MISS |
| esd5z5-esd | v_30ns | 16.9 | 22.27 | +32 % | 22.3 | +32 % | ±15 % | MISS |
| esdm3551-esd | v_peak | 34.8 | 30.75 | -12 % | 29.48 | -15 % | ±40 % | ok |
| esdm3551-esd | v_30ns | 8.5 | 7.153 | -16 % | 7.31 | -14 % | ±15 % | ok |
| isl6123-seq | gap_5_3v3 | -0.0033 | 0.01253 | +480 % | 0.01253 | +480 % | ±25 % | MISS |
| isl6123-seq | gap_3v3_2v5 | 0.0753 | 0.01495 | -80 % | 0.01495 | -80 % | ±25 % | MISS |
| isl6123-seq | gap_2v5_1v5 | 0.0368 | 0.0578 | +57 % | 0.0578 | +57 % | ±25 % | MISS |
| isl75051a-evm | dip_220u | 0.067 | 0.005647 | -92 % | 0.02866 | -57 % | ±30 % | MISS |
| isl75051a-evm | ovs_220u | 0.045 | 0.00565 | -87 % | 0.02653 | -41 % | ±30 % | MISS |
| isl75051a-evm | dip_47u | 0.087 | 0.02558 | -71 % | 0.06594 | -24 % | ±30 % | ok |
| isl75051a-evm | ovs_47u | 0.065 | 0.02459 | -62 % | 0.06045 | -7 % | ±30 % | ok |
| isl75052-evm | dip_10v | 0.053 | 0.00386 | -93 % | 0.03179 | -40 % | ±30 % | MISS |
| isl75052-evm | ovs_10v | 0.045 | 0.00387 | -91 % | 0.02623 | -42 % | ±30 % | MISS |
| isl75052-evm | dip_4v | 0.0193 | 0.003572 | -81 % | 0.02349 | +22 % | ±30 % | ok |
| isl75052-evm | ovs_4v | 0.0262 | 0.003558 | -86 % | 0.02349 | -10 % | ±30 % | ok |
| isl75055-evm | dip | 0.06 | 0.01149 | -81 % | 0.01149 | -81 % | ±30 % | MISS |
| isl75055-evm | ovs | 0.15 | 0.007186 | -95 % | 0.007186 | -95 % | ±30 % | MISS |
| lm3478-boost | dip | 0.085 | 0.3329 | +292 % | 0.3461 | +307 % | ±30 % | MISS |
| lm3478-boost | ovs | 0.078 | 0.3467 | +344 % | 0.3521 | +351 % | ±30 % | MISS |
| lm3881-seq | gap_1v8_1v35 | 0.0101 | 0.008822 | -13 % | 0.008822 | -13 % | ±25 % | ok |
| lm3881-seq | gap_1v35_3v3 | 0.0102 | 0.008756 | -14 % | 0.008756 | -14 % | ±25 % | ok |
| lm3881-seq | gap_3v3_1v1 | 0.00035 | 0.0001386 | -60 % | 0.0001386 | -60 % | ±25 % | MISS |
| lm5155-evm | fc_6v | 2040 | 2946 | +44 % | 2939 | +44 % | ±25 % | MISS |
| lm5155-evm | pm_6v | 65 | 67.4 | +2.4 | 66.88 | +1.9 | ±10.0 | ok |
| lm5155-evm | gm_6v | 13.4 | 14.44 | +1.0 | 14.91 | +1.5 | ±4.0 | ok |
| lm5155-evm | dip_6v | 0.228 | 0.1985 | -13 % | 0.2068 | -9 % | ±30 % | ok |
| lm5155-evm | ovs_6v | 0.218 | 0.2018 | -7 % | 0.205 | -6 % | ±30 % | ok |
| lm5155-evm | fc_18v | 9720 | 8939 | -8 % | 8884 | -9 % | ±25 % | ok |
| lm5155-evm | pm_18v | 75 | 76.48 | +1.5 | 74.95 | -0.1 | ±10.0 | ok |
| lm5155-evm | gm_18v | 20.4 | 22.12 | +1.7 | 22.48 | +2.1 | ±4.0 | ok |
| lm5155-evm | dip_18v | 0.075 | 0.07142 | -5 % | 0.07531 | +0 % | ±30 % | ok |
| lm5155-evm | ovs_18v | 0.07 | 0.07303 | +4 % | 0.07526 | +8 % | ±30 % | ok |
| lp2985-ds | dip_150m | 0.128 | 0.01691 | -87 % | 0.01687 | -87 % | ±30 % | MISS |
| lp2985-ds | ovs_150m | 0.057 | 0.01702 | -70 % | 0.01697 | -70 % | ±30 % | MISS |
| lp2985-ds | dip_150m_nobyp | 0.128 | 0.01691 | -87 % | 0.01687 | -87 % | ±30 % | MISS |
| lp2985-ds | ovs_150m_nobyp | 0.055 | 0.01702 | -69 % | 0.01697 | -69 % | ±30 % | MISS |
| lp5907-ds | dip | 0.048 | 0.1401 | +192 % | 0.1392 | +190 % | ±30 % | MISS |
| lt3070-ds | dip_17u | 0.062 | 0.03803 | -39 % | 0.03803 | -39 % | ±30 % | MISS |
| lt3070-ds | ovs_17u | 0.066 | 0.03801 | -42 % | 0.03801 | -42 % | ±30 % | MISS |
| lt3070-ds | dip_117u | 0.0285 | 0.01185 | -58 % | 0.01185 | -58 % | ±30 % | MISS |
| lt3070-ds | ovs_117u | 0.0245 | 0.01184 | -52 % | 0.01184 | -52 % | ±30 % | MISS |
| lt3073-ds | dip_22u | 0.034 | 0.06125 | +80 % | 0.06125 | +80 % | ±30 % | MISS |
| lt3073-ds | ovs_22u | 0.0205 | 0.06125 | +199 % | 0.06125 | +199 % | ±30 % | MISS |
| lt3073-ds | dip_10u | 0.0505 | 0.1353 | +168 % | 0.1353 | +168 % | ±30 % | MISS |
| lt3073-ds | ovs_10u | 0.0265 | 0.1353 | +410 % | 0.1353 | +410 % | ±30 % | MISS |
| lt3078-ds | dip | 0.0557 | 0.1042 | +87 % | 0.1042 | +87 % | ±30 % | MISS |
| lt3078-ds | ovs | 0.0267 | 0.1042 | +290 % | 0.1042 | +290 % | ±30 % | MISS |
| ltc3307a-ds | dip | 0.0504 | 0.04277 | -15 % | 0.04277 | -15 % | ±30 % | ok |
| ltc3307a-ds | ovs | 0.054 | 0.04417 | -18 % | 0.04417 | -18 % | ±30 % | ok |
| ltc3308a-ds | dip | 0.0516 | 0.04048 | -22 % | 0.04048 | -22 % | ±30 % | ok |
| ltc3308a-ds | ovs | 0.0556 | 0.04056 | -27 % | 0.04056 | -27 % | ±30 % | ok |
| mic68200-seq | gap_1n | 0.00095 | 0.001134 | +19 % | 0.001134 | +19 % | ±25 % | ok |
| mic68200-seq | gap_2n | 0.00184 | 0.00226 | +23 % | 0.00226 | +23 % | ±25 % | ok |
| opa172-electret | g_1k | -4.49 | -4.432 | +0.1 | -4.432 | +0.1 | ±0.3 | ok |
| opa172-electret | g_20 | -4.94 | -4.812 | +0.1 | -4.812 | +0.1 | ±0.3 | ok |
| opa172-electret | g_20k | -4.6 | -4.48 | +0.1 | -4.48 | +0.1 | ±0.3 | ok |
| opa320-tia | f_hi | 1.59e+06 | 1.443e+06 | -9 % | 1.443e+06 | -9 % | ±10 % | ok |
| opa320-tia | peak | 0.116 | 0 | -0.1 | 0 | -0.1 | ±1.0 | ok |
| opa827-noise-filter | g_1 | 39.85 | 39.97 | +0.1 | 39.97 | +0.1 | ±0.3 | ok |
| opa827-noise-filter | f_lo | 0.1035 | 0.09948 | -4 % | 0.09948 | -4 % | ±10 % | ok |
| opa827-noise-filter | f_hi | 9.7 | 9.96 | +3 % | 9.96 | +3 % | ±10 % | ok |
| opa827-noise-pp | vn_pp | 0.027 | 0.008349 | -69 % | 0.02477 | -8 % | ±20 % | ok |
| pesd5v0s1ua-esd | v_30ns | 6.6 | 10.71 | +62 % | 10.4 | +58 % | ±15 % | MISS |
| plug-0j16 | v_peak | 39.6 | 22.09 | -44 % | 22.09 | -44 % | ±10 % | MISS |
| plug-0j16 | v_peak_c_nom | 39.6 | 30.01 | -24 % | 30.01 | -24 % | ±10 % | MISS |
| plug-0j16 | i_peak | 14.6 | 24.36 | +67 % | 24.36 | +67 % | ±30 % | MISS |
| plug-0j16 | i_mosfet_switch | 7 | 24 | +243 % | 24 | +243 % | ±30 % | MISS |
| plug-adi-aftermarket | v_1u | 40 | 44.94 | +12 % | 44.94 | +12 % | ±10 % | MISS |
| plug-adi-aftermarket | v_1u_c_nom | 40 | 49.74 | +24 % | 49.74 | +24 % | ±10 % | MISS |
| plug-adi-aftermarket | v_10u | 32.1 | 40.79 | +27 % | 40.79 | +27 % | ±10 % | MISS |
| plug-adi-aftermarket | v_10u_c_nom | 32.1 | 52.87 | +65 % | 52.87 | +65 % | ±10 % | MISS |
| plug-an048 | v_peak | 29.2 | 23.44 | -20 % | 23.44 | -20 % | ±10 % | MISS |
| plug-an048 | v_peak_c_nom | 29.2 | 43.51 | +49 % | 43.51 | +49 % | ±10 % | MISS |
| plug-an048 | i_peak | 35.5 | 39.45 | +11 % | 39.45 | +11 % | ±30 % | ok |
| plug-an048 | i_lab_cable | 36.4 | 34.77 | -4 % | 34.77 | -4 % | ±30 % | ok |
| plug-an048 | i_twin | 46 | 37.08 | -19 % | 37.08 | -19 % | ±30 % | ok |
| plug-an048 | i_coax | 63.2 | 64.68 | +2 % | 64.68 | +2 % | ±30 % | ok |
| plug-an048 | i_bulk | 42.2 | 53.27 | +26 % | 53.27 | +26 % | ±30 % | ok |
| plug-an88 | v_10u_1uh | 57.2 |  | no value | 39.98 | -30 % | ±10 % | MISS |
| plug-an88 | v_10u_1uh_c_nom | 57.2 |  | no value | 47.51 | -17 % | ±10 % | MISS |
| plug-an88 | v_22u_1uh | 41 |  | no value | 38.36 | -6 % | ±10 % | ok |
| plug-an88 | v_22u_1uh_c_nom | 41 |  | no value | 50.69 | +24 % | ±10 % | MISS |
| plug-an88 | v_22u_10uh | 41 |  | no value | 44.44 | +8 % | ±10 % | ok |
| plug-an88 | v_22u_10uh_c_nom | 41 |  | no value | 72.2 | +76 % | ±10 % | MISS |
| plug-an88 | v_rc_leg | 30 |  | no value | 31.06 | +4 % | ±10 % | ok |
| plug-an88 | v_rc_leg_c_nom | 30 |  | no value | 34.84 | +16 % | ±10 % | MISS |
| plug-an88 | v_electrolytic | 25 |  | no value | 25.56 | +2 % | ±10 % | ok |
| plug-an88 | v_electrolytic_c_nom | 25 |  | no value | 28.09 | +12 % | ±10 % | MISS |
| plug-and90059 | v_peak | 54 | 53.73 | -1 % | 53.73 | -1 % | ±10 % | ok |
| plug-and90059 | v_peak_c_nom | 54 | 61.52 | +14 % | 61.52 | +14 % | ±10 % | MISS |
| plug-lt1936 | v_ceramic | 50 |  | no value | 35.34 | -29 % | ±10 % | MISS |
| plug-lt1936 | v_ceramic_c_nom | 50 |  | no value | 41.28 | -17 % | ±10 % | MISS |
| plug-lt1936 | v_series_r | 27.2 | 24.61 | -10 % | 24.61 | -10 % | ±10 % | ok |
| plug-lt1936 | v_series_r_c_nom | 27.2 | 24.37 | -10 % | 24.37 | -10 % | ±10 % | MISS |
| plug-lt1936 | i_ceramic | 28.2 | 32.11 | +14 % | 32.11 | +14 % | ±30 % | ok |
| plug-lt1936 | i_series_r | 16.5 | 17.72 | +7 % | 17.72 | +7 % | ±30 % | ok |
| plug-lt3470 | v_ceramic | 36.2 | 37.36 | +3 % | 37.36 | +3 % | ±10 % | ok |
| plug-lt3470 | v_ceramic_c_nom | 36.2 | 41.59 | +15 % | 41.59 | +15 % | ±10 % | MISS |
| plug-lt3470 | i_ceramic | 20.4 | 24.82 | +22 % | 24.82 | +22 % | ±30 % | ok |
| plug-lt3470 | i_series_r | 10.7 | 13.13 | +23 % | 13.13 | +23 % | ±30 % | ok |
| plug-lt3493 | v_ceramic | 46.1 | 37.36 | -19 % | 37.36 | -19 % | ±10 % | MISS |
| plug-lt3493 | v_ceramic_c_nom | 46.1 | 41.59 | -10 % | 41.59 | -10 % | ±10 % | ok |
| plug-lt3493 | i_ceramic | 17.2 | 24.82 | +44 % | 24.82 | +44 % | ±30 % | MISS |
| plug-lt3493 | i_series_r | 11.1 | 13.13 | +18 % | 13.13 | +18 % | ±30 % | ok |
| plug-slly019 | v_50v_part | 56.31 |  | no value | 35.3 | -37 % | ±10 % | MISS |
| plug-slly019 | v_50v_part_c_nom | 56.31 |  | no value | 55.53 | -1 % | ±10 % | ok |
| plug-slly019 | v_better_part | 32.67 | 35.08 | +7 % | 35.08 | +7 % | ±10 % | ok |
| plug-slly019 | v_better_part_c_nom | 32.67 | 36.31 | +11 % | 36.31 | +11 % | ±10 % | MISS |
| pmp10231 | fc | 2.816e+04 | 2.299e+04 | -18 % | 2.299e+04 | -18 % | ±25 % | ok |
| pmp10231 | pm | 60.2 | 67.42 | +7.2 | 67.42 | +7.2 | ±10.0 | ok |
| pmp10231 | gm | 25.5 |  | no value |  | no value | ±4.0 | MISS |
| sm6t36ca-surge | v_1000 | 41.05 | 46.22 | +13 % | 46.22 | +13 % | ±15 % | ok |
| smaj33a-surge | v_8a4 | 42.16 | 50.59 | +20 % | 47.63 | +13 % | ±15 % | ok |
| sy20149-ds | dip | 0.0775 | 0.07532 | -3 % | 0.07917 | +2 % | ±30 % | ok |
| sy20149-ds | ovs | 0.113 | 0.07608 | -33 % | 0.07946 | -30 % | ±30 % | ok |
| sy20149-ds | ripple | 0.0042 | 0.001732 | -59 % | 0.001865 | -56 % | ±30 % | MISS |
| sy20149-ds | t_ss | 0.0008 | 0.00108 | +35 % | 0.00108 | +35 % | ±25 % | MISS |
| sy8089a1-ds | dip | 0.064 | 0.204 | +219 % | 0.2027 | +217 % | ±30 % | MISS |
| sy8089a1-ds | ovs | 0.073 | 0.2046 | +180 % | 0.2025 | +177 % | ±30 % | MISS |
| sy8089a1-ds | dip_1a | 0.024 | 0.1183 | +393 % | 0.1159 | +383 % | ±30 % | MISS |
| sy8089a1-ds | ovs_1a | 0.026 | 0.1201 | +362 % | 0.1197 | +361 % | ±30 % | MISS |
| sy8089a1-ds | ripple | 0.0067 | 0.007173 | +7 % | 0.007644 | +14 % | ±30 % | ok |
| sy8089a1-ds | t_ss | 0.00079 | 0.0009005 | +14 % | 0.0009005 | +14 % | ±25 % | ok |
| tlv755p-ds | dip | 0.031 | 0.2622 | +746 % | 0.2605 | +740 % | ±30 % | MISS |
| tlv755p-ds | ovs | 0.072 | 0.2643 | +267 % | 0.2624 | +264 % | ±30 % | MISS |
| tlv9062-sallen-key | g_100 | 0 | -0.0004547 | -0.0 | -0.0004547 | -0.0 | ±0.3 | ok |
| tlv9062-sallen-key | f_hi | 1086 | 997.7 | -8 % | 997.7 | -8 % | ±10 % | ok |
| tpd1e04u04-esd | v_peak | 45.8 | 66.98 | +46 % | 45.39 | -1 % | ±40 % | ok |
| tpd1e04u04-esd | v_30ns | 7.4 | 7.569 | +2 % | 8.273 | +12 % | ±15 % | ok |
| tpd1e10b06-esd | v_peak | 80.5 | 64.44 | -20 % | 53.26 | -34 % | ±40 % | ok |
| tpd1e10b06-esd | v_30ns | 15.2 | 31.13 | +105 % | 15.9 | +5 % | ±15 % | ok |
| tpd4e1u06-esd | v_peak | 148 | 70.54 | -52 % | 112.5 | -24 % | ±40 % | ok |
| tpd4e1u06-esd | v_30ns | 28 | 19.65 | -30 % | 20.42 | -27 % | ±15 % | MISS |
| tps1641-evm | inrush | 0.3 | 0.3141 | +5 % | 0.3141 | +5 % | ±30 % | ok |
| tps1641-evm | rise | 0.0173 | 0.0144 | -17 % | 0.0144 | -17 % | ±25 % | ok |
| tps22810-temp | rise_cold | 0.000483 | 0.0004605 | -5 % | 0.0004605 | -5 % | ±25 % | ok |
| tps22810-temp | rise_room | 0.000463 | 0.0004605 | -1 % | 0.0004605 | -1 % | ±25 % | ok |
| tps22810-temp | rise_hot | 0.000406 | 0.0004605 | +13 % | 0.0004605 | +13 % | ±25 % | ok |
| tps22918-temp | rise_cold | 0.002512 | 0.002543 | +1 % | 0.002543 | +1 % | ±25 % | ok |
| tps22918-temp | rise_room | 0.002532 | 0.002543 | +0 % | 0.002543 | +0 % | ±25 % | ok |
| tps22918-temp | rise_hot | 0.002608 | 0.002543 | -3 % | 0.002543 | -3 % | ±25 % | ok |
| tps22965-temp | rise_cold | 0.002277 | 0.001987 | -13 % | 0.001987 | -13 % | ±25 % | ok |
| tps22965-temp | rise_room | 0.001984 | 0.001987 | +0 % | 0.001987 | +0 % | ±25 % | ok |
| tps22965-temp | rise_hot | 0.001594 | 0.001987 | +25 % | 0.001987 | +25 % | ±25 % | ok |
| tps25210-evm | inrush | 0.485 | 0.35 | -28 % | 0.35 | -28 % | ±30 % | ok |
| tps25210-evm | rise | 0.00616 | 0.008 | +30 % | 0.008 | +30 % | ±25 % | MISS |
| tps25980-evm | inrush | 0.89 | 0.9291 | +4 % | 0.9291 | +4 % | ±30 % | ok |
| tps25980-evm | rise | 0.0224 | 0.02087 | -7 % | 0.02087 | -7 % | ±25 % | ok |
| tps25985-evm-heavy | inrush | 54.5 | 51.97 | -5 % | 51.97 | -5 % | ±30 % | ok |
| tps25985-evm-heavy | rise | 0.00745 | 0.008216 | +10 % | 0.008216 | +10 % | ±25 % | ok |
| tps25985-evm | inrush | 34.9 | 31.52 | -10 % | 31.52 | -10 % | ±30 % | ok |
| tps25985-evm | rise | 0.00735 | 0.008067 | +10 % | 0.008067 | +10 % | ±25 % | ok |
| tps40040-evm | ripple | 0.0102 | 0.009312 | -9 % | 0.009312 | -9 % | ±30 % | ok |
| tps43061-evm | fc_9v | 1.93e+04 | 1.638e+04 | -15 % | 1.615e+04 | -16 % | ±25 % | ok |
| tps43061-evm | pm_9v | 68.6 | 71.87 | +3.3 | 67.86 | -0.7 | ±10.0 | ok |
| tps43061-evm | gm_9v | 12.4 | 15.32 | +2.9 | 15.05 | +2.6 | ±4.0 | ok |
| tps43061-evm | dip_9v | 0.27 | 0.2879 | +7 % | 0.3024 | +12 % | ±30 % | ok |
| tps43061-evm | ovs_9v | 0.257 | 0.2934 | +14 % | 0.304 | +18 % | ±30 % | ok |
| tps43061-evm | ripple_9v | 0.065 | 0.0404 | -38 % | 0.0417 | -36 % | ±30 % | MISS |
| tps54020-evm | fc | 2.91e+04 | 1.701e+04 | -42 % | 1.701e+04 | -42 % | ±25 % | MISS |
| tps54020-evm | pm | 76.1 | 74.08 | -2.0 | 74.08 | -2.0 | ±10.0 | ok |
| tps54020-evm | dip | 0.13 | 0.187 | +44 % | 0.1869 | +44 % | ±30 % | MISS |
| tps54020-evm | ovs | 0.125 | 0.1869 | +49 % | 0.1869 | +49 % | ±30 % | MISS |
| tps54020-evm | t_ss | 0.0226 | 0.02349 | +4 % | 0.02349 | +4 % | ±25 % | ok |
| tps54020-evm | ripple | 0.0084 | 0.005055 | -40 % | 0.005055 | -40 % | ±30 % | MISS |
| tps54060-evm | fc | 1.28e+04 | 1.756e+04 | +37 % | 1.756e+04 | +37 % | ±25 % | MISS |
| tps54060-evm | pm | 75.9 | 72.57 | -3.3 | 72.57 | -3.3 | ±10.0 | ok |
| tps54060-evm | gm | 20.2 | 20.51 | +0.3 | 20.51 | +0.3 | ±4.0 | ok |
| tps54060-evm | dip | 0.021 | 0.02097 | -0 % | 0.02097 | -0 % | ±30 % | ok |
| tps54060-evm | ovs | 0.021 | 0.02097 | -0 % | 0.02097 | -0 % | ±30 % | ok |
| tps54060-evm | t_ss | 0.00325 | 0.003602 | +11 % | 0.003602 | +11 % | ±25 % | ok |
| tps54060-evm | ripple | 0.0022 | 0.001274 | -42 % | 0.001274 | -42 % | ±30 % | MISS |
| tps54218-evm | fc | 4.52e+04 | 5.785e+04 | +28 % | 3.797e+04 | -16 % | ±25 % | ok |
| tps54218-evm | pm | 54.5 | 67.51 | +13.0 | 47.94 | -6.6 | ±10.0 | ok |
| tps54218-evm | gm | 17.8 | 20.44 | +2.6 | 21.64 | +3.8 | ±4.0 | ok |
| tps54240-evm | fc | 5.36e+04 | 6.907e+04 | +29 % | 6.907e+04 | +29 % | ±25 % | MISS |
| tps54240-evm | pm | 64.7 | 68.66 | +4.0 | 68.66 | +4.0 | ±10.0 | ok |
| tps54240-evm | gm | 17.5 | 19.33 | +1.8 | 19.33 | +1.8 | ±4.0 | ok |
| tps54240-evm | dip | 0.048 | 0.04688 | -2 % | 0.04688 | -2 % | ±30 % | ok |
| tps54240-evm | ovs | 0.0475 | 0.05053 | +6 % | 0.05053 | +6 % | ±30 % | ok |
| tps54240-evm | t_ss | 0.0035 | 0.003601 | +3 % | 0.003601 | +3 % | ±25 % | ok |
| tps54240-evm | ripple | 0.0021 | 0.003015 | +44 % | 0.003015 | +44 % | ±30 % | MISS |
| tps54260-evm | ripple | 0.008 | 0.005961 | -25 % | 0.005961 | -25 % | ±30 % | ok |
| tps54302-evm | dip | 0.124 | 0.1536 | +24 % | 0.1575 | +27 % | ±30 % | ok |
| tps54302-evm | ovs | 0.136 | 0.1542 | +13 % | 0.1573 | +16 % | ±30 % | ok |
| tps54302-evm | ripple | 0.008 | 0.008031 | +0 % | 0.008031 | +0 % | ±30 % | ok |
| tps54302-evm | t_ss | 0.00538 | 0.004501 | -16 % | 0.004501 | -16 % | ±25 % | ok |
| tps54319-evm | fc | 4.35e+04 | 5.565e+04 | +28 % | 4.403e+04 | +1 % | ±25 % | ok |
| tps54319-evm | pm | 52.4 | 67.03 | +14.6 | 41.85 | -10.6 | ±10.0 | MISS |
| tps54319-evm | gm | 19.8 | 21.89 | +2.1 | 19.62 | -0.2 | ±4.0 | ok |
| tps54331-evm | fc | 2.51e+04 | 1.905e+04 | -24 % | 2.742e+04 | +9 % | ±25 % | ok |
| tps54331-evm | pm | 56.1 | 63.19 | +7.1 | 55.49 | -0.6 | ±10.0 | ok |
| tps54331-evm | gm | 14.15 | 23.32 | +9.2 | 16.28 | +2.1 | ±4.0 | ok |
| tps54331-evm | dip | 0.091 | 0.1564 | +72 % | 0.1891 | +108 % | ±30 % | MISS |
| tps54331-evm | ovs | 0.092 | 0.1564 | +70 % | 0.1889 | +105 % | ±30 % | MISS |
| tps54331-evm | t_ss | 0.00324 | 0.003601 | +11 % | 0.003602 | +11 % | ±25 % | ok |
| tps54331-evm | ripple_7v5 | 0.003 |  | no value | 0.002568 | -14 % | ±30 % | ok |
| tps54340q-evm | fc | 1.34e+04 | 2.022e+04 | +51 % | 1.568e+04 | +17 % | ±25 % | ok |
| tps54340q-evm | pm | 75 | 67.24 | -7.8 | 68.42 | -6.6 | ±10.0 | ok |
| tps54340q-evm | gm | 22.4 | 20.57 | -1.8 | 20.67 | -1.7 | ±4.0 | ok |
| tps54360-evm | fc | 2.51e+04 | 1.988e+04 | -21 % | 3.058e+04 | +22 % | ±25 % | ok |
| tps54360-evm | pm | 70.8 | 79.47 | +8.7 | 66.32 | -4.5 | ±10.0 | ok |
| tps54360-evm | gm | 16.3 | 22.47 | +6.2 | 17.57 | +1.3 | ±4.0 | ok |
| tps54360-evm | dip | 0.15 | 0.1695 | +13 % | 0.1829 | +22 % | ±30 % | ok |
| tps54360-evm | ovs | 0.166 | 0.1697 | +2 % | 0.1829 | +10 % | ±30 % | ok |
| tps54360-evm | ripple | 0.0044 | 0.001992 | -55 % | 0.002971 | -32 % | ±30 % | MISS |
| tps54361-evm | fc | 1.72e+04 | 2.41e+04 | +40 % | 1.854e+04 | +8 % | ±25 % | ok |
| tps54361-evm | pm | 76.3 | 73.06 | -3.2 | 72.88 | -3.4 | ±10.0 | ok |
| tps54388-evm | fc | 8.82e+04 | 1.419e+05 | +61 % | 8.555e+04 | -3 % | ±25 % | ok |
| tps54388-evm | pm | 41.8 | 80.75 | +39.0 | 47.52 | +5.7 | ±10.0 | ok |
| tps54388-evm | gm | 15.2 |  | no value | 22.27 | +7.1 | ±4.0 | MISS |
| tps54424-evm | fc | 7.9e+04 | 3.909e+04 | -51 % | 5.291e+04 | -33 % | ±25 % | MISS |
| tps54424-evm | pm | 49.5 | 77.68 | +28.2 | 63.6 | +14.1 | ±10.0 | MISS |
| tps54424-evm | gm | 14.15 |  | no value | 18.58 | +4.4 | ±4.0 | MISS |
| tps54424-evm | dip | 0.0695 | 0.07541 | +9 % | 0.0881 | +27 % | ±30 % | ok |
| tps54424-evm | ovs | 0.066 | 0.07539 | +14 % | 0.08808 | +33 % | ±30 % | MISS |
| tps54424-evm | t_ss | 0.001 | 0.0008856 | -11 % | 0.0008864 | -11 % | ±25 % | ok |
| tps54424-evm | ripple | 0.0056 | 0.0052 | -7 % | 0.004281 | -24 % | ±30 % | ok |
| tps54478-evm | fc | 7.95e+04 | 7.689e+04 | -3 % | 7.689e+04 | -3 % | ±25 % | ok |
| tps54478-evm | pm | 64.4 | 53.04 | -11.4 | 53.04 | -11.4 | ±10.0 | MISS |
| tps54478-evm | gm | 19.6 | 19.16 | -0.4 | 19.16 | -0.4 | ±4.0 | ok |
| tps54478-evm | dip | 0.05 | 0.04772 | -5 % | 0.04772 | -5 % | ±30 % | ok |
| tps54478-evm | ovs | 0.0495 | 0.04772 | -4 % | 0.04772 | -4 % | ±30 % | ok |
| tps54519-evm | fc | 7.29e+04 | 1.778e+05 | +144 % | 1.032e+05 | +42 % | ±25 % | MISS |
| tps54519-evm | pm | 54.1 | 54.04 | -0.1 | 49.8 | -4.3 | ±10.0 | ok |
| tps54519-evm | gm | 20.3 | 10.42 | -9.9 | 16.26 | -4.0 | ±4.0 | MISS |
| tps54519-evm | dip | 0.056 | 0.04562 | -19 % | 0.05389 | -4 % | ±30 % | ok |
| tps54519-evm | ovs | 0.054 | 0.04562 | -16 % | 0.05389 | -0 % | ±30 % | ok |
| tps54519-evm | t_ss | 0.0026 | 0.002253 | -13 % | 0.002254 | -13 % | ±25 % | ok |
| tps54519-evm | ripple | 0.0019 | 0.002235 | +18 % | 0.002235 | +18 % | ±30 % | ok |
| tps54561-evm | fc | 1.99e+04 | 2.871e+04 | +44 % | 2.221e+04 | +12 % | ±25 % | ok |
| tps54561-evm | pm | 67.4 | 63.3 | -4.1 | 63.01 | -4.4 | ±10.0 | ok |
| tps54561-evm | gm | 16.8 | 18.42 | +1.6 | 16.93 | +0.1 | ±4.0 | ok |
| tps54618-evm | fc | 6.04e+04 | 3.911e+04 | -35 % | 2.973e+04 | -51 % | ±25 % | MISS |
| tps54618-evm | pm | 58 | 72.76 | +14.8 | 65.76 | +7.8 | ±10.0 | ok |
| tps54618-evm | gm | 19.9 |  | no value | 25.91 | +6.0 | ±4.0 | MISS |
| tps54620-evm | fc | 4.37e+04 | 3.21e+04 | -27 % | 3.775e+04 | -14 % | ±25 % | ok |
| tps54620-evm | pm | 51.6 | 80.79 | +29.2 | 50.01 | -1.6 | ±10.0 | ok |
| tps54620-evm | gm | 31 |  | no value | 26.65 | -4.3 | ±4.0 | MISS |
| tps54620-evm | dip | 0.097 | 0.08651 | -11 % | 0.1228 | +27 % | ±30 % | ok |
| tps54620-evm | ovs | 0.092 | 0.08663 | -6 % | 0.1218 | +32 % | ±30 % | MISS |
| tps54620-evm | ripple | 0.0225 | 0.003814 | -83 % | 0.004681 | -79 % | ±30 % | MISS |
| tps54622-evm | fc | 4.5e+04 | 5.386e+04 | +20 % | 3.817e+04 | -15 % | ±25 % | ok |
| tps54622-evm | pm | 53.9 | 55.14 | +1.2 | 49.34 | -4.6 | ±10.0 | ok |
| tps54622-evm | gm | 19.3 | 16 | -3.3 | 21.69 | +2.4 | ±4.0 | ok |
| tps54678-evm | fc | 5.27e+04 | 5.656e+04 | +7 % | 5.551e+04 | +5 % | ±25 % | ok |
| tps54678-evm | pm | 74.8 | 52.04 | -22.8 | 51.43 | -23.4 | ±10.0 | MISS |
| tps54821-evm | fc | 5.89e+04 | 5.845e+04 | -1 % | 5.051e+04 | -14 % | ±25 % | ok |
| tps54821-evm | pm | 73.6 | 49.62 | -24.0 | 37.91 | -35.7 | ±10.0 | MISS |
| tps54821-evm | gm | 17.4 | 14.76 | -2.6 | 17.18 | -0.2 | ±4.0 | ok |
| tps54821-evm | dip | 0.119 | 0.1799 | +51 % | 0.2112 | +77 % | ±30 % | MISS |
| tps54821-evm | ovs | 0.115 | 0.1806 | +57 % | 0.2121 | +84 % | ±30 % | MISS |
| tps54821-evm | t_ss | 0.0058 | 0.005166 | -11 % | 0.005167 | -11 % | ±25 % | ok |
| tps54821-evm | ripple | 0.0115 | 0.007326 | -36 % | 0.007326 | -36 % | ±30 % | MISS |
| tps55340-evm | fc_12v | 1.164e+04 | 1.832e+04 | +57 % | 1.829e+04 | +57 % | ±25 % | MISS |
| tps55340-evm | pm_12v | 74.5 | 27.36 | -47.1 | 25.34 | -49.2 | ±10.0 | MISS |
| tps55340-evm | gm_12v | 11.7 | 5.918 | -5.8 | 5.256 | -6.4 | ±4.0 | MISS |
| tps55340-evm | fc_5v | 3805 | 8373 | +120 % | 8363 | +120 % | ±25 % | MISS |
| tps55340-evm | pm_5v | 77.8 | 30.37 | -47.4 | 29.46 | -48.3 | ±10.0 | MISS |
| tps55340-evm | gm_5v | 14.4 | 5.775 | -8.6 | 5.491 | -8.9 | ±4.0 | MISS |
| tps55340-evm | dip_12v | 0.594 | 0.5429 | -9 % | 0.5462 | -8 % | ±30 % | ok |
| tps55340-evm | ovs_12v | 0.566 | 0.5465 | -3 % | 0.5487 | -3 % | ±30 % | ok |
| tps55340-evm | dip_5v | 0.79 | 0.7314 | -7 % | 0.7841 | -1 % | ±30 % | ok |
| tps55340-evm | ovs_5v | 0.74 | 0.7176 | -3 % | 0.7502 | +1 % | ±30 % | ok |
| tps55340-evm | ripple_12v | 0.192 | 0.1572 | -18 % | 0.1594 | -17 % | ±30 % | ok |
| tps55340-evm | ripple_5v | 0.148 | 0.1058 | -28 % | 0.1082 | -27 % | ±30 % | ok |
| tps55340-pmp10486 | fc_4v5 | 4194 | 6992 | +67 % | 6952 | +66 % | ±25 % | MISS |
| tps55340-pmp10486 | pm_4v5 | 62.2 | 34.18 | -28.0 | 31.63 | -30.6 | ±10.0 | MISS |
| tps55340-pmp10486 | gm_4v5 | 13 | 7.498 | -5.5 | 6.631 | -6.4 | ±4.0 | MISS |
| tps55340-pmp10486 | fc_5v | 5086 | 7679 | +51 % | 7629 | +50 % | ±25 % | MISS |
| tps55340-pmp10486 | pm_5v | 61.2 | 35.73 | -25.5 | 32.94 | -28.3 | ±10.0 | MISS |
| tps55340-pmp10486 | gm_5v | 12.9 | 8.446 | -4.5 | 7.397 | -5.5 | ±4.0 | MISS |
| tps55340-pmp10486 | fc_5v5 | 5796 | 8352 | +44 % | 8291 | +43 % | ±25 % | MISS |
| tps55340-pmp10486 | pm_5v5 | 61.1 | 36.79 | -24.3 | 33.77 | -27.3 | ±10.0 | MISS |
| tps55340-pmp10486 | gm_5v5 | 12.8 | 9.287 | -3.5 | 8.052 | -4.7 | ±4.0 | MISS |
| tps55340-pmp10486 | dip_0a75 | 0.09 | 0.05936 | -34 % | 0.0616 | -32 % | ±30 % | MISS |
| tps55340-pmp10486 | ovs_0a75 | 0.08 | 0.05836 | -27 % | 0.06057 | -24 % | ±30 % | ok |
| tps55340-pmp10486 | dip_0a5 | 0.172 | 0.1163 | -32 % | 0.1206 | -30 % | ±30 % | ok |
| tps55340-pmp10486 | ovs_0a5 | 0.154 | 0.1126 | -27 % | 0.1169 | -24 % | ±30 % | ok |
| tps55340-pmp10486 | dip_0a25 | 0.246 | 0.1708 | -31 % | 0.177 | -28 % | ±30 % | ok |
| tps55340-pmp10486 | ovs_0a25 | 0.219 | 0.1636 | -25 % | 0.1699 | -22 % | ±30 % | ok |
| tps55340-pmp10486 | ripple_4v5 | 0.146 | 0.07472 | -49 % | 0.07418 | -49 % | ±30 % | MISS |
| tps55340-pmp10486 | ripple_5v5 | 0.12 | 0.06233 | -48 % | 0.06195 | -48 % | ±30 % | MISS |
| tps55340-pmp11228 | fc_100ma | 815 | 2947 | +262 % | 2947 | +262 % | ±25 % | MISS |
| tps55340-pmp11228 | pm_100ma | 129 | 84.61 | -44.4 | 84.61 | -44.4 | ±10.0 | MISS |
| tps55340-pmp11228 | fc_50ma | 380 | 2976 | +683 % | 2976 | +683 % | ±25 % | MISS |
| tps55340-pmp11228 | pm_50ma | 125.5 | 84.6 | -40.9 | 84.6 | -40.9 | ±10.0 | MISS |
| tps563201-ds | dip | 0.0112 | 0.1017 | +808 % | 0.03565 | +218 % | ±30 % | MISS |
| tps563201-ds | ovs | 0.014 | 0.1012 | +622 % | 0.04278 | +206 % | ±30 % | MISS |
| tps563201-ds | ripple | 0.0128 | 0.003877 | -70 % | 0.003876 | -70 % | ±30 % | MISS |
| tps563201-ds | t_ss | 0.00104 | 0.000901 | -13 % | 0.0009012 | -13 % | ±25 % | ok |
| tps563201-pmp21065 | ovs | 0.087 | 0.2576 | +196 % | 0.1563 | +80 % | ±30 % | MISS |
| tps563201-pmp21065 | ripple | 0.0414 | 0.02721 | -34 % | 0.02723 | -34 % | ±30 % | MISS |
| tps563201-pmp21065 | t_ss | 0.004 | 0.0009022 | -77 % | 0.0009055 | -77 % | ±25 % | MISS |
| tps563201-slvae93 | dip_c4u7 | 0.11 | 0.111 | +1 % | 0.111 | +1 % | ±30 % | ok |
| tps563201-slvae93 | ovs_c4u7 | 0.067 | 0.111 | +66 % | 0.111 | +66 % | ±30 % | MISS |
| tps563201-slvae93 | dip_c5u2 | 0.065 | 0.1278 | +97 % | 0.1278 | +97 % | ±30 % | MISS |
| tps563201-slvae93 | ovs_c5u2 | 0.041 | 0.1278 | +212 % | 0.1278 | +212 % | ±30 % | MISS |
| tps563201-slvae93 | dip_c38u | 0.083 | 0.1267 | +53 % | 0.1267 | +53 % | ±30 % | MISS |
| tps563201-slvae93 | ovs_c38u | 0.045 | 0.1267 | +182 % | 0.1267 | +182 % | ±30 % | MISS |
| tps563201-slvae93 | dip_c47u | 0.076 | 0.109 | +43 % | 0.109 | +43 % | ±30 % | MISS |
| tps563201-slvae93 | ovs_c47u | 0.041 | 0.109 | +166 % | 0.109 | +166 % | ±30 % | MISS |
| tps563201-slvae93 | dip_c100u_25 | 0.056 | 0.08299 | +48 % | 0.083 | +48 % | ±30 % | MISS |
| tps563201-slvae93 | ovs_c100u_25 | 0.03 | 0.08299 | +177 % | 0.083 | +177 % | ±30 % | MISS |
| tps563201-slvae93 | dip_c100u_220 | 0.07 | 0.102 | +46 % | 0.102 | +46 % | ±30 % | MISS |
| tps563201-slvae93 | ovs_c100u_220 | 0.044 | 0.102 | +132 % | 0.102 | +132 % | ±30 % | MISS |
| tps564201-ds | dip_f23 | 0.0093 | 0.007552 | -19 % | 0.007552 | -19 % | ±30 % | ok |
| tps564201-ds | ovs_f23 | 0.0035 | 0.006144 | +76 % | 0.006144 | +76 % | ±30 % | MISS |
| tps564201-ds | dip_f24 | 0.0025 | 0.006995 | +180 % | 0.006995 | +180 % | ±30 % | MISS |
| tps564201-ds | ovs_f24 | 0.0028 | 0.006443 | +130 % | 0.006443 | +130 % | ±30 % | MISS |
| tps564201-ds | dip_f25 | 0.0053 | 0.007103 | +34 % | 0.007103 | +34 % | ±30 % | MISS |
| tps564201-ds | ovs_f25 | 0.0071 | 0.007103 | +0 % | 0.007103 | +0 % | ±30 % | ok |
| tps57114-evm | fc | 8.81e+04 | 1.419e+05 | +61 % | 8.555e+04 | -3 % | ±25 % | ok |
| tps57114-evm | pm | 42.7 | 80.75 | +38.1 | 47.52 | +4.8 | ±10.0 | ok |
| tps57114-evm | gm | 10.5 |  | no value | 22.27 | +11.8 | ±4.0 | MISS |
| tps61023-ds | ripple | 0.0285 | 0.03008 | +6 % | 0.03008 | +6 % | ±30 % | ok |
| tps61023-ds | dip | 0.31 | 0.09984 | -68 % | 0.09984 | -68 % | ±30 % | MISS |
| tps61023-ds | ovs | 0.33 | 0.1004 | -70 % | 0.1004 | -70 % | ±30 % | MISS |
| tps61040-ds | dip | 0.05 | 0.05017 | +0 % | 0.05017 | +0 % | ±30 % | ok |
| tps61040-ds | ovs | 0.07 | 0.05048 | -28 % | 0.05048 | -28 % | ±30 % | ok |
| tps61040-evm | ripple_3v6 | 0.08 | 0.07193 | -10 % | 0.07193 | -10 % | ±30 % | ok |
| tps61040-evm | ripple_4v2 | 0.091 | 0.07678 | -16 % | 0.07678 | -16 % | ±30 % | ok |
| tps61178-ds | inrush | 3.7 | 1.26 | -66 % | 1.26 | -66 % | ±30 % | MISS |
| tps61288-ds | inrush | 5.37 | 5.343 | -1 % | 5.343 | -1 % | ±30 % | ok |
| tps61372-ds | inrush | 1.74 | 3.213 | +85 % | 3.213 | +85 % | ±30 % | MISS |
| tps62230-ds | inrush | 0.172 | 0.1347 | -22 % | 0.1347 | -22 % | ±30 % | ok |
| tps62230-ds | t_ss | 7.4e-05 | 9.027e-05 | +22 % | 9.027e-05 | +22 % | ±25 % | ok |
| tps62260-ds | inrush | 0.131 | 0.1189 | -9 % | 0.1189 | -9 % | ±30 % | ok |
| tps62260-ds | t_ss | 0.000274 | 0.0002502 | -9 % | 0.0002502 | -9 % | ±25 % | ok |
| tps7a02-ds | dip_1m_50m | 0.091 |  | no value | 0.02421 | -73 % | ±30 % | MISS |
| tps7a02-ds | ovs_1m_50m | 0.042 | 0.02421 | -42 % | 0.02421 | -42 % | ±30 % | MISS |
| tps7a02-ds | dip_1m_200m | 0.125 | 0.09832 | -21 % | 0.09832 | -21 % | ±30 % | ok |
| tps7a02-ds | ovs_1m_200m | 0.09 | 0.09884 | +10 % | 0.09884 | +10 % | ±30 % | ok |
| tps7a02-ds | dip_0_50m | 0.169 | 0.03431 | -80 % | 0.03431 | -80 % | ±30 % | MISS |
| tps7a02-ds | ovs_0_50m | 0.049 | 0.02212 | -55 % | 0.02212 | -55 % | ±30 % | MISS |
| tps7a02-ds | dip_0_200m | 0.215 | 0.1083 | -50 % | 0.1083 | -50 % | ±30 % | MISS |
| tps7a02-ds | ovs_0_200m | 0.085 | 0.09676 | +14 % | 0.09676 | +14 % | ±30 % | ok |
| tps7a05-ds | dip_0_100m_slow | 0.376 | 0.01112 | -97 % | 0.01112 | -97 % | ±30 % | MISS |
| tps7a05-ds | ovs_0_100m_slow | 0.092 | 0.009245 | -90 % | 0.009245 | -90 % | ±30 % | MISS |
| tps7a05-ds | dip_0_200m_slow | 0.449 | 0.01947 | -96 % | 0.01947 | -96 % | ±30 % | MISS |
| tps7a05-ds | ovs_0_200m_slow | 0.222 | 0.01897 | -91 % | 0.01897 | -91 % | ±30 % | MISS |
| tps7a05-ds | dip_0_50m | 0.288 | 0.03431 | -88 % | 0.03431 | -88 % | ±30 % | MISS |
| tps7a05-ds | ovs_0_50m | 0.07 | 0.02212 | -68 % | 0.02212 | -68 % | ±30 % | MISS |
| tps7a05-ds | dip_0_150m | 0.652 | 0.0836 | -87 % | 0.0836 | -87 % | ±30 % | MISS |
| tps7a05-ds | ovs_0_150m | 0.276 | 0.07188 | -74 % | 0.07188 | -74 % | ±30 % | MISS |
| tps7a05-ds | dip_0_200m | 0.794 | 0.1083 | -86 % | 0.1083 | -86 % | ±30 % | MISS |
| tps7a05-ds | ovs_0_200m | 0.407 | 0.09676 | -76 % | 0.09676 | -76 % | ±30 % | MISS |
| tps7a05-ds | dip_1m_50m | 0.182 | 0.02424 | -87 % | 0.02424 | -87 % | ±30 % | MISS |
| tps7a05-ds | ovs_1m_50m | 0.089 | 0.02423 | -73 % | 0.02424 | -73 % | ±30 % | MISS |
| tps7a05-ds | dip_1m_150m | 0.454 | 0.07364 | -84 % | 0.07364 | -84 % | ±30 % | MISS |
| tps7a05-ds | ovs_1m_150m | 0.29 | 0.07397 | -74 % | 0.07397 | -74 % | ±30 % | MISS |
| tps7a05-ds | dip_1m_200m | 0.582 | 0.09835 | -83 % | 0.09835 | -83 % | ±30 % | MISS |
| tps7a05-ds | ovs_1m_200m | 0.418 | 0.09885 | -76 % | 0.09885 | -76 % | ±30 % | MISS |
| tps7a05-ds | dip_3u_3m | 0.027 | 0.001003 | -96 % | 0.001003 | -96 % | ±30 % | MISS |
| tps7a05-ds | ovs_3u_3m | 0.016 | -0.003771 | -124 % | -0.003771 | -124 % | ±30 % | MISS |
| tps7a20-ds | dip_200n | 0.079 | 0.156 | +97 % | 0.1548 | +96 % | ±30 % | MISS |
| tps7a20-ds | ovs_200n | 0.02 | 0.1575 | +687 % | 0.1563 | +681 % | ±30 % | MISS |
| tps7a20-ds | dip_0a | 0.169 | 0.1631 | -4 % | 0.1621 | -4 % | ±30 % | ok |
| tps7a20-ds | dip_0a_200n | 0.168 | 0.1672 | -0 % | 0.166 | -1 % | ±30 % | ok |
| tps7a20-ds | ovs_0a_200n | 0.0098 | 0.15 | +1430 % | 0.1488 | +1419 % | ±30 % | MISS |
| tps7a21-ds | dip_1m_200n | 0.214 | 0.262 | +22 % | 0.262 | +22 % | ±30 % | ok |
| tps7a21-ds | ovs_1m_200n | 0.034 | 0.2643 | +677 % | 0.2643 | +677 % | ±30 % | MISS |
| tps7a47-evm | dip | 0.0198 | 0 | -100 % | 0.009724 | -51 % | ±30 % | MISS |
| tps7a47-evm | ovs | 0.0217 | 0 | -100 % | 0.009724 | -55 % | ±30 % | MISS |
| tps7a57-ds | dip | 0.0146 | 0.1168 | +700 % | 0.1168 | +700 % | ±30 % | MISS |
| tps7a57-ds | ovs | 0.0173 | 0.1168 | +575 % | 0.1168 | +575 % | ±30 % | MISS |
| tps7a94-ds | dip_1v2_1a | 0.0141 | 0.04437 | +215 % | 0.04413 | +213 % | ±30 % | MISS |
| tps7a94-ds | ovs_1v2_1a | 0.0131 | 0.04437 | +239 % | 0.04413 | +237 % | ±30 % | MISS |
| tps7a94-ds | dip_3v3_500m | 0.0088 | 0.02358 | +168 % | 0.02347 | +167 % | ±30 % | MISS |
| tps7a94-ds | ovs_3v3_500m | 0.0074 | 0.02358 | +219 % | 0.02347 | +217 % | ±30 % | MISS |
| tps7a94-ds | dip_3v3_1a | 0.0162 | 0.05228 | +223 % | 0.05204 | +221 % | ±30 % | MISS |
| tps7a94-ds | ovs_3v3_1a | 0.0133 | 0.05228 | +293 % | 0.05204 | +291 % | ±30 % | MISS |
| tps7a94-ds | dip_5v2_500m | 0.009 | 0.02973 | +230 % | 0.02961 | +229 % | ±30 % | MISS |
| tps7a94-ds | ovs_5v2_500m | 0.0068 | 0.02973 | +337 % | 0.02961 | +335 % | ±30 % | MISS |
| tps7a94-ds | dip_5v2_1a | 0.0159 | 0.06589 | +314 % | 0.06564 | +313 % | ±30 % | MISS |
| tps7a94-ds | ovs_5v2_1a | 0.0131 | 0.06589 | +403 % | 0.06564 | +401 % | ±30 % | MISS |
| tps7h1111-ds | dip_fast | 0.063 | 0.0271 | -57 % | 0.0271 | -57 % | ±30 % | MISS |
| tps7h1111-ds | ovs_fast | 0.0545 | 0.02839 | -48 % | 0.02839 | -48 % | ±30 % | MISS |
| tps7h1111-ds | dip_slow | 0.0069 | 0.007641 | +11 % | 0.007641 | +11 % | ±30 % | ok |
| tps7h1111-ds | ovs_slow | 0.004 | 0.008294 | +107 % | 0.008294 | +107 % | ±30 % | MISS |
| tps7h1111-ds | dip_half | 0.037 | 0.01885 | -49 % | 0.01885 | -49 % | ±30 % | MISS |
| tps7h1111-ds | ovs_half | 0.0355 | 0.0187 | -47 % | 0.0187 | -47 % | ±30 % | MISS |
| tps7h1121-ds | dip | 0.0325 | 0.06144 | +89 % | 0.06144 | +89 % | ±30 % | MISS |
| tps7h1121-ds | ovs | 0.016 | 0.05636 | +252 % | 0.05636 | +252 % | ±30 % | MISS |
| tvs0500-temp | v_cold | 8.62 | 8.655 | +0 % | 8.655 | +0 % | ±15 % | ok |
| tvs0500-temp | v_room | 8.96 | 9.227 | +3 % | 9.227 | +3 % | ±15 % | ok |
| tvs0500-temp | v_hot | 9.54 | 10.11 | +6 % | 10.11 | +6 % | ±15 % | ok |
| tvs1400-temp | v_cold | 17.66 | 17.23 | -2 % | 17.23 | -2 % | ±15 % | ok |
| tvs1400-temp | v_room | 17.91 | 18.39 | +3 % | 18.39 | +3 % | ±15 % | ok |
| tvs1400-temp | v_hot | 18.32 | 20.17 | +10 % | 20.17 | +10 % | ±15 % | ok |
| tvs2200-temp | v_cold | 26.85 | 25.92 | -3 % | 25.92 | -3 % | ±15 % | ok |
| tvs2200-temp | v_room | 26.98 | 27.66 | +3 % | 27.66 | +3 % | ±15 % | ok |
| tvs2200-temp | v_hot | 27.33 | 30.34 | +11 % | 30.34 | +11 % | ±15 % | ok |

| kind of number | cases | typical error blind | worst blind | typical now | worst now |
|---|---|---|---|---|---|
| corner | 4 | 6 % | -9 % | 6 % | -9 % |
| gain | 5 | 0.1 dB | +0.1 dB | 0.1 dB | +0.1 dB |
| i_inrush | 10 | 9 % | +85 % | 9 % | +85 % |
| i_plug | 13 | 19 % | +243 % | 19 % | +243 % |
| i_surge | 2 | 2 % | +2 % | 2 % | +2 % |
| loop_fc | 31 | 40 % | +683 % | 18 % | +683 % |
| loop_gm | 25 | 2.8 dB | -9.9 dB | 2.6 dB | +11.8 dB |
| loop_pm | 31 | 13.0 deg | -47.4 deg | 6.6 deg | -49.2 deg |
| noise | 1 | 69 % | -69 % | 8 % | -8 % |
| peaking | 1 | 0.1 dB | -0.1 dB | 0.1 dB | -0.1 dB |
| ripple | 26 | 34 % | -83 % | 31 % | -79 % |
| step_dv | 161 | 70 % | +1430 % | 57 % | +1419 % |
| t_gap | 8 | 40 % | +480 % | 40 % | +480 % |
| t_start | 30 | 11 % | -77 % | 11 % | -77 % |
| v_clamp | 20 | 10 % | +105 % | 8 % | +58 % |
| v_esd_peak | 8 | 39 % | -61 % | 20 % | -80 % |
| v_plug | 32 | 14 % | +65 % | 16 % | +76 % |

## Why the misses

- **ap63200-ds** dip, ovs: What blind missed by, 54 % on the dip and 61 % on the overshoot: the network the bench designs when a case gives none is faster than this chip's loop. With the loop the sheet's block diagram prints (above) both are inside. Part of that is the block's 200 uA/V, which the sheet doesn't give. A load edge ten times slower takes 14 mV off the bench's own dip, further from the plot, and under 1 mV off the sheet's loop.
- **ap63356-ds** dip: The sheet's loop is slower than the chip's, or its gm is higher than the 0.3 mS printed for an outside network: with 0.42 mS the block gives this dip. Not known which. The step is too deep on this plot, so a report errs on the safe side. blind, the bench's own network, was inside on this row and outside on the overshoot.
- **ap63356-ds** ovs: What blind missed by, 34 %: the network the bench designs is faster than this chip's loop. With the sheet's loop it is inside.
- **ap63356-ds** ripple: Not known. The sheet names no size or rating for its output capacitors. 25 V 1206 parts were taken, with 0.799 left at 5 V. As 10 V 0805 parts they would keep 0.49: the block then gives 0.0123 V here, and the dip hardly moves (0.183 V). The AP63200, with the same assumption, is 30 % low as well.
- **esd441-esd** v_peak: Most likely TI's test setup, not proven: the sheet doesn't describe it. It isn't a slow breakdown, because the sheet's -8 kV strike runs through the forward diode and peaks as high (-177 V). It isn't the loop's inductance alone: 2.6 nH gives the peak, but not the 33 to 62 V the plot holds until 12 ns. TI's ESD451, another part in the same packages, shows the same peak and the same slow part.
- **esd441-esd** v_30ns: Not known. The block took 7 V with no resistance until it followed the sheet's pulse curve. The curve has 7.5 V at 16 A, and this plot is 1.5 V above it.
- **esd5z5-esd** v_peak: Not known. The block's spike is its 1 nH loop times the current's rise, and 0.28 nH would give the plot's. But the scope took a sample every 0.8 ns, about as long as the spike's edge, so the real peak can be higher than the one drawn.
- **esd5z5-esd** v_30ns: Most likely the clamp pair. The sheet's typical voltage stops at 5 A, for an 8/20 us pulse, and the block carries that line on to the 16 A of a strike at 30 ns, where the part has less resistance: the plot fits about 0.6 ohm where the pair gives 1.0. Not proven, as the sheet has no curve at 16 A.
- **esdm3551-esd** v_30ns: The part snaps back and the block had no resistance for it. The pulse curve gives 7.3 V, still 14 % low. At 40 ns the plot is at 8.0 V.
- **isl6123-seq** gap_5_3v3: The delay capacitors. Table 2, which the prediction used, is not what the picture shows. With the 0.01, 0.01, 0.068 and 0.1 uF that Fig 17 draws the block gives -0.5 ms, tried after the reading.
- **isl6123-seq** gap_3v3_2v5: The delay capacitors. Table 2, which the prediction used, is not what the picture shows. With the 0.01, 0.01, 0.068 and 0.1 uF that Fig 17 draws the block gives 73.5 ms, tried after the reading.
- **isl6123-seq** gap_2v5_1v5: The delay capacitors. Table 2, which the prediction used, is not what the picture shows. With the 0.01, 0.01, 0.068 and 0.1 uF that Fig 17 draws the block gives 39.1 ms, tried after the reading.
- **isl75051a-evm** dip_220u, ovs_220u, dip_47u, ovs_47u: Model: with a tantalum output capacitor the LDO's loop gain went flat above the capacitor's ESR zero and never crossed one at ugf, so the loop hid most of the ESR's own drop. The amp's pole now sits on that zero. Input: the loop speed was 300 kHz and is now the data sheet's 186 kHz. What remains is the load's edge, which the guide does not state: the block takes 1 A/us, and with 10 A/us it gives 0.064, 0.063, 0.094 and 0.092 V.
- **isl75052-evm** dip_10v, ovs_10v, dip_4v, ovs_4v: Model: with a tantalum output capacitor the LDO's loop gain went flat above the capacitor's ESR zero and never crossed one at ugf, so the loop hid most of the ESR's own drop. The amp's pole now sits on that zero. Input: the loop speed was 300 kHz and is now the data sheet's, 102 kHz at 10 V out and 195 kHz at 2.5 V. What remains may be the load's edge, which the guide does not state: 10 A/us in place of 1 brings the 10 V rows to 0.039 and 0.038 V but the 4 V rows to 0.040 V, twice the plot, so no one edge fits both. The sheet's speed took dip_4v from 10 % under to 22 % over; it stays, because the rule takes the sheet's speed for every row.
- **isl75055-evm** dip: Not explained. The step takes 7 us to rise (0.33 A/us), slower than the 1 A/us taken, and with that edge the block gives 0.007 V. The capacitors' ESR times the whole step is 0.0225 V, so no bandwidth or edge brings the block to 0.060 V. The needle is about 5 us long. The block has no inductance in the capacitor or the board, and the picture cannot show whether the needle is the rail or probe pickup.
- **isl75055-evm** ovs: Not explained, same as the dip: 0.150 V is seven times the ESR's whole drop, for under 3 us. With the edge read off the plot the block gives 0.003 V.
- **lm3478-boost** dip, ovs: Not the averaging: the same circuit stepped cycle by cycle gives nearly the same step (0.332 V dip, 0.346 V overshoot; the block 0.346, 0.352). The error amp's gm spread (365 to 1265 uS) is too small to explain it. A current sense gain four times higher from COMP would take out most of it (0.15 V, or 0.11 with the slope ramp left out of the change), but the sheet does not state that gain, so this is a guess. The guide states no load edge either, and the plotted spike is 1 to 3 pixels wide.
- **lm3881-seq** gap_3v3_1v1: Input: the converter's power-good and enable delays. The sheets give a 40 us delay for a falling output only, and nothing for the rising one or from enable to the first switching. The block took 40 us and 0; the plot is 0.21 ms longer.
- **lm5155-evm** fc_6v: Most likely the lab's input supply, not the model. The measured gain has a narrow notch at 2.2 kHz, where it crosses zero: 1.9 dB deep at 6 V in, 0.6 at 9 V, 0.4 at 12 V, none at 18 V. Away from it, with typical diode and FET losses put in, the model is within about 1.5 dB from 400 Hz to 30 kHz; those losses move the crossover by only 5 %. A resonance in the supply, fitted to the 6 V notch alone (1 mF, 4.5 uH, 0.22 ohm), gives the other three depths within 0.25 dB and a 6 V crossover of 2.23 kHz. The guide does not describe the supply, so nothing was added and the number stays a miss.
- **lp2985-ds** dip_150m, ovs_150m, dip_150m_nobyp, ovs_150m_nobyp: Model: a report takes 300 kHz as the loop speed of any LDO, and this chip is much slower: the plot read first fits 54 kHz. So the real dip is 7.6 times the block's and the real overshoot 3.3 times. This is the unsafe side.
- **lp5907-ds** dip: Model: a report takes 300 kHz as the loop speed of any LDO, and this chip is faster on a 1 uF output. The table's row, 40 mV for a 10 us edge, fits 397 kHz, and that still gives a dip 2.2 times the real one here. The plot doesn't state its edge; 1 A/us is assumed.
- **lt3070-ds** dip_17u, ovs_17u, dip_117u, ovs_117u: Not known. The plot is a ringing spike about 1 us wide, deeper than the sheet's 1 MHz loop, 5 mohm and the capacitors' own inductance (needle_l.py) give together.
- **lt3073-ds** dip_22u, ovs_22u, dip_10u, ovs_10u: Input, most likely the loop speed: the block assumes 300 kHz, and the real regulator answers several times faster. The sheet gives no figure. The load is also drawn with a 0.3 us edge where the caption says 100 ns.
- **lt3078-ds** dip, ovs: Input, most likely the loop speed: the block assumes 300 kHz, and the real regulator answers several times faster. The sheet gives no figure.
- **opa827-noise-pp** vn_pp: Model: the op-amp had only its flat noise. The block now takes the sheet's 0.1 to 10 Hz peak-to-peak noise as en_lf_pp, and says so when it is missing.
- **pesd5v0s1ua-esd** v_30ns: Input, in part: the sheet gives clamp voltages as maxima only (19 V at 47 A), and the plot stays at the breakdown voltage at 30 ns.
- **plug-0j16** v_peak: The capacitor is held at one value. A real X5R or X7R shrinks as the ring lifts it, and the ring goes higher: this peak is 3.3 times the supply. The `_c_nom` row has the shrinking.
- **plug-0j16** v_peak_c_nom: The capacitor shrinks far more than the generic curve says. The ring's 10.7 us and the assumed 1.83 uH need about 1.6 uF at 12 V, where the curve gives 6. The note gives no rating or dielectric.
- **plug-0j16** i_peak: The capacitor shrinks far more than the generic curve says, as the voltage rows show. A smaller one draws less current.
- **plug-0j16** i_mosfet_switch: Not found. The run closes the switch at once. A MOSFET that turns on over microseconds holds the current down, and the document gives no turn-on time.
- **plug-adi-aftermarket** v_1u, v_1u_c_nom: The real circuit loses more: the ring dies at 0.15 of critical damping, and the guessed wire gives 0.04. The inductance is a guess too: the ring's 12.2 us says about 4.5 uH with this capacitor.
- **plug-adi-aftermarket** v_10u, v_10u_c_nom: The real circuit loses far more: the ring dies at 0.4 of critical damping, and the guessed wire gives 0.11. The article gives no wire, inductance or resistance.
- **plug-an048** v_peak: The capacitor is held at one value. A real X5R or X7R shrinks as the ring lifts it, and the ring goes higher: this peak is 2.4 times the supply. The `_c_nom` row has the shrinking.
- **plug-an048** v_peak_c_nom: Too little loss. The ring in the plot dies at a tenth of critical damping, 0.08 ohm at 1.5 uH; the note's 0.0125 ohm is a seventh of that. With 0.08 ohm the peak is 31.3 V.
- **plug-an88** v_10u_1uh: The capacitor is held at one value. A real X5R or X7R shrinks as the ring lifts it, and the ring goes higher: this peak is above twice the supply, which no fixed capacitor can reach even without loss. The `_c_nom` row has the shrinking. Not blind: the agent knew the value.
- **plug-an88** v_10u_1uh_c_nom: Package, rating and resistance are not given: the capacitor may shrink faster than the generic curve taken here, and the resistance may be under 0.1 ohm. Not blind: the agent knew the value.
- **plug-an88** v_22u_1uh, v_22u_10uh, v_rc_leg, v_electrolytic: Not blind: the document's text gives the value.
- **plug-an88** v_22u_1uh_c_nom, v_rc_leg_c_nom, v_electrolytic_c_nom: With the capacitor shrinking as it rings the peak reads high: the real circuit loses more energy each cycle than the resistance given here takes. The source, the switch or contact and the ceramic itself are not in the document's figures, and nothing was fitted to them. Not blind: the document's text gives the value.
- **plug-an88** v_22u_10uh_c_nom: Far too high. The note says a MOSFET in this converter broke down and cut the peak at 50 V in the trace beside it, and that an inductor may saturate; it doesn't say which happened here. Not blind: the document's text gives the value.
- **plug-and90059** v_peak_c_nom: With the capacitor shrinking as it rings the peak reads high: the real circuit loses more energy each cycle than the resistance given here takes. The source, the switch or contact and the ceramic itself are not in the document's figures, and nothing was fitted to them.
- **plug-lt1936** v_ceramic: The capacitor is held at one value. A real X5R or X7R shrinks as the ring lifts it, and the ring goes higher: this peak is above twice the supply, which no fixed capacitor can reach even without loss. The `_c_nom` row has the shrinking. Not blind: the document's text gives the value.
- **plug-lt1936** v_ceramic_c_nom: The inductance is a guess: the calc's 0.6 uH/m gives 1.1 uH, and the ring in the same picture (14 us) says about 2 uH with this capacitor, which gives 47 V. Not blind: the document's text gives the value.
- **plug-lt1936** v_series_r, v_series_r_c_nom: The inductance is a guess: with the 2 uH that the ring in Fig 8a says, both ways of counting the capacitor give about 26.8 V.
- **plug-lt3470** v_ceramic_c_nom: The real circuit loses more: the ring dies at 0.23 of critical damping where the wire gives 0.18, and the capacitor is a guess. The LT3493's sheet describes the same circuit and shows 46.1 V, so the two parts' capacitors differ.
- **plug-lt3493** v_ceramic: The capacitor is held at one value. A real X5R or X7R shrinks as the ring lifts it, and the ring goes higher. The `_c_nom` row has the shrinking.
- **plug-lt3493** i_ceramic: Not found. The same circuit in words and parts as the LT3470's, which reads 20.4 A. The capacitor shrinks more than the generic curve says (see `v_ceramic_c_nom`), and a smaller one draws less current.
- **plug-slly019** v_50v_part: The capacitor is held at one value. A real X5R or X7R shrinks as the ring lifts it, and the ring goes higher: this peak is above twice the supply, which no fixed capacitor can reach even without loss. The `_c_nom` row has the shrinking. Not blind: the document's text gives the value.
- **plug-slly019** v_50v_part_c_nom: Not blind: the document's text gives the value.
- **plug-slly019** v_better_part_c_nom: With the capacitor shrinking as it rings the peak reads high: the real circuit loses more energy each cycle than the resistance given here takes. The source, the switch or contact and the ceramic itself are not in the document's figures, and nothing was fitted to them.
- **pmp10231** gm: The block's phase never comes down to zero here: its loop is slow next to the switching frequency, and above the crossover the board lags more than the block (MEASURED.md, the missing lag). The board's reaches zero at 152 kHz.
- **smaj33a-surge** v_8a4: Model: the sheet rates the clamp voltage for a 10/1000 us pulse, and the block read it as an 8/20 us one. ipp_wave now says which. The conversion comes from 44 types on Vishay's SM6T and ST's SMAJ sheets, not from this case.
- **sy20149-ds** ovs: Just inside since the ceramics' own ESR went in (2 mOhm, not the default 5). Part of what is left is likely the output capacitance: the ripple on the same sheet fits one 22 uF capacitor, not the two of Fig 1. With one the block gives 0.158 V at 1 A/us and 0.116 V at 0.2. It then misses the dip, 0.154 and 0.116 V against 0.078. The plot shows no load edge.
- **sy20149-ds** ripple: Input, most likely the output capacitance: with one 22 uF capacitor, as in the sheet's electrical table, the block gives 0.0037 V, inside. Fig 1 draws two. The sheet doesn't say which circuit the plots are of.
- **sy20149-ds** t_ss: The chip's soft start is shorter than the typical 1.2 ms its sheet prints: 0.8 ms to 90 % fits about 0.9 ms in all.
- **sy8089a1-ds** dip, ovs, dip_1a, ovs_1a: The chip answers faster than the network the bench designs for it. The maker gives no loop values, and its figure shows no load edge. At 0.2 A/us, about as fast as the plot's inductor current moves, and with the 22 pF put back, the block gives 0.116 V from 0.2 A and 0.070 V from 0 A, still 1.6 to 2.9 times too deep. The rest is not explained.
- **tlv755p-ds** dip, ovs: Model: a report takes 300 kHz as the loop speed of any LDO, and this chip is faster on a 1 uF output: the block's dip is 8.5 times the real one and its overshoot 3.7 times. The real overshoot is also 2.3 times the real dip, and the block gives both the same.
- **tpd1e04u04-esd** v_peak: Input: the loop inductance. The block's default is 1 nH and the plot fits 0.67. The sheet doesn't describe the test board.
- **tpd1e10b06-esd** v_30ns: The clamp pair: the table gives only maxima, 14 V at 5 A, and the block carried that line on to 16 A. The sheet's pulse curve gives 15.9 V.
- **tpd4e1u06-esd** v_peak: The block's 1 nH. A SOT-23-6 has about 1.3 nH in its own leads, and the rule's 1.6 nH gives 112 V. The plot has a point every 0.5 ns, so the real peak may be higher than the 148 V it draws.
- **tpd4e1u06-esd** v_30ns: Not known. The sheet's own TLP curve has 20.7 V at 16 A, and this plot shows 28 V at about that current. It is still ringing a little there.
- **tps25210-evm** rise: Input: the slew rate. The rule took the data sheet's table, 0.5 V/ms, stated at 2.7 V in. The board rose at about 0.64 V/ms, close to the 0.61 that the sheet's equation gives; with that the rise is 6 % long and the current 12 % low. The prediction stays as frozen.
- **tps43061-evm** ripple_9v: Input: the output capacitance. The repo's generic DC-bias curve leaves 28 of the 40 uF fitted; the data sheet's own design example takes 22 uF for the same four capacitors. With 22 the block gives 0.052 V here (-20 %) and the other five numbers stay inside, with 20.6 kHz, 63.5 deg and 12.9 dB. The crossover alone fits about 23 uF, the ripple about 17. The parts list names no maker, so no curve settles it.
- **tps54020-evm** fc, dip, ovs: Not found. 1.7 times the loop gain the sheet gives would put the crossover at 28 kHz, the phase margin at 68 deg and the dip at 123 mV, all inside. The load's edge isn't it: the trace shows 8 to 10 us, and 0.44 A/us gives the same dip.
- **tps54020-evm** ripple: Not found. Output ripple reads higher than the block says on most of these boards (MEASURED.md, Output ripple).
- **tps54060-evm** fc: Not found. Without the factor for small ripple (0.794) the one 47 uF output capacitor would be 36 uF and the crossover 14.0 kHz, inside, with the other numbers still inside too.
- **tps54060-evm** ripple: The smooth part is 5 to 10 pixels tall in the picture, and looks like a short sag in the on-time, no triangle. Output ripple reads higher than the block says on most of these boards (MEASURED.md, Output ripple).
- **tps54218-evm** fc: the 0.77 assumed for the capacitors' small-ripple loss, since taken out: with the DC-bias loss alone the block gave 45.1 kHz. The chip's own slope ramp, which it takes now, makes that 37.9, 16 % low (MEASURED.md, the slope ramp).
- **tps54218-evm** pm: in part the slope ramp: the block assumed a less steep one than the chip has. It now takes the one in TI's average model of the TPS54418, and the error went from 18 to -5 deg (MEASURED.md, the slope ramp). Read off the curve; the guide's table prints 58.
- **tps54218-evm** gm: Just inside: the output ceramics' own ESR, 2 mOhm in place of the default 5, took it from 9 dB too high to 4. What is left is lag the board has and the block doesn't (MEASURED.md, the missing lag).
- **tps54240-evm** fc: Not found. Without the factor for small ripple (0.794) the one 47 uF output capacitor would be 36 uF and the crossover 55 kHz, inside. But the gain margin would be 22.1 dB then, 4.6 over the board's and outside.
- **tps54240-evm** ripple: The smooth part is 5 to 10 pixels tall in the picture, so the reading is good to 30 % only.
- **tps54319-evm** fc: the assumed slope ramp, which gives 55.4 kHz. With the one in TI's average model, which the block takes now, it is 43.9, 1 % high (MEASURED.md, the slope ramp).
- **tps54319-evm** pm: in part the slope ramp: the block assumed a less steep one than the chip has. It now takes the one in TI's average model, and the error went from 17 to -8 deg (MEASURED.md, the slope ramp). The output ceramics' own ESR, 2 mOhm in place of the default 5, took it to -11, just outside. The block now lags more than the board at the crossover and less than it higher up (MEASURED.md, the missing lag). Why is not found. Read off the curve; the guide's table prints 49 at 50 kHz, where the curve has 46.
- **tps54319-evm** gm: Inside since the output ceramics' own ESR went in, 2 mOhm in place of the default 5: it was 5 dB too high. Higher up the board still lags more than the block (MEASURED.md, the missing lag).
- **tps54331-evm** gm: Not the averaging: the same circuit stepped cycle by cycle (eng.sim.switched) reads 17.4 dB. It was 3.4 dB too high until the output ceramics' own ESR went in, 2 mOhm in place of the default 5. What is left is phase lag that neither circuit has, that of a 390 ns delay (MEASURED.md, the missing lag). The sheet gives no value that would explain it.
- **tps54331-evm** dip, ovs: Input: the block steps the load at its default 1 A/us. The plot's load has an RC-like edge of about 90 us and goes from 0.5 to 2.45 A. With that edge and those currents the block gives 0.084 V for both, 8 and 9 % under the plot. The model is not at fault; the default edge is harsher than this board's test. With 42 uF in place of 64 the instant edge dips deeper still, and the slow one the same.
- **tps54331-evm** ripple_7v5: Not predicted blind: the input voltage came off the plot (see ripple). The ripple fits 1.7 mOhm (2 entered) in series with 43 uF, and the maker's curves give 42 uF.
- **tps54340q-evm** fc: the 0.77 assumed for the capacitors' small-ripple loss, since taken out: with the DC-bias loss alone the block gives 15.8 kHz.
- **tps54360-evm** gm: Inside since two inputs its documents give went in: the error amplifier's own capacitance, 22 pF (1.7 dB), and the output ceramics' own ESR, 2 mOhm in place of the default 5 (1.5 dB). It was 4.5 dB too high. The circuit stepped cycle by cycle reads 19.0 dB. The board still lags more than either (MEASURED.md, the missing lag).
- **tps54360-evm** ripple: The output ceramics, in part. The plot shows the inductor current too, 0.65 A against 0.60 A computed, and the ripple lags it as a plain capacitor of about 31 uF would. The maker's curves leave 44 of the 94 uF fitted and the loop crossover asks for about 55, so something else adds to the ripple; not known what. No factor was added.
- **tps54361-evm** fc: the 0.77 assumed for the capacitors' small-ripple loss, since taken out: with the DC-bias loss alone the block gives 18.7 kHz.
- **tps54388-evm** fc: the 0.77 assumed for the capacitors' small-ripple loss, since taken out, and the assumed slope ramp. With the DC-bias loss alone the block gave 111 kHz; with the ramp in TI's average model too it gives 87.9 (MEASURED.md, the slope ramp).
- **tps54388-evm** pm: Inside since the slope ramp and the ESR are the chip's and the capacitors' own. The ramp of TI's average model took the error from 45 to 19 deg (MEASURED.md, the slope ramp), and the ESR of five ceramics side by side, 0.8 mOhm in place of the default 5, from 19 to 6.
- **tps54388-evm** gm: The block gives a gain margin since the output ceramics' own ESR went in (0.8 mOhm, not the default 5); before, its phase never reached zero. It is too high: above the crossover the board lags more than the block (MEASURED.md, the missing lag).
- **tps54424-evm** fc: The part's curves cut the miss from -52 to -33 %. The load-step area independently suggests higher effective gain. With it the crossover is within 10 %. See MEASURED.md, "The TPS54424 load step".
- **tps54424-evm** pm: The original sampling Q was 1.0. With Q 0.45 the error was +16.5 deg. TI's ESR removes 2.4 deg. The remaining error includes reading phase at too low a crossover. The separate load-step estimate puts the margin within 7 deg. The schematic-only score uses no trace.
- **tps54424-evm** gm: TI's ESR cuts the miss from +7 to +4.4 dB. Using the gain from the load step as well brings it within 2 dB in the averaged model. The chip's slope ramp is still unknown.
- **tps54424-evm** ovs: The lower ESR raises this from 30 to 33 % too deep. The dip is also too deep, consistent with low loop gain (see fc).
- **tps54478-evm** pm: Not found. With four times the ESR, 8 mOhm in place of 2, the block gives 78 kHz and 65 deg. That was tried after the reading and is a guess: no document states it.
- **tps54519-evm** fc: In part the slope ramp: the block assumed 2.3 A a cycle and had 178 kHz. With the 9 A in TI's average model, which it takes now, 103. The measured curve fits 16 to 23 A (MEASURED.md, "A buck with a feed-forward capacitor"). Where the rest comes from is not found.
- **tps54519-evm** gm: The slope ramp: the block assumed 2.3 A a cycle and had 10.4 dB. With the 9 A in TI's average model it is 4.04 dB low, where 4 is allowed.
- **tps54561-evm** fc: the 0.77 assumed for the capacitors' small-ripple loss, since taken out: with the DC-bias loss alone the block gives 22.5 kHz.
- **tps54561-evm** gm: Inside since two inputs its documents give went in: the output ceramics' own ESR, 1.3 mOhm in place of the default 5 (3.3 dB), and the error amplifier's own capacitance, 22 pF (1.6 dB). It was 5 dB too high.
- **tps54618-evm** fc: not found. The real loop is faster than the block makes it with either capacitance; it would take about half the fitted capacitance.
- **tps54618-evm** pm: Inside since the slope ramp and the ESR are the chip's and the capacitors' own. The ramp of TI's average model took the error from 18 to 13 deg (MEASURED.md, the slope ramp), and the ESR of five ceramics side by side, 0.8 mOhm in place of the default 5, from 13 to 8.
- **tps54618-evm** gm: The block gives a gain margin since the output ceramics' own ESR went in (0.8 mOhm, not the default 5); before, its phase never reached zero. It is too high: above the crossover the board lags more than the block (MEASURED.md, the missing lag).
- **tps54620-evm** fc: Predicted blind with the generic derating curve, which left 142 uF. With the maker's curves, 100 uF, and the assumed slope ramp the crossover was within 2 %. The chip's own ramp, which the block takes now, makes it 37.9 kHz, 13 % low (MEASURED.md, the slope ramp). The board was held back from the engine's fixes.
- **tps54620-evm** pm: Model: the block took a sampling Q of 1.0. The default is now 0.45, made from the three find bucks. This board was held back from that fix, and its error fell from 29 to 20 deg, then to 15 with the ceramics' own curves. The block now takes the slope ramp in TI's average model of the TPS54623, and the error is 2 deg (MEASURED.md, the slope ramp).
- **tps54620-evm** gm: Too low by a little more than the allowed 4 dB. The block gives one since the ceramics' own ESR went in; before, its phase never reached zero. The same circuit stepped cycle by cycle (eng.sim.switched) still has none below fsw/2, so the block's 27 dB comes from the averaging. The plot's phase flattens near zero from 250 to 310 kHz, so the reading is loose.
- **tps54620-evm** dip: the block takes the slope ramp of TI's average model of the TPS54623 now, and its loop is slower than the board's; with the assumed one it was 2 % too deep (MEASURED.md, the slope ramp). The ceramics' own ESR, 2 mOhm in place of the default 5, took it from 21 to 27 % too deep, and the overshoot from 28 to 32 %.
- **tps54620-evm** ovs: see dip.
- **tps54620-evm** ripple: Not known. The ripple fits 11 mOhm in series with 21 uF; two 100 uF ceramics are fitted, the maker's curves leave 100 uF of them, and the loop crossover on the same board asks for about 80. The plot is the clearest of the six, so it is not the reading. The guide's revision list says C8 and C9 were changed, so the board measured may not have carried the parts now listed.
- **tps54622-evm** fc: the block takes the slope ramp of TI's average model of the TPS54623 now; with the assumed one it was 42.9 kHz, 5 % low (MEASURED.md, the slope ramp).
- **tps54622-evm** gm: the slope ramp, as for fc: with the assumed one it was 19.2 dB (MEASURED.md, the gain margin).
- **tps54678-evm** pm: In part the error amplifier's own pole. The block puts one at half the switching frequency when nothing states it, and TI's average model has 1.3 pF there, which moves it out of the way: 57 kHz and 63 deg. With four times the ESR as well, 3.2 mOhm in place of 0.8, 58 kHz and 71 deg. Both were tried after the reading. The blind number took the TPS54618's slope ramp, 8.56 A a cycle, by a misreading. The chip's own, 9.08, costs 0.6 deg more.
- **tps54821-evm** pm: Not found. With the 8 A a cycle of TI's average model, which the block takes now, it is 38 deg, further off than the 50 of the assumed ramp. With C11, the capacitor the schematic draws and the parts list doesn't count, it is 62.
- **tps54821-evm** dip, ovs: Perhaps C11, which the schematic draws and the parts list doesn't count: with it the block gives a dip of 122 and a rise of 123 mV. But then the crossover is 93 kHz, and the board reads 59. Without it the chip's own ramp made the dip deeper, 180 to 211 mV.
- **tps54821-evm** ripple: Not found. Output ripple reads higher than the block says on most of these boards (MEASURED.md, Output ripple). Here 8 mOhm of ESR in place of 2 would give 12.9 mV.
- **tps55340-evm** fc_12v, pm_12v, gm_12v, fc_5v, pm_5v, gm_5v: Not the averaging: the same circuit stepped cycle by cycle misses the same way (19.8 kHz, 25.7 deg, 5.0 dB at 12 V; 8.8 kHz, 30.7 deg, 5.5 dB at 5 V). The plot fits a loop with about half the gain, but this board's own load steps fit the full gain: at half they come out about 40 to 80 % too deep. The two measurements disagree with each other about the gain, and the guide's text (15.6 kHz, 59.6 deg; 5.3 kHz, 66.5 deg) disagrees with its own plot. A second board with this chip (tps55340-pmp10486) misses its loop plot the same way, and there the load steps agree with the plot. So the chip's real loop has less gain; why this board's steps say otherwise is not known.
- **tps55340-pmp10486** fc_4v5, pm_4v5, gm_4v5, fc_5v, pm_5v, gm_5v, fc_5v5, pm_5v5, dip_0a75: The chip. The first TPS55340 board (tps55340-evm) misses its loop plot the same way, and here the load steps agree with the loop plot: the real loop has less gain than the data sheet's numbers give. The parts' resistances, which the block leaves out, explain about 2 of the 5 dB. A current sense gain of 27.5 mOhm in place of the sheet's 15 brings all 15 loop and step numbers here inside. It was picked after the plots were read and nobody knows why it would be so, so nothing was changed.
- **tps55340-pmp10486** gm_5v5: The chip, as fc_5v5. It was inside at -3.5 dB until the error amplifier's own capacitance went in (115 pF, from the 500 kHz the sheet prints), which takes 1.2 dB off.
- **tps55340-pmp10486** dip_0a5, dip_0a25: Just inside since the error amplifier's own capacitance went in; it was just outside. The rest is the chip. The first TPS55340 board (tps55340-evm) misses its loop plot the same way, and here the load steps agree with the loop plot: the real loop has less gain than the data sheet's numbers give. The parts' resistances, which the block leaves out, explain about 2 of the 5 dB. A current sense gain of 27.5 mOhm in place of the sheet's 15 brings all 15 loop and step numbers here inside. It was picked after the plots were read and nobody knows why it would be so, so nothing was changed.
- **tps55340-pmp10486** ripple_4v5, ripple_5v5: Input, most likely the Oscon capacitor's inductance, which the block does not have: the plot shows a hump in each cycle, as the ceramic and the Oscon would ring. Not checked.
- **tps55340-pmp11228** fc_100ma, pm_100ma, fc_50ma, pm_50ma: The chip, a third time: the plot has the block's shape and less gain. Near the crossover the block is about 7.5 dB too high at 100 mA and 10 at 50 mA, and the curve is so flat there (7 to 9 dB a decade) that this moves the crossover a long way. 27.5 mOhm takes off about 5 dB: 1334 Hz and 109.9 deg at 100 mA, 1356 Hz and 109.6 deg at 50 mA, all four still outside, so it was dropped by the rule above. No one current sense gain fits both loads: the board's gain falls 2.4 dB from 100 to 50 mA and the block's stays put. Why is not known.
- **tps563201-ds** dip: Input: the load's edge. The sheet's text gives none, so the row takes the block's 1 A/us, and the plot's is about 0.12. With that the D-CAP2 loop gives 0.0125 V, 11 % over the plot. Until 2026-12-28 the row ran the peak current loop, which gave 0.105 V, and 0.081 V with the plot's edge.
- **tps563201-ds** ovs: Input: the load's edge. The sheet's text gives none, so the row takes the block's 1 A/us, and the plot's is about 0.12. With that the D-CAP2 loop gives 0.0125 V, 11 % under it. Until 2026-12-28 the row ran the peak current loop, which gave 0.105 V, and 0.081 V with the plot's edge.
- **tps563201-ds** ripple: Not known. The inductor's ripple makes 12.8 mV in about 13 uF, and 43 uF is what the generic curve leaves of the capacitors fitted.
- **tps563201-pmp21065** ovs: The step starts from no load, where the chip skips pulses and holds its output about 87 mV higher. On the release the output climbs to that level and stays: it is a shift, not a peak. The block has no such state and lets the current run backwards, so its 156 mV is a real peak, at 1 A/us. With the plot's own edge, about 0.015 A/us, the D-CAP2 loop gives 12 mV: the transient is that small and the rest is the shift. The peak current loop gave 261 mV, and 76 mV with that edge, near the 87 by luck. The row keeps the 1 A/us it was predicted with.
- **tps563201-pmp21065** ripple: Input, most likely the output capacitance. The plot's period is 1.86 us, 539 kHz where the sheet's typical value is 580. With that the ripple fits 9.2 uF, and the generic curve leaves 12.1 of the capacitors fitted. The other TPS563201 case misses the same way.
- **tps563201-pmp21065** t_ss: The plot is not of the chip's soft start. The 12 V input takes about 30 ms to come up. The chip starts when it is near 4 V, brings the output to 3.6 V in about 1 ms, which is its soft start, and then the output follows the input up, about half a volt below it. The block takes an input that is already there.
- **tps563201-slvae93** ovs_c4u7: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current falls at about 0.073 A/us. With that the block gives 0.036 V, then 46 % too small. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** dip_c5u2: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current rises at about 0.145 A/us. With that the block gives 0.074 V, inside. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** ovs_c5u2: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current falls at about 0.073 A/us. With that the block gives 0.038 V, inside. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** dip_c38u: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current rises at about 0.145 A/us. With that the block gives 0.095 V, inside. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** ovs_c38u: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current falls at about 0.073 A/us. With that the block gives 0.048 V, inside. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** dip_c47u: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current rises at about 0.145 A/us. With that the block gives 0.067 V, inside. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** ovs_c47u: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current falls at about 0.073 A/us. With that the block gives 0.036 V, inside. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** dip_c100u_25: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current rises at about 0.145 A/us. With that the block gives 0.075 V, still 34 % too deep. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** ovs_c100u_25: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current falls at about 0.073 A/us. With that the block gives 0.046 V, still 54 % too high. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** dip_c100u_220: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current rises at about 0.145 A/us. With that the block gives 0.068 V, inside. Found after the reading, so it is not a prediction.
- **tps563201-slvae93** ovs_c100u_220: Input, mostly: the load's edge. The note says 0.25 A/us, and the plot's own current falls at about 0.073 A/us. With that the block gives 0.037 V, inside. Found after the reading, so it is not a prediction.
- **tps564201-ds** ovs_f23: The mode, probably: at 0.1 A the chip skips pulses and this loop does not. After the first peak the output sags and rises again.
- **tps564201-ds** dip_f24: Not known. The peak shape is right and the size is not. Fig 24 is printed at 10 mV/div and its neighbours at 20 and 25. At 20 mV/div it would be 5.0 mV, still 40 % off. Its ripple agrees with Fig 21 at 20, its droop with Fig 16 at 10, so the printed scale stands.
- **tps564201-ds** ovs_f24: Not known. The peak shape is right and the size is not. Fig 24 is printed at 10 mV/div and its neighbours at 20 and 25. At 20 mV/div it would be 5.6 mV, 15 % off. Its ripple agrees with Fig 21 at 20, its droop with Fig 16 at 10, so the printed scale stands.
- **tps564201-ds** dip_f25: Not known. 34 % too deep, with the reading good to 19 %. The plot droops 5.3 mV over this step where Fig 16 gives 3.6.
- **tps57114-evm** fc: the 0.77 assumed for the capacitors' small-ripple loss, since taken out, and the assumed slope ramp. With the DC-bias loss alone the block gave 111 kHz; with the ramp in TI's average model of the TPS54388-Q1 too it gives 87.9 (MEASURED.md, the slope ramp).
- **tps57114-evm** pm: Inside since the slope ramp and the ESR are the chip's and the capacitors' own. The ramp of TI's average model of the TPS54388-Q1 took the error from 44 to 18 deg (MEASURED.md, the slope ramp), and the ESR of five ceramics side by side, 0.8 mOhm in place of the default 5, from 18 to 5.
- **tps57114-evm** gm: The block gives a gain margin since the output ceramics' own ESR went in (0.8 mOhm, not the default 5); before, its phase never reached zero. It is too high: above the crossover the board lags more than the block (MEASURED.md, the missing lag).
- **tps61023-ds** dip: The block picks its own network, for a crossover at a tenth of the clock. The real loop is slower: 0.7 A over 0.31 V and this much capacitance is about 35 kHz (0.7 / (2 pi C dv)), a thirtieth of its 1 MHz.
- **tps61023-ds** ovs: As the dip.
- **tps61178-ds** inrush: Model: the chip first charges the output to 1.1 times the input through a switch that is not a voltage ramp, and that surge is 2.7 times the highest current of the ramp after it. The block has only the ramp.
- **tps61372-ds** inrush: Input: the load. The capture's own settled current is about half of what the printed 12.5 ohm would draw, so the block was given a load the board didn't have.
- **tps7a02-ds** dip_1m_50m: Not predicted blind: the sheet's front page prints this dip, 100 mV, and it was read while the chip was picked.
- **tps7a02-ds** ovs_1m_50m, dip_0_50m, ovs_0_50m, dip_0_200m: Model: a report takes 300 kHz as the loop speed of any LDO and its loop is linear. This chip's gate is parked far off at no load, so it dips 169 to 215 mV from there and the block gives a fifth to a half of it. Set from two of its plots, the gate rule in eng/sim/ldo_gate.py gives 6 of these 7 within 30 % and failed on the other chips.
- **tps7a05-ds** dip_0_100m_slow, ovs_0_100m_slow, dip_0_200m_slow, ovs_0_200m_slow, dip_0_50m, ovs_0_50m, dip_0_150m, ovs_0_150m, dip_0_200m, ovs_0_200m, dip_1m_50m, ovs_1m_50m, dip_1m_150m, ovs_1m_150m, dip_1m_200m, ovs_1m_200m, dip_3u_3m, ovs_3u_3m: Model: a report takes 300 kHz as the loop speed of any LDO. This chip runs on 1 uA and is far slower: from 50 mA up it dips 182 to 794 mV, and the block gives 6 to 34 times less. Set from two of its plots, the gate rule in eng/sim/ldo_gate.py gives 10 of these 18 within 30 %, and too little overshoot on most of the rest.
- **tps7a20-ds** dip_200n, ovs_200n, ovs_0a_200n: Model: a report takes 300 kHz as the loop speed of any LDO, and this chip is faster on a 1 uF output: the plot read first has a 39 mV dip and the block gives 152. No single speed describes it either. Its dip grows from 39 mV (from 1 mA, 1 us edge) to 79 (from 1 mA, 200 ns edge) and 169 (from no load), and its overshoot stays at 20 mV or less. The block's loop is linear and gives about the same for all of them.
- **tps7a21-ds** ovs_1m_200n: Model: a report takes 300 kHz as the loop speed of any LDO. This one is faster when the load falls, so the block's overshoot is 8 times too big.
- **tps7a47-evm** dip, ovs: Model: the LDO's error amp had a flat gain, so the rail sagged and stayed there, and no dip was left. It now has an integrator. What remains is the generic 300 kHz loop bandwidth, as the sheet gives none, and the plot does not state its input voltage or output capacitor.
- **tps7a57-ds** dip, ovs: Input, most likely the loop speed: the block assumes 300 kHz, and the real regulator answers several times faster. The sheet gives no figure. The plot is a spike at the edge with almost no slow dip after it.
- **tps7a94-ds** dip_1v2_1a, ovs_1v2_1a, dip_3v3_500m, ovs_3v3_500m, dip_3v3_1a, ovs_3v3_1a, dip_5v2_500m, ovs_5v2_500m, dip_5v2_1a, ovs_5v2_1a: Model: a report takes 300 kHz as the loop speed of any LDO, and this chip is faster: the block's dips are 2.7 to 4.1 times the real ones and its overshoots 3.2 to 5. The real step is also about the same at 1.2, 3.3 and 5.2 V out (14, 16 and 16 mV for 0.1 to 1 A), while the block's grows from 44 to 66 mV as it takes the output capacitor to lose more of its value at a higher voltage.
- **tps7h1111-ds** dip_fast, ovs_fast, dip_half, ovs_half: Not in the block: inductance. The plot is a needle under 0.1 us wide that is gone before a 530 kHz loop could act. On the four fast steps its height over the drawn edge is the same 4.4 to 5.7 nH (capacitors, board and probe together), and the block has none. The block's own number is the ESR's drop.
- **tps7h1111-ds** ovs_slow: Input, most likely the ESR: 22.5 mohm comes from the capacitor's part number, which is probably its limit. With 10 mohm the block gives 0.0046 V.
- **tps7h1121-ds** dip: Input, most likely the ESR: 65 mohm is the sheet's figure for the capacitor, probably its limit. With 30 mohm the block gives 0.038 and 0.030 V, with 15 mohm 0.028 and 0.019 V. The output had not settled at the plot's edge, so the real dip is 0.033 to 0.050 V; against 0.050 this row would be inside.
- **tps7h1121-ds** ovs: Input, most likely the ESR: 65 mohm is the sheet's figure for the capacitor, probably its limit. With 30 mohm the block gives 0.038 and 0.030 V, with 15 mohm 0.028 and 0.019 V. The output had not settled at the plot's edge, so the real overshoot is 0.016 to 0.036 V: a miss either way.
