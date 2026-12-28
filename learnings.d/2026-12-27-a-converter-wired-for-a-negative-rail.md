## 2026-12-27 [verify][check_ratings] A converter wired for a negative rail is measured from its ground pin, not from 0 V

A plus 12 V converter makes -12 V when its ground pin goes on the -12V net and
its output pin on GND, and its datasheet draws it so. `check_ratings` compared
the output net with 0 V, read "GND = 0 V", and called a correct part an error.
The same board's converter was also missing from `supply_minimums` with no word
said, because any part whose ground is not at 0 V was skipped.

Only the pin ratings had been moved to the part's own ground (#1006). The
output, a part-list input rating and the lowest supply each kept their own idea
of ground. One helper, `own_negative_ground`, now answers for all four.

Judged this way the input matters more: 20 V in is 32 V across a converter
whose ground pin is on -12V.

Lesson: when a check learns a new reference for its volts, look for each other
place in it that still subtracts nothing.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_negative_converter.py
