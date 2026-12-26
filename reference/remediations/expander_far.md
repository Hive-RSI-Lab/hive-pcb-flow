# expander_far

Most lines of an I/O expander are over 20 mm long, and in another place they would add up to at
least 30 % less. An expander needs only two or three wires to the microcontroller, and one wire to
each part it serves, so it belongs beside those parts.

- Emitted by: scripts/place_metrics.py (P6 place gate, family `port_pins`)
- Severity: warning
- Fixer domain: placement   Scripts you may use: place_edit.py, place_metrics.py, render.py
- Fields: pos and refs (the expander), lines (port lines counted), long (how many are over 20 mm),
  mm (total length now, the bus counted), to (x, y of the shortest total), to_mm (the total there)

## Is it real?
- Lengths are straight lines from pad to pad. `to` is a point, not a free place: another part may
  stand there.
- When the parts it serves lie on opposite edges, no place is near them all. Look at `to_mm`.

## Fix ladder (cheapest first)
1. Move the expander, with its decoupling capacitor and address resistors, to the free place nearest
   `to`. Run place_metrics again: its pins may now want another order (`pins_wrong_side`).
2. When its loads stand in two groups far apart, use two smaller expanders, one beside each.
   That is a schematic change: a new address and a line in the firmware's table.

## Do not
- Do not leave it beside the microcontroller to keep the bus short. The bus is the cheap part.
- Check the bus length and its pull-ups when the expander moves far away.

## Verify
- Re-run `place_metrics.py` with the same `--constraints`: no `expander_far` for the part.
