## 2026-12-31 [checks] A ground via close in a straight line can be far along the copper

`check_decoupling` measured a capacitor's ground pad to the nearest ground via
in a straight line. In a planted fault the pad's only way out was a 0.2 mm
track 14 mm long to a via 4.3 mm off, and it said nothing. On other boards of
ours a track or a gap in the pour stood between the pad and the via in the same
way: 17 mm of copper for 4.9 mm in plan on the stereo amplifier.

The first version walked the graph of tracks, which joins a track to a pour
only at the track's ends, so it read too long where a pour touches the track
partway. The shortest line over the layer's copper has no such gap.

The planted fault was wrong at first too: its track ran through the ground
pour, so the pad's real way out was 4.3 mm and the check was right to be quiet.

Lesson: measure a return along the copper it runs in, and when a planted fault isn't caught, first check that the board really has the fault.

Triage: now L2 | target L2 | owner scripts/check_decoupling.py | status done | note tests/test_checks.py::test_decoupling_ground_pad_far_from_its_via_along_the_copper
