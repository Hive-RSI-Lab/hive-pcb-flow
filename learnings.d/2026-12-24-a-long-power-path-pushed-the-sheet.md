## 2026-12-24 [schematic][layout] A long power path pushed the sheet to A2 and lost its headings
Found drawing pcb-0021-a's battery boost, 2026-12-24.

The path itself drew well: input, charger, shared rail, converter, output, as
one wired line. The rest of the sheet didn't follow from it. A low-battery lamp
and a header were laid out as a column of their own, left of the input
connector, so the sheet began with its least important parts and went to A2.
`_under_path` now puts such blocks in a row under the path when they would push
it past an A3's width.

The sheet also had no headings, and nothing reported that. The headings are
worked out from the redrawn sheet, and the path's finder refuses a connector
that is already mirrored. The redraw mirrors connectors itself, so the finder
knew the source and not its own drawing. `_block_titles` now asks with the
connectors unmirrored and puts them back.

Anything that reads the redraw's output has to be tested on that output, with a
connector that needed turning.

A fresh reader still gave that sheet 3.5. What was left was outside the path:
the low-battery lamp stood apart with no heading, the battery rail was wired
all the way round to a header that only taps it, and three power flags had
nothing saying what they were. The finder now draws the detector with its lamp
under the converter, a header with three supplies or more is not a rail's end
once the path is drawn, and the ends, the header and the flags have headings.

The first full redraw with those headings failed, and the copy went back to the
source drawing. The heading placer looked only at parts, and a group of flags
has none. The first look at a drawing stops before the headings go on, so only
the full redraw showed it. Check the full redraw's own status, not its netlist
and rule check: the source drawing passes both.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_power_path.py (blocks beside a wide path go under it; the drawn boost still has its titles)
