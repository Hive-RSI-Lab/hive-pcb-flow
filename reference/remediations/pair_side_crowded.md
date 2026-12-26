# pair_side_crowded

More differential pairs leave a ball grid by one side than that side has ball rows. Boards this full
have been routed twice before anyone saw that some pairs had no way out.

- Emitted by: scripts/place_metrics.py (P6 place gate, family `pair_escape`)
- Severity: warning
- Fixer domain: placement   Scripts you may use: place_edit.py, place_metrics.py, route_escape.py,
  pin_swap.py, render.py
- Fields: pos (the middle of the side), refs (the ball-grid part), side (left, right, up or down on the
  board), pairs, rows, deepest (the pairs that start furthest in, first to give a new side)

## Is it real?
- It is a rule of thumb from two boards: 18 pairs on a side of 16 rows left ten trapped, and 9 on a
  side of 16 rows routed. More signal layers and via-in-pad make room; ask `route_escape.py --plan`
  what the grid's pitch allows.
- It doesn't say which pair will fail. `deepest` is only the order to move them in.

## Fix ladder (cheapest first)
1. Turn the part, or move one of the parts it talks to, so the pairs leave by two sides.
2. Before the pin table is frozen: move the `deepest` pairs to banks on another side, in the schematic
   and the FPGA pin file together.
3. Fan out the pairs first, with `route_escape.py`, and count what gets out before routing anything
   else. If pairs stay in, the layer count or the pins must change.

## Do not
- Do not spend router rounds on it. The room at the grid's edge is the same in each round.

## Verify
- Re-run `place_metrics.py` with the same `--constraints`: no `pair_side_crowded` for the part.
