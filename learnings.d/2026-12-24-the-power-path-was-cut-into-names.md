## 2026-12-24 [schematic][layout] The power path was cut into names and the lint counted nothing
Found on the schem-readable rating of five new boards, 2026-12-24.

A fresh reader gave the redrawn buck converter 2 of 5. Its main path, input
connector, fuse, reverse-polarity transistor, converter, inductor, output, was
six pieces joined by net names, and the switch node ran back over the chip.
schem_lint had 0 on every count: it sees touching text and stray wires, and a
path cut into names has neither.

`_layout_power` now draws that path as one wired line, left to right, with
each net's capacitors and dividers hung under it. It places nothing unless the
whole shape is there, so a board it doesn't know keeps the general layout.

The first full redraw still came out on A2 paper with a ground mark beside the
switch wire. The clean-up passes ran only where a name stood in for a wire, and
this path leaves none. They now run on it too; the sheet is A3, every lint
count is 0, and a second fresh reader gave it 4.

A clean lint says nothing about whether the sheet can be followed. A new kind
of board needs a reader before its drawing is called good.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_power_path.py (the main path is wired from connector to connector, and is cut without the rule)
