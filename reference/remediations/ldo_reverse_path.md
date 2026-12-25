# ldo_reverse_path

A linear regulator's datasheet limits VOUT to VIN plus a little, its output net holds more than 10
times the capacitance of its input net, and no diode runs from output to input. When the input drops
or is hot-plugged, the output stays up and current flows back through the regulator.

- Emitted by: scripts/check_ratings.py (kind="ldo_reverse_path", warning). Gate: verify (P8).
- Fields: ref, net (the output), pins.
- Not judged (facts `not_judged`): no extraction, no VOUT rating row, or a capacitor whose value
  can't be read. A load that pulls the input down faster than the output isn't looked for.

## Is it real?
Read the VOUT row in the absolute maximums, and the reverse-current section. A part with reverse
protection should have a VOUT row that doesn't follow VIN; fix the extraction if so.

## Fix ladder (cheapest first)
1. Less output or more input capacitance, within what the datasheet asks for.
2. A Schottky from OUT (anode) to IN (cathode).
3. A regulator with reverse-current protection.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts
```
