## 2026-12-29 [assembly][check] A quad with short toes had no fit, and the fallback table turned it 90 degrees wrong

eda-crossover-altium's U1 is a TQFP-32 on a land pattern drawn by the board's
author. Its pads sit 0.45 mm further in than the LCSC model's (C8727), at 0.8 mm
pitch. `cpl_verify` wants each model pad nearer its own board pad than any
other, but tested that as "within half the pitch", 0.4 mm. All 32 pads were
nearest their own at 270 degrees and none at the other turns, and it said
`no_fit`. `bom_cpl` then took the package table's turn, 0, because the table
does not know the name My_32A_M.

A turn now also fits when every model pad's centre lies on its own board pad's
copper. A wrong pitch, a row too far in, pads lying crosswise and a number that
two pads share still have no fit.

Over 59 boards and 3,974 placed parts only U1 changed, from `no_fit` to
`wrong_rotation` (270, the CPL had 0).

Lesson: a quick test that stands in for the rule must fail towards the rule. When
it says no, try the rule itself before falling back to a table.

Triage: now L2 | target L2 | owner scripts/cpl_verify.py | status done | note tests/test_cpl_verify.py (test_a_quad_with_shorter_toes_than_its_model_fits_at_one_turn and the two after it)
