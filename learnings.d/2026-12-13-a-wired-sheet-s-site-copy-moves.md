## 2026-12-13 [schematic][layout] A wired sheet's site copy moves its text, never its wires
Found on the schem-readable cold rating, 2026-12-11 (fix E, gaps row 361).
schem_layout skips a sheet a board generator already wired, so its part
names, values and power names stayed where the generator put them: on pins,
on parts and on each other. Electrometer's analog sheet kept a -2V5A name
touching GND_S at U203, and lite-main had 13 text_touch, all on sheets the
redraw never reached. Moving the source's wiring is the board owner's call,
but the site draws its own copy of every sheet (`--out-dir`).

Now, on that copy only, `_settle_wired_text` exports the sheet with kicad-cli,
reads the printed words the way schem_lint does, ties each shown Reference
and Value to its words, and steps each one that touches other text, a wire,
a pin line or a part body to the nearest clear spot within 5.08 mm (0.635 mm
steps, 0.25 mm room, inside the frame, off the title block). Only the
field's `(at x y)` changes and the symbol is marked `fields_autoplaced no`;
no wire, label, pin or symbol moves. The sheet goes back as it was if its
netlist changes or any of text_text, text_touch, text_wire, text_part rises.
In place (no `--out-dir`) nothing moves.

On 54 boards (origin/main sources, site copies, main vs branch): 149 fields
moved on 14 boards; text_touch 227 to 153, text_text 439 to 410, text_wire
210 to 195, text_part 239 to 213; no count rose on any board, close_wires
24 to 24, no new layout failure. What stays is mostly label on label, which
this pass leaves alone (a label is part of the wiring).

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (the site copy of a wired sheet moves text off a part)
