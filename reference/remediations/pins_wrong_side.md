# pins_wrong_side

Four or more plain nets leave a microcontroller or an I/O expander on the side facing away from the
part they go to. Each one has to go round the chip, and together they fill the space the other nets
need. A router then stops at the same count whatever the placement.

- Emitted by: scripts/place_metrics.py (P6 place gate, family `port_pins`)
- Severity: warning
- Fixer domain: schematic   Scripts you may use: pin_swap.py, place_metrics.py, render.py
- Fields: pos (the chip), refs (the chip), count, nets (net, pin, side it leaves, toward: the side its
  part is on, to: the parts), swaps (net, from, to, and `with` when it trades with another net),
  fixed (nets on the wrong side that need a certain pin, and why)

## Is it real?
- What a net needs is read from its name and from the parts on it. Read each net in `swaps` once: one
  that needs an ADC channel, a timer, an interrupt or a wake-up pin must land on a pin that has it.
- Check the new pin in the datasheet: its I/O supply bank (the same voltage as before), its state at
  reset, and any limit on current, speed or direction.
- `fixed` nets are left out of the count. A serial bus or a timer can often move to another set of
  pins, and that is a choice for the firmware's owner.
- A ball grid is not judged. `metrics.port_pins` lists it with `not_judged`.

## Fix ladder (cheapest first)
1. Before the pin table is frozen: change the pins in the schematic as `swaps` says, change the
   firmware's pin table in the same change, bring the netlist into the board and run place_metrics
   again. Tell the firmware's owner.
2. Turn the chip, or put it on the other side of those parts, when most of its nets are on the wrong
   side. Look at `fixed` first: those nets move with it.
3. When the pin table is frozen, leave the pins and plan the lines round the chip before routing: a
   layer and a lane for each.

## Do not
- Do not change the pin in the board file alone. The schematic and the firmware then disagree.
- Do not keep trying placements or router rounds on a stalled board with this warning.

## Verify
- Re-run `place_metrics.py` with the same `--constraints`: no `pins_wrong_side` for the chip. Then
  run erc and the netlist audit on the changed schematic.
