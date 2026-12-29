## 2026-12-29 [pcb][power] A boost was judged only at its top input

Found on PCB-0021-A, a battery board. +SYS is declared 4.4 V with a 3.0 V
minimum, and check_converter worked the TPS61023 out at 4.4 V alone. A boost's
inductor carries Iout / (1 - D), so it works hardest at the lowest input: from
4.4 V to 3.0 V, L1's peak at 1.3 A goes from 1.91 A to 2.92 A, and the load the
switch limit allows falls from 2.56 A to 1.91 A. A 2.2 A load would have passed.
Now a boost whose input net declares a `min` is judged there too, and the record
holds both sets of figures. With no `min` it says so. Run on every board here:
two have a boost, PCB-0021-A still passes, and PCB-0018-A's +5V states no `min`.
Lesson: judge a converter at the end of its input range that is hardest on it.
For a buck's ripple that is the top, for a boost's current the bottom.

Triage: now L2 | target L2 | owner scripts/check_converter.py | status done | note tests/test_check_converter.py
