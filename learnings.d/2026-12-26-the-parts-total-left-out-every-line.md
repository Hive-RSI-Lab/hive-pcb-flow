## 2026-12-26 [ordering][cost] The parts total left out every line the list gave no refs for

Lesson: the quote counted a part's pieces from its `refdes` in parts.json, and most boards' lists have none, so the parts total came out 0 with every line under `unpriced`. The board already holds the count: each footprint carries the code of the part it takes. `order_quote.py` now counts those. Read the footprint's `LCSC` before its `LCSC Part`: the second came with the library part, and on one board it named a red LED where the schematic had picked a green one. A code on the board that the list lacks is now named too.
Triage: now L1 | target L1 | owner scripts/order_quote.py | status done | note tests/test_order_quote_both_sides.py
