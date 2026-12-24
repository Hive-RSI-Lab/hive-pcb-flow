## 2026-12-24 [check][intake] A rated part on a supply with no stated voltage was skipped in silence

A board from outside had ten capacitors rated below the line they sit on: 10 V
parts on a 3-cell battery line, 16 V parts on two solar inputs of up to 24 V.
`check_ratings` said nothing about any of them. It compares a two-net part only
when both nets have a known voltage, and the lines were called `/BATT` and
`/SOLAR1`, with no constraints file. So the parts were dropped, and the report
read as if they had been looked at.

The highest supply on a board is often the one with no number in its name, so
the check was blind exactly where a low rating hurts most.

Six of the ten had no rating to compare either. The part codes were on the
footprints, but an imported board has no parts list, and nothing made one.

Lesson: when a check passes over a part, its report has to name the part and
what is missing. Ask of every early `return None` who will read that it
happened. On a board from outside, state the voltages of its supply lines
before you trust a clean ratings report.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note lines_needing_volts; tests/test_silent_pass.py, test_intake.py (#2176)
