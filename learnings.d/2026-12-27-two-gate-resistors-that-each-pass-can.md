## 2026-12-27 [pcb][power] Two gate resistors that each pass can fail together
#1595 items 4 and 8. Two lessons from board reviews that no check read. A gate
driver states the least series resistance at its output; a designer gives each
of several FETs its own resistor, each above it, and the output sees them in
parallel. And a part picked at exactly a datasheet's minimum value is under it
for half its tolerance band.

check_ratings now errors `gate_r_below_floor` (floor from the extraction's new
`gate_r_min`) and `value_below_minimum` (from a new `value_min` key on a
parts.json line). It names every driver whose floor nobody has read.

Lesson: work out what the driver's pin sees, not what each resistor is, and
write a stated minimum beside the part that has to meet it.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_1595.py, mutants gate-r-below-floor, value-below-minimum
