## 2026-12-24 [schematic][lint] The lint took a P part for an N part and passed it upside down
Found on pcb-0020-a's full redraw, 2026-12-24.

`not_upright` went from 0 to 1 on a sheet a fresh reader had just rated 4 of 5.
The flagged part, an AO3401A battery switch, was drawn right: source on top,
drain on the battery's line. The checker knew a P part only by a word in its
name, "PMOS" or "PNP", so it judged this one as an N part. The old sheet had it
upside down and counted 0. Two functions held the word list, one each.

`q_polarity` is now the only place that decides, for the lint and the redraw,
and it knows common P part numbers too. A P part it has never heard of still
counts as N: add its number to `_P_PART`.

The ten-board check then flagged pcb-0008-b's AO4407A, which lies flat in the
supply's line: its three source pins and four drain pins differ by half a pin's
pitch in height. `q_against` no longer counts a transistor that lies in a line.

When a count rises on a sheet that reads better, check the count against the
part's datasheet before changing the drawing.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_power_path.py (P parts judged by part number, for the lint and the redraw)
