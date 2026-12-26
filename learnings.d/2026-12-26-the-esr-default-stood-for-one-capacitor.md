## 2026-12-26 [power][check] The ESR default stood for one capacitor, however many a board had

The simulator's regulator block takes 5 mOhm for the output capacitors when nobody gives a
number. That is about right for one ceramic. The TPS54388-Q1, TPS57114-Q1 and TPS54618 boards have
five side by side, 0.8 mOhm together, and the default alone made their phase margin read 5 to
13 deg too high. We had looked for a missing delay or pole in the chip first. `pdnlib.py` had a table of
ceramic ESR by size all along, and `check_converter.py` read it; the simulator did not. With the
table in every case, and the error amp's own capacitance where the data sheet prints its
bandwidth, 104 of 188 numbers are inside the allowed error, up from 98.

Lesson: before you look for an effect the model lacks, print every input a case left at its
default and ask whether a document or a table in the repo already gives it.

Triage: now L2 | target L2 | owner scripts/sim_blocks.py | status done | note _output_bank takes each ceramic's ESR by size, in parallel, and tests/test_sim_blocks.py checks it; a hand-written case that leaves esr out still gets the 5 mOhm
