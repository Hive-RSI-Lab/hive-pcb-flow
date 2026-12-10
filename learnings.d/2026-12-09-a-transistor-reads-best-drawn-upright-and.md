## 2026-12-09 [schematic][layout] A transistor reads best drawn upright, and the library symbol is not always upright at 0 degrees
Found on a readability sweep of the 54 boards-site boards, 2026-12-09. The
redraw kept each transistor at the angle the source sheet gave it, so a P-type
FET could come out with its source at the bottom (lumina-par Q101, bms-4s
Q403). KiCad's Device:Q_PMOS puts the drain up at 0 degrees, so a P-type part
placed with no turn is upside down by the usual convention.

The fix (scripts/schem_layout.py `_upright`) judges a transistor by where its
pins sit, not by its angle: N-type drain or collector up and source or emitter
down, P-type source or emitter up. A part already upright keeps its turn; one
that isn't gets the turn or flip that puts it upright, preferring the gate on
the left, then its own mirror, then its own angle. The pin moves keep every
net, and the existing netlist check still refuses a sheet whose circuit moved.
Dual parts and box-shaped symbols are not judged. schem_lint counts
`not_upright`.

Where else it applies: any symbol with a reading direction (diodes, regulators,
op-amps) where the angle alone does not say which way it faces.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (upright, kicad-cli nets kept, only transistors judged), tests/test_schem_lint.py
