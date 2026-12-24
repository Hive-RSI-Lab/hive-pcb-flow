## 2026-12-24 [schematic][layout] Half-bridges were drawn as boxes joined by names
Found on the schem-readable rating of a brushless motor driver, 2026-12-24.

Fresh readers gave the redrawn power stage 3 and then 3.5 of 5. Its six
transistors were plain boxes with eight pins each, and every phase was cut into
names, so nothing on the sheet looked like a half-bridge. schem_lint had
nothing to say about either.

`_layout_bridge` stacks each pair: supply on top, high side, phase node, low
side, shunt, with the gate resistors on the left and the snubbers on the right.
It places nothing unless every part on a pair's gates has a place. That alone
was not enough, because two stacked boxes still read as two chips.
`_draw_box_fets` gives those parts a transistor symbol in the site copy only.
It takes the type from the circuit, never from the part's name, and the sheet
goes back to its boxes if the netlist or ERC gets worse. A fresh reader gave
the result 4.

Lesson: look at the symbol before the wiring. A part drawn as a box hides what
the circuit is, however well the wires around it run.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_half_bridge.py (each pair is stacked and wired, and is cut without the rule)
