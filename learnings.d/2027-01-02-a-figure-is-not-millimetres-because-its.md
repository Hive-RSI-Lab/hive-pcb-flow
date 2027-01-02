## 2027-01-02 [dfm] A figure is not millimetres because its unit wasn't understood
"COPPER IN PLATED HOLES 10 um" was read as 10 mm holes. The pattern took a unit if it knew
it, and called any other figure millimetres. "HOLES 4 PLACES" and "HOLES 90 deg" went the
same way. Now a figure with another unit, or a count, is no hole size. A bare "HOLES 3.2"
still is one.

The same list had U3's name taken for the label of a fiducial 0.8 mm away. A fiducial is for
the placement camera and nobody looks for its name, so it can't claim one
(`check_silk.label_rivals`). A name printed over a fiducial is still a fault.

On 42 boards these two changes took away those two findings and no other, and a note that
really gives the wrong hole size still gets its warning.

Lesson: where a pattern has an optional unit, test it with a unit it doesn't know.

Triage: now L2 | target L2 | owner scripts/lib/board_notes.py | status done | note tests/test_dfm_board_notes.py, tests/test_checks_s5.py
