## 2026-12-24 [schematic][audit] The label audit boxed net labels across their wire

Found on blinky2 and a motor driver's MCU sheet, 2026-12-24.

`schem_refdes.audit_sheet` centred a net label's box on its wire. KiCad prints the text above a level wire and left of an upright one, 1.09 mm from wire to text centre. A name standing on the wire over a hanging LED was therefore reported as printed on the LED. The band kept round a pin for its number also ended in a round cap, 0.7 mm past the pin's tip, where nothing is printed.

Trusting that report made the layout keep names off short wires that have room for them. The box now sits where the text prints, the band ends at the tip, and `schem_layout` takes its offset from the same constant. When an audit and the drawing disagree, render the spot and look before changing the layout.

Triage: now L2 | target L2 | owner scripts/schem_refdes.py | status done | note tests/test_schem_label_audit.py
