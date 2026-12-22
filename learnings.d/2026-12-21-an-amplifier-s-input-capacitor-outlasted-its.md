## 2026-12-21 [analog][verify] An amplifier's input capacitor outlasted its DC-detect window

Found working #1612, 2026-12-21. A TPA3118 board had 2.2 uF input coupling
capacitors at 20 dB gain. With the audio plug pulled, one input ramps to its
3 V bias through 60 kohm while the other already sits there, and the part
reads the difference as DC. With the capacitor and the input impedance both
20 % high it stays over the threshold for 465 ms; the part shuts down after
420 ms. An independent review found it by hand. ERC, DRC and an audio-band
simulation all passed.

`check_amp_input` now works out that time for every amplifier in
`reference/amp_inputs.yaml` and warns when it is over the window. By the same
sum, some capacitors in the datasheet's own table (10 uF at 36 dB) are over
the window at the top of their tolerance, so the finding quotes the table's
value and says what it is for.

Lesson: size an amplifier's input capacitor for the time it takes to settle
as well as for the bass it passes, at the top of its tolerance.

Triage: now L2 | target L2 | owner scripts/check_amp_input.py | status done | note tests/test_check_amp_input.py (the board's 2.2 uF, the datasheet's 20 dB values, all eight gain dividers, unread gain and supply); golden mutant amp-input-slow-cap
