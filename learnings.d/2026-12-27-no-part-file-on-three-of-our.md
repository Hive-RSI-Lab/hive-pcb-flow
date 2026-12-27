## 2026-12-27 [parts][ratings] No part file on three of our boards held a supply range

check_ratings holds a rail's lowest volts to each supply pin's recommended
minimum. On a LiPo boost board, an ADC board and a motor driver it had nothing
to hold: none of the 13 parts with a supply pin had a recommended row in its
extraction, and --validate passed all 13 without a word.

The extractor's brief now asks for a `pin_ratings` row on every power_in pin,
and `datasheet_extract.py --validate` lists the pins still without one under
`not_judged` (supply_has_a_range). It doesn't fail the file: a bootstrap pin
has no range to copy.

With the 13 files filled from their datasheets, and the rails' stated low ends
added to constraints, 8 supply pins are judged where none were. All 8 are
inside their range. The motor driver's MCU also lost its "could not be checked"
warning for VBAT, VREF+ and VDDA. Its pins on +12 V, +5 V and +3.3 V are still
not judged at a low end, because the board's files state none.

Triage: now L2 | target L2 | owner scripts/datasheet_extract.py | status done | note tests/test_datasheet_supply_range.py
