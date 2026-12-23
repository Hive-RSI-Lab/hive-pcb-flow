## 2026-12-23 [schematic][check] The debug header had the right pins

`check_pinouts` held an SWD header's data, clock and ground to the standard
and flagged its supply pin only when it was on ground. An open supply pin, or
one on another rail than the MCU's, passed. A probe reads the target's logic
level there: open, most report no target; on 5 V, they drive 5 V into a 3.3 V
part (#1626).

Lesson: a pin whose signal name is right can still be on the wrong rail. Hold
a level-reference pin to the supply of the pins it is a reference for, by
following the signals to the chip and reading that chip's own IO supply.

`check_pinouts` now does that for the 10-pin Cortex and the TC2030 SWD
headers. A plain 1x4 or 1x5 SWD header has no standard pinout to judge by.

Triage: now L2 | target L2 | owner scripts/check_pinouts.py | status done | note tests/test_debug_vtref.py; mutants debug-vtref-open and debug-vtref-rail
