# pinned_side_wrong

A part sits on the other side of the board than constraints `placement.sides` says. The side was
pinned for a reason outside the layout: a socket that mates from the top, a display, a button, a
sensor that looks out, a heatsink. On the other side the part is mirrored, so the board can be
correct in every electrical check and still not fit its enclosure.

- Emitted by: scripts/place_metrics.py (P6 place gate, family `sides`)
- Severity: error
- Fixer domain: placement   Scripts you may use: place_edit.py, place_metrics.py, render.py
- Fields: pos (the part's centre), refs (the part), side (where it is), want (where the pin puts it)

## Is it real?
- Read the entry's `reason` and requirements.md. If the brief changed and the part now belongs on the
  other side, the entry is wrong, not the board: correct `placement.sides`.
- place_anneal never flips a pinned part. So the part was on the wrong side before annealing, from an
  imported layout, a hand edit or a script, and annealing again won't move it over.

## Fix ladder (cheapest first)
1. Flip the part before anything is routed, `{"op": "flip", "ref": "J2", "side": "front"}`
   (place_edit.py --ops). Then anneal: a flipped part is mirrored, so its neighbours no longer face
   the right pins.
2. A group that belongs beside the part (its ESD part, its decoupling) goes to the same side with it.
   Pin those too if they have to stay there.
3. On a routed board, take up the tracks to the part, flip it, and route those nets again
   (route_edit.py).
4. If the part has no room on the side it is pinned to, ask in OPEN. Don't drop the pin.

## Do not
- Do not delete the `placement.sides` entry to make the gate pass.
- Do not turn the part by 180 degrees in place of a flip: the pads stay on the wrong copper layer.

## Verify
```
bin/pcb-flow place_metrics --pcb <ws>/kicad/<board>.kicad_pcb
bin/pcb-flow render <ws>/kicad/<board>.kicad_pcb
```

## Sources
- reference/constraints_schema.md, `placement.sides`
- scripts/lib/placelib.py side_violations (the rule)
- the first run by a newcomer, 2026-12-24: a USB-C socket pinned to the front went through the place
  gate on the back, seen only in the render
