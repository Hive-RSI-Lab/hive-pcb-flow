## 2026-12-09 [schematic][layout] A wire should leave room for a pin's name
Found on step 3 of the readability sweep of the 54 boards-site boards,
2026-12-09. Two causes put a port name on a wire:

1. The router reserves only the stub cells out from each pin. On stereo-amp
   the RINN net ran first as a vertical wire four cells in front of U1's pins
   2 to 4, just past their stubs, so the SDZ and RINP names found no clear
   spot later and landed on it. Now `_reserve_pins` also marks cells 4 to 8
   out from each pin as that pin's name room (`Drawing.fronts`), and `_route`
   charges another net `FRONT` a cell to pass through it. It is a cost, not a
   block, so a crowded sheet still routes.
2. The straight-stub case of `_plan_stub` did not count own-net wire one pitch
   beside the stub (the turned case already did). On flex-link the LOOP_N3
   wire left its pin one row up, and the name's stub then ran right under it.

Name room is a guess: the router doesn't yet know which pins will end up
labelled. On led-panel it pushed a wire four cells out past a column of pins
whose nets later missed and were labelled there, 12 more names on wires. So
`redraw` scores each drawing (`_name_hits`: names on another net's wire, names
on each other) and, when that is not zero, draws the sheet again without name
room and keeps the lower score. The score counts only grid cells strictly
inside a name's box: rounding the box out to whole cells also counted wires
that only passed beside the text, and on led-panel's rgb sheet that picked the
drawing with 16 names on wires over the one with 4.

Nets do not change; the netlist check still refuses any sheet whose circuit
moved. Judge it with schem_lint's text_wire and close_wires counts against a
redraw from main, not against the raw sheets.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (wire keeps out of name room, straight stub not under own wire, redrawn without name room when names hit)
