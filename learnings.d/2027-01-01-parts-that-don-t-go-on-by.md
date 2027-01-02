## 2027-01-01 [footprints] Parts that don't go on by hand
Three planted faults passed every check: header holes set 0.254 mm off their line
by turns, a ribbon header printed with its key on the wrong side, and a coil with
oven pads on a board soldered by hand. Copper, netlist and courtyards were right
in all three.

`dfm_check` now has a `pin_rows` family, and `check_iron_room` a finding
`iron_pad_hidden`.

A zigzag is not a fault in itself: 0.005 inch holds a header while it is soldered.
What counts is the room a square pin has in the hole. KiCad's own library gave the
key rule: every 2.54 mm header in it with a drawn opening has that on pin 1's side.
Other families differ, so the rule asks for that pitch.

Lesson: try a rule for parts on KiCad's whole library first. It shows in seconds
which families the rule is wrong for.

Triage: now L2 | target L2 | owner scripts/lib/pin_rows.py | status done | note tests/test_dfm_pin_rows.py
