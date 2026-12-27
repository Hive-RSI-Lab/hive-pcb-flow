## 2026-12-26 [pcb][schematic] A push switch joined two nets with nobody pressing it
Found working #1611, 2026-12-26, a list of faults from boards already built. A
4-pad push switch has two pads joined inside it, and only the datasheet's
contact diagram says which two. The netlist looks the same either way. Our
usual one, the XKB TS-1187A, joins pads 1 and 2, and pads 3 and 4.

`netlist_audit` now has the pairs in `reference/switch_pairs.yaml` and gives
an error when a switch is wired across them. A switch with no row gets a
warning. The same list gave five more checks, all warnings: a reset pin with
no capacitor, a tantalum or electrolytic capacitor on the plain symbol, an
encoder or Hall line with no pull-up, a TPS61040 with no feedforward
capacitor, and a battery charger counted into the USB port's load.

One proposed check was left out. It said a part whose letters differ from its
library symbol's is renamed by "reset existing annotations". In the source of
KiCad 9 and 10 that command keeps the letters the part has now.

Lesson: before wiring a 4-pad push switch, read the pad pairs off its contact
diagram, and add them to `reference/switch_pairs.yaml`.

Triage: now L2 | target L2 | owner scripts/lib/switch_pads.py | status done | note tests/test_part_wiring.py
