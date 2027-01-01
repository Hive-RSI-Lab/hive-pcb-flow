## 2026-12-31 [silk] Three false warnings measured the wrong thing
Eleven harmless edits on a finished board gave four new silk and iron-room
warnings. Three were false, each because the check measured to the wrong thing:

- The name C1, right beside its own 10 mm can, was given to the diode 0.84 mm on.
  The rule measured to pads, and a can's pads sit far inside it. It now looks at
  the part's printed outline too (`_by_own_outline`), with 0.25 mm to spare.
- The minus of one terminal's label was given to the jack below it, the nearer
  one. A `+` and a `-` are printed as a pair, so they now go to the connector
  whose two poles they line up with (`_sign_owner`).
- A mask opening took 0.015 mm off the 0.15 mm line of a letter. The rule looked at the area.
  It now looks at how deep the cut goes, and warns from half the line's width.

The fourth was right: 1.00 mm from pad to pad is tight for an iron on a board
that is soldered by hand. The edit wasn't harmless.

The margin came from 140 other boards. Without it the new rule also let go of R1
on pd-trigger, 0.65 mm from its own outline and 0.69 mm from the next part's.

Lesson: run a loosened rule on many boards and look at each finding it drops. One
of the three names it dropped should have stayed.

Triage: now L2 | target L2 | owner scripts/check_silk.py | status done | note tests/test_checks_s5.py, tests/test_silk_words.py, tests/test_fab.py
