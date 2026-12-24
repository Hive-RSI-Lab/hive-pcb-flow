## 2026-12-24 [schematic][layout] A supply with load sharing needs its own drawing, and data names stay at their pins
Found on the schem-readable rating of five new boards, 2026-12-24.

A fresh reader gave the redrawn power sheet of a battery node 2 of 5. A USB
connector, a charger, a cell, a diode and a transistor that share the load, and
a regulator stood apart, joined by rail names only. The converter shapes in
`_layout_power` need an inductor, so neither of them fitted.

`_Share` draws it as two wired lines. The input runs along the top through the
diode to the regulator. The charger and the cell are on the line under it, and
the transistor stands between the two where it joins them.

Three traps on the way:

- The connector has each USB data line on two pins, in turns. Wiring them out
  to the surge part ran through the names beside them. Those nets now carry
  their names on short stubs at the connector (`named`), and no wire leaves.
- A net marked `drawn` is finished: nothing joins its other pins later. A test
  point on such a net was cut off, the self-check refused the drawing, and the
  sheet fell back to the old one without a failed check. `settle` names the
  test points' nets instead. Give a new shape's fixture a test point on every
  net that allows one.
- The headings are read off the finished drawing, where the charger is turned
  and the transistor flipped, so the shape no longer matched and seven of eight
  headings were missing. `_block_titles` now also asks with the parts unturned.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_power_path.py (both lines are wired end to end, and are cut without the rule)
