## 2026-12-27 [review][check_ratings] A supply pin the check skips is named in the report

`check_ratings.py` holds each supply pin to the lowest voltage its rail is
stated to sit at. When a rail stated no lowest voltage, the check left its pins
out and the report did not say so. A run on a board that states none looked the
same as a run where all pins passed.

The report now lists each such pin under `supply_minimums_skipped`, and
`not_judged` has one line per rail with the pins and the volts they need. On
the 24 of our boards that have a layout, three state every lowest voltage they
need and have no pin listed. Another 14 list 44 pins between them.

The first version named one pin for each chip and rail, so a chip with four
supply pins on one rail showed one. It also named a negative supply tied to
ground, and a pin whose lowest allowed voltage is 0 V. Reading the list for
each board showed all three.

Lesson: when a check leaves something out for want of an input, its report
names what it left out and the input to add.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_low_supply.py
