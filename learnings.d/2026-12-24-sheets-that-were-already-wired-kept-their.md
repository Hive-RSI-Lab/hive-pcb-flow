## 2026-12-24 [schematic][layout] Sheets that were already wired kept their transistors upside down
Found on the schem-readable redraw of three boards, 2026-12-24.

The redraw turns a P-channel part so that its supply enters from above, but
only on sheets it places itself. Seven parts sat on sheets it skips because
they already have wires. On the heater board Q31 had its 12 V supply hanging
under it and the load it feeds above.

`_flip_wired_parts` turns such a part over where it stands, on the site's copy
only. The part is mirrored about its gate, and the short wires, names and
supply marks on its other two pins are mirrored with it. A supply mark always
ends pointing away from the part. A part whose pins run on to another part is
left, and so is one whose turn moves a net or raises any lint count.

A turn that is refused gets one more try with the names on its pins pulled in
level with the pin. On the electrometer the relay coil's short tail, turned
over, stood in line with the gate's wire below and the two read as one.

It runs before the pass that wires repeated names together. That pass ties the
part's pins to others, and the part could no longer turn.

Lesson: when a sheet is skipped, list what the skipped pass would have fixed
there. The report said "already wired" and nobody saw the seven parts in it.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_flip_wired.py (a wired P part turns with its supply and load, and stays when a net or a count would suffer)
