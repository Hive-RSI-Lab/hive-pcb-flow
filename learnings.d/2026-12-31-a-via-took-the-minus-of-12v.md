## 2026-12-31 [silk] A via took the minus of -12V
A GND via moved 5 mm on a finished board landed on the minus of the printed
"-12V". The made board would say 12V at the -12 V terminal. Every check passed:
KiCad's `silk_over_copper` looks at mask openings, and a tented via has none,
and `check_silk` only compared silk with pads.

`check_silk` now draws each letter the way KiCad does (gerbonara ships the same
font) and warns when open holes take half of a letter's ink or more
(`silk_cut_by_hole`). The hole counts 0.1 mm wider, the distance Eurocircuits
clips a legend from a hole. The half is our own number, set by looking at
drawings of the 30 worst letters on 97 finished boards: at 45 % most still read.

The first version drew part names reversed when the part was turned half round.
KiCad turns a part's own text upright unless it is unlocked. Comparing 1865 texts
with KiCad's own shapes found it; the board with the fault didn't.

Lesson: when you redo something KiCad draws, compare it with KiCad's own shapes
on many boards before you build a rule on it.

Triage: now L2 | target L2 | owner scripts/check_silk.py | status done | note tests/test_silk_ink.py
