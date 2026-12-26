# lane_order_crosses

Several differential pairs run between the same two parts, or from one connector back to itself, and
the order of their pads makes some of them cross. Each crossing costs a pair two layer changes, and
near a fine-pitch connector there is seldom room for them.

- Emitted by: scripts/place_metrics.py (P6 place gate, family `lane_order`)
- Severity: warning. Info when `placement.lane_order_fixed` names the parts, or when no other order
  has fewer crossings.
- Fixer domain: schematic   Scripts you may use: place_metrics.py, render.py
- Fields: pos (the middle of the pairs' pads), refs (the part or the two parts), pairs (the ones that
  cross), crossings (the count), best (crossings and order: the lane map with the fewest)

## Is it real?
- The count is for pairs drawn side by side on one layer. Pairs that leave different depths of pad
  rows, or different sides of the board, are not held against each other.
- A ball grid is not judged. `metrics.lane_order` lists it with `not_judged`.
- `best` only trades lanes of one kind (receive with receive), read from the pin names. Check that the
  chip, the protocol and the software accept that map. A loopback tester usually does. PCI
  Express has only a full reversal, and that one is optional: read the chip's datasheet.

## Fix ladder (cheapest first)
1. Change the lane map in the schematic to the order in `best`, bring the netlist into the board, and
   run place_metrics again. Write the new map on the schematic and tell the firmware's owner.
2. If only the polarity is swapped, ask whether the receiver can invert it in a register. Then swap p
   and n in the schematic instead of on the board.
3. For a link between two parts, try the second part turned round or on the other side of the board.
   A part that mates from outside stays where it is.
4. If something outside the board sets the map, state it: `"lane_order_fixed": [{"refs": ["J401"],
   "reason": "the module maps its lanes"}]` in constraints `placement`. Then plan the layers for the
   crossings before routing.

## Do not
- Do not write `lane_order_fixed` only to clear the warning. The reason names who sets the order.
- Do not leave the crossings to the router: it finds a way with vias the loss budget did not count.

## Verify
```
bin/pcb-flow place_metrics --pcb <ws>/kicad/<board>.kicad_pcb
```

## Sources
- scripts/lib/lanelib.py (the rule); reference/constraints_schema.md, `placement.lane_order_fixed`
- issue #2104: a loopback tester whose three connectors had 28, 12 and 6 crossings with the lanes tied
  by number, and none with neighbouring pads tied
