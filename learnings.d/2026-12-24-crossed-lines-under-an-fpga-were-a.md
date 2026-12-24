## 2026-12-24 [routing][schematic] Crossed lines under an FPGA were a pin choice

A ten-layer network card stopped at 82 open connections, and more router time
closed almost none of them. About thirty were slow lines (LEDs, enables, I2C)
of three FPGA banks, and their straight lines crossed each other 109 times
right under the part. The schematic had picked those pins before anything was
placed. Any pin of the same bank would have done.

`pin_swap` trades the pins of the lines still open, bank by bank, for the
least length left to route. On that board it left 33 crossings, none of them
between lines of one bank, where a swap worked out by hand left 43. It took
75 s with KiCad's checks, and DRC found nothing new.

Lesson: before giving a router more time, count how often the open lines cross
at one part. If that part's pins are interchangeable, choose them after
placement, not before. The tool can't know which pins are: name them per bank
and leave out clock, configuration and strap pins. Change the schematic in the
same step, or the next board_update puts the old pins back.

Triage: now L2 | target L2 | owner scripts/pin_swap.py | status done | note tests/test_pin_swap.py (crossing lines, groups, pairs, locked copper, a shorted plan)
