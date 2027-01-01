## 2027-01-01 [checks] One finding for the whole board
Two faults were planted on a finished board: the whole top print moved 2.54 mm,
and every via left without solder mask. The first gave over a hundred findings about
single letters and lines, and none said that the print had moved. The second gave
one warning about one via beside a diode, and nothing about the other 41.

`check_silk` now holds each part's own drawing against its Fab outline. When most
are off by the same vector it gives one finding with the move back
(`silk_layer_shifted`). To know which of the other findings to leave out, it puts the
print back in memory and runs every rule again: what is still found stays in the
report. `dfm_check` does the same with the Gerbers. `check_wicking` counts the
open vias (`vias_all_open`). Both stand first in the report.

The limits come from 842 other boards. None has every via open. None has
60 % of its parts off by the same 0.3 mm or more. One has 105 copies of one footprint
drawn 1.22 mm off its middle, so three different footprints have to agree.

Lesson: when one cause can trip a rule many times, look for the cause first. To
decide what it explains, undo it and run the rules again.

Triage: now L2 | target L2 | owner scripts/lib/print_shift.py | status done | note tests/test_whole_board.py
