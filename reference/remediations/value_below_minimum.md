# value_below_minimum

A part's value less its tolerance is under the least value its parts.json line says the circuit needs.
An error (#1595). A 1 uF 10 % capacitor where a regulator asks for at least 1 uF can arrive as 0.9 uF.

- Emitted by: scripts/check_ratings.py (kind="value_below_minimum", error, one per part)
  Gate: verify (P8, via verify_all.py).
- Fields: refs, value (nominal), low (less the tolerance), limit (the line's `value_min`), rating
  (where the tolerance came from).
- `value_min` is a key on the parts.json line: "1uF", "4k7", or a number in F, H or ohm. A line
  without it is not judged.
- The tolerance is the line's Tolerance attribute, else the one written in the value, else the letter
  in the part number, else the usual one for the kind, and then the message says it was assumed.
- A capacitor's loss under DC voltage, with heat and with age is not in it: check_decoupling and
  check_ldo_esr judge that.
- Fact `value_minimums` lists each part judged; one with no readable value is in `not_judged`.

## Is it real?
Find the minimum in the datasheet of the part that needs it. If it is already a derated figure
("effective capacitance"), hold the derated value against it, not this one. If the message says the
tolerance was assumed, look the part up and fill in its attribute.

## Fix ladder (cheapest first)
1. The next value up in the same package.
2. The same value in a tighter tolerance.
3. Two in parallel, if the board has room.

## Do not
- Do not lower `value_min` to the part's low end: it belongs to the circuit, with its source in
  `role`.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
