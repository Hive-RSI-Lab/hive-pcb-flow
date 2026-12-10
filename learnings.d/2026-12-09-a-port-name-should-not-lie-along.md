## 2026-12-09 [schematic][layout] A port name should not lie along its own wire
Found on a readability sweep of the 54 boards-site boards, 2026-12-09. The
redraw places a hierarchical or global label on a short stub off the pin. The
stub planner only counted crossings with other nets, so it could lay the name
box over its own net's wire, or run the stub one grid pitch beside that wire.
The name then reads as struck through and the two parallel lines look like
two nets (linux-computer: 9 close-wire pairs, most of them a stub hugging its
own wire).

The fix (scripts/schem_layout.py `_on_own_wire`, `_beside_own`, `_plan_stub`)
counts own-net wire under the name box and own-net wire one pitch beside the
turned leg, and keeps the old plan whenever the new one is no better on
other-net hits. Nets do not change; the netlist check still refuses any sheet
whose circuit moved.

Measuring trap: schem_lint's text boxes come from pdftotext, and kicad-cli's
Type 3 stroke fonts give a line height that depends on which glyphs land in
the font subset. Moving three labels on one sheet changed the line height from
2.52 to 4.09 mm and made unmoved texts "overlap". Compare text counts only
after checking the overlapping texts actually moved.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (name not along own wire, stub not one pitch from own wire)
