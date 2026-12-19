## 2026-12-19 [layout] One DRC pass names at most 199 silk findings per check, so one silk_fix pass leaves the rest
Found on a 4-layer board of about 400 parts, mostly 0402 passives in dense
groups. Its DRC showed silk_overlap 199 and silk_over_copper 199, and still
showed 199 and 199 after silk_fix had hidden 177 fields. KiCad stops
reporting a check at its error limit, so the first report named only the
first 199 of each, and silk_fix treated those as all of them. Run again by
hand, it took three passes: 398 findings, then 59, then 0, with no other
count changing.

Now silk_fix repeats itself: after each apply it runs DRC again. While silk
is left and the new report names silk it has not handled yet, it plans and
applies again, up to MAX_PASSES. A pass that brings no new op ends the loop,
so a finding no op can clear stops it instead of looping. The report gives
`passes`.

Lesson: a count of exactly 199 from KiCad DRC is the cap, not the total. A
fixer that plans from one report has to repeat until the report shrinks
below the cap, or until it stops changing.

Triage: now L2 | target L2 | owner scripts/silk_fix.py | status done | note tests/test_silk_fix.py (test_run_repeats_while_the_drc_cap_hides_silk)
