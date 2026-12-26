# pair_balls_apart

The two halves of a differential pair sit on balls that are not neighbours, so another ball or its
via stands between them. They can't leave the grid side by side.

- Emitted by: scripts/place_metrics.py (P6 place gate, family `pair_escape`)
- Severity: warning
- Fixer domain: schematic   Scripts you may use: pin_swap.py, place_metrics.py, render.py
- Fields: pos (between the balls), net and other_net (the halves), refs (the ball-grid part), balls,
  gap_mm, pitch_mm

## Is it real?
- Look at the part's ball map. Some makers do split a pair by one ball, and give the breakout for it:
  follow that drawing and leave the pins.
- On an FPGA the two halves must be the P and N pins of one IO pair. If they are not neighbours, check
  first that the symbol has the right balls.

## Fix ladder (cheapest first)
1. Move the pair to two neighbouring balls that do the same job (bank, voltage, clock capable) in the
   schematic, and change the firmware or FPGA pin file in the same change.
2. When the maker fixed the balls, route this pair first, by the maker's breakout, and match its
   lengths outside the grid.

## Do not
- Do not swap only one half to a nearer ball without reading what both balls are.

## Verify
- Re-run `place_metrics.py` with the same `--constraints`: no `pair_balls_apart` for the net. Then run
  erc and the netlist audit on the changed schematic.
