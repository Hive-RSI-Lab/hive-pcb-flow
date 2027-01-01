## 2026-12-31 [checks] Two faults sat inside a footprint
Two faults planted inside footprints of a finished board passed every check:

- One slot of a power jack was turned a quarter, so the leg wouldn't go in. The
  checks compared a slot with the drawing by one number, its narrow side, and a
  turned slot has the same narrow side.
- The pads of an 0805 ceramic capacitor were 2.2 mm wide on a chip of 1.25 mm.
  Murata asks for pads narrower than the chip, because more solder puts more
  stress on the chip when the board bends. No check compared the two widths.

A part record can now give a hole's size along x and along y (`hole_mm`), and
both checks compare the two axes with the board. Without a record the slot is
compared with KiCad's own footprint. That caught the planted jack and the test
board, and then none of 77 slots turned in copies of 61 finished boards: their
connectors were imported from LCSC, so they had no record and no KiCad name. The
check now also compares a slot, by place, with the LCSC model, and catches 71 of
the 77. A ceramic capacitor's pads over 1.5 times
the chip's width are a warning. The 1.5 is our own number: over 97 finished
boards, pads drawn for one chip size were at most 1.33 times as wide.

The first version warned falsely on one finished board. Its footprint
`Pad_Generic_0805-1210` fits any chip from 0805 to 1210, and the check took the
first size in the name.

Lesson: plant a fault in many finished boards before you call a check done.
Compare a hole or a pad along both axes, and when a name gives a range,
judge by the end of the range that fits.

Triage: now L2 | target L2 | owner scripts/check_fp_geometry.py | status done | note tests/test_fp_geometry.py
