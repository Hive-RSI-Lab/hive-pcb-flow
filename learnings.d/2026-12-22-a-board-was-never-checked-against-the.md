## 2026-12-22 [mechanical][verify] A board was never checked against the case it goes in

Found working #1593, 2026-12-22. check_mounting asked only whether a big board
had any mounting hole. An outline over the brief's size cap, a hole 1 mm off its
boss and a 5 V track under a screw's washer all passed: KiCad's DRC knows the
drill, not the case, the drawing or the screw head.

Now the brief's numbers go into constraints `mechanical.outline_max_mm` and
`mechanical.mounting_holes`, and check_mounting holds the board to them
(`outline_over_cap`, `mounting_pattern_mismatch`). Copper on any net but ground
or the hole's own within the washer's radius is `copper_under_washer`: half the
keepout rect drawn for the hole, else one drill diameter.

Lesson: a number the brief gives about the case is only checked if it is written
where a script reads it. Copy size caps and hole positions into constraints when
the requirements are written, not when the board meets the case.

Triage: now L2 | target L2 | owner scripts/check_mounting.py | status done | note tests/test_check_mounting.py, mutants outline-over-cap, mounting-hole-off-pattern, track-under-washer
