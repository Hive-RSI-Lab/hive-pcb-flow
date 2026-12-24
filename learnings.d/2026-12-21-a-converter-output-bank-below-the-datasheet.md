## 2026-12-21 [converter][cout][power] A converter output bank below the datasheet's table row passes every DC check
Found working #1584 (item 2 of 3), 2026-12-21. An internally compensated
buck's loop is designed around the output capacitance its datasheet table
lists for the switching frequency and output voltage (LMR33630 SNVSAN3F
p. 20 Table 9-2: 2 x 22 uF at 1.4 MHz and 5 V, 4 x 22 uF at 400 kHz). A
board with half that bank, or with one of the two caps marked DNP, has
the right nets, the right DC levels and a clean ERC, and nothing flagged
it.

Now check_converter reads reference/converter_cout.yaml (per-part rows
quoted from the datasheet with its page and sha256), takes the row within
10 % of the board's fsw and 5 % of its Vout (the larger if two match),
sums the rated Values of the fitted capacitors from the output net to
ground, and errors converter_cout_low when the sum is under the row. DNP
caps are named and not counted. An IC with no table is recorded only; one
whose table has no row near the board, or a cap whose value can't be read,
is listed as not judged with the rows the table has.

Lesson: the comparison is rated against rated, because the table is; the
derated (DC-bias) value is a separate, later question, not a reason to
skip the rated one.

Triage: now L2 | target L2 | owner scripts/check_converter.py | status done | note tests/test_check_converter.py (one 22 uF of two errors, DNP named; two pass; no row near is not judged)
