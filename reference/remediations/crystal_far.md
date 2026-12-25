# crystal_far

A crystal's longest line to the chip it clocks is over 12 mm, in a straight line between pad centres.
The line adds stray capacitance, which pulls the frequency, and it picks up noise. Far enough, the
clock starts late or not at all.

- Emitted by: scripts/place_metrics.py (P6 place gate) and scripts/check_crystal.py (P8, via verify_all.py)
- Severity: warning, so both gates pass with it. `place_judge.py` counts it in its `legal` score, and
  routing waits for that score.
- Fixer domain: placement   Scripts you may use: place_edit.py, place_metrics.py, render.py
- Fields: pos (the crystal's pad), net, refs (the crystal and the chip, sorted by name), pin,
  dist_mm, limit_mm

## Is it real?
- The distance is a straight line, so the track is usually longer still.
- Check that the part is a crystal. An oscillator has a supply pin and is left alone; one whose supply
  net has an odd name can be read as a crystal. Then fix the net's name or the symbol's pin type.
- A line with one series resistor is measured to the chip behind it, not to the resistor.

## Fix ladder (cheapest first)
1. Before the board is placed: tie the crystal to its chip in constraints `placement.groups`, next to the
   group that ties its load capacitors to it, and seed again: `{"name": "xtal-u1", "anchor": "U1",
   "members": ["Y1"], "pin": "5"}`, the pin being one of the chip's oscillator pads.
   Once it is placed: move the crystal and its two load capacitors together, beside the chip's oscillator
   pins and on the chip's side of the board (place_edit.py --ops). Keep the gap the chip's own layout
   guide asks for: Espressif wants at least 2.0 mm between an ESP32-S3 and its crystal.
2. If another part is in the way, move that part first. One that is tied to no pin (an LED, a bulk
   capacitor, a pull-up) gives way to the crystal.
3. If the oscillator pins face away from the free room, turn the chip, then place its capacitors again.
4. On a routed board, take up the crystal's tracks and route them again after the move (route_edit.py).
5. If nothing brings it within 12 mm, ask for an oscillator in OPEN. It drives a logic level, which may
   run further.

## Do not
- Do not put the crystal on the other side of the board to shorten the number: the vias add capacitance.
- Do not move the crystal and leave its load capacitors behind.
- Do not route another signal under the crystal or between its two lines. No check looks for that yet.

## Verify
```
bin/pcb-flow place_metrics --pcb <ws>/kicad/<board>.kicad_pcb
bin/pcb-flow check_crystal --pcb <ws>/kicad/<board>.kicad_pcb
```

## Sources
- Microchip, dsPIC33AK512MPS512 Family Data Sheet, 2.7 External Oscillator Layout Guidance (12 mm)
- ST, AN2867 (as close as possible, no number); Espressif, ESP32-S3 Hardware Design Guidelines (2.0 mm)
- scripts/lib/crystallib.py (the rule); docs/failure-modes.yaml ANA-10
