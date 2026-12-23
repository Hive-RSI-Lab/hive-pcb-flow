# debug_vtref_rail

The supply pin of an SWD debug header is on another rail than the one that powers the MCU's debug pins
(#1626). The probe sets its own drivers to the level it reads there, so a pin on 5 V drives 5 V into a
3.3 V MCU, and one on 1.8 V is too low for it to read.

- Emitted by: scripts/check_pinouts.py (kind="debug_vtref_rail", one per header; the rules are in
  scripts/lib/debug_vtref.py)   Gate: verify (P8, via verify_all.py).
- Severity: error when both rails' volts are known and differ by more than 5 %; warning when a rail's
  volts can't be read, so the two can't be compared.
- Fields: refs (the header, the MCU), net (the rail the pin is on), pin, standard, want (the rails that
  power the MCU's debug pins).
- Volts come from constraints.json `voltages`, else from the net's name. Two rails at the same volts are
  quiet, and so is the MCU's own rail through a small resistor, bead, diode or jumper.

## Is it real?
An error is. For a warning, read both rails' volts off the schematic: if they are the same, declare them
in constraints.json `voltages` and the finding goes.

## Fix ladder (cheapest first)
1. A warning on rails that match: declare both nets in `voltages`.
2. Move the header's supply pin to the rail in `want`.
3. The debug pins really swing to another supply than `want` says: check the MCU's datasheet for the IO
   supply of those two pins, then waive with that page in the reason.

## Do not
- Do not rename a net to make its volts read the same.
- Do not count on the MCU's pins being 5 V tolerant: with the MCU unpowered they often are not.

## Verify
```
bin/pcb-flow check_pinouts --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
```
