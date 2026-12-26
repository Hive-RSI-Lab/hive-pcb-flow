# pair_sides_apart

One half of a differential pair goes to a part on one side of the ball grid and the other half to a
part on another side. The halves have no side in common to leave by, so they part inside the grid.

- Emitted by: scripts/place_metrics.py (P6 place gate, family `pair_escape`)
- Severity: warning
- Fixer domain: placement   Scripts you may use: place_edit.py, place_metrics.py, render.py
- Fields: pos (between the balls), net and other_net (the halves), refs (the ball-grid part), balls,
  sides (the sides each half faces)

## Is it real?
- Each half is measured to its nearest pad on another part. A test point, a bias resistor or an ESD
  part on one half only can be that nearest pad. Look at where the pair itself goes.

## Fix ladder (cheapest first)
1. Put the two series or termination parts of the pair side by side, on the way to its far end.
2. Move a test point or bias resistor to the far end, past the grid.
3. Only then look at other pins.

## Do not
- Do not route the halves round opposite sides and match the lengths afterwards. They stop being a pair.

## Verify
- Re-run `place_metrics.py` with the same `--constraints`: no `pair_sides_apart` for the net.
