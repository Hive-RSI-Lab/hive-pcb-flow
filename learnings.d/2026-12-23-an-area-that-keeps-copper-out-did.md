## 2026-12-23 [placement][power][gate] An area that keeps copper out did not block a power path
The power corridor check looks for room between the parts for each supply's
copper. It was meant to stay out of rule areas that forbid tracks and pours,
but it asked each area for `tracks` when the parser keeps that under `flags`.
No area ever answered, so a supply could be passed through an antenna keepout.
Nothing failed: a missing key read as "copper is welcome here".

Found by planting a fault: a no-copper wall across the only way through, which
the check passed.

Lesson: a check that has only seen boards it should pass has not been tested.
Plant the fault it is for and see it fail, once for each kind of thing it says
it looks at.

Provenance: a PCIe card's placement, 2026-12-23.

Triage: now L2 | target L2 | owner scripts/lib/power_corridor.py | status done | note tests/test_power_corridor.py test_an_area_that_keeps_copper_out_blocks_the_path (tracks, pours, and an area that allows both)
