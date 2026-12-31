## 2026-12-31 [checks] Side lines passed for a cathode bar
Two faults of 28 on a list no check had seen (`projects/layout-test`):

- An SMA diode lost its cathode bar. The two lines along its sides reach further
  at the cathode than at the anode, and `cpl_verify.polarity_mark` took that lean
  for the mark. `silk_fix` asks the same question, so it would have cut the bar
  off itself. A lean now counts only with a stroke that isn't along the part.
  `polarity_mark_missing` warns when both ends are printed alike. It found 8 bare
  diodes and LEDs on 6 of our boards, among 480 board files.
- A 2x8 header's pin 1 blocks stood at pins 15 and 16. Only marks beside pin 1
  were read. All marks at the far end now give `silk_polarity_wrong`.

Lesson: when a check says a mark is good, take the mark off and run it again. If
it still says good, it was reading something else.

Triage: now L2 | target L2 | owner scripts/check_silk.py | status done | note tests/test_silk_polarity.py
