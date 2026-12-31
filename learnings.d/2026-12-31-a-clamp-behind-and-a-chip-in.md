## 2026-12-31 [checks] A clamp behind and a chip in a slot
Two faults of place planted in a finished power board passed every check:

- The surge clamp TH1 was moved to the far end of +15V, past both converters.
  check_esd looked at the net on the connector itself. On this board a switch, a
  diode and a fuse stand between the jack and +15V, so it never got there.
- The capacitor C8 was turned into the slot between a tall converter and a
  ribbon header. Pad to pad there is room, so check_iron_room passed. No iron
  gets down there.

check_esd now walks the supply through what carries its current, and compares
copper lengths from where it comes in. check_body_clash tries the shape of a real
iron tip on each pad soldered by hand, past the 3D bodies.

The first draft of the iron check named parts with nothing near them on 8 of 60
boards. It didn't let the tip touch the part's own end or lead, and that is
where a tip goes. Drawing the findings showed it in a minute; the count of
findings had looked plausible.

Lesson: draw the first findings on other boards before believing a new geometry
check, and let the tool touch what it is meant to touch.

Triage: now L2 | target L2 | owner scripts/check_body_clash.py | status done | note tests/test_body_clash.py, tests/test_check_esd.py
