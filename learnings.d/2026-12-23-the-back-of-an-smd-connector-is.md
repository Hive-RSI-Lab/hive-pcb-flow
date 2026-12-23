## 2026-12-23 [placement][gate] The back of an SMD connector is free except at its pegs
Found on a network card. The place gate counted any through pad as "goes
through the board" for the whole part, so capacitors on the back behind an SFP
or QSFP connector, which has only two 1.6 mm locating pegs, came out as 32
courtyard overlaps. The same run flagged each connector against its own cage,
and the bracket screw beside a cage mouth as in the way of the module.

Now a surface-mount part meets the other side only with its through pads and
pegs, each grown pad_margin_mm. A through-hole part still claims both sides.
placement.nested names a connector inside its cage; that pair is judged by pad
copper. A cage's insertion zone has no finger room at the sides, because the
module is pulled from in front of the bracket.

Lesson: when a gate reports dozens of the same finding, work out what the parts
share before you move any of them.

Triage: now L2 | target L2 | owner scripts/lib/placelib.py | status done | note tests/test_place.py, tests/test_mating.py
