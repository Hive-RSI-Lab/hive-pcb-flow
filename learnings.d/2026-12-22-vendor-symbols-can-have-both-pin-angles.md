## 2026-12-22 [schematic][layout] Vendor symbols can have both pin angles half a turn out
mains-psu's `mains.kicad_sch` never got a redrawn copy: the self-check found
BR1 pins 1 and 2 joined (#1964). BR1 was fine. The short was at C3, whose
symbol has its pins at +-5.08 with angles 0 and 180, so each pin says its wire
leaves toward the other. `_turn` stood the part upside down, and `_lay_bank`
then drew its rail and its ground along one row.

`Sym.inward` is true for a two-pin part with both pins like that, and
`pin_out` then turns the direction round: where the pins sit is right, the
angle is not. One odd pin alone is left as it is. In the 57 boards' 224 sheets
four parts are drawn this way: C3, and an electrolytic each on pcb-0023-a's
stage and pcb-0026-a's power_in and power_stage.

Such a symbol also draws its pin lines away from the body, so C3 stood in a gap
and read as not connected; no lint count sees that, only a look at the render.
In the site copy `_face_pins_out` turns both lines round in the sheet's embedded
symbol and makes each long enough to reach the plate. The board's own file keeps
its symbol: there the library is what to mend.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (a bank with backward pin angles draws as one with right angles)
