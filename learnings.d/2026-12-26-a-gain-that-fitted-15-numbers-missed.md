## 2026-12-26 [power][check] A gain that fitted 15 numbers missed all four on the next board

With 27.5 mOhm in place of the data sheet's 15 mOhm current sense gain, all 15
loop and step numbers of a TPS55340 board came inside the allowed error. The value
had been picked with that board's plots open. On a third board (PMP11228) both
predictions were committed before its plot was opened, and 27.5 missed all four
loop numbers, as 15 did. The board's gain also falls 2.4 dB from 100 to 50 mA, where
the model's stays put, so no single value could fit it.

Lesson: a constant picked with the plots open is a guess, however many numbers it
fits. Before a check uses it, predict a new board with the old and the new value, write
down what counts as holding, commit that, and only then open the plot.

Triage: now L3 | target L3 | owner eng/sim/blocks/regulator.py | status done | note the case tps55340-pmp11228 holds both predictions, the rule and the result; eng/tests/test_sim_measured.py keeps its numbers, eng/sim/MEASURED.md (Boost loop) says 27.5 is dropped
