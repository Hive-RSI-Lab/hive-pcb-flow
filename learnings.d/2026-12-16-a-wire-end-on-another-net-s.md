## 2026-12-16 [schematic][layout] A wire end on another net's wire is a false short that no netlist check sees
Found on the schem-readable site sweep, 2026-12-15 (fix L, gaps row 366).
In pd-trigger's site copy, J1's GND wire and GND symbol ended at
(88.9, 165.1), on the middle of the VBUS wire, with no junction dot. KiCad
joins a wire only at its ends or at a dot, so the netlist compared with the
source showed no change, ERC was clean, and wire_cross (which counts only
wires that pass right through each other) stayed 0. A reader sees GND
tied to VBUS. schem_layout's own Sheet model treats an end on a wire's
span as joined, so later passes could also take the two nets for one.
Scanning fix K's site copies found 32 such touches on 18 sheets of 12
boards; the sources had none.

Now schem_lint counts wire_touch: a wire end or a visible pin strictly
inside a level or upright wire with no junction there. It is in measure(),
so every gated site pass refuses a move that adds one, and the CLI takes
--max-wire-touch. The redraw's loop router now keeps to zero crossings on
the site copy (keep_cross=0 when crossless), so a run that would cross
becomes a label. On the 13 boards that had touches or extra crossings,
the new copies have no touch, no sheet above its source's crossings, no
netlist diff and no ERC change.

Lesson: a netlist diff proves the copy's connections are unchanged; it
cannot prove the drawing shows them. Any check of a redraw needs a count
of what a reader would take for a connection: crossings, ends on spans,
marks on other nets' wires.

Triage: now L2 | target L2 | owner scripts/schem_lint.py | status done | note tests/test_schem_lint.py (wire_touch: end on a wire counts, a real tee passes)
