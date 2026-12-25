## 2026-12-24 [power] A slew rate read off a table row at another input voltage put the rise time 30 % out

Inrush was checked for the first time: five starts on four TI eFuse boards,
predicted blind. Nine of ten numbers were inside the allowed error. The miss was
an input, not the model: the TPS25210 data sheet's table gives 0.5 V/ms for the
capacitor fitted, at 2.7 V in, and the board at 5 V rose at about 0.64 V/ms. The
sheet's own equation gives 0.61. The inrush came out 28 % low for the same reason,
and low is the unsafe side.

Lesson: inrush is capacitance times slew rate, so check the slew rate's test
conditions against your own input voltage. Where the table and the equation
differ, size the supply and the fuse with the faster of the two.

Triage: now L2 | target L2 | owner eng/sim | status done | note eng/sim/MEASURED.md
