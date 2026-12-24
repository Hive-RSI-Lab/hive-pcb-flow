## 2026-12-22 [pcb][thermal] The heat check only read the rise
Found working #1601, 2026-12-22. check_thermal worked out how hot a part gets
and counted vias near it. It never looked at whether the things that carry the
heat away could work. A heatsink's land could be under solder mask, or its one
screw let it turn. Vias could sit beside the pad and not in it, or lead to a
net with no copper on any other layer. min_vias 0 switched the via check off
with no reason given. Two parts on one pour were each judged as if alone.

It now has a rule for each, and warns when a part over 60 C on the bench has
no HOT legend within 10 mm. On 18 saved boards it named 6 parts on one board
whose vias would reach nothing, 12 groups on 5 boards that pass alone and fail
together, 2 via checks switched off, and 35 unmarked hot parts on 13 boards.
None of those boards says where its heatsink sits, so the land and screw rules
have only been tried on test boards. The same run crashed on a coil bigger than
the copper model's ceiling (645 mm2), which is fixed.

Lesson: a temperature figure is only as good as the path it assumes. Check that
the vias land on copper, the heatsink touches bare metal, and the neighbours'
heat is in the sum.

Triage: now L2 | target L2 | owner scripts/check_thermal.py | status done | note tests/test_thermal_lessons.py, seven golden mutants in tests/golden/manifest.d/check_thermal.yaml
