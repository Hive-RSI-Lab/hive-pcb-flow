# gate_r_below_floor

The resistors between one gate-driver output and the FET gates it drives come, taken together, under
the lowest series gate resistance the driver's datasheet allows. An error (#1595). The usual way in is
one resistor per FET: 3.3 ohm at each of two gates passes a 2 ohm floor part by part, and the output
sees 1.65 ohm.

- Emitted by: scripts/check_ratings.py (kind="gate_r_below_floor", error, one per output net of each
  driver)   Gate: verify (P8, via verify_all.py).
- Fields: refs, net (the output's), pin, ohms (what the output sees), limit_ohm, parts (the resistors
  counted), rating (where the floor came from).
- The floor is the extraction's `gate_r_min` ({pins, min_ohm, optional, source}). `optional: true`
  lets a gate sit straight on the output, and still holds a resistor that is fitted.
- Resistors in a row add, branches are in parallel, a net tie or a bead is 0 ohm. Unfitted parts and
  anything to ground or a known supply are left out. Nominal values, no tolerance.
- Fact `gate_resistance` lists each output judged. A driver with no `gate_r_min`, an unreadable
  resistor, a FET whose gate pin is not known, an output with no gate behind it, and a path through a
  diode are named in `not_judged`.

## Is it real?
Read the sentence in the driver's datasheet: it is often in the application section, and says whether
the figure is per output pin or for each FET. Per FET: compare each resistor on its own, and correct
the extraction. Then open the schematic at the output and count the resistors that reach a gate.

## Fix ladder (cheapest first)
1. Raise the resistors so that together they clear the floor: N equal ones each need N x the floor.
   Recheck the switching loss, the gates turn on slower.
2. One shared resistor at the output, plus a small one per gate against ringing between the FETs.
3. A driver output for each FET, or a driver with a lower floor.

## Do not
- Do not enter an example circuit's resistor as the floor.
- Do not mark the floor `optional` because the board works on the bench: the limit protects the
  driver's output from the ringing on a fast edge.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
