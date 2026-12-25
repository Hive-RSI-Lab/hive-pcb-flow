## 2026-12-25 [schematic][layout] A centred note was measured as if it started at its anchor
Found redrawing PCB-0005-A, 2026-12-25. KiCad centres a sheet note on its anchor when its
`effects` name no side. `schem_refdes.Sheet` took such a note to start at the anchor and run
right, so the left half of each line was not counted at all.
When the packing moved a page's groups to a smaller sheet, it put the anchors at the frame and
nine words of the notes went off the left edge of the paper. The netlist check cannot see that.

Now a note with no side named has its box centred on its anchor. Labels are as before: they
hang off their anchor whether or not a side is named.

Lesson: when code works out where text is drawn, check the default as well as each named
setting against a page the tool itself drew.

Triage: now L2 | target L2 | owner scripts/schem_refdes.py | status done | note tests/test_schem_note_box.py
