# power_polarity_unmarked

A connector or battery holder takes power on two wires, one supply and one ground, and nothing in sight
says which is +. A warning (#1595). Someone with two bench leads, or making the cable, has to guess, and
the wrong guess puts the supply in backwards.

- Emitted by: scripts/check_silk.py, scripts/lib/silk_labels.py (kind="power_polarity_unmarked",
  warning, one per connector). Gate: verify (P8, via verify_all.py).
- Fields: ref, plus_pads (the pads the + goes beside), plus_net, minus_net.
- A mark is a "+", a "-", the supply's name or the ground's, within 5 mm and 0.5 mm nearer its own pad
  than the other pole's. One text with both ("+ 12V -", "CENTRE +") passes, and so does a drawn plus.
- Not a mark: a pole number, one title centred between the pads ("5V OUT"), or anything under the
  fitted part. A mark on the back counts for a through-hole part.
- Judged: refs J, CN, P, X and BT with exactly one supply net and one ground net, a keyed plug or a
  barrel jack too. Left out: USB, `mating_pairs`, and a part that has `pin_labels_missing` already.

## Is it real?
Look at the board render from the side the cable goes in. If you can't tell + from - with the connector
fitted, it is. A key only stops the plug going in backwards; it doesn't stop a cable wired backwards.

## Fix ladder (cheapest first)
1. Print "+" beside the pads in `plus_pads`, outside the connector's body, 1 mm tall or more. Add "-"
   or "GND" by the other if there is room.
2. For a barrel jack, print "CENTRE +" beside it.
3. No room: move the nearest reference or value text, or print the mark where the wires come in.

## Do not
- Do not put the + from the pin number alone. Read which pad is on the supply net in the finding;
  the two sides of a plug are easy to mirror. A + by the wrong pole is `silk_polarity_wrong`, an error.
- Do not count the mark as reverse protection. The circuit still needs its own.

## Verify
```
bin/pcb-flow check_silk --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
```
